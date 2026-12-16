# Layer 2 (01): External Product Concepts, Real-Time Async Workbench, and Multi-Agent Collaboration Rooms

Back to Overview: [README.md](../../README.md) · Layer 2 Overview: [evolution/README.md](./README.md) · Layer 1 Storage Mapping: [foundation/02-existing-products-and-storage.md](../foundation/02-existing-products-and-storage.md) · VoltAgent Core Concepts: [voltagent/concepts.md](../../voltagent/concepts.md) · Decision Ledger: [decisions.md](../../decisions.md) (related: **LD-1 / LD-2 / LD-3 / LD-10 / LD-11**)

> **Document Scope**: This document serves as the **single external conceptual and interaction backbone for Dify Layer 2 (Evolution)**. It defines how the 5 underlying VoltAgent runtime primitives + 2 `api/` host concepts are folded for frontends, end users, and OpenAPI callers (**`Agent` / `Channel` / `Participant` / `Machine`** + a single unified `WS /ws/agent/v3`), and specifies the product and API design for upgrading from Layer 1's synchronous compatibility mode to a "real-time async collaboration workbench + multi-Agent collaboration rooms".

---

## 1. Underlying 7 Concepts -> Product-Layer Exposure Mapping (Visible vs. Hidden Boundaries)

Internally, **VoltAgent** preserves 5 orthogonal primitives (`ResourceGroup` / `Machine` / `Channel` / `Thread` / `Checkpoint`; see [voltagent/concepts.md](../../voltagent/concepts.md) §2), while Dify `api/` maintains `Agent` and `CallerScope` (see [foundation/01-host-adapter-and-auth.md](../foundation/01-host-adapter-and-auth.md) §2). Product users, frontend engineers, and OpenAPI integrators should not be exposed to 14 underlying tables or multi-entity lifecycle assembly details. Instead, those concepts fold into **4 intuitive first-class / on-demand product objects + 1 unified WebSocket**, with `api/` translating external IDs to internal IDs via `agent_v3_sessions`:

| External Product Concept | Exposure Level | Underlying Concept & `api/` Internal Mapping | Product Mental Model |
| --- | --- | --- | --- |
| **`Agent`** | **First-class object (directly exposed)** | `api/` `Agent` (including required bound PAT, config version snapshots, `Snapshot`, and future unified Memory) | "Which digital coworker to work with" -- possesses identity, capabilities, permissions, and cross-session long-term memory |
| **`Channel`** | **First-class object (directly exposed)** | `api/`-side conversation/room record -> 1:1 backend binding to **`ResourceGroup` + primary `Channel`** (via `agent_v3_sessions`) | "The shared space where humans and one or more Agents collaborate continuously" -- 1:1 chats and multi-Agent group chats use the exact same object with zero-migration promotion |
| **`Participant`** | **Secondary object (surfaced on demand)** | VoltAgent **`Thread`** (and explicit `voltagent_channel_members` role `member \| moderator \| direct`) | Hidden by default in 1:1 chats (callers may omit `participant_id`); surfaces naturally in multi-Agent group chats, concurrent collaboration, removing/stopping a single Agent, or inspecting background subagents |
| **`Machine`** | **First-class object (exposed on demand for direct control)** | VoltAgent purely logical **`Machine`** (with M:N mounting, direct file/command operations, bounded `keep_awake`, and snapshots) | "The managed cloud computer attached to a session or user" -- physical online/dormant state is completely transparent; files and commands can be operated independently of chat |
| **`CallerScope`** | **Completely hidden (implicitly derived)** | `api/`-internal `(tenant_id, agent_id, user_from, user_id)` | Automatically derived from Cookie / WebApp Passport / API Key / PAT auth context; callers are never asked to manage it manually |
| **`ResourceGroup`** | **Completely hidden (managed in backend)** | VoltAgent flat `ResourceGroup` | Surfaces externally as the two-stage lifecycle of a `Channel` (`retire` archives, destroys machines, and preserves read-only history vs. `DELETE` for full purge) and optional cross-session persistent `Machine` mounting |
| **`Checkpoint`** | **Completely hidden (exposed only via actions)** | VoltAgent disposable physical `Checkpoint / Harness Session` | Internal snapshot format is never exposed; externally surfaced only through three semantic actions: **`compact`** (compress context), **`rebuild`** (reset and reconstruct memory), and **`fork`** (branch a new channel) |

---

## 2. Interaction Paradigm Upgrade: From "Synchronous Function Call" to "Real-Time Async Collaboration Workbench"

To keep existing frontends unchanged in Layer 1, the `api/` edge retained a single-turn synchronous SSE compatibility bridge (see [foundation/02-existing-products-and-storage.md](../foundation/02-existing-products-and-storage.md) §3). In Layer 2, Dify product interactions converge uniformly on **"fast, idempotent HTTP control writes + a single long-lived `api_websocket` connection for real-time reads"**:

```text
[1. Persistent Observation Stream (multi-device sync, lossless reconnect catch-up)]
Client --(Cookie / Passport / first-frame auth)--> Nginx (/ws/agent/v3) --> api_websocket
  subscribe(channel_id, after_seq, include_execution_steps?)
    -> api_websocket validates CallerScope/RBAC and enforces role-based narrowing of message_kinds and include_execution_steps
    -> reuses multiplexed internal WS to voltagent-gateway -> replay_event -> replay_end -> live_event & ephemeral_delta & execution_step

[2. Idempotent Control Writes (immediate 202 response, never holds HTTP workers)]
Client --> Dify API (Console / WebApp / OpenAPI)
  send message (steer/queue/interrupt) | withdraw | approval card | add/remove member | cancel | compact/rebuild | operate Machine
    -> api/ resolves CallerScope + RBAC + queries agent_v3_sessions to translate to internal IDs
    -> calls the corresponding voltagent-gateway control endpoint and returns message_id / input_id immediately
    -> subsequent streamed text, approval cards, Workflow callbacks, and execution steps are pushed in real time via WS [1]
```

### Minimal Frontend Single-Subscription Model and Tiered Observability Toggle (`WS /ws/agent/v3`)

1. **Subscribe to a single `channel_id` only**: After connecting to `api_websocket` (see [foundation/03-ws-edge-and-deployment.md](../foundation/03-ws-edge-and-deployment.md) §1 for topology), the frontend only needs to pass `channel_id` and its local consumed cursor `after_seq` to perform lossless reconnect replay and live incremental subscription -- without manually tracking `thread_id`s of dynamically spawned subagents or multiple Agents in the channel.
2. **Tiered observability toggle (`include_execution_steps: bool`)**:
   - **Console / Developers / Authorized Admins**: When `include_execution_steps = true`, `api_websocket` -> `voltagent-gateway` (see [voltagent/05-interfaces.md](../../voltagent/05-interfaces.md) §2.2) automatically attaches the persisted `voltagent_thread_events` trajectories and streaming thought/tool deltas (`execution_step` frames) of every `Participant` in that channel (including dynamically spawned `direct` subagents) over the same `channel` subscription. The frontend collapses and attaches them to each conversation turn by `participant_id` + `turn_id` + `causation_message_id`;
   - **External WebApp EndUsers**: `api_websocket` forcibly locks `include_execution_steps = false` and narrows `message_kinds = ["chat", "action_card"]`, ensuring zero leakage of internal execution traces, tool arguments, or subagent prompts.
3. **Legacy API compatibility policy**: The existing `/v1/chat-messages` single-turn synchronous SSE compatibility bridge can continue serving unmigrated external integrators without constraining the decoupled asynchronous contract of first-class v3 product APIs.

---

## 3. Core Capabilities and External API Surface of the Real-Time Async Workbench

### 3.1 `Channel` (Unified 1:1 and Group-Chat Interaction)

| Product Action | Conceptual Endpoint Shape | Backend Mapping & Key Experience |
| --- | --- | --- |
| **Start chat / create group / fork** | `POST .../channels` | Specifying 1 `agent_id` creates a 1:1 chat; specifying multiple creates a multi-Agent group chat (optional `dispatch_policy`, initial `machine`, and `fork_from_channel_id` summary seed; see [voltagent/02-agent-loop.md](../../voltagent/02-agent-loop.md) §2.3). Internally, `api/` provisions `ResourceGroup + primary Channel + Participant(Thread)` in one flow and records `agent_v3_sessions` |
| **Send message anytime (incl. `steer` interjection)** | `POST .../channels/{id}/messages` | Supports `mentions`, `attachments`, and delivery timing `when: now \| after_turn \| when_idle \| interrupt`. Sending `now` while an Agent is running automatically acts as a `steer` correction (taking effect at the next model or tool boundary without clicking Stop first). Maps internally to `POST /v3/channels/{id}/deliver` |
| **Withdraw unread message** | `DELETE .../channels/{id}/messages/{input_id}` | Withdraws a queued message before the Agent consumes it; maps to `POST /v3/threads/{id}/withdraw` |
| **Fetch history & full-text search** | `GET .../channels/{id}/messages`<br/>`POST .../channels/search` | Cursor-paginated history and keyword search; `api/` automatically narrows `message_kinds` by caller role (Console/developers see full `chat\|action_card\|actor_signal\|system`; external EndUsers see `chat\|action_card` by default) |
| **Non-blocking approval cards** | `POST .../channels/{id}/actions/{action_id}/{approve,deny,cancel}` | High-risk tools emit an `action_card` into the channel stream (frozen arguments + same-turn deduplication; see [voltagent/02-agent-loop.md](../../voltagent/02-agent-loop.md) §3.2). Approval supports `override_args`; while awaiting approval, users can still send follow-up messages in the channel without deadlocking the session |
| **Collaboration order & emergency brake** | `PATCH .../channels/{id}/settings`<br/>`POST .../channels/{id}/auto-wake` | Switches `mention_only / moderator / broadcast`, configures the optional auto-wake credit limit (nullable to disable), or triggers the one-click `auto_wake_paused` emergency brake |
| **Two-stage termination** | `POST .../channels/{id}/retire`<br/>`DELETE .../channels/{id}` | `retire` archives the channel (immediately destroys billable `Machine`s, closes writes, and preserves read-only history); `DELETE` triggers `tombstones` for full physical purge |

### 3.2 `Participant` (Dynamic Membership Management and Execution Control)

| Product Action | Conceptual Endpoint Shape | Backend Mapping & Key Experience |
| --- | --- | --- |
| **Zero-migration 1:1-to-group promotion** | `POST .../channels/{id}/participants` | Adds an `Agent` (`role: member \| moderator`) to any existing `Channel`; `channel_id` and message history stay completely continuous with zero data migration. Maps internally to `POST /v3/threads` |
| **Remove member / upgrade role** | `PATCH / DELETE .../channels/{id}/participants/{participant_id}` | Removes a single Agent (`POST /v3/threads/{id}/archive` while keeping the channel active); or promotes a `direct`-role subagent in the same channel to a full `member` via `PATCH /v3/channels/{id}/members/{actor_id}` |
| **Dual-mode execution cancellation** | `POST .../channels/{id}/cancel`<br/>`POST .../channels/{id}/participants/{participant_id}/cancel` | Can target the channel directly in 1:1 chats; supports **`cooperative`** (stops safely after finishing the current tool) and **`force`** (terminates immediately and injects an honest interruption notice on the next resume; see [voltagent/02-agent-loop.md](../../voltagent/02-agent-loop.md) §4.1) |
| **Context maintenance actions** | `POST .../channels/{id}/participants/{participant_id}/compact`<br/>`POST .../channels/{id}/participants/{participant_id}/rebuild` | `participant_id` may be omitted in 1:1 chats. `compact` triggers tiered compaction; `rebuild` discards the current physical `Checkpoint / Harness Session` and reconstructs baseline context from `Channel Replay Projection` within the same `Participant` (`Thread`) identity (preserving ID and `Machine` mounts; see [voltagent/02-agent-loop.md](../../voltagent/02-agent-loop.md) §2.3) |

> For Direct `Machine` control APIs and cross-session persistent machine evolution, see [03-openapi-and-persistent-machines.md](./03-openapi-and-persistent-machines.md) §2–3.

---

## 4. Multi-Agent Collaboration Rooms (`owner_type = ROOM`) and Order Governance (LD-11)

Built on VoltAgent's single isomorphic `Channel`-scoped message bus, multi-Agent group chat requires no separate room storage model -- it lands as a natural generalization of 1:1 sessions:

1. **Host and structural isomorphism (`1 Room = 1 ResourceGroup`)**:
   - Tracked in `api/` `agent_v3_sessions` with `owner_type = ROOM` / `owner_id = room_id` (or group `conversation_id`);
   - Structurally identical underneath: **1 `ResourceGroup` + 1 primary `Channel` + N `Participant`s (`Thread`s)**. Agents can share a group `Machine` for collaborative editing or mount separate `Machine`s and exchange artifacts via managed file references;
   - Clicking "Add Agent" in any 1:1 conversation appends a `Participant` in place and optionally switches `addressing_mode` to `strict_addressed`, with zero timeline disruption.
2. **Explicit role semantics and `@AgentName` addressing**:
   - When a user types `@AgentName` in the UI/product layer, `api/` resolves it to the exact `thread:<thread_id>` within that channel (never substituting `agent:<agent_id>`, avoiding ambiguity when multiple instances of the same Agent exist in one group);
   - Every `Participant` in a channel holds an explicit role `member | moderator | direct` in `voltagent_channel_members` (see [voltagent/03-egress-and-messaging.md](../../voltagent/03-egress-and-messaging.md) §4.2):
     - `member`: formal group member participating according to the channel's `dispatch_policy`;
     - `moderator`: coordinator role that handles unmentioned human messages and delegates work when `dispatch_policy = moderator`;
     - `direct`: dedicated background helper (such as a subagent) that receives only targeted `to = thread:<self>` signals and never accidentally ingests group chatter; users can promote it to `member` with one click if needed.
3. **Unobtrusive anti-loop UX and emergency brake**:
   - Rooms default to `dispatch_policy = mention_only` + no self-echo + soft prompt convergence (output `DONE` silently for pure acknowledgments or pleasantries);
   - Tenant/room administrators can enable or disable the **optional auto-wake credit bucket** in settings (leaving `auto_wake_credit_limit` empty/null imposes no hard limit; setting a positive integer refills the budget on new human messages or when clicking "Refill Credits");
   - A persistent **one-click emergency brake button** at the top of the room (calling `POST /v3/resource-groups/{id}/credits` with `auto_wake_paused = true`) immediately freezes inter-Agent automatic waking while always preserving direct human `@` control.

---

## 5. Evolution Comparison Across Dify's Six Product Entry Points

The table below shows how all 6 Dify product entry points converge onto the unified `Agent` / `Channel` / `Participant` / `Machine` + `WS /ws/agent/v3` contract once Layer 2 is complete:

| Product Entry Point | Auth & Isolation Model | Layer 2 Product Experience | Underlying `api/` Mapping & Reuse Path |
| --- | --- | --- | --- |
| **Console Preview / Build** | Console Cookie + `AGENT_PREVIEW` / `AGENT_EDIT` RBAC | Single-active rotating Preview `Channel` / dedicated `BUILD_DRAFT` `Channel + Machine`; supports mid-turn `steer`, approval cards, full collapsible execution steps (`include_execution_steps = true`), and Direct Machine panel | Upgrade `api/services/agent/console_runtime.py`, `build_session_service.py`, `agent_app_sandbox.py` |
| **WebApp / Explore** | WebApp Passport + `CallerScope` | Asynchronous multi-conversation `Channel`s (conversation lists query `api`-local `agent_v3_sessions` only); supports interjection, withdrawal, approval cards, file attachments, and multi-device sync (`include_execution_steps = false` enforced) | Upgrade `api/controllers/web/{conversation,message,completion}.py` + `api_websocket` |
| **Multi-Agent Collaboration Rooms** | Console / WebApp member RBAC | Multiple `Participant`s sharing one `Channel`; supports zero-migration 1:1 promotion, role switching, `mention_only / moderator / broadcast`, and one-click auto-wake brake | Add room & membership endpoints reusing the same `Channel` / `Participant` / `WS` contract |
| **Workflow / Chatflow** | Host App / Workflow permissions | Asynchronous non-blocking `DifyAgentNode` (Graphon `ExternalWait` releasing Celery Workers), `agent_actor_links` cascading cancel, and bidirectional `handoff`/`resume`; standard Workflows share a primary `Channel` per Run, Chatflows share a primary `Channel` per Conversation | Upgrade `api/core/workflow/nodes/agent_v2/agent_node.py` + async `WorkflowTool` replacement + `actor-callbacks` (see [02-workflow-bidirectional-actors.md](./02-workflow-bidirectional-actors.md)) |
| **Console Logs, Search & Analytics** | `AGENT_LOG_MANAGE` RBAC | Session lists and user display names query `api`-local `agent_v3_sessions`; details/exports read `Channel` messages and step events directly; full-text search enforces `message_kinds` view filtering | Upgrade `api/controllers/console/agent/roster.py`, `log_export.py` |
| **Open API `/openapi/v1`** | Required bound PAT (`PersonalAccessTokenPolicy`) + real-time RBAC | Exposes canonical `Agent` / `Channel` / `Participant` / `Machine` / async `Workflow` and `WS` endpoints; doubles as the unified outbound protocol for `/host/difyctl/*` over VoltAgent's `TransportTunnel` | Extend `api/controllers/openapi/app_run.py` and `pat_resource_type` (see [03-openapi-and-persistent-machines.md](./03-openapi-and-persistent-machines.md)) |
