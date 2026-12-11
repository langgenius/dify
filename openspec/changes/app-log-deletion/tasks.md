# Tasks

Each section corresponds to one independently reviewable incremental delivery step.

## 0. OpenSpec Review & Alignment

- [x] 0.1 Sync latest `myori/main`, create isolated worktree, and author `proposal.md`, `specs/app-log-deletion/spec.md`, `design.md`, and `tasks.md`.
- [x] 0.2 Review and lock down two minor open choices before Step 1/Step 6: (a) Console role gate (`Owner/Admin` via centralized policy) and (b) Service API route style (mode-specific `/v1/{conversation|workflow|agent}-log-deletions`).

## 1. Data Model, Migration & Per-App Toggle (Step 1)

- [x] 1.1 Add `enable_api_log_deletion` (boolean, default `false`) to `App` and create the `app_log_deletion_tasks` persistence model plus a dialect-portable PostgreSQL/MySQL Alembic migration.
  - Verification: `uv run --project api --group dev pytest --no-cov api/tests/unit_tests/models/test_log_deletion_models.py` (passed) and Alembic single-head verification (`9f4e2c1a7b38`).
- [x] 1.2 Implement the centralized log-deletion privilege & Cloud paid-plan entitlement policy and expose the Console toggle endpoint (`GET`/`POST /console/api/apps/<uuid:app_id>/api-log-deletion-enable`).
  - Verification: Targeted unit & controller tests (`test_policy.py`, `test_settings_service.py`, `test_log_deletion_settings.py`, `test_app_definition_query_repository.py`), `ruff`, `pyrefly`, and `lint-imports` (all passed).

## 2. Durable Task Engine, State Machine & Concurrency Control (Step 2)

- [x] 2.1 Implement `api/domain/log_deletion/` (task aggregate, status transitions, cutoff invariants, explicit filter validation rules) and `api/services/log_deletion/` (contracts, ports, application service) with `.importlinter` boundary contracts.
  - Verification: Unit tests for domain invariants (`test_task_agg.py`) and `uv run --project api --group dev lint-imports`.
- [x] 2.2 Implement `api/repositories/log_deletion/task_repository.py`, Redis workspace FIFO queue/lease adapter, and Celery execution/recovery sweep tasks for `pending`/`processing` tasks with stale leases.
  - Verification: Targeted unit & SQLite repository tests (`test_task_repository.py`, `test_task_service.py`) covering per-app active exclusivity, workspace FIFO queueing, `pending` cancel, `processing` cancel between chunks, terminal cancel rejection, retryable/fatal failure handling, and stale-lease recovery.

## 3. Hard-Deletion Executor A — Workflow Logs (Step 3)

- [x] 3.1 Implement `WorkflowLogDeleter` with chunked hard deletion, `cutoff_at` enforcement, active (`running`/`paused`) skipping, shared `workflow_run` exclusion, storage-before-DB cleanup (`WorkflowPause.state_object_key`), and `UploadFileReclaimer(scan_full_chat_history=True)`.
  - Verification: Targeted unit & repository tests (`test_workflow_deleter.py`) verifying full cascade removal across all dependent tables, active run skipping (`skipped_count`), shared run & shared file preservation, tied-timestamp keyset pagination, mid-run cancel, lease-loss rollback, preview timeout handling, and retry idempotency.

## 4. Hard-Deletion Executor B — Conversation, Chatflow & Completion Logs (Step 4)

- [x] 4.1 Implement `ConversationLogDeleter` covering `completion`, `chat`, `agent-chat`, and `advanced-chat`: FK-safe `message_annotations` detachment (`conversation_id = NULL, message_id = NULL`), hard deletion of `app_annotation_hit_histories` and all conversation/message dependent tables, Chatflow exclusive `workflow_run` cascade deletion, active execution skipping, and shared `ToolFile`/`UploadFile` reclamation.
  - Verification: Targeted tests (`test_conversation_deleter.py`) covering annotation preservation/detachment, hit history deletion, Chatflow linked run deletion vs shared run retention, active conversation skipping, shared `ToolFile`/`UploadFile` preservation, all 4 app modes (`completion`, `chat`, `agent-chat`, `advanced-chat`), keyset pagination with tied timestamps, mid-run cancel, lease-loss protection, preview timeout, and MySQL same-second cutoff.

## 5. Hard-Deletion Executor C — New Agent Logs (Step 5)

- [x] 5.1 Implement `AgentLogDeleter` for `AppMode.AGENT` reusing `ConversationLogDeleter` for Agent-owned `webapp` logs while guaranteeing external host workflow runs are never deleted.
  - Verification: Targeted tests (`test_agent_deleter.py`) confirming Agent-owned webapp conversations, messages, exclusive uploads/tool files, and retired AgentWorkspaces are hard-deleted while Studio debug conversations, Agent config/bindings, active/post-cutoff conversations, and external host workflow runs/node executions remain completely untouched.

## 6. Service API Surface (Step 6)

- [x] 6.1 Implement `api/controllers/service_api/app/log_deletion.py` (`preview`, `create`, `list`, `get`, `cancel`) with `service_api_app_admission`, `enable_api` + `enable_api_log_deletion` + Cloud paid-plan runtime checks (including post-downgrade rejection), strict no-default filter schemas (`extra="forbid"`, mandatory UTC bounds, `end_user_session_ids`, workflow non-terminal status rejection), and OpenAPI schema registration.
  - Verification: Targeted Service API HTTP tests (`test_log_deletion.py`) and OpenAPI contract tests (`test___init__.py`) covering `ApiToken`, `ResourceAccessToken` (`X-Dify-App-ID`), toggle disabled (`403`), `enable_api=False` (`403`), Cloud free/downgraded (`403` `paid_plan_required`), billing unavailable (`503`), mode mismatch / unsupported mode (`400`), missing/undeclared/naive/non-terminal filter (`400`), active task conflict (`409`), cancel terminal (`409`), and end-to-end preview/create/get/list/cancel flows across conversation, workflow, and agent routes.

## 7. Console API Surface (Step 7 — Deferred)

- [ ] 7.1 (Deferred for future Console manual log-deletion milestone) Implement Console log-deletion endpoints for Conversation, Workflow, and Agent logs (`preview`, `create`, `latest`, `status`, `cancel`) aligned with `log-export` conventions and backed by the shared application service.
  - Verification: Targeted Console controller contract tests covering privilege role gate, EE RBAC checks, Cloud paid-plan gate, timezone normalization, and OpenAPI/oRPC contract generation checks.

## 8. Console Web UI — Per-App Toggle (Step 8)

- [x] 8.1 Regenerate `@dify/contracts` oRPC/OpenAPI clients, add Console cache policy for `apps.byAppId.apiLogDeletionEnable`, add localized i18n keys across all 25 locales, and add the per-app "Allow Service API log deletion" toggle to both App and New Agent Service API access cards (with Owner/Admin + RBAC visibility gating, Cloud paid-plan upgrade gating, and downgrade-safe disable).
  - Verification: Targeted Vitest unit & Chromium Browser Mode tests (`--maxWorkers=2`), `packages/contracts` & `web` TypeScript type-check, `vp check`, `lint:browser-spec-policy`, and `i18n:check`.
- [ ] 8.2 (Deferred with Step 7) Implement Console log-deletion preview confirmation modal, active task progress banner, and result notifications across Conversation, Workflow, and Agent log pages.
