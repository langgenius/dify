# `v3` Runtime Design 01: Process Architecture, Multi-Replica Scheduling, and Authoritative Storage

Back to v3 Overview: [README.md](./README.md) · Core Concepts: [concepts.md](./concepts.md) · Global Decision Ledger: [../decisions.md](../decisions.md) (Related: **LD-4 / LD-5 / LD-7 / LD-10 / LD-11 / LD-12 / LD-13**)

---

## 1. Process Split and Multi-Replica Topology (LD-5)

v2 coupled the HTTP/SSE gateway and the in-process `RunScheduler` inside a single `uvicorn` process (`dify-agent/Dockerfile`). Under multi-replica deployments, rolling releases interrupted active loops, and heavy execution workloads degraded long-lived connections.

v3 continues to be delivered as a **single container image**, split by `MODE` into two independent runtime roles (local/single-node development can run `MODE=all` in one process, while production/Kubernetes deploys and scales `MODE=gateway` and `MODE=worker` independently):

| Dimension | `dify-agent-gateway` (`MODE=gateway`) | `dify-agent-worker` (`MODE=worker`) |
| --- | --- | --- |
| **Role & Network Surface** | **Completely stateless**, high-concurrency I/O-bound (100% internal network in Dify integration mode; optional edge authentication in front in standalone mode) | **Stateful execution pool** with **zero inbound listening ports**; long-running compute, `Machine` lease, and external harness subprocess intensive |
| **Core Responsibilities** | 1) Parameter validation, idempotent persistence, and lightweight queries for the HTTP v3 Control API;<br/>2) Multiplexed `WS /v3/stream` (DB `after_seq` replay -> `replay_end` -> Redis Pub/Sub live delta switchover with deduplication);<br/>3) API Token authentication and `4008 slow_consumer` protection | 1) Claiming and running Thread Loops via PG `SKIP LOCKED` + `Lease/Fencing Token`;<br/>2) Standalone `EgressGate`, tool execution, in-lease `PendingAction` execution, and config hot-switching;<br/>3) `MachineBackend` execution (Direct Machine API data-plane requests, in-memory active keepalive, and standalone Reverse-H2 Transport hosting `/llm/*`, `/mcp/*`, `/artifacts/*`, `/host/*`);<br/>4) Control-shell driver for Machine-hosted OAR harnesses ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md));<br/>5) Leader-elected Lease Reaper and Machine/cold-data GC |
| **Scaling Metrics** | HTTP QPS, active WS subscription count, and outbound throughput | PG `has_pending_work = true` queue depth, active Thread count, CPU/memory |
| **Inter-Process Communication** | **Zero Gateway <-> Worker point-to-point RPC or sticky routing** (Thread control writes persist to PG first, then nudge via Redis Pub/Sub; real-time deltas flow back to Gateway via Redis Pub/Sub) | Subscribes to `v3:thread:{thread_id}:control` only for currently leased active Threads to receive sub-second `steer` / `cancel` / `revocation` nudges, with DB fallback checks at step boundaries |
| **Machine Backend Network Access** | By default **does not need direct access to the Machine backend network** (connects only to PG and Redis); `retire/destroy`, `snapshots`, `exec`, and `files/*` are handled in production mode by Workers holding backend network access; small-scale/dev deployments may permit restricted direct access by policy | Holds Machine backend network access (Local Landlock / container isolation network / E2B / OpenShell / Enterprise) and outbound SPI network access; connects outbound to Machines via the standalone Reverse-H2 Transport Channel so Workers require zero inbound ports |
| **Lossless Rolling Deployment** | `SIGTERM` -> stop accepting new connections -> send `1001 going_away` over WS -> upstream gateway/clients reconnect to healthy replicas in milliseconds and catch up from each `sub_id`'s latest `seq` | `SIGTERM` -> immediately stop claiming new tasks -> wait during a grace period (e.g., 60-120s) for active Threads to finish their current turn naturally and return to `idle` -> any Thread exceeding the grace period persists a checkpoint at the next safe step boundary, transitions to `interrupted(reason="worker_draining")`, and proactively releases its Thread Lease (closing the local `MachineLease` stops renewal, leaving physical hibernation to backend TTL) for millisecond-scale takeover by a healthy Worker |

---

## 2. Multi-Replica Scheduling: PG Claim Queue, Single-Writer Lease, and Crash Harvesting

### 2.1 Sticky-Free Task Claiming (PG Source of Truth + Redis Nudge)

1. When the Gateway receives any write control command (`deliver`, `approve`, `cancel`, `withdraw`, `revocation`), it **does not need to know which Worker is running the target Thread**:
   - Inside a PostgreSQL transaction, it inserts into `v3_inbox_deliveries` or `v3_control_signals`, sets `v3_threads.has_pending_work = true`, and updates `wake_requested_at = COALESCE(wake_requested_at, now())`;
   - After commit, it publishes a best-effort lightweight Redis notification (`v3:wake` for wakes; `v3:thread:{thread_id}:control` for in-flight controls), keeping end-to-end wake latency under 10ms.
2. Upon receiving `v3:wake` (backed by a 1-2s fallback poll so Redis jitter or restarts never drop tasks), an idle Worker claims up to its remaining local concurrency slots using an atomic SQL claim query:

```sql
SELECT thread_id
FROM v3_threads
WHERE status IN ('idle', 'interrupted')
  AND has_pending_work = true
  AND (next_wake_at IS NULL OR next_wake_at <= now())
  AND (lease_expires_at IS NULL OR lease_expires_at < now())
ORDER BY wake_requested_at ASC
FOR UPDATE SKIP LOCKED
LIMIT :batch;
```

### 2.2 Single-Writer Mutual Exclusion: Lease + Fencing Token

Multi-replica Workers must strictly prevent two processes from executing the same Thread concurrently:
- Within the claim transaction, the Worker atomically updates: `status = 'running'`, `lease_owner = :worker_id`, `lease_expires_at = now() + interval '30 seconds'`, and `fencing_token = fencing_token + 1`;
- During execution, a background coroutine renews the lease every 1/3 of the lease TTL (e.g., every 10s) with `WHERE thread_id = :id AND fencing_token = :token`;
- **Every state persistence carries a fencing check**: writing `v3_thread_checkpoints`, appending `v3_thread_events`, committing `v3_channel_messages`, or updating `v3_pending_actions` all require `fencing_token = :token`. If a GC pause or network partition causes lease loss, the stale Worker is fenced immediately and aborts its local coroutine, never corrupting the state of the newly elected Worker.

### 2.3 Honest Liveness: Lease Reaper

A lightweight **Lease Reaper** coroutine runs on a leader elected within the Worker pool via PostgreSQL Advisory Lock:
- Periodically scans expired Threads matching `status = 'running' AND lease_expires_at < now()`, atomically appends an explicit fact event `worker_lease_expired(previous_owner, expired_at)` to `v3_thread_events`, transitions the Thread to `interrupted`, and clears the stale `lease_owner` (aligning with the OAR honest-liveness principle); based on recovery policy, the Thread either awaits wake or is re-enqueued.
- Physical `Machine` hibernation requires no Lease Reaper intervention: when a Worker crashes, its in-memory keepalive stops automatically, and the underlying backend's inactivity TTL (e.g., E2B / Enterprise) safely hibernates the Machine.

---

## 3. PostgreSQL Authoritative Storage Model (LD-4 / LD-7 / LD-12)

`dify-agent` owns an independent PostgreSQL logical database/schema and its own Alembic migrations (single-node development may share one PG instance using a separate database; production/cloud deployments may use a dedicated instance). **Cross-database SQL JOINs against the `v3` database by any host service are strictly forbidden** -- all access goes through strongly typed HTTP/WS interfaces.

### 3.1 Design of the 15 Core Tables

| Table | Primary Key / Key Indexes | Core Columns and Responsibilities |
| --- | --- | --- |
| `v3_resource_groups` | `resource_group_id`; `(tenant_id, status)` | Purely logical lifecycle and risk-control group (**flat structure with no `parent_resource_group_id` hierarchy**; `status: active \| retired`); anti-loop configuration `auto_wake_credit_limit: int \| null` (`NULL` disables the hard cap), `auto_wake_credits: int \| null`, `credit_pool_group_id` (used solely for optional energy-bucket quota attribution, never representing a lifecycle hierarchy), and `auto_wake_paused: bool` (independent emergency circuit breaker) |
| `v3_machines` | `machine_id`; `(resource_group_id, status)`, `(backend_type, status, last_used_at)` | **Purely logical** execution and tool space owned by a **single owner `ResourceGroup`** (**LD-7**, storing no underlying physical power state): `backend_type` (`local \| e2b \| openshell \| enterprise`), a single opaque `machine_ref`, `base_home_snapshot_id`, `env_generation`, `home_outdated: bool`, `access_mode` (`concurrent \| exclusive_shell`), `allow_cross_group_mount: bool` (default `false`; only when explicitly set to `true` by the host may it be mounted across groups within the same tenant), logical state `status` (`active \| retired \| destroyed`), `last_used_at` (used by the internal OpenShell Idle Stopper), optional `awake_until: timestamptz \| null` (bounded `keep_awake` deadline), GC retry state, and `next_gc_at` |
| `v3_thread_machines` | `(thread_id, machine_id)` PK; `(thread_id, alias)` UNIQUE; `(machine_id)` | **`Thread <-> Machine` M:N mount table**: `alias` (unique within the Thread, e.g., `default` / `gpu`), `is_default: bool`, `is_execution_host: bool` (at most 1 `true` per `thread_id`, requires `permissions = 'rw'`, designates the execution host for `machine_local` OAR harnesses), `permissions` (`rw \| ro`), `mounted_at`. Enforces strict write validation: requires `thread.resource_group_id == machine.resource_group_id` by default, permitting explicit host cross-group mounting only when `machine.allow_cross_group_mount = true` and `thread.tenant_id == machine.tenant_id` |
| `v3_threads` | `thread_id`; `(resource_group_id)`, `(channel_id)`, `(tenant_id, agent_id)`, partial index `(wake_requested_at) WHERE has_pending_work` | Thread metadata, **mandatory immutable `channel_id` within the same `ResourceGroup` (`NOT NULL`, cannot migrate across channels after creation, strictly `N:1`, enforcing `thread.resource_group_id == channel.resource_group_id`)**, `last_consumed_channel_seq` (watermark of the latest `Channel seq` ingested into this Thread's Checkpoint, guaranteeing lossless catch-up after `mention_only` sleep and preventing duplicate injection on crash recovery), status (`idle \| running \| interrupted \| archived`), `has_pending_work`, `wake_requested_at`, `next_wake_at`, `addressing_mode` (`strict_addressed \| implicit_default_recipient`), `config_version_policy` (`upgrade_on_turn_boundary \| pinned`), `current_config_snapshot_id`, `pinned_config_snapshot_id`, `lease_owner`, `lease_expires_at`, `fencing_token`, and `last_seq` (**stores no host user identifiers or caller isolation scopes**) |
| `v3_channels` | `channel_id`; `(resource_group_id, status)` | **Single homogeneous scoped message bus** (owned by a single `ResourceGroup`, cardinality `1 : 0..N` -- groups with execution flows default to sharing **1 primary `Channel`** as the sole group-wide `seq` source of truth, Machine-only groups have 0, and additional sub-channels remain supported on demand; **no `kind`, `owner_thread_id`, or `human_chat_enabled`**): `status` (`active \| archived`), `dispatch_policy` (`mention_only \| moderator \| broadcast`), and `default_responder` (optional `thread_id`) |
| `v3_channel_members` | `(channel_id, actor_kind, actor_id)` | Channel subscription and permission roles (the sole input to `Message Router`, keeping `v3_threads` clean of routing columns and eliminating implicit absent-row semantics): every Thread is explicitly registered as `member \| moderator \| direct` (`member \| moderator` subscribe to channel-level `to = channel:<id>` messages and participate in `dispatch_policy` routing; same-channel Subagents / external nodes are explicitly registered as `direct` and receive only targeted `to = thread:<self>` messages); other participants use `chat_user` (authorized human chat participant; presence of `chat_user` directly determines whether human chat is enabled), `observer` (read-only observer), or `external_sender` (host-authorized same-tenant cross-group sender) |
| `v3_channel_messages` | `(channel_id, seq)` UNIQUE; `(idempotency_key)` | Immutable structured channel record stream: `message_kind` (`chat \| action_card \| actor_signal \| system`), `from`/`to`/`origin`/`causation_id`/`correlation_id`, clean body text after stripping `@to:` headers plus attachment references, and full-text search index (for `POST /v3/messages/search`) |
| `v3_inbox_deliveries` | `delivery_id`; `(target_thread_id, status, priority, created_at)` | Reliable delivery queue (**stores only lightweight pointers to `channel_message_id` or `action_id` without duplicating message bodies**, covering both normal messages and high-priority `execute_approved_action` control items): `input_id`, `when`, `status` (`pending \| consumed \| withdrawn \| dropped`), and `drop_reason` |
| `v3_control_signals` | `signal_id`; `(thread_id, status, created_at)` | Cross-process control intents (`cancel(cooperative \| force)`, `compact`, `revocation_check`), persisted by Gateway + nudged via Redis, consumed by the lease-holding Worker |
| `v3_thread_events` | `(thread_id, seq)` UNIQUE | Monotonically increasing OAR-style lossless record stream (control requests/responses + execution milestone facts: `turn_started`, `config_version_changed`, `context_rebuilt`, `harness_switched`, `tool_call`, `tool_result`, `admission_denied`, `worker_lease_expired`, `cancelled`, etc.) |
| `v3_thread_checkpoints` | `(thread_id, checkpoint_seq)`; `(host_machine_id)` | Physical execution session state supporting two localities ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3.3): `locality` (`control_plane \| machine_local`), `harness_type` (`pydantic_ai \| oar`), `state` (`complete \| interrupted \| invalidated`), `config_snapshot_id`; for `control_plane`, stores the serialized `ContinuableSnapshot` payload (`host_machine_id = NULL`); for `machine_local`, stores OAR pointer metadata (`oar_runtime`, `harness_session_id`, nullable soft ref `host_machine_id`, isolated `session_dir`) |
| `v3_tool_effects` | `(thread_id, tool_call_id)` UNIQUE | Two-phase tool side-effect ledger (`idempotency_class`, `status: started \| completed \| failed \| interrupted`), driving crash-recovery notice injection |
| `v3_pending_actions` | `action_id`; `(thread_id, tool_name, args_hash, status)` | Non-blocking high-risk tool approval table (**LD-2**): frozen `validated_args`, deduplication hash, `status` (`pending \| approved \| denied \| cancelled \| executed \| rejected_by_version`), `override_args`, and `answered_by` |
| `v3_actor_links` | `(parent_actor_id, child_actor_id)` | `ExecutionActor`-layer parent-child invocation edges (Subagent / external workflow / HITL, connecting execution actors rather than `ResourceGroup`s), `credit_pool_group_id` inheritance, and actor-level cascading `cancel` propagation tracking |
| `v3_tombstones` | `(scope_type, scope_id)` | Native-dimension (`tenant \| agent \| resource_group`) deletion fences that prevent delayed callbacks from resurrecting deleted data and drive physical purging (does not introduce a host-side `app` concept; the host resolves deletions into affected `agent_id` / `resource_group_id` scopes and submits them) |

### 3.2 Zero Static-Credentials-at-Rest Invariant (LD-6)

All PostgreSQL tables and Redis keys listed above **must never store** any plaintext token, model API key, or proxy signing secret; they hold only non-sensitive logical identifiers (`tenant_id`, `agent_id`, `resource_group_id`, `thread_id`).

---

## 4. Three-Stage Lifecycle, Retirement Reclamation, and Worker-Side Physical GC (LD-12)

To satisfy two orthogonal requirements simultaneously -- "stop billable compute resources (destroy `Machine`s)" and "preserve read-only audit logs (such as completed task replay, evaluation archives, and log inspection)" -- `v3` strictly splits the lifecycle of a `ResourceGroup` and its member entities into 3 independent stages (see [concepts.md](./concepts.md) §4 for the conceptual overview):

| Stage | Trigger Entry | `Thread` and `Channel` Changes | `Machine` Changes | Historical Messages & Events |
| --- | --- | --- | --- | --- |
| **Stage 1: Turn Idle** | Natural turn completion / waiting on HITL, approval, or external callback | Thread `running -> idle` (can be woken at any time); owning `Channel` remains `active` (read/write, zero idle compute cost) | Closes the turn's in-memory `MachineLease` (stops keepalive; optionally emits an `idle` hint); logical status stays `active`, and physical hibernation is handled automatically by backend TTL | Full read/write |
| **Stage 2: Business Retirement (Retire)** | `POST /v3/resource-groups/{id}/retire` (or local `channels/{id}/archive` / `threads/{id}/archive` / `machines/{id}/retire`) | On group retirement, all owned `Channel`s are write-locked to `archived` (rejecting new `deliver` calls and pushing a WS `retired` frame), and all active owned `Thread`s are force-stopped and set to `archived` (propagating `cancel` to active child actors in `v3_actor_links`). Single-channel `archive` archives that `Channel` and cascades archive to its `1..N` `Thread`s. Single-thread `archive` keeps a multi-party `Channel` `active` (optionally archiving the channel if it was the last Thread). Single-machine retirement does not affect `Thread`/`Channel` liveness | **Single-owner ownership**: owned `Machine`s are immediately marked `retired` and all `v3_thread_machines` mounts (including external cross-group borrowers) are forcefully detached, then handed to Worker GC for idempotent `destroy_machine`; external `Machine`s borrowed across groups by this group's Threads are **only detached, never destroyed** | **Read-only retained** (channel messages and event logs remain inspectable after task completion) |
| **Stage 3: Physical Purge (Tombstone / Retention)** | `POST /v3/tombstones` (`tenant \| agent \| resource_group`-level deletion) or tenant retention expiry | Writes fences to permanently block resurrection and physically deletes `v3_threads`, `v3_channels`, and `v3_channel_members` | Force-destroys any remaining undestroyed `Machine`s | **Physically deleted** (including `messages`, `events`, `checkpoints`, `tool_effects`, and `pending_actions`) |

### 4.1 Retirement Fencing and Worker-Side GC Closed Loop

1. **Atomic fencing and runtime termination**:
   - When the Gateway receives an idempotent `retire` or `tombstones` request, it updates `v3_resource_groups.status = 'retired'` and owned `v3_channels.status = 'archived'` (or writes `v3_tombstones`) inside a transaction, inserts `cancel(mode="force", reason="retired")` control signals for running Threads, and nudges Workers over Redis to abort immediately.
   - For any `sub_id` on `WS /v3/stream` matching an affected resource, the Gateway sends only a **per-subscription error frame** `{ "type": "error", "sub_id": "...", "code": "retired | revoked" }` and stops streaming that subscription (never closing the upstream shared multiplexed connection due to a single resource revocation; see [05-interfaces.md](./05-interfaces.md) §2.3).
2. **Background GC scheduler (leader-elected in the Worker pool)**:
   - **Retired Machine destruction (`retired -> destroyed`)**: `retired` is a logical fence committed synchronously in a DB transaction (making no external cloud API calls on the request path and immediately rejecting all new operations). GC scans `v3_machines(status='retired')` or records matching `v3_tombstones`, idempotently invokes `MachineBackend.destroy_machine(machine_ref)`, and transitions the row to `destroyed` once physical destruction is confirmed, preserving audit timestamps until Stage 3 purge (failures stay in `retired` and retry with exponential backoff via `next_gc_at`).
   - **OpenShell backend internal physical hibernation sweep (Idle Stopper)**: Exclusively for `backend_type = 'openshell'`, whose server side does not yet offer a native inactivity shutdown TTL, GC scans `status = 'active' AND last_used_at < now() - openshell_idle_stop_ttl AND (awake_until IS NULL OR awake_until < now())` and calls `stop_sandbox(machine_ref)` to reclaim host CPU/memory (**logical status stays `active` and disk state is preserved**; see [04-machine-and-stub.md](./04-machine-and-stub.md) §2.2).
   - **Cold Checkpoint pruning and cold data purge**: For long-idle Threads, background GC may prune bulky historical `v3_thread_checkpoints` on a shorter retention window (e.g., 14-30 days of inactivity) while keeping the compact, lossless `v3_channel_messages`, transparently rebuilding context upon the next wake per [02-agent-loop.md](./02-agent-loop.md) §2.3. Once `v3_tombstones` or tenant retention expiry is reached, GC physically purges `v3_thread_checkpoints`, `v3_thread_events`, `v3_channel_messages`, and expired `v3_inbox_deliveries`.
