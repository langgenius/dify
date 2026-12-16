# `dify-agent` v3 Core Concepts, Ownership, and Lifecycle (Concepts)

Back to v3 Overview: [README.md](./README.md) · Global Overview: [../README.md](../README.md) · Global Decision Ledger: [../decisions.md](../decisions.md)

> **Document Scope**: This document is the conceptual backbone and single authoritative definition source for the `dify-agent` v3 **standalone runtime product**. Internally, `v3` is completely decoupled from host business logic -- it defines only its own **5 core runtime primitives (`ResourceGroup` / `Machine` / `Channel` / `Thread` / `Checkpoint`)** and integrates with host control planes via opaque external identifiers (`tenant_id` / `agent_id`). For Dify host-side concepts and the two-tier product integration design, see [../v3_dify_integration/README.md](../v3_dify_integration/README.md).

---

## 1. Overview of the Five Runtime Primitives and Host Boundary

```text
[Host Control Plane (any application backend / Dify / standalone caller)]
  Owns: tenant & user auth · host business mappings · Agent assets / config snapshots / long-term memory · credential vault
  Passes to v3 only: opaque identifiers (tenant_id, agent_id) + control commands; supplies admission, models, and storage via outbound SPIs

==================== Strongly Typed HTTP Control + WS /v3/stream + 5 Outbound SPIs ====================

[dify-agent v3 Standalone Runtime (No User Concept · Zero Static Credentials · Dedicated PG/Redis)]
ResourceGroup (flat lifecycle and risk-control group; no parent-child hierarchy between groups)
  ├── 0..N  Machine  (purely logical execution & tool space; single owner RG; same-group isolated by default; explicit allow_cross_group_mount allows cross-group mounting within the same tenant)
  └── 0..N  Channel  (scoped durable message bus; single homogeneous type with no kind; groups with execution flows default to sharing 1 primary Channel as the sole seq source of truth)
              └── 1..N  Thread  (stable logical workflow identity; strictly N:1 bound to an immutable same-group channel_id; M:N mounted with Machines)
                          ├── v3_thread_events (continuous monotonic execution observation & control fact stream)
                          ├── v3_tool_effects / v3_pending_actions (tool side-effect & non-blocking approval ledgers)
                          └── Checkpoint / Harness Session (internal physical execution state: durable intra-turn, disposable across turns, rebuildable across harness switches)
```

---

## 2. Authoritative Definitions of the Five Core Runtime Primitives

| Concept | Ownership & Cardinality | Core States, Responsibilities, and Key Boundaries | Detailed Reference |
| --- | --- | --- | --- |
| **`ResourceGroup`** | Belongs to `tenant_id`; **completely flat with no parent-child hierarchy between groups**; owns `0..N Machine`, `0..N Channel`, and `0..N Thread` | Purely logical synchronized reclamation and risk-control boundary (`status: active \| retired`). Bundles resources belonging to the same host lifecycle unit into a fate-sharing reclamation boundary, and carries the independent emergency circuit breaker `auto_wake_paused` plus an optional, disableable single energy bucket (`auto_wake_credits` / `credit_pool_group_id`, used solely for quota attribution and never representing a lifecycle hierarchy) | [01-runtime-and-storage.md](./01-runtime-and-storage.md) §3-4 |
| **`Machine`** | Strictly owned by a **single owner `ResourceGroup`**; **`M:N` mounted** with `Thread` (`v3_thread_machines`) | Purely logical isolated execution and tool space (3 states: `active \| retired \| destroyed`) atomically encapsulating the execution environment, `$HOME`, `/workspace`, and command execution entry point (a Landlock directory pair on Local; an isolated VM/container on E2B / OpenShell / Enterprise). Underlying physical online/sleep transitions are completely transparent to upper layers (no `pause/resume`, no automatic cold eviction; physical hibernation is backed by backend inactivity TTL + optional bounded `keep_awake`, and unilateral external cloud loss honestly raises `MachineLostError`). Exposes a standalone Direct Machine API. Defaults to `allow_cross_group_mount = false` to enforce same-group isolation; setting `true` explicitly permits host-authorized cross-group mounting (`rw \| ro`) within the same `tenant_id` | [04-machine-and-stub.md](./04-machine-and-stub.md) §1-3, [05-interfaces.md](./05-interfaces.md) §1.2 |
| **`Channel`** | Owned by a single `ResourceGroup` (`1 : 0..N`); owns `1..N Thread` (strictly `N:1`) | **Single homogeneous scoped durable message bus** (2 states: `active \| archived`; no `kind`, `owner_thread_id`, or `human_chat_enabled`): groups with execution flows default to sharing 1 primary `Channel` as the sole group-wide `seq` source of truth (0 channels for Machine-only groups). `v3_channel_messages` stores `message_kind: chat \| action_card \| actor_signal \| system` without compaction; all read, search, and subscription paths enforce permission-scoped `message_kinds` filtering. `Message Router` performs targeted and channel-level routing based on `to` and explicit roles in `v3_channel_members` (Threads: `member \| moderator \| direct`; other actors: `chat_user \| observer \| external_sender`) | [03-egress-and-messaging.md](./03-egress-and-messaging.md) §2, §4-5, [05-interfaces.md](./05-interfaces.md) §1.4 |
| **`Thread`** | Strictly `N:1` bound to a single `Channel` in the same `ResourceGroup`; **both `agent_id` and `channel_id` are immutable** | **Stable logical workflow identity** of a logical Agent (opaque `agent_id`) within a `Channel` (4 states: `idle \| running \| interrupted \| archived`). Holds the single-writer `Lease + fencing_token`, `v3_thread_machines` mounts, `v3_actor_links`, explicit `v3_channel_members` role, `last_consumed_channel_seq` watermark, and the continuous monotonic `v3_thread_events` stream (dedicated to observation, collapsible frontend steps, auditing, and control facts -- never used as an LLM rebuild source). `thread_id` remains stable across config version hot-switches, cold context rebuilds, and underlying harness switches | [02-agent-loop.md](./02-agent-loop.md) §1-6 |
| **`Checkpoint` (and `Harness Session`)** | Strictly subordinate to a single `Thread`; optional soft locality affinity (`host_machine_id`) when running OAR inside a `Machine` | **Disposable, replaceable physical execution state** internal to a `Thread` supporting two physical storage localities: **`control_plane`** (`v3_thread_checkpoints` in PostgreSQL for Worker-hosted `pydantic-ai`, `host_machine_id = NULL`) and **`machine_local`** (isolated session directory on a designated `rw` `Machine` for OAR, with PG holding only pointer metadata `harness_session_id` + `host_machine_id`). Persisted within a turn (paired with `v3_tool_effects` to prevent non-idempotent replay); across turns, treated as a disposable hot cache eligible for cold GC pruning and deterministically rebuildable within the same `thread_id` from its owning `Channel` via `Channel Replay Projection` (including if `host_machine_id` is retired, detached, replaced, or lost) | [02-agent-loop.md](./02-agent-loop.md) §1.1, §2.1-2.3, [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3.3 |

> **Contract Boundary with Host External Entities**: `v3` stores only non-sensitive opaque identifiers `tenant_id` and `agent_id` -- `tenant_id` enforces hard multi-tenant isolation and drives `tombstones`, while `agent_id` resolves effective configuration through the `AdmissionProvider` SPI and provides telemetry attribution. Host-side user/caller isolation domains, business application/conversation mappings, and cross-session long-term memory all live outside `v3`.

---

## 3. Ownership Boundaries vs. Reference / Communication Edges

`v3` strictly separates **"fate-sharing single-owner ownership"** from **"cross-group, detachable reference/communication edges"**, ensuring that cross-group collaboration never compromises the synchronized group-wide retirement semantics of a `ResourceGroup`:

| Mechanism / Table | Nature | Cross-`ResourceGroup` Allowed? | Behavior When Owner or Borrower Retires (`retire`) |
| --- | --- | --- | --- |
| `v3_machines.resource_group_id`<br/>`v3_channels.resource_group_id`<br/>`v3_threads.resource_group_id` | **Single-owner ownership** | No (each entity has strictly one owner `ResourceGroup`) | When the owner `ResourceGroup` retires, all owned `Channel` / `Thread` entities are synchronously archived and all owned `Machine` entities are destroyed |
| `v3_threads.channel_id` | **Strict same-group `N:1` binding (immutable)** | No (enforces `thread.rg == channel.rg`; cannot be rebound after creation) | Archiving a `Channel` cascades archive to its `1..N` `Thread`s; archiving a single `Thread` does not affect the liveness of a multi-party `Channel` |
| `v3_thread_machines` | **Reference mount edge (Borrow / Mount)** | No by default (`allow_cross_group_mount = false`); allowed only when the host explicitly sets `true` within the same `tenant_id` | Retiring the borrowing `ResourceGroup` **only detaches the mount and never destroys the external `Machine`**; retiring the owning `ResourceGroup` or the individual `Machine` destroys the `Machine` and forcefully detaches all mounts (including external borrowers). At most one `rw` mount per `Thread` may set `is_execution_host = true` to host a `machine_local` OAR runner |
| `v3_thread_checkpoints.host_machine_id` | **Soft storage/execution locality affinity** (non-owning) | Follows the `Thread`'s mounted `execution_host` `Machine` (`NULL` for `control_plane` Checkpoints) | Retiring, replacing (`env_generation`), detaching, or losing `host_machine_id` **only invalidates the disposable `machine_local` Checkpoint** without affecting `Thread` identity or `Channel` history; the next wake rebuilds context cleanly via `Channel Replay Projection` |
| `v3_channel_members` | **Channel subscription & permission edge** | Thread roles (`member \| moderator \| direct`) are restricted to the same group; `external_sender` / `observer` may cross groups within the same `tenant_id` when authorized by the host | `external_sender` grants delivery permission only without changing the sender's owning `Channel`; once the target `Channel` retires, new deliveries return `channel_retired` directly without coupling lifecycles |
| `v3_actor_links` | **`ExecutionActor` parent-child invocation edge** | Yes (e.g., a parent execution actor invoking an external workflow or subtask in an independent `ResourceGroup`) | Retiring the parent group force-stops the parent `Thread` -> propagates `cancel` only at the `ExecutionActor` layer to active child actors -> once a child actor reaches a terminal state, host rules independently decide when to retire its corresponding `ResourceGroup` |

---

## 4. Three-Tier Lifetime Gradient and Three-Stage Lifecycle

1. **`ResourceGroup` (group-level, Stage 1 / Stage 2 / Stage 3 lifecycle)**
   - **Stage 1: Turn Idle (`idle`)**: The `Thread` releases its lease back to `idle`; the `Channel` stays `active` (zero compute cost); the `Machine` stops local keepalive while its logical state stays `active`, with physical hibernation handled by the backend TTL.
   - **Stage 2: Business Retirement (`retire`)**: Synchronous fence -- all owned `Channel`s and `Thread`s transition to `archived` (**write-locked, read-retained**); owned `Machine`s are marked `retired` and handed to Worker GC for asynchronous physical destruction (`retired -> destroyed`), while cross-group borrowed `Machine`s are only detached and never destroyed; active child actors in `v3_actor_links` receive `cancel` propagation per the actor protocol.
   - **Stage 3: Physical Purge (`tombstones` / Retention)**: Fences are written along native dimensions (`tenant | agent | resource_group`) to prevent resurrection, and Worker GC physically deletes all table records and any remaining `Machine`s.
2. **Intra-group local lifecycles (do not affect other live entities in the same group)**
   - **Single-channel `archive`** (`POST /v3/channels/{id}/archive`): Locks writes while retaining reads, cascading archive to its `1..N` `Thread`s.
   - **Single-thread `archive`** (`POST /v3/threads/{id}/archive`): Removes a single Agent from a multi-party channel or reclaims a one-shot subtask Thread while keeping the primary `Channel` `active`.
   - **Single-machine `retire`** (`POST /v3/machines/{id}/retire`): Immediately destroys the single `Machine` regardless of `awake_until` and forcefully detaches all mounts (including external cross-group borrowers), without affecting the liveness or history of `Thread` / `Channel`.
3. **`Checkpoint / Harness Session` (most volatile physical execution state)**
   - Persisted synchronously alongside `v3_tool_effects` within a turn to guarantee resumability;
   - After prolonged `idle` dormancy, eligible for cold cleanup by Worker GC on a short retention period (e.g., 14-30 days) to reclaim storage; upon next wake, corrupted-context reset, or underlying harness switch, a baseline snapshot is reconstructed within the same `thread_id` from its owning `Channel` via `Channel Replay Projection`.

---

## 5. Five Core Runtime Invariants

1. **Orthogonal separation of objective facts, execution observations, and subjective working memory**: The lossless interaction fact source of truth for a session lives in `Channel` (`v3_channel_messages` is never compacted); per-thread execution traces and control facts live in `v3_thread_events` (dedicated to observation and audit, never used as an LLM rebuild source); subjective, compactable hot working memory lives in `Checkpoint`.
2. **No cross-`Channel` `Thread` migration; every single `Channel` is 100% self-contained and rebuildable**: Both `v3_threads.agent_id` and `v3_threads.channel_id` are immutable after creation. Outbound messages sent to an external `Channel` via `EgressGate` / `ExecutionActor` record a zero-local-wake outbound `actor_signal` in the source `Channel` within the same transaction. Carrying context into a new `Channel` uses `Fork / Handoff` (writing a `system` summary seed at the start of the new `Channel` and creating a new `Thread`).
3. **All routing and visibility converge explicitly in `Message Router + v3_channel_members`**: No routing fields are added to `v3_threads`, and absent rows are never used to encode implicit state -- every `Thread` is explicitly registered in `v3_channel_members` as `member | moderator | direct` (`direct` receives only explicitly addressed `to = thread:<self>` messages). Every read, search, and WebSocket subscription path (`GET /messages`, `POST /messages/search`, `WS subscribe`) supports fail-closed `message_kinds` filtering.
4. **Physical transparency and cold-contract separation**: Physical `Machine` hibernation and wake-up are completely transparent to upper layers; `Channel` accepts only cold-contract facts validated by `EgressGate`, and the transport layer never injects LLM self-correction prompts.
5. **Host agnosticism and zero static credentials**: `v3` databases and Redis must never store plaintext credentials or host user entities; all external capabilities are injected via the 5 outbound SPIs and held transiently in Worker process memory only.
