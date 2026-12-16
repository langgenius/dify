# App Log Deletion

## Purpose

Let operators clean up historical conversations and workflow runs for one application through the Service API. History here means logs in the live application log store within a caller-selected time range. Cleanup uses recorded timestamps and visible execution state. It provides no guarantee of erasure across other systems or of isolation from concurrent writers.

## Requirements

### Requirement: Limit cleanup to the authorized application's live logs

Dify SHALL support cleanup for completion, chat, legacy agent chat, chatflow, workflow, and new Agent. It SHALL restrict preview, deletion, and task access to the authorized workspace, application, and log kind. Archived workflow bundles, unsupported modes, and executions owned by another application are outside the scope.

#### Scenario: Reject an unsupported mode or mismatched log kind

- **WHEN** a caller requests conversation cleanup for a workflow application, RAG pipeline, or channel
- **THEN** Dify rejects the request without changing any logs

#### Scenario: Keep overlapping history in other scopes

- **GIVEN** two applications with live logs in the same period and an archived workflow bundle covering that period
- **WHEN** a caller cleans up the first application's workflow logs
- **THEN** the other application's logs and the archived bundle remain intact

#### Scenario: Keep new Agent cleanup separate from host workflows

- **GIVEN** a new Agent with direct conversations, Studio debug sessions, and executions inside a host workflow
- **WHEN** a caller previews or cleans up the Agent's logs
- **THEN** only the Agent's own matching live conversations are eligible
- **AND** the debug sessions, Agent configuration, and host workflow runs and node executions remain intact

### Requirement: Require explicit Service API access

Service API log deletion SHALL be disabled by default. All operations SHALL require both the application's Service API and its log-deletion setting to be enabled. Only the workspace Owner with the applicable permissions SHALL be allowed to view or change the setting in Console.

#### Scenario: An Admin with log permissions cannot manage the setting

- **GIVEN** a workspace Admin who can manage logs for an application or Agent
- **WHEN** the Admin opens the Service API access card
- **THEN** Console hides the log-deletion setting
- **AND** Dify rejects direct attempts to read, enable or disable the setting and leaves its value unchanged

#### Scenario: A valid credential alone cannot authorize cleanup

- **GIVEN** a valid application credential and either the default log-deletion setting or a disabled application Service API
- **WHEN** the caller requests a preview or submits a task
- **THEN** Dify denies the request and creates no task

#### Scenario: EE - Application permissions restrict the setting

- **GIVEN** a workspace Owner without the required application or Agent log permission
- **WHEN** the Owner tries to view or change the setting
- **THEN** Dify denies access and leaves the setting unchanged

### Requirement: Check the Cloud entitlement when enabling and using cleanup

On Cloud, Dify SHALL require an active paid plan to enable the setting or invoke any Service API log-deletion operation. The workspace Owner with the applicable permissions SHALL be able to disable it after a downgrade. Other deployments SHALL use the same access controls without a Cloud billing check.

#### Scenario: Free and downgraded workspaces cannot use cleanup

- **GIVEN** a Cloud workspace on a free plan
- **WHEN** an Owner attempts to enable cleanup or a caller uses a setting enabled before a downgrade
- **THEN** Dify rejects the operation with a paid-plan error
- **AND** the Owner can still turn off a previously enabled setting

### Requirement: Require explicit filters for preview and submission

Dify SHALL require inclusive UTC start and end times, external end-user session IDs, workspace account IDs, and the applicable annotation or workflow status filter. Callers SHALL explicitly specify unrestricted dimensions. Dify SHALL reject missing or undeclared fields, invalid time ranges, and explicit non-terminal workflow statuses.

#### Scenario: Reject an ambiguous scope

- **WHEN** a caller omits a filter, adds an unknown field, supplies a timestamp without a timezone, or places the start after the end
- **THEN** Dify rejects the request without applying defaults or creating a task

#### Scenario: Select historical workflow runs

- **WHEN** a caller provides valid UTC bounds, empty identity lists, and an explicit null workflow status
- **THEN** terminal runs in the time range are eligible regardless of identity or terminal status
- **AND** explicitly requesting a running or paused status is rejected

### Requirement: Bound the historical period and skip visible activity

Dify SHALL fix the task's filters and use a cutoff no later than the earlier of the requested end and submission time. It SHALL use recorded timestamps to select conversations or live workflow logs. When processing a candidate, Dify SHALL skip the whole conversation if a newer message is visible beyond the cutoff and skip logs with a recorded non-terminal execution, open pause, or pending human input.

#### Scenario: A future end time does not extend a running task

- **GIVEN** a task submitted before the requested end time
- **WHEN** a conversation with a recorded creation time after submission becomes visible during the scan
- **THEN** that conversation remains intact even if the worker processes the period later

#### Scenario: A conversation started long ago but has newer messages

- **GIVEN** a conversation created within the requested period with a message recorded after the cutoff
- **WHEN** the worker checks that conversation
- **THEN** it keeps the conversation and all its messages and counts one skipped conversation

#### Scenario: A paused workflow is skipped

- **GIVEN** three eligible completed runs and one paused run matching the time and identity filters with no status restriction
- **WHEN** cleanup finishes
- **THEN** the task reports three deleted and one skipped, and the paused run remains intact

### Requirement: Preview the current scope without reserving it

Preview SHALL apply the same authorization, filter validation, and eligibility rules as submission and execution, using the preview time in place of submission time. It SHALL return unpaginated counts of currently eligible logs and their messages or runs without deleting logs or creating a task. Counts SHALL be null if counting times out.

#### Scenario: Activity after preview changes the result

- **GIVEN** a preview reports ten eligible conversations for a historical period
- **WHEN** one conversation receives a message dated after that period before the task processes it
- **THEN** the task skips that conversation and deletes the other nine if they remain eligible

#### Scenario: A timeout is distinguishable from an empty period

- **WHEN** counting eligible logs exceeds the preview time limit
- **THEN** the caller receives null counts and no deletion task is created

### Requirement: Delete eligible log data and preserve shared records

Dify SHALL delete eligible conversations with their messages and directly owned log data, or eligible workflow runs with their live logs and node execution records. It SHALL keep shared workflow runs, end-user directory entries, and application annotations. Deleted logs SHALL no longer be available in live history. Committed deletions cannot be undone through Dify.

#### Scenario: Delete a chatflow conversation with an exclusive run

- **GIVEN** a matching conversation with messages, feedback, and an exclusively linked workflow run
- **WHEN** cleanup deletes the conversation
- **THEN** its messages, feedback, linked run, and node execution records are deleted

#### Scenario: Preserve a workflow run used by an evaluation

- **GIVEN** a workflow run also referenced by an evaluation
- **WHEN** a workflow cleanup task encounters the run
- **THEN** the task counts it as skipped and keeps the run available to the evaluation

#### Scenario: Keep reusable annotations

- **WHEN** cleanup deletes a conversation with an application annotation and annotation hit history
- **THEN** the annotation remains available with its conversation and message links cleared
- **AND** the deleted messages' annotation hit history is removed

### Requirement: Reclaim files conservatively on a best-effort basis

Dify SHOULD reclaim uploads and tool files from deleted logs. It SHALL keep files with a protected or uncertain use, including conversation attachments and inputs, workflow definitions, active or paused runs, knowledge bases and skills. Finished run snapshots, inputs, outputs, node history and links or IDs in annotations alone SHALL NOT prevent reclamation. Cleanup failures SHALL leave committed log counts and results unchanged.

#### Scenario: Keep a file used elsewhere

- **GIVEN** a retained conversation attachment, workflow definition, active or paused run, knowledge base, or skill also uses an upload or tool file from the selected conversation
- **WHEN** cleanup removes the matching conversation and its file links
- **THEN** the shared file stays available to its other users

#### Scenario: Reclaim images generated in a model reply

- **GIVEN** a model reply in a chat, legacy agent chat, or completion app contains two generated images
- **AND** another conversation uses one of those images as an attachment
- **WHEN** cleanup deletes the original conversation
- **THEN** the image used only by the deleted conversation is eligible for reclamation
- **AND** the other image remains available in the retained conversation

#### Scenario: Reuse an upload in two finished runs

- **GIVEN** two runs of the same application used the same uploaded PDF and both have finished
- **AND** no protected use of the PDF remains
- **WHEN** cleanup deletes only the earlier run
- **THEN** the later run and its log remain, but the PDF is eligible for reclamation
- **AND** if cleanup removes the PDF, the later log cannot supply a working preview or download of that file

#### Scenario: Save a model reply as an annotation

- **GIVEN** an operator saves a model reply as an annotation and the saved answer embeds a Dify image and links to a tool-generated PDF
- **AND** only the source conversation uses these files as an attachment or tool output
- **WHEN** cleanup deletes the source conversation
- **THEN** the annotation keeps its question and answer text unchanged
- **AND** the image and PDF remain eligible for reclamation, so the embedded image and download link may stop working

#### Scenario: Warn operators to download files before deletion

- **WHEN** an operator reads the Service API log deletion instructions
- **THEN** a brief notice advises them to download files they need before permanently deleting logs
- **AND** it warns that uploads and generated files may be removed, breaking links and images in saved annotations or other completed workflow runs

#### Scenario: File cleanup fails after log deletion

- **GIVEN** an eligible conversation was deleted but its exclusive file could not be removed
- **WHEN** the remaining log cleanup succeeds
- **THEN** the task completes with that conversation counted as deleted even though the file may remain

### Requirement: Track one active task per application

Dify SHALL return a task identifier on submission and allow at most one pending or processing deletion task per application. Authorized callers SHALL be able to list tasks and inspect the recorded request context, filters, cutoff, status, progress, deleted and skipped counts, and any failure summary after processing ends as well as during execution.

#### Scenario: A second submission conflicts with active work

- **GIVEN** a pending or processing task for an application
- **WHEN** another caller submits a cleanup task for that application
- **THEN** Dify rejects the second submission and leaves the first task unchanged

### Requirement: Report committed progress through interruption and failure

Dify SHALL count each committed deletion once, including after recovery. A task SHALL reach `completed` only after finishing its scan of eligible live logs. Skipped logs may remain. If log processing cannot continue after applicable retries, Dify SHALL report `failed` with a failure summary and retain the counts from successful batches.

#### Scenario: Resume after interruption

- **GIVEN** a worker stops after deleting a batch
- **WHEN** another worker resumes the task
- **THEN** it continues from the saved progress without double-counting the prior batch

#### Scenario: Log deletion fails partway through

- **GIVEN** a task deleted ten conversations before a later batch failed
- **WHEN** the failure cannot be recovered
- **THEN** task history shows `failed`, the failure summary, and ten deleted conversations

### Requirement: Cancel remaining work without undoing prior deletions

Dify SHALL cancel a pending task with zero deletions. For a processing task, Dify SHALL honor cancellation between batches and retain committed progress. Dify SHALL reject cancellation of a completed, failed, or canceled task.

#### Scenario: Cancel while cleanup is in progress

- **GIVEN** a processing task has deleted its first batch
- **WHEN** the worker observes cancellation before starting the next batch
- **THEN** it stops with status `canceled`, retaining the first batch's counts and leaving later batches untouched
