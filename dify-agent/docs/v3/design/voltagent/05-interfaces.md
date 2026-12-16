# VoltAgent Runtime Design 05: Standalone Product Boundary and Interface Contracts (HTTP / WS / 5 Outbound SPIs)

Back to VoltAgent Overview: [README.md](./README.md) | Core Concepts: [concepts.md](./concepts.md) | Transport, MCP & OAR: [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) | Built-in StandaloneAdapter: [08-standalone-adapter-and-shared-plumbing.md](./08-standalone-adapter-and-shared-plumbing.md) | Global Decision Log: [../decisions.md](../decisions.md) (Related: **LD-1 / LD-2 / LD-4 / LD-5 / LD-6 / LD-7 / LD-10 / LD-11 / LD-12 / LD-13**)

> **Boundary Scope**: This document defines the complete external contract exposed by **VoltAgent** as a **standalone Headless Persistent Agent Runtime** (external HTTP/WS API version **`v3`**), comprising three faces -- **"§1 Inbound HTTP Control API (`/v3/*`) + §2 Multiplexed `WS /v3/stream`"** (Host Control Plane), **"§3 Five Pluggable Outbound SPIs"** (Host Integration Plugins), and **"§4 Agent-Facing Built-In Runtime Tools vs. Host-Only Surface"** (LLM / OAR Harness boundary) -- with zero hardcoded paths or coupling to any specific host platform.

---

## 1. Inbound HTTP Control API (Host Control Plane -> `voltagent-gateway`)

All inbound control and query endpoints are served by the stateless `voltagent-gateway` and uniformly protected by `Authorization: Bearer <API_TOKEN>` (fail-closed; standalone deployments can attach an API Key / JWT auth middleware at the edge, while host-integrated deployments run on an isolated private network).

### 1.1 `ResourceGroup` API (Lifecycle & Risk-Control Container)

| Endpoint | Purpose & Key Semantics |
| --- | --- |
| `POST /v3/resource-groups` | Creates a flat logical `ResourceGroup` (optional `namespace: str = "default"`, optional `auto_wake_credit_limit: int \| null`, `credit_pool_group_id`) |
| `GET /v3/resource-groups/{group_id}` | Reads the group's logical status (`active \| retired`), current remaining `auto_wake_credits`, `auto_wake_credit_limit`, `credit_pool_group_id`, and `auto_wake_paused` circuit-breaker toggle |
| `POST /v3/resource-groups/{group_id}/credits` | Manually tops up `auto_wake_credits` / adjusts the cap when the optional energy bucket is enabled, or toggles the `auto_wake_paused` emergency kill switch (optionally cascading cancellation to active `Thread`s in the group) |
| `POST /v3/resource-groups/{group_id}/retire` | **Stage 2 business retirement (idempotent)**: marks the `ResourceGroup` retired, seals all owned `Channel`s to `archived` (rejects new `deliver` calls and sends a `retired` frame to affected `sub_id`s), force-stops owned active `Thread`s and transitions them to `archived` (emitting `cancelled`/`archived` facts via `ActorCallbackSink` / `WS /v3/stream`), marks the group's **owned** `Machine`s as `retired` for Worker GC destruction (force-detaching all mounts pointing to them), and **only detaches without destroying** external `Machine`s borrowed cross-group by this group's `Thread`s; **preserves read-only message and event history** |

### 1.2 `Machine` API (Direct Operations on Managed Logical Cloud Computers)

Owned directly by a single owner `ResourceGroup`; purely logical view with underlying physical online/sleep state completely transparent:

| Endpoint | Purpose & Key Semantics |
| --- | --- |
| `POST /v3/resource-groups/{group_id}/machines` | Explicitly creates 1 logical `Machine` under the specified `ResourceGroup` (`backend_type`, `snapshot_ref: str \| null`, `access_mode: concurrent \| exclusive_shell`, optional `allow_cross_group_mount: bool = false`, optional `keep_awake_seconds`; no longer accepts `existing_workspace_ref`) |
| `GET /v3/resource-groups/{group_id}/machines` | Lists logical statuses and mounted `thread_id` lists for all `Machine`s in the group |
| `GET /v3/machines/{machine_id}` | Reads logical details of a single `Machine` (`status: active \| retired \| destroyed`, `base_snapshot_id`, `allow_cross_group_mount`, `last_used_at`, `awake_until`; **does not expose underlying physical online/sleep state and offers no synchronous live runtime-status query API**) |
| `POST /v3/machines/{machine_id}/exec` | Executes a controlled command directly on the `Machine` (supports optional `keep_awake_seconds`; transparently wakes the backend, maintains in-memory keepalive during execution, refreshes `last_used_at`, and executes via the Worker pool in production mode) |
| `POST /v3/machines/{machine_id}/keep-awake` | Optional bounded keep-awake endpoint (accepts `duration_seconds`, capped by `max_keep_awake_seconds`, `0` cancels; unsupported backends honestly return `supported: false`; corresponds to the optional agent tool `machine_keep_awake`) |
| `POST /v3/machines/{machine_id}/files/{list,read,write,upload,download}` | Directly browses, read-only previews, writes, and streams uploads/downloads for files inside the `Machine` (transparently wakes the backend and refreshes `last_used_at`) |
| `POST /v3/machines/{machine_id}/snapshots` / `DELETE /v3/snapshots/{snapshot_id}` | Captures an immutable `Snapshot` from the specified `Machine` or deletes a snapshot |
| `POST /v3/machines/{machine_id}/retire` | Idempotently retires and destroys a single `Machine`, automatically force-detaching all `voltagent_thread_machines` mounts pointing to it (including external cross-group borrowers; overrides `awake_until`, without affecting peer `Machine`s or `Thread` histories in the same group) |

> Note: No `pause` / `resume` endpoints are exposed; callers simply issue operations on demand. Underlying physical instances are woken transparently by the backend and automatically sleep via inactivity TTL once no active keepalive remains (`release` at most sends an optional best-effort `idle` hint to the backend).

### 1.3 `Thread` API (Stable Logical Execution Identity, Mounting, and Execution Control)

| Endpoint | Purpose & Key Semantics |
| --- | --- |
| `POST /v3/threads` | Creates a `Thread` (binding `channel_id`, explicit `channel_role: "member" \| "moderator" \| "direct"`, `addressing_mode`, optional opaque `profile_id` tag, optional `harness` config selecting built-in `pydantic_ai` vs. Machine-hosted `oar` per [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3, optional standalone inline `runtime_config`, initial `machine_mounts` including optional `is_execution_host`; **does not accept user identity, `human_chat_enabled`, or host version-pinning policies**). Enforces `thread.resource_group_id == channel.resource_group_id` (strict `N:1` and `channel_id` is immutable after creation). Standard chat/group-chat participants explicitly pass `channel_role="member"`, while same-group subagents / external nodes explicitly pass `channel_role="direct"` (written synchronously to `voltagent_channel_members` to prevent implicit missing-row states). **If `resource_group_id` is omitted, a `ResourceGroup` is implicitly created; if `channel_id` is omitted, a primary `Channel` is automatically created inside the same `ResourceGroup`, and both `resource_group_id` and `channel_id` are returned in the response** |
| `GET /v3/threads/{thread_id}` | Reads the `Thread`'s current state (`idle \| running \| interrupted \| archived`), optional `profile_id`, latest `seq`, `last_consumed_channel_seq`, `last_config_hash`, mounted `machines` list (including `base_snapshot_id` and mount permissions), and unresolved `pending_actions` |
| `GET /v3/threads/{thread_id}/events?after_seq=...&limit=...` | Pages through the lossless durable execution observation and control event stream by monotonic `seq` |
| `POST /v3/threads/{thread_id}/machines` | Mounts the specified `machine_id` onto the `Thread` (with a `Thread`-unique `alias`, `is_default`, optional `is_execution_host: bool` requiring `permissions = "rw"` with at most one per `Thread`, and `permissions: rw \| ro`). Requires the same `ResourceGroup` by default; cross-group mounting is allowed only if the target `Machine` explicitly has `allow_cross_group_mount = true` and shares the `Thread`'s `namespace`, otherwise returns `403` directly |
| `DELETE /v3/threads/{thread_id}/machines/{machine_id}` | Unmounts the specified `Machine` from the `Thread` (detaches only; does not destroy the `Machine`) |
| `POST /v3/threads/{thread_id}/cancel` | Writes to `voltagent_control_signals` + sends a Redis nudge: supports `mode: "cooperative" \| "force"` and an idempotent `reason` |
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
| `POST /v3/messages/search` | Executes full-text search across VoltAgent messages within a host-authorized set of `resource_group_id` / `channel_id` values and a **mandatory `message_kinds` filter scope** (preventing restricted callers from matching internal `actor_signal` prompts via search) |
| `POST /v3/channels/{channel_id}/archive` | Idempotently archives the specified `Channel` (`status = 'archived'`, sealing writes while preserving reads and emitting `retired` frames to connected `sub_id`s) and cascade-archives the `1..N` `Thread`s attached to it (optionally cascade-retiring their exclusive `Machine`s), without affecting peer `Channel`s or `Thread`s in the same `ResourceGroup` |

### 1.5 Governance and Ops

| Endpoint | Purpose & Key Semantics |
| --- | --- |
| `POST /v3/revocations` | Idempotently receives host-resolved lists of affected `resource_group_ids` / `thread_ids` for revocation (VoltAgent never looks up users): nudges lease-holding Workers via Redis to immediately abort or re-verify affected running `Thread`s, and sends per-subscription `revoked` frames to WS `sub_id`s matching the affected resources (without dropping the shared multiplexed connection) |
| `POST /v3/tombstones` | **Stage 3 physical purge fence (idempotent)**: accepts only native VoltAgent dimensions **`scope_type: namespace \| resource_group`** (host-level business concepts such as apps, agents, or users are resolved by the host into affected `resource_group_id`s before submission; multi-tenant hosts map workspace/tenant purge onto `scope_type = "namespace"`), blocking delayed callbacks from resurrecting state and driving Worker GC to permanently purge `Machine`s and historical records |
| `GET /healthz` / `GET /readyz` | Stateless Gateway liveness probe and dependency readiness check (PostgreSQL / Redis connectivity and Worker queue health) |

---

## 2. Multiplexed WebSocket Real-Time Stream (`WS /v3/stream`, LD-1 / LD-10)

VoltAgent standardizes all runtime real-time stream observation on **WebSocket** (SSE is no longer used).

### 2.1 Integration Model (Supports Both Host Multiplexing Proxies and Standalone Direct Connections)

- `voltagent-gateway` exposes the multiplexed `WS /v3/stream` endpoint: in host-integrated mode, a host edge WS gateway connects via a small number of multiplexed persistent connections; in standalone mode, clients or a custom edge auth layer can connect directly.
- **Single deduplication state machine**: The state machine -- "subscribe and buffer Redis first -> backfill `replay_event` from PostgreSQL for `seq > after_seq` -> emit `replay_end` -> deduplicate and seamlessly switch to `live_event` + `execution_step` + `ephemeral_delta`" -- is implemented exactly once in `voltagent-gateway`. Upstream services never connect directly to VoltAgent's DB or Redis.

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
   - Upon receiving `POST /v3/revocations`, `retire`, or `tombstones`, `voltagent-gateway` sends `error(sub_id, code="revoked | retired")` and unsubscribes only the `sub_id`s matching the affected resources, **never closing the entire upstream multiplexed connection with `4003`**.
3. **Standard Close Code conventions**:
   - `1001 going_away`: Graceful handoff during Gateway rolling deployments;
   - `4001 unauthorized`: Authentication failure;
   - `4003 permission_revoked`: End-client permissions revoked (triggered toward the end client by the edge auth layer);
   - `4008 slow_consumer`: Outbound queue full; the client reconnects with its latest persisted `seq` for lossless catch-up;
   - `4010 cursor_expired`: `after_seq` has been pruned by cold-data retention policies; the client must re-fetch a snapshot.

---

## 3. Five Pluggable Outbound SPIs (`voltagent-worker` -> Host Adapter)

Core VoltAgent code (Loop, `EgressGate`, Router, `Machine`) never couples directly to any host platform paths or proprietary protocols; instead, it obtains external capabilities through **5 standard Python `Protocol` interfaces (Outbound SPIs)**:

| Outbound SPI (`Protocol`) | Core Responsibility & Method Contract | Standalone Default (`StandaloneAdapter`) | External Host Custom Adapter |
| --- | --- | --- | --- |
| **`AdmissionProvider`** | Performs admission validation before waking a `Thread`, executing an approved `PendingAction`, or renewing a long turn; returns the effective `runtime_config`, deterministic `config_hash`, and short-lived runtime credentials held exclusively in Worker memory (any host-side version release or pinning policy is resolved inside the adapter); distinguishes permanent denials (`401/403/404` -> `admission_denied`) from transient failures (`5xx` -> exponential backoff) | Local static profile manifest, inline `runtime_config` from `POST /v3/threads`, or a custom host webhook | Validates host permissions, resolves host-managed config versions/pinning policies, and mints short-lived runtime credentials via the host's control plane |
| **`ModelGateway`** | Executes streaming LLM inference calls and returns unified token usage; also backs the `/llm/*` loopback proxy on `TransportTunnel` for `Machine`-hosted OAR harnesses ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §1.2, §3.4) | Direct connections to OpenAI / Anthropic / Gemini / LiteLLM (natively supported by `pydantic-ai-slim`) | Routes through the host's unified model hosting and billing gateway |
| **`ArtifactStore`** | Issues pre-signed upload/download URLs and immutable generic `artifact_uri` identifiers for managed files shared across independent `Machine`s (also exposed over `/artifacts/*` and `/mcp/runtime`) | S3 / MinIO / local object storage | Routes through the host's managed file service (e.g., a custom managed URI scheme) |
| **`ActorCallbackSink` & Tool Tunnel** | Notifies the host when a `Thread` driven by an external orchestrator reaches a terminal state or emits `handoff`; plugs upstream MCP servers (`/mcp/ext/{server_id}`) and optional host-specific reverse HTTP services (`/host/*`) into the standalone `TransportTunnel` scoped per `(thread, machine)` ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §1-2) | Standard webhook callbacks + Streamable HTTP MCP Server / upstream MCP proxy | Resumes host-side orchestration / external-actor pause points + mounts host-specific reverse HTTP / tool routes under `/host/*` and `/mcp/ext/*` |
| **`TelemetrySink`** | Batch-reports application-level tracing spans and `Machine` / token usage metering events | Standard OpenTelemetry OTLP Exporter + Prometheus metrics | Feeds back into host tracing and billing/monitoring aggregation |

### 3.1 Startup-Configurable Integration Plugin Loading (`VOLTAGENT_INTEGRATION`)

`apps/voltagent/server` defines all 5 Outbound SPI `Protocol`s and `IntegrationAdapter` container in `voltagent.spi.protocols`, and **never statically imports any host integration package**. At startup, `voltagent.spi.loader` resolves `VOLTAGENT_INTEGRATION` using two mechanisms:

1. **Named Python entry point** (group `voltagent.integrations`):
   - `VOLTAGENT_INTEGRATION=standalone` (default) -> built-in `voltagent.spi.standalone:build_adapter`;
   - `VOLTAGENT_INTEGRATION=<name>` -> any installed host integration package declaring a `<name>` entry point under `voltagent.integrations`;
2. **Explicit import path**: `VOLTAGENT_INTEGRATION=<module.path:factory>` for custom hosts without entry-point packaging.

This preserves a strictly acyclic dependency graph: host integration packages implement `voltagent.spi` `Protocol`s without coupling VoltAgent core to any host platform, while host applications connect to VoltAgent strictly as an external HTTP/WS service.

---

## 4. Host Control Plane API vs. Agent-Facing Runtime Tools (`Native Tools` & `/mcp/runtime`)

Agents (LLMs and Machine-hosted OAR harnesses) **never** receive `VOLTAGENT_API_TOKEN` and **never** call `/v3/*` HTTP Control API endpoints directly (**LD-5 / LD-6**). Instead, any VoltAgent capability exposed to a running `Thread` is served exclusively through `voltagent-worker`'s in-process runtime tool surface — bound as native tools for Worker-hosted `pydantic-ai` loops, and exposed as the **`/mcp/runtime`** Streamable HTTP MCP Server over `TransportTunnel` for Machine-hosted OAR harnesses ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §2.2).

Every agent-invoked runtime tool call automatically inherits its non-forgeable caller identity from Worker memory (`TunnelContext(namespace, resource_group_id, thread_id, fencing_token)`) and passes through `EgressGate`, two-phase `voltagent_tool_effects`, optional `PendingAction` approval gating, and `auto_wake_credits` enforcement.

### 4.1 Strictly Host-Only Control Surface (Never Exposed to Agents)

Operations that alter trust/security boundaries, resolve human approvals, override anti-loop budgets, or destroy resources beyond the calling `Thread`'s scope belong **solely** to the Host Control Plane (`/v3/*` + `WS /v3/stream`):

| Capability Group | Host-Only `/v3/*` Endpoints | Security Invariant |
| --- | --- | --- |
| **`ResourceGroup` & Anti-Loop Governance** | `POST /v3/resource-groups`, `.../credits`, `.../retire` | Agents cannot escape into new groups, refill `auto_wake_credits`, disable `auto_wake_paused`, or retire an entire `ResourceGroup` |
| **System Governance & Stream Observation** | `POST /v3/revocations`, `POST /v3/tombstones`, `WS /v3/stream`, `GET /healthz\|readyz` | Host-level revocation, physical purge fences, and multiplexed observation streams |
| **Approval Resolution & Input Withdrawal** | `POST /v3/threads/{id}/actions/{action_id}/{approve,deny,cancel}`, `.../withdraw`, `.../rebuild-context` | An Agent can never self-approve its own `PendingAction`, withdraw unconsumed human input, or forcibly discard its Checkpoint without host direction |
| **Channel Governance & Permission Edges** | `POST /v3/channels`, `PATCH /v3/channels/{id}`, `POST/PATCH/DELETE /v3/channels/{id}/members`, `.../archive` | Agents cannot self-grant `external_sender` cross-group routes, add `chat_user`, change `dispatch_policy`, or archive multi-party channels |
| **Cross-Group `Machine` Sharing & Mounting** | Creating a `Machine` with `allow_cross_group_mount=true`, cross-group `POST /v3/threads/{id}/machines` | Cross-group mounting requires host authorization; the LLM can never initiate cross-group mounts ([04-machine-and-stub.md](./04-machine-and-stub.md) §3.2) |

### 4.2 Standard Agent-Facing Runtime Tools (Scoped to Active `Thread`)

Exposed by default (subject to mounted `Machine`s and `runtime_config` tool policies) over Worker Native Tools and `/mcp/runtime`:

| Capability Domain | Underlying Runtime Operation | Agent Tool Surface | Enforced Runtime Guardrails |
| --- | --- | --- | --- |
| **Messaging & Egress** | Scoped `deliver` | `reply_to(to, content, attachments?)`, `deliver_draft(draft_id, to)`, `discard_draft(draft_id)` (alongside plain-text `@to:` / `DONE`) | Routed strictly through `EgressGate` (**LD-3**); cross-group/cross-channel targets require pre-existing `voltagent_channel_members.external_sender` + same `namespace` and write an atomic outbound mirror |
| **Same-Group Subagent / Actor Orchestration** | Same-group `direct` `Thread` creation & targeted `deliver` | `spawn_subagent(...)`, `deliver_actor(...)` | Strictly scoped to the calling `Thread`'s own `ResourceGroup` and primary `Channel` (`channel_role="direct"`); returns immediate non-blocking handles (**LD-2**); decrements `auto_wake_credits`; runs `AdmissionProvider` on wake |
| **Mounted `Machine` Execution & Files** | `exec`, `files/*`, `keep-awake` | Mounted machine shell/file tools (multi-machine peer access via `remote_machine_exec(machine="<alias>", ...)` and `remote_machine_files_*`), `machine_keep_awake(duration_seconds, machine?)` | Restricted to `Machine`s already mounted on the calling `Thread` (resolved by `alias`, enforcing `rw \| ro`); `keep-awake` capped by `max_keep_awake_seconds`; 0-mount lazy creation only provisions 1 same-group default `Machine` when enabled in `runtime_config` |
| **Cross-Machine Artifact Bus** | `ArtifactStore` SPI | `upload_artifact`, `download_artifact` | Bound strictly to `TunnelContext.namespace` and `resource_group_id` with size/SHA-256 verification |

### 4.3 Policy-Gated Optional Agent Tools (Off by Default; Opt-In via `runtime_config`)

The following runtime self-service tools are **disabled by default** and exposed only when explicitly enabled in the `Thread`'s `runtime_config` (high-impact operations may additionally require human approval via `PendingAction`):

| Optional Agent Tool | Underlying Runtime Operation | Mandatory Scope & Safety Guardrails |
| --- | --- | --- |
| **`read_channel_messages` / `search_channel_messages`** | `GET /v3/channels/{id}/messages`, `POST /v3/messages/search` | Hard-scoped to the calling `Thread`'s own `channel_id` and visibility rules (never leaks private `actor_signal` messages directed between other `direct` threads) |
| **`cancel_subagent(thread_id, mode?, reason?)`** | `POST /v3/threads/{id}/cancel` | Restricted strictly to same-group `direct` child `Thread`s spawned by the calling `Thread` (cannot cancel peer `member` threads or parent threads) |
| **`compact_context()`** | `POST /v3/threads/{id}/compact` | Allows long-running Agents to explicitly trigger `TieredCompaction` on their own `Thread` |
| **Same-Group Ephemeral `Machine` & `Snapshot` Tools** (`create_machine`, `retire_machine`, `capture_snapshot`) | `POST /v3/resource-groups/{id}/machines`, `POST /v3/machines/{id}/retire`, `POST /v3/machines/{id}/snapshots` | Strictly limited to the calling `Thread`'s own `ResourceGroup` (`allow_cross_group_mount` forced `false`; cannot retire cross-group borrowed machines); recommended to enforce `PendingAction` approval due to billing, template hygiene, and destructive impact |
