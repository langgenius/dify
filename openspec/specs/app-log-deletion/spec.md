# App Log Deletion

## Purpose

Let workspace Owners use Console to permanently delete one application's live conversations or workflow runs within a selected time range. Cleanup uses recorded timestamps and visible execution state. It provides no guarantee of erasure across other systems or of isolation from concurrent writers.

## Requirements

### Requirement: Restrict log deletion to the workspace Owner in Console

Only the current workspace Owner SHALL be able to preview, submit, inspect, list or stop deletion tasks for an application in that workspace. Dify SHALL enforce access on every operation. Enterprise Edition SHALL also require the corresponding application or Agent log permission. This feature SHALL be available only through Console, with no per-application switch or Service API access.

#### Scenario: Preserve export access for non-Owners

- **GIVEN** an Admin who can export logs
- **WHEN** the Admin opens the application's logs
- **THEN** the existing export controls remain available without deletion controls or deletion history
- **AND** Dify denies direct attempts to preview, submit, inspect or stop a deletion

#### Scenario: EE - Enforce the target's log permission

- **GIVEN** the workspace Owner lacks log permission for an application or Agent
- **WHEN** the Owner tries to manage that target's deletions
- **THEN** Dify denies access without disclosing task details or changing any task

### Requirement: Require a paid Cloud plan for new deletions

On Cloud, Dify SHALL verify an active paid plan for both preview and submission. An authorized Owner SHALL retain access to progress, history and cancellation after a downgrade. Self-hosted workspaces SHALL use the same access rules without a Cloud subscription check.

#### Scenario: Plan expires between preview and submission

- **GIVEN** an Owner previewed a deletion while the workspace was on a paid Cloud plan
- **WHEN** the plan expires before confirmation
- **THEN** Dify rejects submission and further previews until the workspace has an active paid plan

#### Scenario: Manage existing work after a downgrade

- **GIVEN** a deletion is queued or running when the workspace downgrades
- **WHEN** the Owner returns to the application's logs
- **THEN** the task continues under the original selection
- **AND** the Owner can view its progress, stop remaining work and inspect previous results

### Requirement: Manage exports and deletions in one dialog

For Owners with deletion access, Console SHALL offer Export and Delete tabs in Log Management. Tab labels SHALL show only the action names. Console SHALL display the form or task progress for the selected action only. Export permissions SHALL remain unchanged. Export results and downloads belong to the exporting user. Deletion tasks belong to the application.

#### Scenario: Export and deletion overlap

- **GIVEN** someone is exporting logs for an application
- **WHEN** the Owner reviews a deletion for the same application
- **THEN** the confirmation advises waiting for exports to finish because an export can succeed with missing records
- **AND** neither operation blocks the other solely because one is active

#### Scenario: Switch tabs while both tasks run

- **GIVEN** the Owner has an active export and the application has an active deletion
- **WHEN** the Owner switches tabs
- **THEN** only the selected task's progress and controls are visible
- **AND** both tasks continue in the background

### Requirement: Limit cleanup to the authorized application's live logs

Dify SHALL support cleanup for completion, chat, legacy agent chat, chatflow, workflow, and new Agent. It SHALL restrict preview, deletion, and task access to the authorized workspace, application, and log kind. Logs generated through the Service API remain eligible. Archived workflow bundles, unsupported modes, and executions owned by another application are outside the scope.

#### Scenario: Reject an unsupported mode or mismatched log kind

- **WHEN** a caller requests conversation cleanup for a workflow application, RAG pipeline, or channel
- **THEN** Dify rejects the request without changing any logs

#### Scenario: Keep overlapping history in other scopes

- **GIVEN** two applications with live logs in the same period and an archived workflow bundle covering that period
- **WHEN** a caller cleans up the first application's workflow logs
- **THEN** the other application's logs and the archived bundle remain intact

#### Scenario: Remove a workflow application during log deletion

- **GIVEN** a log deletion task has already deleted some workflow runs
- **WHEN** the application is removed before the task selects its next batch
- **THEN** the task finishes with its committed counts and leaves the remaining runs to application cleanup

#### Scenario: Keep new Agent cleanup separate from host workflows

- **GIVEN** a new Agent with direct conversations, delegated conversations initiated by another Agent, Studio debug sessions, and executions inside a host workflow
- **WHEN** a caller previews or cleans up the Agent's logs
- **THEN** only the Agent's own matching live conversations are eligible
- **AND** the delegated conversations, debug sessions, Agent configuration, and host workflow runs and node executions remain intact

### Requirement: Require explicit filters for preview and submission

The Owner SHALL select a bounded time range. Console SHALL display dates and times in the viewer's current time zone without a separate time zone label. Preview and deletion SHALL use the same inclusive UTC time bounds, users and applicable annotation or workflow status filter. A log matches if it belongs to a selected end user or workspace member. Leaving both lists empty includes all users. Dify SHALL reject invalid time ranges, invalid identities and explicit non-terminal workflow statuses.

#### Scenario: Select a bounded deletion period

- **GIVEN** the log list shows all time
- **WHEN** the Owner opens Delete
- **THEN** Console requires explicit start and end dates and interprets them in the Owner's current time zone
- **AND** the Owner may include recent logs without a minimum age restriction

#### Scenario: Resolve unsupported filters before preview

- **GIVEN** the log list is filtered by a keyword, an Agent source or a non-terminal workflow status
- **WHEN** the Owner opens Delete
- **THEN** Console carries over supported filters and omits keywords and Agent sources without a prompt
- **AND** if the list shows scheduled, running or paused runs, Delete defaults to all terminal statuses
- **AND** the log list and Export keep their own selections
- **AND** the deletion preview counts eligible logs using the filters shown in Delete, independently of any export count

#### Scenario: Review the applicable filters

- **WHEN** the Owner selects a period and users for deletion
- **THEN** completion, chat, legacy agent chat and chatflow offer annotation status
- **AND** workflow apps offer all terminal runs or a specific terminal status
- **AND** new Agent cleanup covers its direct conversations across sources and offers neither an annotation nor a source filter

#### Scenario: Reject an ambiguous scope

- **WHEN** a caller selects an invalid user identifier or places the start after the end
- **THEN** Dify rejects the scope without creating a task or deleting logs

#### Scenario: Select historical workflow runs

- **WHEN** the Owner selects a valid time range, all users and all terminal statuses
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

#### Scenario: Protect an Agent conversation during delegation

- **GIVEN** a direct Agent conversation with a turn that is still running and can delegate work
- **WHEN** the Owner previews deletion or the worker checks that conversation
- **THEN** the preview excludes it and the worker skips the entire conversation, including its messages
- **AND** a closed or expired delegation alone does not prevent deletion

#### Scenario: A paused workflow is skipped

- **GIVEN** three eligible completed runs and one paused run matching the time and identity filters with no status restriction
- **WHEN** cleanup finishes
- **THEN** the task reports three deleted and one skipped, and the paused run remains intact

### Requirement: Preview the current scope without reserving it

Preview SHALL apply the same access checks as submission and the same eligibility rules as execution, using the preview time in place of submission time. It SHALL return counts for the entire selection without deleting logs or creating a task. Counts SHALL be null if counting times out.

#### Scenario: Activity after preview changes the result

- **GIVEN** a preview reports ten eligible conversations for a historical period
- **WHEN** one conversation receives a message dated after that period before the task processes it
- **THEN** the task skips that conversation and deletes the other nine if they remain eligible

#### Scenario: A timeout is distinguishable from an empty period

- **WHEN** counting eligible logs exceeds the preview time limit
- **THEN** the caller receives null counts and no deletion task is created

### Requirement: Confirm the reviewed scope before permanent deletion

Console SHALL allow confirmation and submission only when the latest preview of the current selection reports at least one eligible log. A separate confirmation SHALL show the application or Agent name, time range, selected users or all users, applicable filters and estimated counts. Console SHALL explain that deletion is irreversible and require the Owner to type the displayed name before submission. Changing the scope SHALL invalidate the preview and confirmation.

#### Scenario: Confirm a specific application and selection

- **GIVEN** a preview estimates 12 conversations containing 80 messages
- **WHEN** the Owner proceeds to confirmation
- **THEN** Console shows both estimates and explains that entire eligible conversations will be deleted
- **AND** a missing or mismatched application name prevents submission
- **AND** changing the selection requires a fresh preview and name confirmation

#### Scenario: Preview the number of workflow runs

- **WHEN** a workflow preview returns a count
- **THEN** Console shows the number of eligible runs and disables submission if the count is zero

#### Scenario: Require a new preview after a timeout

- **WHEN** counting eligible logs times out
- **THEN** Console clears any previous estimate, explains that counting timed out and suggests a shorter time range
- **AND** the Owner can adjust the filters or retry the preview with the same selection
- **AND** confirmation and submission remain disabled until a fresh preview finds eligible logs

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

- **WHEN** an operator reviews the deletion scope in Console before submitting a task
- **THEN** a brief notice advises them to download files they need before permanently deleting logs
- **AND** it warns that uploads and generated files may be removed, breaking links and images in saved annotations or other completed workflow runs

#### Scenario: File cleanup fails after log deletion

- **GIVEN** an eligible conversation was deleted but its exclusive file could not be removed
- **WHEN** the remaining log cleanup succeeds
- **THEN** the task completes with that conversation counted as deleted even though the file may remain

### Requirement: Track one active task per application

Dify SHALL return a task identifier on submission and allow at most one pending or processing deletion task per application. Dify SHALL queue deletions for different applications in the same workspace for sequential processing.

#### Scenario: A second submission conflicts with active work

- **GIVEN** a pending or processing task for an application
- **WHEN** another caller submits a cleanup task for that application
- **THEN** Dify rejects the second submission and leaves the first task unchanged

### Requirement: Follow a deletion in Console

After submission, Console SHALL replace the deletion form with task progress. It SHALL distinguish queued, running, stopping, completed, stopped and failed tasks. Progress SHALL show committed conversation and message counts or workflow run counts, plus skipped conversations or runs, without a percentage. Closing the dialog SHALL leave the task active. Console SHALL refresh the log list when the task ends, including after a failure or stop.

#### Scenario: Reopen an application with active work

- **GIVEN** a deletion is queued behind another application's task or is already running
- **WHEN** the Owner reopens Delete or another submission conflicts with the active task
- **THEN** Console shows the existing task and its scope instead of offering a second submission, even for a different period
- **AND** the Owner can stop a queued task immediately or request a stop during processing

#### Scenario: Stop a running deletion

- **WHEN** the Owner requests a stop during processing
- **THEN** Console shows that stopping is pending until the task ends and explains that completed deletions cannot be undone
- **AND** the final result retains the committed and skipped counts

#### Scenario: Receive a background result

- **WHEN** a deletion finishes while its progress is out of view
- **THEN** Console shows the authorized Owner a workspace notification identifying the application and outcome
- **AND** a result already shown in the open progress view does not produce a duplicate notification

### Requirement: Inspect deletion history by application

When Delete is selected, Console SHALL show a history button alongside the tabs. It SHALL open a separate view listing the newest submissions first. Each entry SHALL show the submission time, selected scope, status, committed and skipped counts and any failure summary without requiring the Owner to expand it.

#### Scenario: Inspect a partial failure

- **GIVEN** a task failed after deleting some logs
- **WHEN** the Owner opens the application's deletion history
- **THEN** the result shows the failure and how much was already deleted
- **AND** a new deletion requires another preview and confirmation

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
