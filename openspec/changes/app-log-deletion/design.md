# Design

## Context

Log export already groups live application logs into conversations, workflow runs, and new Agent conversations. Operators need the same application and time boundaries when removing old logs. An interrupted cleanup can leave real changes behind, so its progress must survive the worker and the dispatch queue.

## Goals / Non-Goals

### Goals

- Give operators a controlled way to remove historical logs through the Service API. Keep access off by default and make the scope explicit before execution.
- Keep newer conversations, visibly active work, and shared resources safe. Prefer leaving an uncertain file in place to breaking a surviving reference.
- Make progress, cancellation, partial failures, and recovery understandable in terms of the live logs actually deleted.

### Non-Goals

- Certifying erasure of a person's data, reclaiming every byte, or proving deletion across backups, existing exports, trace stores, and archives. Archived workflow bundles have their own deletion workflow.
- Coordinating every producer of messages, node executions, and traces with cleanup. This is a bounded scan of recorded history. It does not establish a write barrier or a continuous retention policy.
- Adding manual Console cleanup in this phase. Console manages access to Service API cleanup.

## Decisions

### 1. Keep admission and execution separate

Only the workspace Owner can read or change the Console setting. The App and Agent access cards hide the setting and skip its request for all other roles, including Admin. The backend enforces the same restriction on both reads and writes. Where RBAC applies, the Owner also needs `APP_LOG_AND_ANNOTATION` for an application or `AGENT_LOG_MANAGE` for a new Agent.

This restriction governs the setting. Once enabled, callers use the application's Service API credential for log deletion. Cloud checks the paid plan on enablement and on each Service API operation. The Owner can still disable the setting after a downgrade.

Use `service_api_app_admission` to resolve the application from an app API token or a Resource Access Token with `X-Dify-App-ID`. Require both `enable_api` and `enable_api_log_deletion`. Validate the log kind and explicit filters before preview or task creation. Reading or canceling a task also requires the admitted workspace and application.

Keep policy and task transitions in `api/domain/log_deletion/`, orchestration and ports in `api/services/log_deletion/`, and transactions in `api/repositories/log_deletion/`. Controllers resolve services through `application_services()`. The workers and recovery sweep in `api/tasks/log_deletion_tasks.py` share the same task service.

### 2. Select a historical window using recorded timestamps

The caller chooses the period. For periodic cleanup, use an end time far enough in the past for normal traffic and asynchronous writes to settle. No fixed minimum age or new retention setting is required.

Persist the normalized filters and `cutoff_at = min(requested_end, submitted_at)` when accepting a task. Preview uses its own request time. Keep the upper bound fixed across batches and retries. Each batch selects candidates from the live data using those criteria.

- Match conversations by their creation time and the requested identity and annotation filters. A conversation is one unit of cleanup. Skip it if a visible message is newer than the upper bound or paused, or if a linked execution is non-terminal, paused, or waiting for input.
- Match workflow runs through live application logs in the requested period and check the run's application, trigger source, creation time, and optional terminal status. Exclude runs that are still active, awaiting input, or referenced by a message or evaluation.
- Count eligible conversations and messages, or eligible runs, for preview. A timeout returns null counts. A later change to a filter match or execution state can change the outcome. Only the task reports committed results.

Use the same timestamp rules for preview and execution. Source records can have whole-second timestamps even when a task records microseconds. Prefer excluding an ambiguous boundary when the source precision is known. Recorded times cannot establish the exact order of concurrent writes.

### 3. Persist task state and commit progress with each batch

The additive PostgreSQL/MySQL migration defaults `apps.enable_api_log_deletion` to false and creates `app_log_deletion_tasks`. Existing applications require explicit enablement. The table supports task history and recovery. It records the following information.

| Purpose                   | Fields                                                                                                                     |
| ------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Scope and request context | `id`, `tenant_id`, `app_id`, `log_kind`, `actor_type`, `requested_by`, `filters_snapshot`, `cutoff_at`                     |
| Progress                  | `status`, `cancel_requested`, `estimated_count`, `deleted_log_count`, `deleted_row_count`, `skipped_count`, `last_cursor`  |
| Recovery and diagnostics  | `attempt`, `claim_token`, `lease_expires_at`, `error_code`, `error_message`, creation, start, update, and completion times |

Keep task history for operational troubleshooting. Store only non-secret requester information. Workspace account attribution alone cannot identify which API credential was used.

PostgreSQL enforces one active task per application with a partial unique index on `(tenant_id, app_id)` for `pending` and `processing`. MySQL serializes creation by locking the owning application row before checking for an active task. Index history by workspace, application, and creation time, and recovery by status and lease expiry.

Use a per-workspace Redis queue to pace work across applications under normal operation. The database owns per-app exclusion and progress. Losing queue state may change dispatch order without losing committed progress.

1. Persist a `pending` task before dispatch. A worker claims it with a lease and changes it to `processing`.
2. Scan in bounded batches ordered by `(created_at, id)`. Lock the task row and verify the worker claim and cancellation state before deleting. Check the visible activity and sharing indicators for the batch.
3. Commit eligible log deletions, skipped and deleted counts, the cursor, and lease renewal together. A rolled-back batch advances none of them. A recovery sweep can redispatch pending tasks and resume expired claims from the last committed cursor.
4. Attempt file and workspace reclamation only after commit. Pace subsequent batches to limit database load.

`deleted_log_count` counts conversations or workflow runs. `deleted_row_count` counts messages or workflow runs. `skipped_count` counts protected candidates encountered during execution. File reclamation and other dependent records do not add to these totals.

| Outcome     | Meaning                                                                                                             |
| ----------- | ------------------------------------------------------------------------------------------------------------------- |
| `completed` | The scan finished. Eligible logs were deleted and protected candidates may have been skipped.                       |
| `failed`    | Log processing hit a fatal error or exhausted its retries. The caller can inspect the failure and committed counts. |
| `canceled`  | A pending task made no changes, or a processing task stopped between batches. Committed work remains.               |

Reject cancellation of a terminal task. A caller can submit another task for the same period to pick up remaining eligible logs.

### 4. Delete log records according to ownership

| Log kind                                                  | Database work within the batch                                                                                                                                                                                                            | Records to keep                                                                                                                     |
| --------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| Workflow                                                  | Delete eligible published runs, their live application logs, node executions, and directly owned execution data such as offload records, pauses, and input forms. Retire run-owned Agent workspaces.                                      | Debug runs, archives, active runs, and runs shared with messages or evaluations.                                                    |
| Conversation, completion, legacy agent chat, and chatflow | Delete selected conversations, messages, feedback, file links, annotation hits, retrieval history, and conversation variables. Retire conversation-owned Agent workspaces. For chatflow, apply workflow cleanup to exclusive linked runs. | End-user directory records, reusable annotations, and runs referenced by other messages, workflow application logs, or evaluations. |
| New Agent                                                 | Reuse conversation cleanup for the Agent's own live conversations.                                                                                                                                                                        | Studio debug sessions, Agent configuration and bindings, and workflow executions owned by host applications.                        |

Clear the conversation and message links on `message_annotations` before deleting the referenced records. This preserves the annotation and satisfies the foreign key. A shared file or linked run can survive the removal of a conversation that used it.

### 5. Reclaim resources after commit on a best-effort basis

Collect candidates only from logs selected for deletion. Use `UploadFileReclaimer` to check retained conversation attachments and file inputs, workflow definitions and variables, active executions, and other owners such as knowledge bases and skills. Keep files when a protected use is uncertain. A tool file's originating conversation alone does not establish exclusive ownership.

Only log deletion excludes finished workflow history from file ownership checks. Check scheduled, running and paused runs, including unresolved pauses and pending human input. Apply the same scope to run snapshots, node payloads and externally stored node content. Retain direct storage associations and draft state. Ordinary file deletion and orphan maintenance keep their existing checks.

This avoids searching every finished run's graph, inputs, outputs and node data for each batch of files. If two finished runs reuse one upload, deleting the first can leave the second run intact with an unavailable file. A signed link can expire while the original file still exists. Once the original is removed, issuing a new link cannot recover it.

Detaching an annotation leaves its question and answer text unchanged. Log cleanup does not scan annotation or chat text for file links or IDs. A link alone neither makes a file a cleanup candidate nor protects it from reclamation. If cleanup removes the underlying file, an embedded image or download link in a saved reply may stop working.

After each commit, remove exclusive objects such as pause state and temporary copies, and request collection of retired Agent workspaces. Within one worker claim, deduplicate upload and tool file IDs across up to five committed batches. Check at most 100 files at a time and flush the last group before completing the task. Each group locks the candidates and verifies current owners in a fresh transaction. Only the IDs are buffered.

All groups processed after the same log commit share up to 45 seconds. Reserve 15 seconds of the remaining lease for the worker to resume log processing or finish the task. If the lease has 15 seconds or less left, skip the checks due at this point. A timeout or canceled query suspends further file checks for this claim. Other check failures affect only their group. Continue deleting logs in either case.

Check attachments first. For unresolved files, filter conversation and message inputs by the tenant's application IDs. This scan also has a 30-second budget. Check elapsed time between pages and after each query, even when it returns no rows. PostgreSQL statement limits shrink with the remaining group budget. Check the shared deadline between storage reads and before committing file metadata. Roll back an expired check so the files remain available.

After metadata commits, stop starting blob deletes when the budget expires. Log the tenant ID, task ID, file ID and storage key together for each skipped object. A blocking storage call or cursor fetch already in progress may finish after the deadline.

For manual follow-up, filter worker logs by tenant, task and attempt. Separate upload and tool IDs from `failed`, `skipped` and `unprocessed` entries. A `pending` entry alone does not establish failure. Never delete objects based solely on logged IDs.

After the task stops, verify the tenant and deduplicate each kind. Use the callable returned by `build_log_deletion_file_cleanup` with the application session factory and `delete_upload_blob`. Pass the original `tenant_id` and `task_id` with `upload_file_ids` and `tool_file_ids` in groups of at most 100 file IDs total. Set a fresh `deadline=time.monotonic() + 45` for each manual call. Each call rechecks current ownership before deleting metadata. If metadata has already been deleted, investigate remaining blobs separately using the logged storage keys and storage maintenance tools.

These diagnostics are best effort. Cancellation or lease loss stops new file checks. A hard crash can lose buffered IDs or interrupt logging. Resuming from the committed log cursor does not replay previous file checks.

### 6. Service API and Console setting

Console reads and updates `/console/api/apps/<uuid:app_id>/api-log-deletion-enable` with `GET` and `POST`. Service API operations use the admitted application and the existing mode-specific routes.

| Log Kind (`AppMode`)                                               | Routes                                                                                                                                                                                                                                                                               |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Conversation (`completion`, `chat`, `agent-chat`, `advanced-chat`) | `POST /v1/conversation-log-deletions/preview` (`200`), `POST /v1/conversation-log-deletions` (`202`), `GET /v1/conversation-log-deletions` (`200`), `GET /v1/conversation-log-deletions/<uuid:task_id>` (`200`), `POST /v1/conversation-log-deletions/<uuid:task_id>/cancel` (`200`) |
| Workflow (`workflow`)                                              | `POST /v1/workflow-log-deletions/preview` (`200`), `POST /v1/workflow-log-deletions` (`202`), `GET /v1/workflow-log-deletions` (`200`), `GET /v1/workflow-log-deletions/<uuid:task_id>` (`200`), `POST /v1/workflow-log-deletions/<uuid:task_id>/cancel` (`200`)                     |
| New Agent (`agent`)                                                | `POST /v1/agent-log-deletions/preview` (`200`), `POST /v1/agent-log-deletions` (`202`), `GET /v1/agent-log-deletions` (`200`), `GET /v1/agent-log-deletions/<uuid:task_id>` (`200`), `POST /v1/agent-log-deletions/<uuid:task_id>/cancel` (`200`)                                    |

Each preview and submission requires all declared fields and rejects unknown fields. All kinds require `end_user_session_ids` (external session identifiers) and `account_ids` (workspace account UUIDs). A match on either supplied identity list qualifies. Passing two empty lists removes the identity restriction.

| Kind         | Inclusive UTC bounds                      | Additional required field                                                                                     |
| ------------ | ----------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Conversation | `start`, `end`                            | `annotation_status` of `annotated`, `not_annotated`, or `all`                                                 |
| Workflow     | `created_at__after`, `created_at__before` | `status` of `succeeded`, `failed`, `stopped`, `partial-succeeded`, or explicit `null` for any terminal status |
| Agent        | `start`, `end`                            | None                                                                                                          |

| Outcome                                                                                       | Error code                          | HTTP Status                            |
| --------------------------------------------------------------------------------------------- | ----------------------------------- | -------------------------------------- |
| App toggle disabled                                                                           | `api_log_deletion_disabled`         | 403                                    |
| Cloud paid plan required / downgraded                                                         | `paid_plan_required`                | 403 (existing `PaidPlanRequiredError`) |
| Unsupported app mode (`rag-pipeline`, `channel`)                                              | `log_deletion_unsupported_app_mode` | 400                                    |
| Invalid / missing / undeclared filter (e.g., extra field, `running`/`paused`, naive datetime) | `invalid_param`                     | 400                                    |
| Active deletion task already exists for app                                                   | `log_deletion_task_in_progress`     | 409                                    |
| Task not found in app scope                                                                   | `log_deletion_task_not_found`       | 404                                    |
| Task already terminal on cancel                                                               | `log_deletion_task_not_cancelable`  | 409                                    |

## Risks / Trade-offs

- A conversation or workflow can change while the scan is running. An in-flight turn may have no visible activity marker yet. Late writes and asynchronous deliveries can leave records behind or change eligibility. Operators should select a settled historical period and can repeat cleanup later.
- A completed task can leave skipped logs, independently retained traces, or unreclaimed files. Task history describes the live log operation and cannot certify removal of every copy.
- Live statistics derived from conversations, messages, or workflow runs can decrease. Deletion is irreversible through Dify even if the task later fails or is canceled.

## Verification

- Exercise the setting, authorization, Cloud downgrade, strict filters, and tenant and app boundaries through the policy and controller tests.
- Check preview and execution for older conversations with newer messages, active and paused runs, shared files, annotation detachment, and new Agent host workflows. Include tied timestamps and source precision at the cutoff.
- Exercise cancellation, lease loss, recovery, and failed batches. Compare committed counts to remaining live logs. Verify that a file cleanup failure after commit leaves counts intact and a rolled-back batch does not reclaim files.
- Run `openspec validate app-log-deletion --strict` for the change structure. Use the targeted behavior tests in `tasks.md` to check the implementation separately.
