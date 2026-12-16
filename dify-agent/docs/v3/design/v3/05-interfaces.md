# `v3` Runtime Design 05: Standalone Product Boundary and Interface Contracts (HTTP / WS / 5 Outbound SPIs)

Back to v3 Overview: [README.md](./README.md) | Core Concepts: [concepts.md](./concepts.md) | Transport, MCP & OAR: [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) | Global Decision Log: [../decisions.md](../decisions.md) (Related: **LD-1 / LD-2 / LD-4 / LD-5 / LD-6 / LD-7 / LD-10 / LD-11 / LD-12 / LD-13**)

> **Boundary Scope**: This document defines the complete external contract exposed by `dify-agent` v3 as a **standalone Headless Persistent Agent Runtime product**, comprising two faces -- **"§1 Inbound HTTP Control API + §2 Multiplexed `WS /v3/stream`"** and **"§3 Five Pluggable Outbound SPIs"** -- with zero hardcoded paths to any specific host. For the Dify host adapter mapping and implementation, see [../v3_dify_integration/foundation/01-host-adapter-and-auth.md](../v3_dify_integration/foundation/01-host-adapter-and-auth.md).

---

## 1. Inbound HTTP Control API (Host Control Plane -> `dify-agent-gateway`)

All inbound control and query endpoints are served by the stateless `dify-agent-gateway` and uniformly protected by `Authorization: Bearer <API_TOKEN>` (fail-closed; standalone deployments can attach an API Key / JWT auth middleware at the edge, while host-integrated deployments run on an isolated private network).

### 1.1 `ResourceGroup` API (Lifecycle & Risk-Control Container)

| Endpoint | Purpose & Key Semantics |
| --- | --- |
| `POST /v3/resource-groups` | Creates a flat logical `ResourceGroup` (`tenant_id`, optional `auto_wake_credit_limit: int \| null`, `credit_pool_group_id`) |
| `GET /v3/resource-groups/{group_id}` | Reads the group's logical status (`active \| retired`), current remaining `auto_wake_credits`, `auto_wake_credit_limit`, `credit_pool_group_id`, and `auto_wake_paused` circuit-breaker toggle |
| `POST /v3/resource-groups/{group_id}/credits` | Manually tops up `auto_wake_credits` / adjusts the cap when the optional energy bucket is enabled, or toggles the `auto_wake_paused` emergency kill switch (optionally cascading cancellation to active `Thread`s in the group) |
| `POST /v3/resource-groups/{group_id}/retire` | **Stage 2 business retirement (idempotent)**: marks the `ResourceGroup` retired, seals all owned `Channel`s to `archived` (rejects new `deliver` calls and sends a `retired` frame to affected `sub_id`s), force-stops owned active `Thread`s and transitions them to `archived` (propagating `cancel` to active `v3_actor_links` child actors per the Actor protocol), marks the group's **owned** `Machine`s as `retired` for Worker GC destruction (force-detaching all mounts pointing to them), and **only detaches without destroying** external `Machine`s borrowed cross-group by this group's `Thread`s; **preserves read-only message and event history** |

### 1.2 `Machine` API (Direct Operations on Managed Logical Cloud Computers)

Owned directly by a single owner `ResourceGroup`; purely logical view with underlying physical online/sleep state completely transparent:

| Endpoint | Purpose & Key Semantics |
| --- | --- |
| `POST /v3/resource-groups/{group_id}/machines` | Explicitly creates 1 logical `Machine` under the specified `ResourceGroup` (`backend_type`, `home_snapshot_ref: str \| null`, `access_mode: concurrent \| exclusive_shell`, optional `allow_cross_group_mount: bool = false`, optional `keep_awake_seconds`; no longer accepts `existing_workspace_ref`) |
| `GET /v3/resource-groups/{group_id}/machines` | Lists logical statuses and mounted `thread_id` lists for all `Machine`s in the group |
| `GET /v3/machines/{machine_id}` | Reads logical details of a single `Machine` (`status: active \| retired \| destroyed`, `env_generation`, `home_outdated`, `allow_cross_group_mount`, `last_used_at`, `awake_until`; **does not expose underlying physical online/sleep state and offers no synchronous live runtime-status query API**) |
| `POST /v3/machines/{machine_id}/exec` | Executes a controlled command directly on the `Machine` (supports optional `keep_awake_seconds`; transparently wakes the backend, maintains in-memory keepalive during execution, refreshes `last_used_at`, and executes via the Worker pool in production mode) |
| `POST /v3/machines/{machine_id}/keep-awake` | Optional bounded keep-awake endpoint (accepts `duration_seconds`, capped by `max_keep_awake_seconds`, `0` cancels; unsupported backends honestly return `supported: false`; corresponds to the optional agent tool `machine_keep_awake`) |
| `POST /v3/machines/{machine_id}/files/{list,read,write,upload,download}` | Directly browses, read-only previews, writes, and streams uploads/downloads for files inside the `Machine` (transparently wakes the backend and refreshes `last_used_at`) |
| `POST /v3/machines/{machine_id}/snapshots` / `DELETE /v3/home-snapshots/{snapshot_id}` | Captures an immutable `HomeSnapshot` from the specified `Machine`'s `$HOME` or deletes a snapshot |
| `POST /v3/machines/{machine_id}/retire` | Idempotently retires and destroys a single `Machine`, automatically force-detaching all `v3_thread_machines` mounts pointing to it (including external cross-group borrowers; overrides `awake_until`, without affecting peer `Machine`s or `Thread` histories in the same group) |

> Note: No `pause` / `resume` endpoints are exposed; callers simply issue operations on demand. Underlying physical instances are woken transparently by the backend and automatically sleep via inactivity TTL once no active keepalive remains (`release` at most sends an optional best-effort `idle` hint to the backend).

### 1.3 `Thread` API (Stable Logical Workflow Identity, Mounting, and Execution Control)

| Endpoint | Purpose & Key Semantics |
| --- | --- |
| `POST /v3/threads` | Creates a `Thread` (binding `agent_id`, `channel_id`, explicit `channel_role: "member" \| "moderator" \| "direct"`, `addressing_mode`, optional `harness` config selecting built-in `pydantic_ai` vs. Machine-hosted `oar` per [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3, `config_version_policy`, optional `pinned_config_snapshot_id` / standalone inline static `config_snapshot`, initial `machine_mounts` including optional `is_execution_host`, optional `parent_actor_id` to auto-register `v3_actor_links`; **does not accept user identity or `human_chat_enabled`**). Enforces `thread.resource_group_id == channel.resource_group_id` (strict `N:1` and `channel_id` is immutable after creation). Standard chat/group-chat agents explicitly pass `channel_role="member"`, while same-group subagents / external nodes explicitly pass `channel_role="direct"` (written synchronously to `v3_channel_members` to prevent implicit missing-row states). **If `resource_group_id` is omitted, a `ResourceGroup` is implicitly created; if `channel_id` is omitted, a primary `Channel` is automatically created inside the same `ResourceGroup`, and both `resource_group_id` and `channel_id` are returned in the response** |
| `GET /v3/threads/{thread_id}` | Reads the `Thread`'s current state (`idle \| running \| interrupted \| archived`), latest `seq`, `last_consumed_channel_seq`, active `config_snapshot_id`, mounted `machines` list (including `home_outdated`), active `actor_links`, and unresolved `pending_actions` |
| `GET /v3/threads/{thread_id}/events?after_seq=...&limit=...` | Pages through the lossless durable execution observation and control event stream by monotonic `seq` |
| `POST /v3/threads/{thread_id}/machines` | Mounts the specified `machine_id` onto the `Thread` (with a `Thread`-unique `alias`, `is_default`, optional `is_execution_host: bool` requiring `permissions = "rw"` with at most one per `Thread`, and `permissions: rw \| ro`). Requires the same `ResourceGroup` by default; cross-group mounting is allowed only if the target `Machine` explicitly has `allow_cross_group_mount = true` and shares the `Thread`'s `tenant_id`, otherwise returns `403` directly |
| `DELETE /v3/threads/{thread_id}/machines/{machine_id}` | Unmounts the specified `Machine` from the `Thread` (detaches only; does not destroy the `Machine`) |
| `POST /v3/threads/{thread_id}/cancel` | Writes to `v3_control_signals` + sends a Redis nudge: supports `mode: "cooperative" \| "force"` and an idempotent `reason` |
| `POST /v3/threads/{thread_id}/withdraw` | Withdraws a specified `input_id` that has not yet been consumed by the model |
| `POST /v3/threads/{thread_id}/compact` | Manually triggers context compaction (automatic threshold-based compaction is also supported) |
| `POST /v3/threads/{thread_id}/rebuild-context` | Explicitly discards the `Thread`'s current physical `Checkpoint` / `Harness Session` and rebuilds a baseline snapshot within the same `thread_id` from its owning `Channel` via `Channel Replay Projection` ([02-agent-loop.md](./02-agent-loop.md) §2.3) (preserving `thread_id` and `Machine` mounts) |
| `POST /v3/threads/{thread_id}/actions/{action_id}/{approve,deny,cancel}` | Resolves non-blocking high-risk tool approvals (**LD-2**): `approve` may carry `override_args` and `answered_by`, enqueuing a high-priority inbox item `execute_approved_action` on the `Thread` for serialized execution under its lease |
| `POST /v3/threads/{thread_id}/archive` | Archives an individual `Thread` (e.g., removing one agent from a multi-agent channel) so it can no longer be woken; multi-party `Channel`s remain `active`. If this `Thread` is the last active `Thread` on its owning `Channel`, an optional flag can cascade-archive the channel; if it mounted an exclusive `Machine`, an optional flag can cascade-retire that `Machine` |

### 1.4 `Channel` API (Scoped Durable Message Bus & Routing)

| Endpoint | Purpose & Key Semantics |
| --- | --- |
| `POST /v3/channels` | Creates a unified homogeneous `Channel` under the specified `ResourceGroup` (`dispatch_policy: mention_only \| moderator \| broadcast`, optional `default_responder`, initial `members` such as `chat_user` / `observer`; no `kind` or `human_chat_enabled` distinction) |
| `GET /v3/channels/{channel_id}` / `PATCH /v3/channels/{channel_id}` | Reads or dynamically updates channel settings (`status`, `dispatch_policy`, `default_responder`) |
| `POST / PATCH / DELETE /v3/channels/{channel_id}/members` | Manages channel subscriptions and explicit permission roles (`Thread`: `member \| moderator \| direct`; others: `chat_user \| observer \| external_sender`). Adding a `chat_user` to any `Channel` enables direct human chat; `PATCH`ing a same-channel `direct` subagent to `member` promotes it directly into group-chat routing |
| `POST /v3/channels/{channel_id}/deliver` | **The sole message delivery entrypoint across the entire product** (uniformly handles 1:1 human-agent chat, multi-agent group chat, external orchestration/subagent task dispatches and `handoff`/`report` signals, and async tool callbacks): accepts `idempotency_key`, `input_id`, `MessageEnvelope(message_kind: chat \| action_card \| actor_signal \| system, from, to, origin, causation_id, correlation_id, content)`, and `when: "now" \| "after_turn" \| "when_idle" \| "interrupt"` |
| `GET /v3/channels/{channel_id}/messages?after_seq=...&limit=...&message_kinds=...` | Reads the channel's committed structured record stream by `seq` (supports view filtering by `message_kinds`) |
| `POST /v3/messages/search` | Executes full-text search across v3 messages within a host-authorized set of `resource_group_id` / `channel_id` values and a **mandatory `message_kinds` filter scope** (preventing restricted callers from matching internal `actor_signal` prompts via search) |
| `POST /v3/channels/{channel_id}/archive` | Idempotently archives the specified `Channel` (`status = 'archived'`, sealing writes while preserving reads and emitting `retired` frames to connected `sub_id`s) and cascade-archives the `1..N` `Thread`s attached to it (optionally cascade-retiring their exclusive `Machine`s), without affecting peer `Channel`s or `Thread`s in the same `ResourceGroup` |

### 1.5 Governance, Cross-Actor Links, and Ops

| Endpoint | Purpose & Key Semantics |
| --- | --- |
| `POST /v3/actor-links` / `DELETE /v3/actor-links` | Explicitly registers or removes cross-actor parent-child invocation edges (`parent_actor_id` -> `child_actor_id`, e.g., binding an external workflow engine to a running `Thread` for cascading `cancel` and `EgressGate` reply permissions; auto-registered when `parent_actor_id` is supplied at `Thread` creation) |
| `POST /v3/revocations` | Idempotently receives host-resolved lists of affected `resource_group_ids` / `thread_ids` for revocation (`v3` never looks up users): nudges lease-holding Workers via Redis to immediately abort or re-verify affected running `Thread`s, and sends per-subscription `revoked` frames to WS `sub_id`s matching the affected resources (without dropping the shared multiplexed connection) |
| `POST /v3/tombstones` | **Stage 3 physical purge fence (idempotent)**: accepts only native `v3` dimensions **`scope_type: tenant \| agent \| resource_group`** (host-level business concepts are resolved by the host into affected `agent_ids` / `resource_group_ids` before submission), blocking delayed callbacks from resurrecting state and driving Worker GC to permanently purge `Machine`s and historical records |
| `GET /healthz` / `GET /readyz` | Stateless Gateway liveness probe and dependency readiness check (PostgreSQL / Redis connectivity and Worker queue health) |

---

## 2. Multiplexed WebSocket Real-Time Stream (`WS /v3/stream`, LD-1 / LD-10)

v3 standardizes all runtime real-time stream observation on **WebSocket** (SSE is no longer used).

### 2.1 Integration Model (Supports Both Host Multiplexing Proxies and Standalone Direct Connections)

- `dify-agent-gateway` exposes the multiplexed `WS /v3/stream` endpoint: in host-integrated mode, the host edge WS gateway connects via a small number of multiplexed persistent connections (for Dify integration details, see [../v3_dify_integration/foundation/03-ws-edge-and-deployment.md](../v3_dify_integration/foundation/03-ws-edge-and-deployment.md) §1); in standalone mode, clients or a custom edge auth layer can connect directly.
- **Single deduplication state machine**: The state machine -- "subscribe and buffer Redis first -> backfill `replay_event` from PostgreSQL for `seq > after_seq` -> emit `replay_end` -> deduplicate and seamlessly switch to `live_event` + `execution_step` + `ephemeral_delta`" -- is implemented exactly once in `dify-agent-gateway`. Upstream services never connect directly to `v3`'s DB or Redis.

### 2.2 Standard Frame Protocol

```json
// Upstream -> Gateway
{ "type": "subscribe", "sub_id": "s1", "target": { "kind": "channel | thread", "id": "ch_..." }, "after_seq": 42, "include_ephemeral": true, "message_kinds": ["chat", "action_card"], "include_execution_steps": false }
{ "type": "unsubscribe", "sub_id": "s1" }
{ "type": "ping", "ts": 1797313500000 }

// Gateway -> Upstream
{ "type": "replay_event", "sub_id": "s1", "seq": 43, "event": { "...": "Committed durable record" } }
{ "type": "replay_end", "sub_id": "s1", "last_seq": 48 }
{ "type": "live_event", "sub_id": "s1", "seq": 49, "event": { "...": "Newly persisted durable fact; advances cursor" } }
{ "type": "execution_step", "sub_id": "s1", "thread_id": "th_1", "thread_seq": 12, "turn_id": "t_1", "causation_message_id": "msg_...", "event": { "...": "Attached execution step from an owned Thread; pushed only when a channel subscription enables include_execution_steps=true" } }
{ "type": "ephemeral_delta", "sub_id": "s1", "thread_id": "th_1", "turn_id": "t_1", "part_index": 0, "delta": { "...": "Worker-coalesced delta; does not consume seq" } }
{ "type": "error", "sub_id": "s1", "code": "cursor_expired | not_found | revoked | retired | slow_subscription", "message": "..." }
{ "type": "pong", "ts": 1797313500000 }
```

> Control operations (`deliver` / `cancel` / `withdraw` / `approve`) always use idempotent HTTP REST endpoints as their primary contract. When `target.kind == "channel"` and `include_execution_steps = true` (available only to authorized callers), the Gateway automatically aggregates and pushes execution steps from all `Thread`s under that `Channel` (including dynamically spawned `direct` subagents) so downstream consumers need not manually track dynamic `thread_id`s. `target.kind == "thread"` remains available for targeted single-thread debugging or headless task replay.

### 2.3 Backpressure and Revocation Isolation Constraints

1. **Per-connection and per-subscription backpressure**:
   - Outbound buffers on a shared persistent connection are isolated per `sub_id`: a single slow subscription emits `error(sub_id, code="slow_subscription")` so the upstream proxy disconnects only that end client with `4008 slow_consumer`, **without dragging down other healthy subscriptions on the same multiplexed connection**;
   - Only when the entire connection itself builds severe backlog is it disconnected with `4008 slow_consumer` to reconnect.
2. **Revocation and retirement never drop shared connections**:
   - Upon receiving `POST /v3/revocations`, `retire`, or `tombstones`, `dify-agent-gateway` sends `error(sub_id, code="revoked | retired")` and unsubscribes only the `sub_id`s matching the affected resources, **never closing the entire upstream multiplexed connection with `4003`**.
3. **Standard Close Code conventions**:
   - `1001 going_away`: Graceful handoff during Gateway rolling deployments;
   - `4001 unauthorized`: Authentication failure;
   - `4003 permission_revoked`: End-client permissions revoked (triggered toward the end client by the edge auth layer);
   - `4008 slow_consumer`: Outbound queue full; the client reconnects with its latest persisted `seq` for lossless catch-up;
   - `4010 cursor_expired`: `after_seq` has been pruned by cold-data retention policies; the client must re-fetch a snapshot.

---

## 3. Five Pluggable Outbound SPIs (`dify-agent-worker` -> Host Adapter)

Core `dify-agent` code (Loop, `EgressGate`, Router, `Machine`) never couples directly to any host platform paths or proprietary protocols; instead, it obtains external capabilities through **5 standard Python `Protocol` interfaces (Outbound SPIs)**:

| Outbound SPI (`Protocol`) | Core Responsibility & Method Contract | Standalone Default (`StandaloneAdapter`) | Host Custom Implementation Example (e.g., Dify) |
| --- | --- | --- | --- |
| **`AdmissionProvider`** | Performs admission validation before waking a `Thread`, executing an approved `PendingAction`, or renewing a long turn; returns the effective `config_snapshot` and short-lived runtime credentials held exclusively in Worker memory; distinguishes permanent denials (`401/403/404` -> `admission_denied`) from transient failures (`5xx` -> exponential backoff) | Local static config source, inline snapshot from `POST /v3/threads`, or a custom host webhook | See [../v3_dify_integration/foundation/01-host-adapter-and-auth.md](../v3_dify_integration/foundation/01-host-adapter-and-auth.md) §1 |
| **`ModelGateway`** | Executes streaming LLM inference calls and returns unified token usage; also backs the `/llm/*` loopback proxy on `TransportTunnel` for `Machine`-hosted OAR harnesses ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §1.2, §3.4) | Direct connections to OpenAI / Anthropic / Gemini / LiteLLM (natively supported by `pydantic-ai-slim`) | Routes through the host's unified model hosting and billing gateway |
| **`ArtifactStore`** | Issues pre-signed upload/download URLs and immutable generic `artifact_uri` identifiers for managed files shared across independent `Machine`s (also exposed over `/artifacts/*` and `/mcp/runtime`) | S3 / MinIO / local object storage | Routes through the host's managed file service (e.g., a custom managed URI scheme) |
| **`ActorCallbackSink` & Tool Tunnel** | Notifies the host when a `Thread` driven by an external orchestrator reaches a terminal state or emits `handoff`; plugs upstream MCP servers (`/mcp/ext/{server_id}`) and optional host-specific reverse HTTP services (`/host/*`) into the standalone `TransportTunnel` scoped per `(thread, machine)` ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §1-2) | Standard webhook callbacks + Streamable HTTP MCP Server / upstream MCP proxy | Resumes host workflow pause points + mounts host-specific OpenAPI / tool routes under `/host/*` and `/mcp/ext/*` |
| **`TelemetrySink`** | Batch-reports application-level tracing spans and `Machine` / token usage metering events | Standard OpenTelemetry OTLP Exporter + Prometheus metrics | Feeds back into host tracing and billing/monitoring aggregation |
