# `v3` Runtime Design 03: Standalone Egress Gateway (`EgressGate`) and Scoped Message Bus

Back to v3 Overview: [README.md](./README.md) | Core Concepts: [concepts.md](./concepts.md) | Global Decision Log: [../decisions.md](../decisions.md) (Related: **LD-1 / LD-3 / LD-5 / LD-10 / LD-11**)

---

## 1. Harness-Agnostic Standalone `EgressGate` and Dual-Track Collaborative Output (LD-3)

### 1.1 Why Decouple `EgressGate` Between the Thread Runtime and Channel Router

- **Do not embed it in Pub/Sub or the Router**: If a shared channel synthesizes corrective prompts and pushes them back to the model, invalid messages leak to other subscribers, the transport layer becomes tightly coupled to LLM prompts, and unbounded retry loops are introduced. The Channel Router must maintain a cold contract (accepting only structurally and authorization-valid `MessageEnvelope` payloads, and immediately returning a typed error otherwise).
- **Do not hardwire it inside Pydantic AI**: Relying on Pydantic AI's proprietary `output_validator` prevents reuse when integrating external black-box harnesses bridged through OAR (Claude Code, Codex, OpenCode, Pi, etc.).

Therefore, `EgressGate` sits as an independent module between the **Thread Runtime control shell and the Channel Router**, uniformly governing all tool and text egress across every harness:

```mermaid
flowchart TB
    Router["Channel Router (Scoped Message Bus)<br/>(Cold contract: accepts only validated MessageEnvelopes; rejects violations directly)"]
    subgraph Runtime["Thread Runtime (Harness-Agnostic Control Shell - Holds Lease & Retry Budget)"]
        Gate["Standalone EgressGate (Shared Rules Across All Harnesses)<br/>Path 1: Synchronous Tool/MCP Interception (reply_to / deliver_draft)<br/>Path 2: 4-State First-Line Buffered Stream Filter + Private Turn-End Recovery"]
        PA["Pydantic AI Harness<br/>Native Toolset + Text Stream"]
        EXT["External Harness (OAR / Claude / Codex...)<br/>Host MCP Server + Record Stream"]
        PA --> Gate
        EXT --> Gate
    end
    Gate -- "Only authorized & schema-valid messages" --> Router
```

### 1.2 Actor-Neutral Inbound Envelope and Dual-Track Egress Division of Responsibilities

A `Thread` does not assume inbound messages come from human users; every external message entering the model context is wrapped in a `MessageEnvelope`:

```json
{
  "message_id": "msg_019...",
  "seq": 42,
  "channel_id": "ch_019...",
  "message_kind": "chat | action_card | actor_signal | system",
  "from": { "kind": "user | thread | workflow | tool_job | system", "id": "u_123", "display_name": "Alice" },
  "to": { "kind": "channel | thread | workflow", "id": "ch_019..." },
  "origin": "user | notification | automation",
  "causation_id": "msg_019...",
  "correlation_id": "trace_...",
  "content": { "text": "...", "attachments": [] }
}
```

When rendered into an LLM `UserPromptPart`, a fixed header prefix is prepended (e.g., `[from: user:u_123 | channel: ch_019...]` or `[from: workflow:wf_09 | kind: actor_signal | origin: notification]`).

On the outbound side, to align with LLM post-training distributions and external harness text-stream conventions, **direct plain-text output is allowed as the primary response and works alongside the `reply_to` tool with a clear division of responsibilities**:

| Output Mechanism | Responsibility | Typical Scenarios |
| --- | --- | --- |
| **Direct plain-text output** (primary path) | **Primary response** at the end of a turn; the body remains 100% native Markdown, with only the **first line** carrying a lightweight addressing header (`@to: <actor_id>`), or outputting `DONE` alone to end silently | Standard Q&A, long-form analysis and code output, default root text streams of external harnesses |
| **`reply_to(to, content, attachments?)` tool** (auxiliary / multi-party path) | **Mid-turn communication**, **replying to multiple distinct recipients in a single turn**, or **sending structured payloads / managed attachments** | Sending a progress update before a long-running tool call, reporting back to an external workflow while notifying a user, or delivering messages across channels |

- **Deduplication rule**: If the full reply has already been sent via `reply_to` during the turn, outputting `DONE` at turn end is silently consumed by `EgressGate` and never enters the `Channel`. If the agent sends a progress update via `reply_to(to=X)` mid-turn and then delivers the final conclusion with `@to: X` at the end, both explicitly declare a recipient and are valid messages. Any **stray trailing text lacking `@to:` and not equal to `DONE`** is intercepted immediately and never accidentally broadcast.

### 1.3 Dual-Path Integration and the 4-State First-Line Buffered Streaming State Machine

1. **Path 1: Synchronous Tool/MCP Interception (`reply_to` / `deliver_draft`)**
   - Pydantic AI invokes the exact same `EgressGate.validate_and_commit(...)` through its Native Toolset, while Machine-hosted OAR harnesses invoke it through Worker's **`/mcp/runtime` MCP Server over the Reverse-H2 Transport Channel** ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §2.2).
   - If `to` is missing, the target is unauthorized, or the schema is invalid, `EgressGate` refuses to write to the `Channel` and returns a structured error (translated to `ModelRetry` / Tool Error in Pydantic AI, or standard MCP `isError: true` in OAR harnesses), letting the model self-correct natively within the current turn.
2. **Path 2: 4-State First-Line Buffered Stream Filter (Direct Plain-Text Output)**
   - Note: Native `ThinkingPart` / `<think>` blocks go directly to the private `Execution Stream` and bypass this state machine.
   - Every `text_delta` emitted by any harness passes through this state machine:

```text
[State 1: HEADER_BUFFERING]
  Buffer initial text_delta chunks (skip leading whitespace; buffer up to 128 bytes or until the first '\n')
  Do not push deltas to any chat channel during this phase (first-line latency ~5-10 tokens / ~100ms)
    │
    ├─ Matches valid `@to: <actor_id>` and passes send-permission check
    │    └─> [State 2: STREAMING_AUTHORIZED(target)]
    │          Strip the first-line addressing header (record in MessageEnvelope.to; frontend never displays raw `@to:` syntax)
    │          Stream subsequent body text at full speed after Loop-side coalescing/debouncing, exclusively to subscribers authorized to read target
    │
    ├─ Exact match for `DONE` (trailing whitespace only)
    │    └─> [State 3: SILENT_SUPPRESS]
    │          Push no message to any channel (if non-empty body unexpectedly follows, mark as violation at turn end)
    │
    └─ Missing header / invalid target / unauthorized / exceeded 128 bytes without newline
         └─> [State 4: VIOLATION_HOLD]
               Immediately stop pushing any deltas to chat channels (zero cross-recipient leakage; remains visible in internal debug stream)
               Stage the full body as a temporary draft (`draft_id`) and trigger low-cost private recovery at turn end
```

3. **`deliver_draft` Zero-Rewrite Recovery**:
   - When entering `VIOLATION_HOLD`, `EgressGate` does not force the model to rewrite an entire long response. Instead, within a bounded retry budget (e.g., max 2), the Thread Runtime initiates a private corrective round with the current harness (never entering the shared `Channel`; `ModelRetry` in Pydantic AI, or a private recovery turn in external harnesses), exposing two lightweight tools uniformly via Native Toolset / MCP:
     - `deliver_draft(draft_id, to)`: attaches the target recipient to the staged draft and delivers it directly (only ~20 tokens);
     - `discard_draft(draft_id)` / `DONE`: confirms the text was an internal working draft and silently discards it.
   - If compliance still fails after exhausting the retry budget, the turn terminates as `turn_failed(reason="egress_protocol_violation")`.

### 1.4 Scenario-Based Addressing Modes (`addressing_mode`)

- **`strict_addressed` (default; mandatory in multi-party scenarios)**: Whenever the owning `Channel` contains multiple active `Thread`s with the `member` role, active `v3_actor_links` (subagents / external workflows), or multiple valid communication targets, explicit `@to:` (such as `@to: channel:<id>` or `@to: thread:<id>`), `reply_to`, or `DONE` is required.
- **`implicit_default_recipient` (optional, strictly limited to pure 1:1 human direct chats)**: When the `Thread`'s sole owning `Channel` has exactly **1 active `member` `Thread` + 1 authorized human `chat_user`** and no active external `v3_actor_links`, as soon as `HEADER_BUFFERING` confirms the output begins with neither `@to:` nor `DONE` (determinable within the first 5-6 characters), it immediately binds `target = channel:<channel_id>` (`message_kind = chat`) by default and flushes the buffer for full-speed streaming with zero cross-stream leakage risk. The moment a second `member` `Thread` joins that `Channel` (seamless 1:1 to group-chat upgrade) or the `Thread` spawns a subagent / external workflow, the mode automatically escalates to `strict_addressed`.

---

## 2. Two-Layer Record Decoupling: Single-Thread Execution Observation Stream vs. Scoped Message Bus (`Channel`)

Real-world agent frontends typically display **actual chat messages, approval cards / collaboration callbacks, and collapsible internal tool steps** within the same conversation timeline. Accordingly, v3 splits `v3_thread_events` and `v3_channel_messages` into separate tables **not** to prevent the frontend from rendering internal events, but to satisfy two underlying engineering constraints: **lock-free single-writer guarantees per `Thread` via `fencing_token`**, and **preventing Agent A's 50 internal tool steps from polluting Agent B's LLM context in a multi-agent channel**.

| Dimension | Thread Execution Stream (Per-Thread Observation Stream) | Scoped `Channel` Bus (Durable Message Bus) |
| --- | --- | --- |
| **Ownership & Cardinality** | Strictly 1:1 owned by a single `Thread` (and via the `Thread`, strictly `N:1` uniquely mapped to its owning `channel_id`) | Owned by a single `ResourceGroup` (`1 : 0..N`); holds `1..N` `Thread`s within the same group (strictly `N:1`) |
| **Carried Payload** | `thinking_delta`, `tool_call`, `tool_result`, unverified debug text, `usage`, `turn_started/ended`, `checkpoint_saved`, `worker_lease_expired`, `config_version_changed`, `context_rebuilt` | Structured `MessageEnvelope` (distinguished by `message_kind`: `chat \| action_card \| actor_signal \| system`): human chat messages, `EgressGate`-authorized agent replies and `STREAMING_AUTHORIZED` body streams, `PendingAction` approval cards, external workflow `handoff`/`report` signals, subagent reports, async tool callbacks, and system notifications |
| **Persistence & Coalescing Strategy** | **Milestone facts are written synchronously to DB** (`v3_thread_events`, monotonic `seq`, protected by the `Thread`'s lease `fencing_token`); **high-frequency deltas are coalesced/debounced on the Worker side** (reusing/extending v2 `event_coalescer.py`, 100ms / 4096 chars) and published only to Redis Pub/Sub | **100% of committed messages are written transactionally to DB first** (`v3_channel_messages` + targeted `v3_inbox_deliveries`) before publishing notifications; `STREAMING_AUTHORIZED` live body deltas are likewise coalesced/debounced on the Worker side and published to Redis Pub/Sub |
| **Frontend Presentation & Multi-Agent Boundary** | Aggregated and pushed inline over `WS /v3/stream` when `include_execution_steps = true` is enabled under authorization (or subscribed independently via `thread:<id>`), unambiguously collapsed and attached to the owning `Channel` timeline via `turn_id` / `causation_message_id`; **strictly forbidden** from being injected into any other agent's LLM context | Forms the **single ordered collaborative backbone timeline** for the session / group chat / task; in multi-agent setups, wakes targets selectively according to `dispatch_policy` and enforces LLM context-isolation filtering on targeted `actor_signal` messages (see §4.2) |

---

## 3. Dataflow Pattern: Write-Ahead Durable Log + Live Fan-Out

### 3.1 Why Not Use a "Mandatory Always-On Background Pub/Sub History Collector"

If a long-lived background subscriber listens to ephemeral Pub/Sub and writes into a history database, any consumer restart, backlog, or disconnect causes silent history loss or permanent divergence from runtime `Checkpoint` state. v3 adopts **Write-Ahead Durable Log + Live Fan-Out**:

```mermaid
flowchart LR
    Host["Host Control Plane (HTTP Control)"] -- "HTTP Control API" --> GW["dify-agent-gateway<br/>(Stateless - N Replicas)"]
    GW -- "Transactional write: messages / inbox / signals<br/>Read durable history by after_seq" --> DB[("v3 PostgreSQL<br/>channel_messages<br/>thread_events (seq)<br/>inbox_deliveries")]
    DB -- "SKIP LOCKED claim<br/>Lease + Fencing Token" --> WK["dify-agent-worker<br/>(Loop Worker Pool - M Replicas)<br/>Pydantic AI / Harness - EgressGate - Reverse Tunnel"]
    WK -- "Milestone facts / Checkpoint / Authorized messages (sync write)" --> DB
    WK -- "Coalesced Ephemeral Deltas<br/>+ Committed Seq notifications" --> LivePubSub["Redis Pub/Sub<br/>(Live Deltas & Control Nudges)"]
    GW -- "Wake / Steer / Cancel / Revocation nudges" --> LivePubSub
    LivePubSub -- "Live Fan-Out" --> GW
    LivePubSub -- "Control nudges (active Threads only)" --> WK
    GW -- "Multiplexed WS /v3/stream" --> Edge["Host Edge WS Gateway / Standalone Client<br/>(Instant live view; catch up via after_seq on reconnect)"]
    DB -. "Optional: async catch-up by seq cursor" .-> Proj["Audit / Billing / External Trace Projection"]
```

### 3.2 Exact Responsibilities of the Two Reader Roles

1. **Ephemeral Real-Time Consumers for Frontends / Upstreams (Ephemeral Observer)**: Subscribe via `WS /v3/stream` (**LD-1**). The server first streams `replay_event` frames from DB for `seq > after_seq` up to `replay_end`, then seamlessly transitions into `live_event` (advancing the cursor), `execution_step`, and `ephemeral_delta` (does not consume `seq`, not backfilled after disconnect). Slow subscribers are actively disconnected via `slow_subscription` / `4008 slow_consumer` and automatically converge on reconnect using their latest `seq`.
2. **Always-On Background Components (running inside `dify-agent-worker`, all backed by PostgreSQL durable logs as the source of truth)**:
   - **Loop Worker Pool**: Consumes PostgreSQL `has_pending_work` / `v3_inbox_deliveries` (Redis nudges reduce latency; DB fallback guarantees zero loss);
   - **Lease Reaper & GC Loop**: Sweeps expired leases and reclaims retired resources based on DB state;
   - **Optional Async Projector**: Asynchronously syncs aggregated metrics externally by durable `seq` cursor, catching up with zero data loss across restarts.

---

## 4. Unified Homogeneous `Channel` (Strict `N:1` Scoped Message Bus) and Multi-Agent Topologies

Following the entity ownership and reference-edge contracts in [concepts.md](./concepts.md) §1-3, v3 no longer splits `Channel` into two kinds (`thread_mailbox` and `room`), nor does it degrade into a separate `Thread Inbox` API for headless `Thread`s. Instead, it converges on a **single, homogeneous, strict `N:1` scoped durable message bus model** (communication topology is orthogonal to physical `Machine` mounting; see [04-machine-and-stub.md](./04-machine-and-stub.md)):

```mermaid
flowchart LR
    subgraph SameRG["Single Homogeneous Channel as Group-Wide Unified seq Source of Truth (All via Single POST /v3/channels/{id}/deliver)"]
        subgraph HeadlessMulti["Topology 1: Headless Multi-Node / Pipeline (0 chat_user + N direct-role Threads)"]
            WF["External Orchestrator"] -- "to=thread:T1 / T2 (actor_signal)" --> C0["Primary Channel C0 (Sole seq Source of Truth)"]
            C0 -- "Deliver to targeted recipient only" --> T0["Thread T1 / T2 (role=direct, receives to=self only)"]
        end

        subgraph ChatSub["Topology 2: 1:1 Direct Chat + Same-Group Subagent (1 chat_user + 1 member + direct Subagent)"]
            U1["User (chat_user)"] -- "to=channel:C1 (chat)" --> C1["Primary Channel C1<br/>(Unified seq for chat + approval cards + subagent traffic)"]
            C1 -- "default_responder (member)" --> T1["Main Thread A (role=member)"]
            T1 -- "to=thread:S (actor_signal)" --> C1
            C1 -- "Wake S only (no other parties woken)" --> S1["Subagent Thread S (role=direct)"]
        end

        subgraph MultiAgent["Topology 3: Multi-Agent Group Chat (0..N chat_user + N member-role Threads)"]
            U2["User (chat_user)"] -- "to=channel:C2 (@ThreadA)" --> C2["Primary Channel C2<br/>(dispatch_policy=mention_only)"]
            C2 -- "Route match -> inbox" --> TA["Thread A (role=member)"]
            C2 -. "Not @mentioned or actor_signal targeted at A -> not woken" .-> TB["Thread B (role=member)"]
            TA -- "reply_to(to=channel:C2, @ThreadB)" --> C2
            C2 -- "Route match -> inbox" --> TB
        end
    end
```

### 4.1 Same-Group Default Primary `Channel` as Source of Truth and End-to-End View Filtering

- **Unified `seq` source of truth**: Within the same `ResourceGroup`, the main agent, same-group subagents, and multiple nodes/parallel branches of a single external orchestration run **share one primary `Channel` of that `ResourceGroup` by default**. User messages, agent replies, approval cards (`action_card`), multi-turn subagent delegations and reports, and external orchestrator dispatches/callbacks (`actor_signal`) all land in causal order on the same `(channel_id, seq)` stream. Auditing, replay, and frontend timelines require no cross-channel stitching (`ResourceGroup : Channel` still remains `1 : 0..N` without a `UNIQUE` lock to support `Machine`-only groups with `0` channels and on-demand sub-channels).
- **Zero `kind` fragmentation and seamless upgrades**:
  - **Headless subtask**: When `POST /v3/threads` omits `channel_id`, a primary `Channel` with no `chat_user` is automatically created in the same `ResourceGroup` (the `Thread` is explicitly registered as `role="direct"`). If human direct chat is needed later, simply add a `chat_user` to `v3_channel_members` and update the target `Thread`'s role to `member`.
  - **1:1 human-agent direct chat**: The primary `Channel` contains `1 chat_user + 1 member-role Thread` (`default_responder = thread_id`).
  - **Seamless upgrade from 1:1 to multi-agent group chat**: Simply add the 2nd..Nth `member`-role `Thread` under the same `channel_id` (or promote an existing `direct` subagent in the same channel to `member`). The `channel_id` and message history remain completely continuous with zero migration.
- **Strict `N:1` ownership**:
  - `v3_threads.channel_id NOT NULL` enforces `thread.resource_group_id == channel.resource_group_id` and is immutable after creation (see [concepts.md](./concepts.md) §2, §5 for full ownership rules and invariants). Each `Thread`'s `v3_thread_events` uniquely belongs to its owning `channel_id`, allowing downstream consumers to merge and render them unambiguously by `turn_id` / `causation_message_id`.
- **End-to-end view filtering by `message_kinds` (fail-closed protection against internal prompt leakage)**:
  - The `Channel` database stores the complete source of truth (`chat | action_card | actor_signal | system`).
  - **`GET /v3/channels/{id}/messages`, `POST /v3/messages/search`, and `WS subscribe`** all enforce `message_kinds` filtering end-to-end so the host edge layer can narrow views according to caller permissions (developers/admins read the full set; external end users are limited to `chat | action_card`), eliminating side-channel leakage of internal subagent or orchestration prompts through listings, live streams, or full-text search.

### 4.2 `Message Router` Dual-Rule Routing and Context Isolation (Converged on Router + `v3_channel_members`)

Decisions on "which messages on a channel bus are routed to and visible to which `Thread`" are made **entirely by the `Message Router` based on the message target `to`, explicit roles in `v3_channel_members` (`member | moderator | direct`, never relying on missing rows for implicit state), and `dispatch_policy`**, without introducing extra routing columns onto `v3_threads`:

1. **Targeted messages (`to = thread:<X>`)**: Regardless of whether the target `Thread` is registered as `member`, `moderator`, or `direct` in `v3_channel_members`, the Router **always delivers to and wakes only `thread:<X>`**. During LLM context projection, the message is **visible only to `Thread`s where `from == self OR to == self`** (covering subagent delegation/Q&A/reports and parallel branch task dispatches; peer `Thread`s in the same group are neither woken nor polluted).
2. **Channel-wide messages (`to = channel:<C>`, e.g., human messages, group discussions, `system` notifications)**: The Router executes `dispatch_policy` wake routing and channel history projection **only for `Thread`s explicitly registered as `member | moderator` in `v3_channel_members`**. Same-channel subagents or nodes registered as `direct` completely ignore `to = channel:<C>` messages (even if the channel enables `broadcast`, they are never erroneously woken):
   - **`mention_only` (recommended default)**: Only `member` `Thread`s explicitly addressed via `@to` / `mentions` receive a wake delivery. When a human sends a message without mentions, only the sole `default_responder` is woken (so 1:1 human-agent chats work naturally with zero special-casing). When a non-human sends a message without mentions, 0 `Thread`s are woken. Other `member` `Thread`s automatically catch up on missed channel-visible history (`seq > last_consumed_channel_seq`) using the `v3_threads.last_consumed_channel_seq` watermark on their next wake -- never missing context and never re-injecting duplicates.
   - **`moderator`**: All messages are routed to a designated `moderator` `Thread`, which decides how to dispatch work by explicitly mentioning targets.
   - **`broadcast` (enable with caution)**: Fans out wake deliveries to all active `member | moderator` `Thread`s in the channel (strongly recommended to pair with the `auto_wake_credits` energy bucket cap in §5.2).

### 4.3 Cross-`ResourceGroup` / Cross-Channel Communication and Authorization Boundaries

`ResourceGroup`s are **completely flat with no parent-child hierarchy**, and every `Thread` strictly belongs to a single `Channel` in its own group (never spanning groups). Cross-`ResourceGroup` or same-group cross-channel communication is uniformly performed via **cross-channel message delivery**. Because `v3` internally has no awareness of host-side user isolation domains, cross-channel and cross-group messaging strictly enforces five boundaries:

1. **Two valid authorization paths (strictly forbidding unauthorized direct sends by guessing `thread_id` / `channel_id`)**:
   - **Path A (In-engine direct path: `@to: thread:<B>` / `@to: channel:<C2>` / `reply_to` -> `EgressGate` -> `Message Router`)**: Enforces **same `tenant_id`**, and requires an explicit pre-established edge in the database created by the host -- either (1) a parent-child invocation edge in `v3_actor_links` (directed to `thread:B`, where the Router automatically resolves `B`'s unique `channel_id`), or (2) registration of the sender as `external_sender` in the target channel's `v3_channel_members` (allowing direct delivery to `channel:<C2>`, routed by `C2`'s own `dispatch_policy`; the sender still belongs solely to its original `C1` and does not automatically become a `member` of `C2`). Any cross-group/cross-channel addressing outside pre-established edges is rejected by `EgressGate`.
   - **Path B (External cross-boundary calls without pre-established edges)**: Uniformly authenticated in real time by the tool proxy / host control plane, which then calls `POST /v3/channels/{channel_id}/deliver` (if ongoing two-way conversation is required, the host can then establish membership or a `v3_actor_links` edge).
2. **Cross-channel outbound mirror record (preserving single-`Channel` self-contained rebuildability)**:
   - Whenever a message is sent from `C1` to an external `Channel C2` or external `Thread B` via **`EgressGate` (`@to:` / `reply_to`) or `ExecutionActor` primitives**, within the same PostgreSQL transaction that writes the inbound delivery and wakes the target in `C2`, a **zero-local-wake outbound record** is also written to source `C1` (`message_kind = "actor_signal"`, `from = thread:A`, `to = <external target>`, linked via `target_message_id`).
   - Because `to` is outside `C1`, the Router wakes 0 `Thread`s in `C1`, and peer `Thread`s in `C1` cannot see it under the `from/to == self` rule (restricted read views also hide it via `message_kinds` filtering). Meanwhile, `C1` retains a complete two-way record of "outbound sent -> peer reply", guaranteeing that `Channel Replay Projection` ([02-agent-loop.md](./02-agent-loop.md) §2.3) never breaks and that deleting `C2` does not impair `C1`'s outbound audit trail. Ordinary external tool calls remain logged solely in `v3_thread_events` and are not mirrored.
3. **Flat independent retirement and Actor cascading cancellation**:
   - In peer-to-peer cross-group communication, if `ResourceGroup B` is retired first (its `Channel` and `Thread`s transition to `archived`), subsequent messages from `ResourceGroup A` to `thread:B` or the target channel immediately receive an explicit rejection error (`target_archived` / `channel_retired`), never resurrecting B and never disrupting A's execution.
   - There is no hierarchical operation where a "parent `ResourceGroup` directly retires a child `ResourceGroup`". Only when a `v3_actor_links` parent-child invocation edge exists does retiring the parent group force-cancel the parent `Thread` -> propagate `cancel` to active child actors at the `ExecutionActor` layer -> once child actors reach a terminal state, host rules independently decide whether to `retire` their corresponding `ResourceGroup`.
4. **Cross-group file collaboration**: When cross-group `Machine` mounting is not explicitly configured, `Thread`s across groups exchange files uniformly via managed file references (generic Artifact URIs) as defined in [04-machine-and-stub.md](./04-machine-and-stub.md) §4.
5. **Cross-group anti-loop credit deduction**: See §5.2; independent peer cross-group wakes deduct uniformly from the `credit_pool_group_id` of the woken target `Thread`'s group.

---

## 5. Minimalist, Optional Anti-Loop Strategy for Multi-Agent Collaboration (LD-11)

Guided by the principle of being "so simple it obviously has no bugs", v3 avoids heuristic pair detection, debounce timers, and overlapping counter systems. Instead, it uses **"soft prompt conventions + 2 minimal ironclad routing rules as the primary defense, backed by an optional/disableable single energy-bucket hard cap + an independent emergency manual kill switch"**:

### 5.1 Primary Defense (Enabled by Default, Zero False Positives)

1. **Soft prompt rule**: System prompts explicitly specify that upon receiving polite acknowledgments, pure confirmations, or messages requiring no substantive follow-up from a non-human sender (`from.kind != "user"`), the agent must output `DONE` and terminate silently rather than replying for pleasantries.
2. **Routing rule 1 (No self-echo)**: Before writing to `v3_inbox_deliveries`, the `Message Router` hard-filters `target_actor != from_actor`, ensuring an agent posting to a channel never wakes itself.
3. **Routing rule 2 (No wake without mention in multi-party channels)**: `Channel` defaults to `mention_only`, cleanly separating "ability to read history (visibility)" from "triggering a wake-up (compute cost)".

### 5.2 Optional Energy-Bucket Hard Cap (Can Be Disabled by Setting `NULL`)

Three minimalist columns are maintained on `v3_resource_groups`:
- `auto_wake_credit_limit: int | null`: Configured maximum automatic wake credits per human interaction (e.g., `20`); **setting `NULL` disables the hard cap** to support long-running autonomous collaboration.
- `auto_wake_credits: int | null`: Currently remaining credits (`NULL` when disabled).
- `credit_pool_group_id: uuid`: Defaults to its own `resource_group_id`. An independent `ResourceGroup` or child actor spawned by a **non-human** automatically inherits its parent's `credit_pool_group_id` (used solely to share the optional anti-loop quota; does not constitute a `ResourceGroup` lifecycle parent-child hierarchy), preventing quota bypass by recursively creating new groups.

**Execution rules**:
- **When the target group's `auto_wake_credit_limit IS NOT NULL` (energy bucket enabled)**:
  - Before any **non-human source** (`origin != "user"`) writes a wake delivery or spawns a child actor, the Router executes a single atomic deduction inside the transaction against **the `credit_pool_group_id` of the woken target `Thread`'s group** (for parent-child spawn chains, both point to the same root `credit_pool_group_id`; for independent peer cross-group messaging, the target side consuming wake compute guards its own switch and quota):
    ```sql
    UPDATE v3_resource_groups
    SET auto_wake_credits = auto_wake_credits - 1
    WHERE resource_group_id = :target_credit_pool_group_id
      AND auto_wake_paused = false
      AND auto_wake_credits > 0
    RETURNING auto_wake_credits;
    ```
  - On deduction failure (credits exhausted or circuit breaker tripped): the message is still written to `v3_channel_messages` (**zero data loss**), no wake delivery is created, and an `auto_wake_exhausted` (or `auto_wake_paused`) system event is emitted downstream to await a human decision.
  - Zero-cost convergence hint: when remaining credits returned are `<= 2`, a `[budget: N auto-wakes left]` line is appended to the inbound message header to nudge the model to wrap up naturally or emit `DONE`.
  - **Sole recharge paths**: Automatically reset to `auto_wake_credits = auto_wake_credit_limit` whenever a human sends a new message (`origin == "user"`), or manually topped up by an operator via `POST /v3/resource-groups/{group_id}/credits`.
- **When `auto_wake_credit_limit IS NULL` (hard cap disabled)**: Skip deduction and check only `auto_wake_paused = false`, permitting unbounded autonomous collaboration.

### 5.3 Independent Emergency Manual Kill Switch (Always Available)

`v3_resource_groups.auto_wake_paused: bool` exists independently of the energy-bucket toggle: even when `auto_wake_credit_limit` is disabled, operators or users can immediately halt runaway automatic wake-ups at any time via `POST /v3/resource-groups/{group_id}/credits` (setting `auto_wake_paused = true`, with an optional flag to cascade-cancel all running `Thread`s in the group).
