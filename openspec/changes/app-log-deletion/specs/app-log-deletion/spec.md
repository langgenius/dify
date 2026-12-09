# App Log Deletion

## Purpose

Define the observable behavior of per-application asynchronous hard deletion of live logs in Dify across Service API and Console surfaces: supported application modes, explicit Service API safety toggle and Cloud paid-plan gating, strict filter validation without implicit defaults, preview counting, asynchronous task lifecycle and concurrency control, durable audit retention, and GDPR-compliant permanent removal with shared-resource preservation.

## ADDED Requirements

### Requirement: Support all six user-facing application modes for live log deletion

Dify SHALL support per-application asynchronous hard deletion of live logs for all six user-facing application modes: completion, chat, legacy agent chat, chatflow, workflow, and new Agent. Dify SHALL reject log-deletion requests targeting internal or unsupported application modes (such as RAG pipelines or channels). Log deletion SHALL operate exclusively on live application logs and SHALL leave archived workflow logs untouched.

#### Scenario: Supported application modes are accepted by matching log-deletion entry points

- **GIVEN** an admitted application whose mode is completion, chat, legacy agent chat, chatflow, workflow, or new Agent
- **WHEN** an authorized caller previews or creates a log-deletion task using the entry point matching that application's log kind
- **THEN** Dify accepts the request for that application

#### Scenario: Mode mismatch or unsupported application mode is rejected

- **GIVEN** an application whose mode is workflow, RAG pipeline, or channel
- **WHEN** a caller invokes conversation log deletion for that application
- **THEN** Dify rejects the request with a mode-mismatch or unsupported-application failure without modifying any logs

#### Scenario: Archived workflow logs remain untouched

- **GIVEN** a workflow application that has both live logs and archived workflow bundles covering an overlapping time range
- **WHEN** an authorized caller hard-deletes live workflow logs for that time range
- **THEN** only the live workflow logs are deleted and existing archived workflow bundles remain intact

### Requirement: Gate Service API log deletion behind an explicit per-application toggle and Cloud paid-plan entitlement

Every application SHALL have a per-application setting controlling whether Service API log deletion is allowed, defaulting to disabled (`false`). Enabling or disabling this setting SHALL require privileged workspace access. On Cloud deployments, enabling this setting and invoking any Service API log-deletion operation SHALL require an active paid subscription plan; downgrading to a free plan SHALL immediately block Service API log deletion even if the setting remains enabled. Outside Cloud deployments, the setting SHALL still default to disabled and require explicit enablement without a Cloud billing check. When an application's Service API is disabled, Service API log deletion SHALL be rejected regardless of the log-deletion setting.

#### Scenario: Service API log deletion is blocked by default on a newly created application

- **GIVEN** a newly created application with Service API enabled and default settings
- **WHEN** a caller invokes Service API log deletion preview or task creation using a valid application API credential
- **THEN** Dify rejects the request as forbidden and creates no deletion task

#### Scenario: Cloud free workspace cannot enable the Service API log-deletion toggle

- **GIVEN** a Cloud workspace on a free plan and a privileged workspace member
- **WHEN** the member attempts to enable Service API log deletion for an application
- **THEN** Dify rejects the change with a paid-plan entitlement error and leaves the setting disabled

#### Scenario: Cloud plan downgrade revokes runtime Service API log deletion

- **GIVEN** a Cloud workspace that previously enabled Service API log deletion for an application while on a paid plan and has since downgraded to a free plan
- **WHEN** a caller invokes Service API log deletion using a valid application API credential
- **THEN** Dify rejects the request with a paid-plan entitlement error and creates no deletion task

#### Scenario: Disabling the application Service API also blocks Service API log deletion

- **GIVEN** an application where Service API log deletion is enabled but the application's Service API is disabled
- **WHEN** a caller invokes Service API log deletion using a valid application API credential
- **THEN** Dify rejects the request because the application's Service API is disabled

#### Scenario: EE - Role-based permission check denies unauthorized member changing the toggle

- **GIVEN** an Enterprise deployment with RBAC enabled and a member lacking permission to manage the application's API or logs
- **WHEN** the member attempts to change the Service API log-deletion toggle
- **THEN** Dify denies the request and leaves the setting unchanged

### Requirement: Enforce explicit, non-defaulted Service API filters

Service API log-deletion preview and task creation SHALL require callers to supply every filter key defined for the target log kind (time bounds, end-user session identifiers, account identifiers, and log-kind-specific dimensions such as workflow status or conversation annotation status) with no implicit server defaults for omitted keys, and SHALL reject undeclared fields. Service API requests SHALL require non-null UTC time bounds (start and end, with start less than or equal to end). For filter dimensions that the caller intentionally leaves unrestricted, the caller SHALL explicitly pass empty, null, or explicit-all values as defined by the log kind's schema rather than omitting those keys. Service API SHALL filter end users by external session identifier rather than requiring internal user identifiers. For workflow log deletion on Service API, explicit non-terminal statuses (`running` or `paused`) SHALL be rejected at submission time.

#### Scenario: Omitting a required filter key on Service API is rejected

- **GIVEN** an application with Service API log deletion enabled and valid paid entitlement
- **WHEN** a Service API caller submits a log-deletion request that omits any required filter key (such as omitting the end-user session list or time bounds)
- **THEN** Dify rejects the request with a validation error without applying an implicit default

#### Scenario: Undeclared filter fields are rejected

- **GIVEN** an authorized Service API or Console caller
- **WHEN** the caller includes a field outside the log kind's declared filter schema in a log-deletion preview or creation request
- **THEN** Dify rejects the request with a validation error

#### Scenario: Inverted or missing UTC time bounds on Service API are rejected

- **GIVEN** an authorized Service API caller
- **WHEN** the caller submits a log-deletion request with a missing start or end bound, a naive timestamp lacking timezone offset, or a start time later than the end time
- **THEN** Dify rejects the request with a validation error

#### Scenario: Non-terminal workflow status filter on Service API is rejected

- **GIVEN** a workflow application with Service API log deletion enabled
- **WHEN** a Service API caller submits a workflow log-deletion request with status `running` or `paused`
- **THEN** Dify rejects the request with a validation error

#### Scenario: Explicit unrestricted dimensions with valid UTC range are accepted

- **GIVEN** a workflow application with Service API log deletion enabled
- **WHEN** a Service API caller explicitly provides valid UTC start and end timestamps, a terminal status or explicit `null`, and empty lists for end-user session identifiers and account identifiers
- **THEN** Dify accepts the request and evaluates matches within the bounded time window

### Requirement: Enforce Console authorization and Cloud paid-plan entitlement for manual log deletion

Console log-deletion preview, task creation, status inspection, latest-task lookup, and cancellation SHALL require an authenticated workspace member holding a privileged workspace role (Owner or Admin, enforced via a single centralized policy) and, on Cloud deployments, an active paid subscription plan. Console filters SHALL accept the declared filter dimensions for the target log kind, reject undeclared fields, and normalize time ranges from the caller's workspace timezone to UTC.

#### Scenario: Non-privileged workspace member cannot delete logs in Console

- **GIVEN** an authenticated workspace member with a standard editor or normal role
- **WHEN** the member attempts to preview or create a log-deletion task in Console
- **THEN** Dify denies the request as forbidden

#### Scenario: Cloud free workspace cannot use Console log deletion

- **GIVEN** a Cloud workspace on a free plan and a privileged workspace member
- **WHEN** the member attempts to preview or create a log-deletion task in Console
- **THEN** Dify rejects the request with a paid-plan entitlement error

#### Scenario: EE - Role-based permission check gates Console log deletion

- **GIVEN** an Enterprise deployment with RBAC enabled and a privileged workspace member who lacks log-management permission for the target application or Agent
- **WHEN** the member attempts to preview or create a log-deletion task in Console
- **THEN** Dify denies the request without inspecting or deleting logs

### Requirement: Preview matching log counts before permanent deletion

Dify SHALL provide a preview capability on both Service API and Console that returns the unpaginated count of logs matching the validated filters without modifying any stored data. When the count query exceeds its bounded execution budget, Dify SHALL return a null count result rather than failing unpredictably or stalling request workers. Preview SHALL enforce the same admission, toggle, entitlement, and filter validation rules as task creation.

#### Scenario: Preview returns exact matched count without side effects

- **GIVEN** an application with ten live logs matching the caller's filters and five outside them
- **WHEN** an authorized caller requests a log-deletion preview with those filters
- **THEN** Dify reports ten matching logs and deletes zero records

#### Scenario: Preview returns null counts when count query times out

- **GIVEN** a large application where counting matched logs exceeds the read query timeout
- **WHEN** an authorized caller requests a log-deletion preview
- **THEN** Dify returns a successful response with a null count indicator instead of failing the request

### Requirement: Manage asynchronous deletion task lifecycle, snapshot cutoff, concurrency, and durable audit history

When a deletion task is created, Dify SHALL persist a durable task record in `pending` state, freeze the validated filter snapshot and an upper creation-time cutoff no later than the submission timestamp, and return the task identifier immediately. Logs created after the submission cutoff SHALL never be deleted by that task. At most one active (`pending` or `processing`) deletion task SHALL exist per application across both Service API and Console callers; concurrent creation requests for the same application SHALL be rejected with a conflict error. Deletion work within a workspace SHALL be queued or bounded to protect multi-tenant stability. Callers SHALL be able to query a task's status, progress, deleted counts, skipped counts, and failure summary, as well as list durable historical deletion tasks for the application. Cancelling a `pending` task SHALL transition it to `canceled` with zero deletions; cancelling a `processing` task SHALL request early stop before subsequent batches and finish in `canceled` while preserving counts of records already permanently deleted; cancelling a terminal task (`completed`, `failed`, `canceled`) SHALL be rejected. Durable task records SHALL remain queryable after completion for compliance auditing.

#### Scenario: Submission cutoff prevents deletion of newly arriving logs

- **GIVEN** an authorized caller creates a deletion task at time T1
- **WHEN** new logs are created for the same application at time T2 after T1 before the background worker finishes
- **THEN** the task deletes only matching logs created on or before its frozen cutoff and leaves the logs created at T2 intact

#### Scenario: Concurrent deletion task for the same application is rejected

- **GIVEN** an application already has a `pending` or `processing` log-deletion task created via Console or Service API
- **WHEN** any caller attempts to create another log-deletion task for the same application
- **THEN** Dify rejects the second request with an active-task conflict error and leaves the first task unaffected

#### Scenario: Cancelling a pending deletion task prevents all deletions

- **GIVEN** a deletion task in `pending` state not yet claimed by a worker
- **WHEN** an authorized caller cancels the task
- **THEN** the task transitions to `canceled`, no worker executes it, and zero logs are deleted

#### Scenario: Cancelling a processing deletion task stops remaining batches without claiming rollback

- **GIVEN** a deletion task in `processing` state that has already permanently deleted its first batch
- **WHEN** an authorized caller cancels the task before the next batch starts
- **THEN** the worker halts before processing remaining batches, transitions the task to `canceled`, and records the counts of logs already permanently deleted

#### Scenario: Terminal deletion tasks retain durable audit history

- **GIVEN** a deletion task that reaches `completed`, `failed`, or `canceled`
- **WHEN** an authorized caller inspects the task or lists the application's deletion tasks later
- **THEN** Dify returns the persisted audit metadata including initiator attribution, normalized filter scope, frozen cutoff, terminal status, and deleted/skipped counts

### Requirement: Permanently hard-delete log-owned data while preserving active executions and shared resources

When executing a deletion task, Dify SHALL permanently hard-delete matched live logs and all exclusively owned dependent records and stored file objects (including chatflow-linked workflow runs, node executions, offloaded payloads, pause state objects, human-input forms and deliveries, feedbacks, annotation hit histories, retriever resources, conversation variables, and tool-generated files). Dify SHALL skip any matched log that is currently active (`running` or `paused`, or a conversation containing an active execution) and report the number of skipped logs in `skipped_count`. Dify SHALL preserve resources that are still referenced outside the deleted logs:

- Uploaded files and tool files still referenced by remaining logs, knowledge bases, workflow drafts, evaluations, skills, or other workspace resources SHALL NOT be deleted; unreferenced files SHALL have their external binary objects removed before deleting metadata rows so retries remain safe and leak-free.
- Workflow runs still referenced by remaining records outside the deletion target SHALL NOT be deleted.
- Application-level annotations SHALL NOT be deleted when conversations are deleted; their references to deleted conversations and messages SHALL be cleared so hard deletion succeeds cleanly, while per-message annotation hit history logs SHALL be hard-deleted.
- For new Agent applications, external workflow runs owned by host workflow applications that invoked the Agent SHALL NOT be deleted when deleting the Agent's logs.

#### Scenario: Chatflow conversation hard deletion removes linked exclusive workflow runs and unreferenced files

- **GIVEN** a chatflow conversation containing completed messages linked to an exclusive workflow run and an uploaded file referenced nowhere else
- **WHEN** a deletion task matching that conversation executes to completion
- **THEN** the conversation, its messages and dependent records, the linked workflow run and its node executions, and the unreferenced uploaded file object and metadata are all permanently removed

#### Scenario: Active running or paused logs are skipped without failing the task

- **GIVEN** a deletion task whose filter matches three completed workflow runs and one currently paused workflow run
- **WHEN** the deletion task executes
- **THEN** the three completed runs are permanently deleted, the paused run remains intact, and the completed task reports three deleted and one skipped

#### Scenario: Shared uploaded file referenced by a knowledge base or remaining conversation is preserved

- **GIVEN** a conversation matched for deletion that references an uploaded file also used by another conversation or a knowledge base document
- **WHEN** the deletion task executes
- **THEN** the matched conversation and its message-file link are deleted, while the underlying uploaded file metadata and stored binary object remain intact

#### Scenario: Application annotation is preserved and detached while hit history is hard-deleted

- **GIVEN** a conversation matched for deletion that originated an application annotation and also produced annotation hit history rows
- **WHEN** the deletion task executes
- **THEN** the conversation and its annotation hit history rows are permanently deleted, and the application annotation remains intact with its conversation and message links cleared

#### Scenario: New Agent log deletion preserves host workflow runs owned by another workflow application

- **GIVEN** a new Agent that has both its own direct conversations and executions triggered as a node inside a separate host workflow application
- **WHEN** a deletion task runs for the new Agent
- **THEN** the Agent's own matching conversations and dependent data are permanently deleted, while the external host workflow application's workflow runs and node executions remain intact
