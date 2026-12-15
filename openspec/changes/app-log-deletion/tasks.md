# Tasks

The current milestone covers the Service API and its Console access setting. Steps 7 and 8.2 are deferred. Checked items record work on the listed paths and test cases.

## Acceptance criteria for historical cleanup

- Use the same bounded period and filters for preview and execution. Check newer messages, visible pauses, shared references, and application ownership in the deleter tests.
- Verify committed counts after cancellation, retry, and terminal failure in the task service and repository tests. A failed log batch cannot count as a successful deletion.
- Exercise a failed file removal after a successful log batch. The log stays deleted and the task can complete. No check requires proof that every stored copy was removed.

## 0. OpenSpec Review & Alignment

- [x] 0.1 Sync latest `myori/main`, create isolated worktree, and author `proposal.md`, `specs/app-log-deletion/spec.md`, `design.md`, and `tasks.md`.
- [x] 0.2 Restrict reading and changing the Console setting to the workspace Owner and use mode-specific Service API routes (`/v1/{conversation|workflow|agent}-log-deletions`).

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
- [x] 2.3 Group file candidates across committed batches, suspend checks after a timeout and record IDs for manual follow-up.
  - Verify group size, the shared time budget, the lease margin and interruption in `test_task_service.py`. Cover empty input scans in `test_upload_file_references.py` and interrupted storage reads in `test_workflow_upload_file_references.py`. Check rollback, post-commit storage skips and recovery using current owners in `test_workflow_run_cleanup.py`.

## 3. Workflow Log Cleanup (Step 3)

- [x] 3.1 Delete eligible live workflow runs and directly owned execution records in batches. Skip active or shared runs. Attempt storage and upload reclamation after committing the batch.
  - Verify with `test_workflow_deleter.py` covering filters, cutoff, active and shared runs, uploads reused by finished runs, tied timestamps, preview timeout, cancellation, lease loss, and post-commit cleanup errors.
- [x] 3.2 Limit run and node reference checks to active runs and standalone debug nodes during log deletion. Keep ordinary file cleanup unchanged.
  - Verify all seven run statuses in `test_upload_file_repository.py`, including workflow defaults, inline node data and externally stored payloads.

## 4. Conversation, Chatflow & Completion Log Cleanup (Step 4)

- [x] 4.1 Delete eligible conversations and their messages for `completion`, `chat`, `agent-chat`, and `advanced-chat`. Detach annotations, remove hit history, and clean up exclusive linked workflow runs. Check for newer messages, recorded activity, and shared files.
  - Verify with `test_conversation_deleter.py` covering annotation detachment, shared and exclusive runs, active or paused conversations, newer messages, shared uploads and tool files, pagination, cancellation, lease loss, preview timeout, and storage errors.
- [x] 4.2 Verify in `test_conversation_deleter.py` that a saved annotation keeps its question and answer text when cleanup reclaims an exclusive image and tool-generated PDF linked in the answer. Cover per-turn file inputs and links copied into ordinary messages.

## 5. New Agent Log Cleanup (Step 5)

- [x] 5.1 Reuse conversation cleanup for new Agent conversations owned by the runtime application. Exclude Studio debug sessions and executions owned by host workflows.
  - Verify with `test_agent_deleter.py` covering Agent conversations, identity filters, cutoff, preview timeout, workspace retirement, and preservation of debug sessions, Agent configuration, and host workflow runs.

## 6. Service API Surface (Step 6)

- [x] 6.1 Implement `api/controllers/service_api/app/log_deletion.py` (`preview`, `create`, `list`, `get`, `cancel`) with `service_api_app_admission`, `enable_api` + `enable_api_log_deletion` + Cloud paid-plan runtime checks (including post-downgrade rejection), strict no-default filter schemas (`extra="forbid"`, mandatory UTC bounds, `end_user_session_ids`, workflow non-terminal status rejection), and OpenAPI schema registration.
  - Verification: Targeted Service API HTTP tests (`test_log_deletion.py`) and OpenAPI contract tests (`test___init__.py`) covering `ApiToken`, `ResourceAccessToken` (`X-Dify-App-ID`), toggle disabled (`403`), `enable_api=False` (`403`), Cloud free/downgraded (`403` `paid_plan_required`), billing unavailable (`503`), mode mismatch / unsupported mode (`400`), missing/undeclared/naive/non-terminal filter (`400`), active task conflict (`409`), cancel terminal (`409`), and end-to-end preview/create/get/list/cancel flows across conversation, workflow, and agent routes.

- [x] 6.2 Keep the Service API warning brief. Recommend downloading files first and explain how file removal can affect saved annotations and other completed workflow runs.
  - Verify all three deletion descriptions in `test_log_deletion.py`.

## 7. Console API Surface (Step 7 — Deferred)

- [ ] 7.1 (Deferred for future Console manual log-deletion milestone) Implement Console log-deletion endpoints for Conversation, Workflow, and Agent logs (`preview`, `create`, `latest`, `status`, `cancel`) aligned with `log-export` conventions and backed by the shared application service.
  - Verification: Targeted Console controller contract tests covering privilege role gate, EE RBAC checks, Cloud paid-plan gate, timezone normalization, and OpenAPI/oRPC contract generation checks.

## 8. Console Web UI — Per-App Toggle (Step 8)

- [x] 8.1 Regenerate `@dify/contracts` oRPC/OpenAPI clients, add Console cache policy for `apps.byAppId.apiLogDeletionEnable`, add localized i18n keys across all 25 locales, and add the per-app "Allow Service API log deletion" toggle to both App and New Agent Service API access cards. Show and fetch the setting only for the workspace Owner with the required log permissions. Preserve the Cloud upgrade check and allow the Owner to disable the setting after a downgrade.
  - Verification: Targeted Vitest unit & Chromium Browser Mode tests (`--maxWorkers=2`), `packages/contracts` & `web` TypeScript type-check, `vp check`, `lint:browser-spec-policy`, and `i18n:check`.
- [ ] 8.2 (Deferred with Step 7) Implement Console log-deletion preview confirmation modal, active task progress banner, and result notifications across Conversation, Workflow, and Agent log pages.
  - In the confirmation modal, explain that links, saved annotations and reuse in another finished run do not preserve files. Advise operators to download files they need before deletion.
