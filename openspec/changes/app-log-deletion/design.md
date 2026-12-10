# Design

## Context

Dify's existing log export feature (`api/services/retention/log_export_*.py`, `api/controllers/console/app/{conversation,workflow}_log_export.py`, `api/controllers/console/agent/log_export.py`) established the application-scoped, filter-driven async job pattern across three log kinds:

- `conversation`: `AppMode.COMPLETION`, `AppMode.CHAT`, `AppMode.AGENT_CHAT`, `AppMode.ADVANCED_CHAT`
- `workflow`: `AppMode.WORKFLOW`
- `agent`: `AppMode.AGENT` (New Agent V2, bound 1:1 to an `App` via `Agent.app_id`)

However, log export stores ephemeral tasks in Redis with 1–7 day TTLs, only serves Console, and only performs read-only scans. GDPR-compliant permanent hard deletion introduces four distinct architectural requirements:

1. **Service API safety**: `controllers/service_api` currently grants full app access to any valid `ApiToken(type="app")` or app-bound `ResourceAccessToken` without operation-level scopes. Destructive bulk hard deletion must therefore be gated by an explicit per-app toggle (`apps.enable_api_log_deletion`, default `False`) plus Cloud paid-plan verification and strict non-defaulted filters.
2. **Durable task state and GDPR audit trail**: Deletion tasks must persist in PostgreSQL/MySQL so operators have verifiable compliance records and interrupted workers can resume safely.
3. **Thorough, reference-safe hard deletion**: Every dependent table and external storage object must be cleaned in foreign-key-safe and retry-safe order (delete external object before DB row), while preserving shared resources via Dify's existing `UploadFileReclaimer` and reference checks.
4. **Backend architecture standard**: All new code must follow `docs/BACKEND_ARCHITECTURE.md`, `docs/BACKEND_DATABASE_SCHEMA.md`, and `api/.importlinter` contracts (domain/application purity, consumer-owned ports, repository-owned sessions, and composition-root wiring).

## Goals / Non-Goals

**Goals:**

- Deliver one shared application core (`api/domain/log_deletion/`, `api/services/log_deletion/`, `api/repositories/log_deletion/`) serving both Service API (primary phase) and Console API + Web UI (follow-up phase).
- Cover all 6 user-facing `AppMode` values (`completion`, `chat`, `agent-chat`, `advanced-chat`, `workflow`, `agent`).
- Guarantee GDPR-grade hard deletion without leaving orphaned blobs or violating FK constraints (notably `message_annotations.conversation_id -> conversations.id`).
- Protect multi-tenant SaaS stability via per-app mutual exclusion, per-workspace serialized dispatch, chunked deletion transactions, and batch pacing.

**Non-Goals:**

- Deleting archived workflow run bundles (`workflow_run_archive_bundles` / archive storage) — already served by `services/retention/workflow_run/archive_deletion.py`.
- Deleting `end_users` directory rows, application-level `message_annotations`, or external third-party tracing records.
- Supporting `AppMode.RAG_PIPELINE` or `AppMode.CHANNEL`.

## Decisions

### 1. Slice Architecture & Import Boundaries

Follow the ports-and-adapters layout in `docs/BACKEND_ARCHITECTURE.md`:

```text
api/
  domain/
    log_deletion/
      task_agg.py              # LogDeletionTaskAgg, status transitions, filter/cutoff invariants, policy helpers
      errors.py                # Pure domain errors
  services/
    log_deletion/
      contracts.py             # Immutable records, enums (LogDeletionKind, Status, ActorType), filter VOs
      errors.py                # Application error hierarchy
      ports.py                 # Task store, lease/queue, preview query, batch deleter, billing/policy ports
      service.py               # Application service (preview, create, get, list, get_latest, cancel, execute)
      adapters.py              # Redis lease/queue adapter, Celery dispatch adapter, billing/role policy adapter
  repositories/
    log_deletion/
      task_repository.py       # SQLAlchemy CRUD + atomic per-app uniqueness + sweep recovery
      workflow_deleter.py      # Chunked workflow hard deletion + storage-before-DB cleanup
      conversation_deleter.py  # Chunked conversation/chatflow/completion hard deletion + annotation detach
      agent_deleter.py         # New Agent V2 hard deletion (webapp-owned logs only; external workflow runs excluded)
  tasks/
    log_deletion_tasks.py      # Celery worker task + periodic recovery sweep task
  controllers/
    service_api/app/
      log_deletion.py          # Service API endpoints (Step 6)
    console/app/
      log_deletion.py          # Console API endpoints + app toggle endpoint (Steps 1 & 7)
```

Add two import-boundary contracts in `api/.importlinter`:
- `services.log_deletion` (excluding `adapters.py`) forbids `flask`, `sqlalchemy`, `models`, `repositories`, `celery`, `tasks`, `configs`, `extensions`, `controllers`, `core`, `werkzeug`.
- `controllers.{service_api,console}.app.log_deletion` reaches persistence exclusively through `application_services()`.

### 2. Database Schema & Migrations

All new columns and tables follow `docs/BACKEND_DATABASE_SCHEMA.md` (tenant-scoped, dialect-portable via `models.types`, no redundant indexes, PostgreSQL + MySQL compatible migrations).

#### A. Per-App Toggle on `apps`

Add column to `apps`:
- `enable_api_log_deletion: Mapped[bool]` — `sa.Boolean, nullable=False, server_default=sa.text("false")` (dialect-checked in migration if needed; `sa.false()` generates portable DDL).

Console exposes a dedicated toggle endpoint (mirroring `POST /console/api/apps/<uuid:app_id>/api-enable`):
- `POST /console/api/apps/<uuid:app_id>/api-log-deletion-enable` with body `{"enable_api_log_deletion": bool}`.
- Enabling requires: privileged workspace role (centralized in a single policy function so Owner-only vs Owner/Admin can be toggled in one place; see Open Policy Decision below), RBAC check (`APP_LOG_AND_ANNOTATION` / `AGENT_LOG_MANAGE`), and on Cloud an active paid plan (`FeatureService.requires_paid_plan_for_log_deletion()` + `is_cloud_edition_billing_paid_plan`). Disabling is always permitted for authorized members even after plan downgrade.

#### B. Durable Task & Audit Table: `app_log_deletion_tasks`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | `StringUUID` PK | Task ID |
| `tenant_id` | `StringUUID`, NOT NULL | Workspace owner scope |
| `app_id` | `StringUUID`, NOT NULL | Owning App ID (for `agent`, the Agent's runtime `app_id`; `agent_id` also recorded if applicable) |
| `log_kind` | `String(32)`, NOT NULL | `conversation` \| `workflow` \| `agent` |
| `actor_type` | `String(32)`, NOT NULL | `console_account` \| `service_api_token` \| `resource_access_token` |
| `requested_by` | `StringUUID`, NOT NULL | Account ID (Console) or Token ID (Service API) for audit trail |
| `status` | `String(32)`, NOT NULL | `pending` \| `processing` \| `completed` \| `failed` \| `canceled` |
| `cancel_requested` | `Boolean`, NOT NULL, default `false` | Allows graceful halt between batches when cancelling a `processing` task |
| `filters_snapshot` | `AdjustedJSON`, NOT NULL | Normalized UTC filter snapshot |
| `cutoff_at` | `DateTime` (`DATETIME(6)` on MySQL), NOT NULL | Naive UTC upper bound `min(filter.end, created_at)` frozen at creation with microsecond precision |
| `estimated_count` | `Integer`, nullable | Optional preview estimate |
| `deleted_log_count` | `Integer`, NOT NULL, default `0` | Conversations or workflow runs hard-deleted |
| `deleted_row_count` | `Integer`, NOT NULL, default `0` | Messages (for conversation/agent) or runs deleted |
| `skipped_count` | `Integer`, NOT NULL, default `0` | Active (`running`/`paused`) records skipped |
| `last_cursor` | `String(255)`, nullable | Persisted monotonic pagination checkpoint committed atomically with each deleted batch |
| `attempt` | `Integer`, NOT NULL, default `0` | Retry attempt counter |
| `claim_token` | `String(64)`, nullable | Active worker lease token |
| `lease_expires_at` | `DateTime` (`DATETIME(6)` on MySQL), nullable | DB-persisted lease deadline for stale-worker recovery |
| `error_code` | `String(64)`, nullable | Safe machine-readable terminal error code |
| `error_message` | `LongText`, nullable | Safe user-facing summary (no stack traces or PII) |
| `created_at` | `DateTime` (`DATETIME(6)` on MySQL), NOT NULL | Submission timestamp (naive UTC with microsecond precision) |
| `started_at` | `DateTime`, nullable | First execution claim timestamp |
| `completed_at` | `DateTime`, nullable | Terminal timestamp |
| `updated_at` | `DateTime`, NOT NULL | Last progress heartbeat |

**Indexes & Concurrency Enforcement:**
- `idx_app_log_del_tenant_app_created (tenant_id, app_id, created_at)` — serves task history listing and latest-task queries.
- `idx_app_log_del_status_lease (status, lease_expires_at)` — serves periodic recovery sweep for stalled `pending`/`processing` tasks.
- **Per-app active exclusivity**:
  - On PostgreSQL: partial unique index `uq_app_log_del_active_app ON (tenant_id, app_id) WHERE status IN ('pending', 'processing')`.
  - Cross-dialect fallback (MySQL): repository acquires a row lock (`SELECT ... FOR UPDATE` on `apps` row for `app_id`) inside the creation transaction before checking active tasks and inserting, guaranteeing race-free single-active-task enforcement on both PostgreSQL and MySQL.

**Alternatives considered:**
- *Redis-only task storage (matching log export)*: Rejected because Redis eviction/restart loses compliance audit proof and breaks recovery of partially executed hard deletions.

### 3. Queueing, Execution, Cancellation & Recovery

- **Workspace serialization**: Maintain a lightweight Redis FIFO queue per `tenant_id` (modeled on `log_export_task_cache.py`) so only one deletion task per workspace executes heavily at a time, protecting RDS I/O in multi-tenant SaaS.
- **DB as source of truth**: Every state transition (`pending -> processing -> completed|failed|canceled`) and batch progress increment (`deleted_log_count`, `deleted_row_count`, `skipped_count`, `lease_expires_at`) commits to `app_log_deletion_tasks`.
- **Periodic recovery sweep** (Celery Beat): Scans `app_log_deletion_tasks` for `pending` tasks whose dispatch was lost or `processing` tasks whose `lease_expires_at < utc_now()` (worker crashed), and re-enqueues them up to `MAX_ATTEMPTS`. Because hard deletion is chunked and idempotent, resumption picks up remaining matching rows naturally.
- **Cancellation**:
  - If `status == pending`: atomic conditional `UPDATE ... SET status = 'canceled', completed_at = now WHERE id = :id AND status = 'pending'`.
  - If `status == processing`: atomic `UPDATE ... SET cancel_requested = true WHERE id = :id AND status = 'processing'`. The worker checks `cancel_requested` between every chunk; if set, it stops before the next chunk and transitions to `canceled` (retaining accurate counts of already-deleted chunks).
  - If terminal: raise `LogDeletionTaskNotCancelableError` (`409`).

### 4. Hard-Deletion Scope, FK Ordering & Shared-Resource Preservation

Every deleter operates in bounded chunks (e.g., 100–200 root IDs per transaction) with brief pacing between chunks to avoid long locks and replication lag. Each batch transaction locks the task row (`FOR UPDATE` + `populate_existing=True`), verifies active `claim_token` ownership and `not cancel_requested`, deletes eligible DB rows, and persists audit counts + `last_cursor` atomically. All external storage and file reclamation I/O runs strictly **after** the DB batch commits (best-effort with warning logs, matching Dify's `UploadFileReclaimer` and app-deletion storage cleanup semantics) so rolled-back, canceled, or lost-lease batches never touch external objects. On MySQL, where source log `created_at` columns store whole-second precision (`DATETIME(0)`), both preview and execution conservatively cap live upper bounds at `floor_second(submitted_at) - 1s` so post-submission logs falling inside the submission second are never matched.

#### A. Workflow App (`WorkflowLogDeleter`)
1. Query matching `WorkflowRun.id` via the declared workflow log deletion filter criteria, constrained by `tenant_id`, `app_id`, matching live `WorkflowAppLog` entries (`created_at <= upper_bound`), `WorkflowRun.created_at <= upper_bound`, and excluding non-live `DEBUGGING`/`RAG_PIPELINE_*` trigger sources (so `APP_RUN`, `WEBHOOK`, `SCHEDULE`, and `PLUGIN` published runs are all covered).
2. Inside the single atomic DB batch transaction:
   - Lock the task row once (`FOR UPDATE` + `populate_existing=True`) and verify `claim_token` and `not cancel_requested`.
   - Lock candidate `WorkflowRun` rows (`FOR UPDATE` + `populate_existing=True`), exclude active (`status in {SCHEDULED, RUNNING, PAUSED}`, unresumed `WorkflowPause`, or `WAITING` HITL forms) and shared (`evaluation_run_items.workflow_run_id` or `messages.workflow_run_id`) runs, incrementing `skipped_count` for protected runs.
   - Collect exclusive storage keys (`WorkflowPause.state_object_key`, unshared temporary `ExternalAgentFileLease.storage_key`) and candidate `UploadFile` IDs for `deletable_run_ids` only.
   - Retire `WORKFLOW_RUN`-owned `AgentWorkspace` rows and hard-delete dependent rows (`workflow_pause_reasons`, `workflow_pauses`, legacy HITL tables, HITL v2 tables, `execution_extra_contents`, `external_agent_*`, `workflow_node_execution_offload`, `workflow_node_executions`, `workflow_trigger_logs`, `workflow_app_logs`, `workflow_runs`).
   - Atomically update task audit counters, `last_cursor`, and lease deadline on the already-locked task row.
3. **Post-commit external storage & shared `UploadFile` reclamation (outside DB tx)**:
   - Delete exclusive storage blobs, enqueue retired `AgentWorkspace` collection, and pass candidate `UploadFile` IDs to `build_upload_file_reclaimer(session_factory=..., files=..., scan_full_chat_history=True).delete_unreferenced_files(..., retry_on_contention=True)`, which checks all 8 Dify domain reference queries and deletes storage objects + `upload_files` rows **only** when zero references remain.

#### B. Conversation / Chatflow / Completion (`ConversationLogDeleter`)
1. Query matching `Conversation.id` via the declared conversation log deletion filter criteria, constrained by `app_id`, `Conversation.created_at <= cutoff_at`.
2. For each batch of `conversation_ids`:
   - Collect all `Message.id` and `Message.workflow_run_id` belonging to these conversations.
   - **Active execution guard**: Query whether any linked `workflow_run_id` has `status in {RUNNING, PAUSED}` or any open active `human_input_forms` / `hitlv2_forms` pause exists. Exclude affected `conversation_id`s from the batch and add them to `skipped_count`.
3. **Exclusive vs shared linked `workflow_run_id` resolution (Chatflow)**:
   - For the remaining `conversation_ids`, collect distinct non-null `Message.workflow_run_id` values.
   - Exclude any `workflow_run_id` referenced by `messages` outside this batch, by `workflow_app_logs`, or by `evaluation_run_items`.
   - The remaining `workflow_run_id`s are exclusively owned by this batch and deleted using the shared Workflow-run deletion helper from Section 4A.
4. **Atomic DB batch transaction** (after locking task row once with `FOR UPDATE` + `populate_existing=True` and verifying active `claim_token` & `not cancel_requested`):
   - Lock target conversations and linked workflow runs before checking active state (`SCHEDULED`/`RUNNING`/`PAUSED`, unresumed `WorkflowPause`, `WAITING` legacy/v2 HITL forms). Skip active conversations (`skipped_count`).
   - Collect post-commit cleanup candidates strictly for deletable conversations, messages, exclusive linked workflow runs, and unreferenced `ToolFile`s (excluding any `ToolFile` referenced by remaining `message_files`, `skill_draft_files.tool_file_id`, or `skill_versions.archive_tool_file_id`).
   - **Detach shared annotations (FK-safe)**:
     ```sql
     UPDATE message_annotations
        SET conversation_id = NULL, message_id = NULL
      WHERE app_id = :app_id
        AND (conversation_id IN (:batch_conversation_ids) OR message_id IN (:batch_message_ids))
     ```
     This preserves `message_annotations` while satisfying `message_annotations.conversation_id -> conversations.id`.
   - Retire `CONVERSATION`-owned `AgentWorkspace`s via `AgentWorkspaceRepository.retire_all_for_conversations`.
   - Delete `app_annotation_hit_histories` (by `message_id`), `dataset_retriever_resources` (by `message_id`), `execution_extra_contents` (by `message_id`, excluding shared workflow runs), `external_agent_invocations` (by `message_id`, excluding shared workflow runs, along with commands/leases/context-slot reservation clears), `external_agent_context_slots` (by `conversation_id`).
   - Delete `message_agent_thoughts`, `message_chains`, `message_files`, `saved_messages`, `message_feedbacks`.
   - Delete `tool_conversation_variables`, `workflow_conversation_variables` (`ConversationVariable`), unreferenced `tool_files`.
   - Delete `human_input_form_upload_files`, `human_input_form_upload_tokens`, `human_input_form_recipients`, `human_input_form_deliveries`, `human_input_forms` (by `conversation_id`, excluding shared workflow runs).
   - Delete `messages`, `pinned_conversations`, `agent_debug_conversations`, `conversations`.
   - Delete the exclusive linked Chatflow `workflow_runs` and their dependent rows (via Section 4A helper).
   - Persist `deleted_log_count` (conversations), `deleted_row_count` (messages), `skipped_count`, `last_cursor`, and lease renewal on the locked task row.
5. **Post-commit external storage, workspace, and shared `UploadFile` reclamation**:
   - Delete exclusive storage blobs (unreferenced `ToolFile.file_key`, exclusive `WorkflowPause.state_object_key`, unshared temporary `ExternalAgentFileLease.storage_key`), enqueue retired `AgentWorkspace` collection, and reclaim candidate `UploadFile` IDs via `UploadFileReclaimer(scan_full_chat_history=True)`.

#### C. New Agent (`AgentLogDeleter`)
- In `AgentObservabilityRepository`, an Agent's observable logs come from two sources:
  - `webapp`: `Conversation` / `Message` rows belonging to the Agent's own runtime `App` (`app_id = agent.app_id`).
  - `workflow`: `WorkflowNodeExecutionModel` rows owned by external **host Workflow Apps** that invoked this Agent as a workflow node.
- Per the shared-resource preservation rule, deleting logs on an Agent **only deletes the Agent's own `webapp` conversations** (delegating to `ConversationLogDeleter` with the matched `conversation_ids`). External `workflow`-sourced executions belong to their host Workflow App and are never deleted from the Agent surface; if callers specify workflow sources on Agent log deletion, external host runs are not eligible for deletion (documented clearly in API contracts and preview counts).

### 5. Service API & Console API Transport Contracts

#### Service API (`/v1/...`, Step 6)

Authenticated via existing `service_api_app_admission` (supports `ApiToken(type="app")` and `ResourceAccessToken` with `X-Dify-App-ID`), plus explicit checks for:
1. `app.enable_api is True`
2. `app.enable_api_log_deletion is True` (else `403`, `api_log_deletion_disabled`)
3. Cloud paid plan active (else `403`, `paid_plan_required`, matching existing `PaidPlanRequiredError` in `controllers/common/errors.py`)

Routes (matching existing mode-specific Service API routes such as `/v1/workflows/logs` and `/v1/conversations`, and symmetric with Console log export/deletion routes; app resolved from token):

| Log Kind (`AppMode`) | Routes |
| --- | --- |
| Conversation (`completion`, `chat`, `agent-chat`, `advanced-chat`) | `POST /v1/conversation-log-deletions/preview` (`200`), `POST /v1/conversation-log-deletions` (`202`), `GET /v1/conversation-log-deletions` (`200`), `GET /v1/conversation-log-deletions/<uuid:task_id>` (`200`), `POST /v1/conversation-log-deletions/<uuid:task_id>/cancel` (`200`) |
| Workflow (`workflow`) | `POST /v1/workflow-log-deletions/preview` (`200`), `POST /v1/workflow-log-deletions` (`202`), `GET /v1/workflow-log-deletions` (`200`), `GET /v1/workflow-log-deletions/<uuid:task_id>` (`200`), `POST /v1/workflow-log-deletions/<uuid:task_id>/cancel` (`200`) |
| New Agent (`agent`) | `POST /v1/agent-log-deletions/preview` (`200`), `POST /v1/agent-log-deletions` (`202`), `GET /v1/agent-log-deletions` (`200`), `GET /v1/agent-log-deletions/<uuid:task_id>` (`200`), `POST /v1/agent-log-deletions/<uuid:task_id>/cancel` (`200`) |

Each route enforces that the token's admitted `app.mode` matches that log kind (rejecting mismatched or unsupported modes with `400`) and validates a dedicated strict Pydantic request schema (`extra="forbid"`, **every key required with no defaults**):
  - **Conversation (`completion`, `chat`, `agent-chat`, `advanced-chat`)**:
    - `start: AwareDatetime` (required, UTC)
    - `end: AwareDatetime` (required, UTC, `start <= end`)
    - `annotation_status: Literal["annotated", "not_annotated", "all"]` (required, no default)
    - `end_user_session_ids: list[str]` (required, no default; empty list `[]` means unrestricted)
    - `account_ids: list[UUID]` (required, no default; empty list `[]` means unrestricted)
  - **Workflow (`workflow`)**:
    - `created_at__after: AwareDatetime` (required, UTC)
    - `created_at__before: AwareDatetime` (required, UTC, `after <= before`)
    - `status: Literal["succeeded", "failed", "stopped", "partial-succeeded"] | None` (required, no default; `running`/`paused` rejected with `400`)
    - `end_user_session_ids: list[str]` (required, no default)
    - `account_ids: list[UUID]` (required, no default)
  - **Agent (`agent`)**:
    - `start: AwareDatetime` (required, UTC)
    - `end: AwareDatetime` (required, UTC, `start <= end`)
    - `end_user_session_ids: list[str]` (required, no default)
    - `account_ids: list[UUID]` (required, no default)

**Error Codes (Service API & Console):**

| Outcome | Error code | HTTP Status |
| --- | --- | --- |
| App toggle disabled | `api_log_deletion_disabled` | 403 |
| Cloud paid plan required / downgraded | `paid_plan_required` | 403 (existing `PaidPlanRequiredError`) |
| Unsupported app mode (`rag-pipeline`, `channel`) | `log_deletion_unsupported_app_mode` | 400 |
| Invalid / missing / undeclared filter (e.g., extra field, `running`/`paused`, naive datetime) | `invalid_param` | 400 |
| Active deletion task already exists for app | `log_deletion_task_in_progress` | 409 |
| Task not found in app scope | `log_deletion_task_not_found` | 404 |
| Task already terminal on cancel | `log_deletion_task_not_cancelable` | 409 |

#### Console API (`/console/api/...`, Step 7)

Mirrors `conversation-log-exports`, `workflow-log-exports`, and `agent/log-exports`:
- `/console/api/apps/<uuid:app_id>/conversation-log-deletions{/preview, /latest, /<uuid:task_id>, /<uuid:task_id>/cancel}`
- `/console/api/apps/<uuid:app_id>/workflow-log-deletions{/preview, /latest, /<uuid:task_id>, /<uuid:task_id>/cancel}`
- `/console/api/agent/<uuid:agent_id>/log-deletions{/preview, /latest, /<uuid:task_id>, /<uuid:task_id>/cancel}`
- `/console/api/apps/<uuid:app_id>/api-log-deletion-enable` (Step 1)

### 6. Centralized Console Role Gate

- **Console role gate**: Confirmed as **Workspace Owner or Admin** (`owner` / `admin`, matching log export), centralized in a single pure domain policy function (`domain.log_deletion.policy.can_manage_log_deletion(role)`) so tightening to Owner-only in the future requires changing one constant without touching any controller or repository.

## Risks / Trade-offs

- **Statistics drift after hard deletion**: Existing app statistics endpoints aggregate directly over `conversations`, `messages`, and `workflow_runs`. Hard-deleting logs reduces historical chart totals. Mitigation: document clearly in Service API reference and surface an explicit warning in the Console confirmation dialog.
- **Partial `UploadFile` orphan risk on crash between DB delete and reclamation**: Mitigation: follow `app_storage_cleanup_service.py` conventions—delete `WorkflowPause.state_object_key` and exclusively owned `ToolFile` blobs before removing DB rows, and run `UploadFileReclaimer(scan_full_chat_history=True)` per batch; failed batches fail the task attempt so retries re-verify remaining records.
- **High-volume deletion I/O on SaaS RDS**: Mitigation: single active task per app, per-workspace serialized queue, small chunk sizes, brief inter-chunk pacing, and explicit time-bounded Service API filters.

## Verification

- **Unit tests**: Domain state transitions, explicit-required filter validation (missing keys, undeclared fields, naive timestamps, non-terminal workflow status), policy/entitlement gates (Cloud paid/free/downgraded, self-hosted, Owner/Admin), and task service concurrency/cancellation/recovery.
- **Repository & deleter tests**: Real SQLAlchemy transaction behavior for FK-safe `message_annotations` detachment, `app_annotation_hit_histories` deletion, Chatflow linked `workflow_run` deletion vs shared preservation, active `running`/`paused` skipping, `UploadFileReclaimer` shared-file preservation, and New Agent host-workflow preservation.
- **Controller contract tests**: Both `ApiToken` and `ResourceAccessToken` (`X-Dify-App-ID`) admission on Service API, Console RBAC (`EE`) and entitlement tests, and OpenAPI schema / response contract lint.
- **Layering lint**: `uv run --project api lint-imports` confirming new `.importlinter` contracts pass with zero new baseline exceptions.
- **OpenSpec check**: Verify all behavior requirements in `specs/app-log-deletion/spec.md` map to automated test suites (no Cucumber fixture required until end-to-end UI flow is added in Step 8).
