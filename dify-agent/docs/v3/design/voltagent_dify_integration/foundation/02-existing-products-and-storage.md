# Layer 1 - 02: Seamless Adoption for Existing Products, Host Lifecycle, Thin-Index Storage, and v2 Migration

Back to Layer 1 Overview: [README.md](./README.md) · Dify Integration Overview: [../README.md](../README.md) · VoltAgent Core Concepts: [../../voltagent/concepts.md](../../voltagent/concepts.md) · OpenSOL Shared Backend: [../../voltagent/07-machine-opensol-and-transport.md](../../voltagent/07-machine-opensol-and-transport.md) · Global Decision Ledger: [../../decisions.md](../../decisions.md) (Related: **LD-4 / LD-7 / LD-12 / LD-13**)

---

## 1. Core Storage Principle: Strictly No Dual-Writes of Message Bodies to `api.messages` (LD-4)

Following repository architecture rules `DIFY-EXT-01/02` (single write ownership; no cross-service direct DB access), the dual-database division between `api/` and VoltAgent strictly adheres to **"runtime and message source of truth in VoltAgent PostgreSQL (14 core tables) + product catalog / host mappings / thin index / billing aggregations in `api` DB, with zero dual-writes of message bodies"**:

- **Why messages are not projected back to `api`'s legacy `messages` table**: The legacy `messages` table is tightly coupled to a single-turn `(query, answer)` pair model. VoltAgent's multiple mid-turn `reply_to` outputs, non-blocking approvals, streaming collaboration, and multi-Agent events cannot fit losslessly into `(query, answer)`; forcing dual-writes would only introduce semantic distortion and cross-database consistency drift;
- **Physical and query isolation**: `api/` is strictly prohibited from running cross-database SQL JOINs against the VoltAgent database; all reads of messages, events, full-text search, and direct `Machine` file previews go through strongly typed HTTP/WS interfaces on `voltagent-gateway`.

---

## 2. Complete Existing Dify Product Host -> `ResourceGroup` Ownership Matrix (LD-12)

In Layer 1 (Foundation), all existing Dify product surfaces retain their original product semantics and interaction experience, while seamlessly swapping the underlying runtime to VoltAgent's flat `ResourceGroup` + primary `Channel` + `Thread` + `Machine`.

**Overarching principle**: `ResourceGroup`s are **completely flat, with no parent-child group hierarchy**. **Conversationless execution flows (Workflow / Trigger / Pipeline / nested Workflow-as-Tool / Eval) own a short-lived `ResourceGroup` per Run; all existing conversational products (WebApp / Explore / Service API / Chatflow / central Agent DM) uniformly own one `ResourceGroup` per `Conversation` (`1 Conversation = 1 ResourceGroup`); Console Build debugging owns a dedicated `ResourceGroup` per `BUILD_DRAFT`** (fully aligned with `api/models/agent.py:AgentWorkspaceOwnerType`, `api/core/workflow/nodes/agent_v2/{session_store,workspace_retirement_layer}.py`, `api/services/app_task_service.py`, `api/services/agent/{console_runtime,build_session_service,evaluation_target_service}.py`, and `api/repositories/conversation/lifecycle.py`):

### 2.1 Existing Product Host Mapping Table (Full Layer 1 Coverage)

| Existing Product Scenario / Entry Point | Host (`owner_type` / `owner_id`) | Creation & Execution on the VoltAgent Foundation | Stage 2 `retire` (Destroy `Machine`, Keep Read-Only Logs) | Stage 3 `tombstones` (Physical Purge) |
| --- | --- | --- | --- | --- |
| **WebApp / Explore / Service API standard multi-conversation** | `CONVERSATION` / `conversation_id` | First message calls `POST /v3/threads` (automatically creating `ResourceGroup` + primary `Channel` + `member`-role `Thread` + `chat_user`, passing `namespace = tenant_id` and `profile_id = agent_id`) and records an entry in `agent_v3_sessions`; **creating another `Conversation` does not affect older `ResourceGroup`s** | Triggered when the `Conversation` is deleted (or archived read-only) | Deletion of `Conversation` / `Agent` / `App` / `Tenant`, or Retention expiry |
| **Central Agent single-user persistent direct chat (DM mode)** | `CONVERSATION` (or `CALLER_DM`) / caller's default conversation ID | Each `CallerScope` maps to one default long-lived `ResourceGroup`; when the user clicks "New topic / Reset", performs atomic rotation (create new group + `retire` old group) | Retires the old group when the user resets the conversation | Deletion of conversation / `Agent` / `Tenant`, or Retention expiry |
| **Console Preview debugging** (`console_runtime.py`) | `CONVERSATION` (per-editor pointer `AgentDebugConversation`) | **Single-active rotation**: each `(agent_id, account_id)` keeps only 1 Preview `ResourceGroup` alive; clicking `debug-conversation/refresh` creates a new group and **immediately `retire`s the previous one** | Replaced by a new Preview rotation, or batch-`retire`d by `(app_id, account_id)` when closing the debug panel / disconnecting on refresh (without affecting other collaborators or deleting records) | Deletion of `App` / `Agent` / `Tenant`, or debug log retention expiry |
| **Console Build debugging** (`build_session_service.py`) | **`BUILD_DRAFT`** / `build_draft_id` (**not** a UI `Conversation`) | Build Draft owns an exclusive `ResourceGroup`, primary `Channel`, and mutable `Machine`; `Apply` first captures a `Snapshot` via `POST /v3/machines/{id}/snapshots` and writes it back to the shared draft, retiring the old group only after commit succeeds (unattached snapshots are discarded on write-back conflict) | Atomically `retire`d on `Apply`, `Discard`, `Refresh`, or forced `Checkout` | Deletion of draft / `Agent` / `Tenant` |
| **Standard Workflow (including Trigger / Pipeline) and single-step node preview** | **`WORKFLOW_RUN`** / `workflow_run_id` (`node_execution_id` for single-step preview) | `1 WorkflowRun = 1 ResourceGroup` (sharing 1 primary `Channel` as the unified `seq` source of truth for the entire Run): all `DifyAgentNode`s, sequential/parallel branches, and spawned Subagents in the same Run attach to this primary `Channel` (explicit `channel_role="direct"`, directed `to = thread:<self>` routing and isolated context, with independent or shared `Machine`s in the same group as needed); **never `retire` in `PAUSED` state** | **Immediately `retire`d when the Run reaches a terminal state (Succeeded/PartialSucceeded/Failed/Aborted) or is manually Stopped while `PAUSED`** (destroys all `Machine`s to stop billing while retaining read-only logs); single-step preview `retire`s immediately upon completion | Deletion of Workflow / `App` / `Tenant`, or Retention expiry |
| **Chatflow (`ADVANCED_CHAT`)** | **`CONVERSATION`** / `conversation_id` (single unified group) | An entire Chatflow conversation always maps to **1 `Conversation`-level `ResourceGroup` and 1 primary `Channel`**:<br/>- `continue_agent_session=True` nodes reuse a persistent `direct` `Thread` and `Machine` under the primary `Channel` across turns (starting a new `Thread` when `session_generation` increments);<br/>- `continue_agent_session=False` nodes create a one-shot `direct` `Thread` under the primary `Channel` on each turn (with an optional exclusive ephemeral `Machine`, and optionally mounting the persistent node's `Machine` read-only); when that turn's Run finishes, only that one-shot `Thread` is archived via `POST /v3/threads/{id}/archive` and its exclusive `Machine` is reclaimed (without affecting the primary `Channel` or persistent `Thread`s) | Entire group `retire`s when the Chatflow `Conversation` is deleted; single-turn `continue=False` ephemeral `Thread`s are individually `archive`d when their `WorkflowRun` ends | Deletion of the Chatflow `Conversation` / `App` / `Tenant` |
| **Nested `Workflow-as-Tool`** (invoked by a Workflow or Agent) | **Current child `WORKFLOW_RUN`** (isolated `workflow_tool_invocation_id`) | Regardless of whether the outer flow is a Chatflow, the child Run always owns an **independent `ResourceGroup` and independent primary `Channel`** (flat, with no parent-child group hierarchy; cascading `cancel` is driven by Dify's `agent_actor_links` in [../evolution/02-workflow-bidirectional-actors.md](../evolution/02-workflow-bidirectional-actors.md) §2.1, and `credit_pool_group_id` is passed at group creation), preserving cross-App `Machine` and permission isolation | Immediately `retire`d when the child Workflow finishes to release child `Machine`s (without waiting for the long-running outer flow to finish) | Deletion of owning `App` / `Tenant`, or Retention expiry |
| **Subagent** | No standalone product host; **belongs to the parent `Thread`'s `ResourceGroup` and primary `Channel`** | Shares the same `ResourceGroup` and primary `Channel` with the parent `Thread` (explicit `channel_role="direct"`, receiving only directed `actor_signal`s with `to = thread:<self>` so it never accidentally receives human chatter; external EndUsers have internal delegation messages hidden via `message_kinds` view filtering); can share the parent `Machine` or mount an independent `Machine` as needed | Cascading `retire` when the parent `ResourceGroup` retires; one-shot subtasks may be individually archived early via `POST /v3/threads/{id}/archive` upon completion | Purged along with the parent `ResourceGroup` Tombstone |
| **Evaluation** (`evaluation_target_service.py`) | **`EVALUATION_RUN_ITEM`** / `eval_run_item_id` | Runs against a fixed `pinned` config snapshot (enforced in Dify `agent_v3_sessions` / `wake-admission`, see [01-host-adapter-and-auth.md](./01-host-adapter-and-auth.md) §5.1) with complete per-sample isolation | Immediately `retire`d when each sample evaluation finishes (destroying the `Machine` immediately while keeping read-only replay logs) | Deletion of evaluation / `Agent` / `Tenant` |

> Product hosts added in Layer 2 (Evolution) (Multi-Agent `ROOM` and future optional long-lived persistent `Machine` groups under `CALLER_SCOPE`) are covered in [../evolution/01-product-concepts-and-workbench.md](../evolution/01-product-concepts-and-workbench.md) and [../evolution/03-openapi-and-persistent-machines.md](../evolution/03-openapi-and-persistent-machines.md).

### 2.2 Asset-Level / Organization-Level Cascading Lifecycle (Cross-Product Safeguards)

| Upper-Layer Business Event | Action on VoltAgent Runtime State | Code Basis & Security Boundary |
| --- | --- | --- |
| **Removing an inline `WORKFLOW_ONLY` Agent node in a Workflow** | Archive orphan `Agent` -> issue `retire` / cleanup for associated `ResourceGroup`s and `Snapshot`s | Aligned with `api/services/agent/retirement_service.py` (draft save, DSL import, and snippet deletion all sweep orphans post-commit) |
| **Archiving a Roster Agent (`AgentStatus.ARCHIVED`)** | **Does not delete historical data**; `wake-admission` returns `agent_archived` to block new wake-ups; may immediately `retire` active `Machine`s per policy to stop billing while keeping history read-only | Archival is a soft lifecycle state that preserves historical references and audit trails |
| **Deleting an App / Hard-deleting an Agent** | `api/` queries `agent_v3_sessions` and associated Agents to resolve all affected `resource_group_id`s, retires them, and fans out `resource_group`-level `POST /v3/tombstones` (VoltAgent supports only native `namespace \| resource_group` tombstones and has no awareness of `app` or first-class `agent` assets; see [01-host-adapter-and-auth.md](./01-host-adapter-and-auth.md) §5.1) + deletes associated `Snapshot`s + notifies `api_websocket` to disconnect live connections | Aligned with `api/services/app_service.py` (covers both the App's own sessions and groups created when invoked as Workflow-as-Tool) |
| **Deleting an entire Tenant (Workspace)** | Issues a `namespace`-level `POST /v3/tombstones(scope_type="namespace", scope_id=tenant_id)` (full sweep independent of the App list) | Aligned with `api/services/workspace/resource_cleanup_service.py` (covers resources without a backing App, archived resources, and workflow-only orphans) |
| **Member departure / RBAC change / PAT invalidation** | **Never `retire`s or `tombstone`s tenant business groups or logs**; only pushes `POST /v3/revocations` + disconnects affected frontends with `4003` + `wake-admission` fails closed to pause new wake-ups | Prevents a creator's departure from accidentally destroying tenant-wide sessions and `Machine`s; once an admin rotates and rebinds a new PAT via `issue_or_rotate`, existing `ResourceGroup`s resume seamlessly |

---

## 3. Thin Compatibility Bridges for Legacy Synchronous Endpoints (Zero Breakage for Layer 1 Frontends and External Callers)

Most existing Dify product endpoints use a "single-turn synchronous HTTP SSE request-response" contract. To avoid forcing existing frontends and legacy Service API clients to rewrite immediately in **Layer 1 (Foundation)**, `api/` provides thin adapter bridges at the edge (new Layer 2 frontends and v3 OpenAPI will switch directly to asynchronous `HTTP control writes + WS reads`):

1. **Legacy chat SSE endpoints** (`api/controllers/console/app/completion.py:280` `/agent/<id>/chat-messages`, `api/controllers/web/completion.py:235` `/chat-messages`, `api/controllers/service_api/app/completion.py:344` `/v1/chat-messages`):
   - Upon receiving a request, `api/` resolves or creates an `agent_v3_sessions` entry by `CallerScope` -> calls `POST /v3/channels/{channel_id}/deliver` to deliver the user message -> opens a short-lived subscription to internal `WS /v3/stream` (narrowed to the caller's permitted `message_kinds`) for the duration of the request, translating `ephemeral_delta` and committed events into the legacy SSE event format until `turn_ended` completes the response;
   - Legacy `/chat-messages/<task_id>/stop` maps to `POST /v3/threads/{thread_id}/cancel(mode="force")`.
2. **Transitional Layer 1 path for existing `DifyAgentNode`** (`api/core/workflow/nodes/agent_v2/agent_node.py`):
   - Layer 1 only needs to swap the underlying invocation client: reuse/create the `ResourceGroup` + primary `Channel` + `direct` `Thread` per the §2.1 host ownership rules, call `POST /v3/channels/{id}/deliver(to=thread:<T>, actor_signal)`, and consume the stream until terminal completion to emit `NodeRunResult` (allowing all existing Workflows and Chatflows to run losslessly);
   - Freeing `DifyAgentNode` into non-blocking Graphon `ExternalWait` and enabling bidirectional Agent <-> Workflow suspension belongs to **Layer 2 (Evolution)** ([../evolution/02-workflow-bidirectional-actors.md](../evolution/02-workflow-bidirectional-actors.md)).

---

## 4. New Thin Index Table in `api` DB: `agent_v3_sessions`

To satisfy existing Console logging and observability contracts (`api/services/agent/observability_contracts.py` requires filtering by `keyword`, `statuses`, `sources`, `start/end`, `end_user_ids`, and `account_ids`, as well as displaying user names) and to store Dify-owned config pinning and release generation metadata, a lightweight mapping index table `agent_v3_sessions` is added to the `api` DB:

| Column | Purpose |
| --- | --- |
| `session_id` (PK) | Product-side session/record primary key |
| `tenant_id`, `app_id`, `agent_id` | Tenant, App, and Agent ownership (supports RBAC filtering and reverse lookup on App/Agent deletion) |
| `owner_type`, `owner_id`, `owner_scope_key` | Unique product host ownership key (supports exact lookup and prevents cross-context unauthorized access, aligned with `agent-v2-sandbox/spec.md`) |
| `source` | Origin channel (Console Preview / Build / WebApp / Service API / OpenAPI / Workflow / Room / Eval) |
| `user_from`, `user_id` | Caller principal (`CallerScope` ownership dimension: supports local SQL JOIN against `Account` / `EndUser` for display names and per-user filtering, as well as local reverse lookup for `wake-admission` and revocation) |
| `resource_group_id`, `channel_id`, `thread_id` | Logical handles pointing to VoltAgent runtime entities (indexed to support `wake-admission`, revocation, and `app`/`agent` deletion fan-out) |
| `config_version_policy`, `pinned_config_snapshot_id`, `env_generation` | Dify-owned version resolution policy (`upgrade_on_turn_boundary \| pinned`), pinned `AgentConfigSnapshot` ID, and active `env_generation` for machine rotation checks ([01-host-adapter-and-auth.md](./01-host-adapter-and-auth.md) §5) |
| `title`, `status` | List display title and summary status |
| `message_count`, `last_message_at`, `created_at`, `retired_at` | Sorting, time-window filtering, and retirement state |

- Written synchronously by `api/` when creating a session/run record; `title`, `status`, `message_count`, and `last_message_at` are lightly updated on `api/` delivery entrypoints or via an optional asynchronous `seq`-cursor projector.

---

## 5. Existing Console Read Paths, Sandbox Panel, Monitoring, and Retirement Closure

| Existing Product Capability | Existing Code Location | Layer 1 `api/`-Side Implementation |
| --- | --- | --- |
| **Console session/log listing, pagination, filtering, RBAC, and user names** | `api/controllers/console/agent/roster.py:785` | Resolved in a single local SQL query in `api` against `agent_v3_sessions` + JOIN `Account`/`EndUser` + RBAC filters |
| **Conversation message details, history replay, and full log CSV export** | `roster.py:824`, `api/controllers/console/agent/log_export.py`, `api/controllers/web/message.py` | `api/` authenticates and resolves `channel_id` / `thread_id`, attaches role-scoped `message_kinds` (all kinds for Console; `chat\|action_card` only for external EndUsers), and reads directly from `GET /v3/channels/{id}/messages` using an `after_seq` cursor (Console may additionally overlay `GET /v3/threads/{id}/events`) |
| **Full-text keyword search (`keyword` filter)** | `roster.py:785` | After `api/` applies RBAC and metadata filtering, it dispatches the authorized `resource_group_id` / `channel_id` list and **role-narrowed `message_kinds`** to `POST /v3/messages/search`, then hydrates metadata locally |
| **Console working directory and Sandbox file panel** | `api/controllers/console/app/agent_app_sandbox.py:159-254` | `api/` strictly verifies caller ownership of the target `ResourceGroup` and `machine_id` by `owner_type`/`owner_id` (prohibiting cross-context fallback) and proxies requests to the Direct `Machine` API (`files/{list,read,download}`); computes `outdated = (machine.base_snapshot_id != agent.active_snapshot_id)` dynamically |
| **LLM billing, Machine usage dashboard, and OTel Tracing** | `roster.py:858`, `api/controllers/inner_api/agent/{llm,runtime_usage,tracing}.py` | Continues flowing back to `api/` through existing `DifyHostAdapter` Inner APIs, maintaining idempotent incremental aggregation tables in the `api` DB and directly reusing existing Billing and Monitoring dashboards |
| **Business retirement and Tombstone purge (replacing v2 dual ledgers)** | `api/tasks/`, `api/repositories/conversation/lifecycle.py` | `api/` converges into a pure business-lifecycle decision maker: Stage 2 writes `retired_at` + dispatches a retryable Celery task calling idempotent `POST /v3/resource-groups/{id}/retire` (or single-thread `archive` / single-machine `retire`); Stage 3 translates `Conversation` / `Agent` / `App` / `Tenant` deletion into VoltAgent's native dimensions (`namespace \| resource_group`, mapping Dify `tenant_id -> namespace`) and calls idempotent `POST /v3/tombstones`, with zero cross-database physical reconciliation |

---

## 6. Dify Proprietary `EnterpriseMachineBackend` Plugin and Legacy v2 Migration Cutover (LD-7 / LD-13)

Standard multi-backend sandboxes (`local`, `docker`, `e2b`, `openshell`, `agent-sandbox`, `ssh`) are provided directly inside VoltAgent by the host-agnostic `OpenSolMachineBackend` ([../../voltagent/07-machine-opensol-and-transport.md](../../voltagent/07-machine-opensol-and-transport.md) §2). Dify's proprietary Enterprise Sandbox Gateway backend and code-level migration deltas from legacy Dify v2 `dify-agent` / `dify-agent-runtime` live strictly in Dify's integration layer.

### 6.1 Dify Proprietary `EnterpriseMachineBackend` Plugin (`enterprise.py`)

Dify's `VOLTAGENT_INTEGRATION` adapter registers `EnterpriseMachineBackend` (`backend_type = "enterprise"`) into VoltAgent's pluggable `MachineBackend` registry at startup:

| Aspect | Dify `EnterpriseMachineBackend` Behavior (`dify-agent/src/dify_agent/runtime_backend/enterprise.py`) |
| --- | --- |
| **`create_machine` / `acquire`** | Transparently wakes sleeping instances via Enterprise Gateway `health()`; starts an in-memory `_keepalive` loop (every 60s) during `MachineLease` ownership to refresh the Enterprise Gateway inactivity timer |
| **`release`** | Stops `_keepalive` and closes the local client/tunnel; **never forces a hard `pause`** -- delegates dormancy entirely to Enterprise Gateway's native inactivity TTL |
| **Unilateral Expiry (`MachineLostError`)** | When the Enterprise Gateway returns `sandbox_expired`, `acquire()` maps it honestly to `MachineLostError` instead of silently creating a blank sandbox |
| **`keep_awake`** | Pushes an extended timeout to Enterprise Gateway (capped by `max_keep_awake_seconds`) or refreshes keepalive via lightweight Worker sweeps until `voltagent_machines.awake_until` |
| **Tier 2 Forward Data Plane** | Dials `voltagent-transportd` inside the Enterprise sandbox through the Enterprise Gateway proxy endpoint |

### 6.2 Legacy Dify v2 (`dify-agent` / `dify-agent-runtime`) -> VoltAgent Migration Reference

| Legacy Dify v2 Artifact | Disposition in VoltAgent + `voltagent_dify_integration` |
| --- | --- |
| `dify-agent/Dockerfile` single-process `uvicorn` + in-process `RunScheduler` | Replaced by `apps/voltagent/server` (`MODE=gateway \| worker \| all`) with PG `SKIP LOCKED` + `Lease/Fencing Token` |
| `dify-agent/src/dify_agent/runtime_backend/protocols.py` (`existing_workspace_ref`, `workspace_ref`, `destroy_workspace`, `ExecutionBindingAllocation`, `SharedWorkspaceUnsupportedError`, `WorkspacePreservationUnsupportedError`) | Dropped completely; replaced by flat `ResourceGroup` + purely logical `Machine` + 4-method `MachineBackend` ([../../voltagent/04-machine-and-stub.md](../../voltagent/04-machine-and-stub.md)) |
| `dify-agent/src/dify_agent/runtime_backend/{local,e2b,openshell}.py` | Replaced by VoltAgent's shared `OpenSolMachineBackend` ([../../voltagent/07-machine-opensol-and-transport.md](../../voltagent/07-machine-opensol-and-transport.md)); Dify's `enterprise.py` stays as a Dify-registered `MachineBackend` plugin (§6.1) |
| `dify-agent/src/dify_agent/agent_stub/tunnel/` & `dify-agent-runtime/internal/tunnel/tunnel.go` | Pure Reverse-H2 transport extracted into standalone Go `apps/voltagent/transportd`; all legacy `shellctl` `/v1/jobs/*`, `tmux.go`, SQLite job ledger, and `agent-stub` business logic (`/agent-stub/*`, `/difyctl/*`, JWE `channel_mode="direct"`, `/_catalog`, `/_version`) are excluded from VoltAgent. Dify mounts its reverse OpenAPI routes (`/host/difyctl/*` -> `/openapi/v1/*`) via VoltAgent's pluggable `/host/*` ASGI hook |
| `dify-agent/src/dify_agent/runtime/compaction.py` (`TieredCompaction`) | Concepts carried forward in VoltAgent `TieredCompaction` (`ClearToolResults(exclude_tools={"reply_to", "deliver_draft"})` + boundary-only `SummarizingCompaction`) |
| `dify-agent/src/dify_agent/runtime/event_coalescer.py` & `close_tool_admission()` | Concepts carried forward in `voltagent-worker` delta coalescing (100ms / 4096 chars) and cooperative cancel tool-admission closing |
| `DIFY-SEC-05` (no credentials in Machine env/disk) | Satisfied natively by VoltAgent's zero-static-credentials `TunnelContext` memory model (**LD-6**) |
