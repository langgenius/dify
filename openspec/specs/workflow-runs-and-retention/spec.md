# Workflow Run Logs, Statistics, Export, and Retention

## Purpose

Define the observable persistence, Console run-history and published app-log querying, secret redaction and large-payload offloading, retry and nested Workflow-Tool trace projection, timezone-aligned workflow statistics, filtered CSV log export, free-plan retention cleanup, and paid-plan monthly archiving, ZIP download, restoration, and permanent archive deletion behavior for Workflow and Chatflow runs in Dify. Runtime execution and pause/resume transitions are owned by [Workflow and Chatflow Execution](../workflow-execution/spec.md); per-run read-only node output inspection and per-member draft variables are owned by [Workflow Debugging, Draft Variables, and Output Inspection](../workflow-debugging-and-inspection/spec.md); async trigger execution logs are cross-referenced with [Trigger Workflow Execution](../trigger-workflow-execution/spec.md); and signed file delivery is owned by the dedicated File Handling specification. Tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Authorize run history, execution logs, statistics, exports, and monthly archives

Queries SHALL scope to active apps in the active workspace, hiding missing, cross-workspace, wrong-mode, or internal apps as not found. Without Enterprise RBAC, any member MAY view run history, traces, pause details, Workflow App Logs, identity options, and statistics; CSV exports SHALL always require `owner` or `admin` (even under RBAC, plus a paid Cloud plan); monthly archive downloads require Cloud paid-plan `owner` or `admin`; and permanent archive deletion requires Cloud paid-plan `owner`.

#### Scenario: Members view logs and traces while CSV exports and monthly archives enforce privileged roles and Cloud paid plans

- **GIVEN** a workspace on Cloud Sandbox versus a Cloud paid plan (or self-hosted deployment) with an `owner`, an `admin`, and an `editor`
- **WHEN** the `editor` views logs, traces, and statistics versus starting a CSV export; the `admin` exports CSV logs on Cloud Sandbox versus a paid plan and attempts permanent monthly archive deletion; and the `owner` deletes a monthly archive on a Cloud paid plan
- **THEN** the `editor` can view logs, traces, and statistics while CSV export is forbidden; CSV exports and monthly archives require a paid plan on Cloud (and monthly archives are unavailable outside Cloud); and on a Cloud paid plan the `admin` can export CSV logs and download monthly archives while permanent monthly archive deletion is forbidden for `admin` and permitted for `owner`

#### Scenario: EE - Expanding nested Workflow-as-Tool traces requires permission on every source app

- **GIVEN** an Enterprise workspace with RBAC enabled where Parent Workflow `P` invokes Workflow Tool `T`, and a member holds management permission on `P`
- **WHEN** the member views `P`'s top-level node traces and expands `T`'s child traces with versus without management permission on `T`'s source app
- **THEN** `P`'s top-level traces succeed in both cases, while expanding `T`'s child traces succeeds only when the member also holds management permission on `T`'s source app (and logs/exports require log-and-annotation permission while statistics require monitor permission)

### Requirement: Separate Console run history from published Workflow App Logs

Console Run History SHALL list runs by invocation source (draft debugging by default, or published runs) for Workflow and Chatflow apps—enriching Chatflow entries with conversation and message IDs—and report status counts. Published Workflow App Logs SHALL apply only to Workflow apps (reporting Chatflow apps as not found), listing live runs from published and triggered surfaces while excluding draft debugging runs, and attaching trigger details and completed evaluation scores when requested.

#### Scenario: Draft debugging runs appear in Console Run History but stay excluded from published Workflow App Logs

- **GIVEN** a Workflow app with one draft debug run, one Web App run, and one plugin-triggered run, plus a Chatflow app with a preview run
- **WHEN** a member queries Console Run History, Chatflow Run History, and Workflow App Logs
- **THEN** default Console Run History returns the draft debug run, Chatflow Run History includes conversation and message IDs, Workflow App Logs return only the Web App and plugin-triggered runs (with trigger metadata when details are requested), and Workflow App Logs on the Chatflow app report not found

### Requirement: Filter and paginate run history, Workflow App Logs, and caller identity options

Console Run History SHALL paginate newest-first by cursor and optional status filter. Workflow App Logs SHALL paginate newest-first by page with inclusive start/end timestamps, status filtering, keyword matching (substring search across inputs, outputs, and end-user session ID, plus exact run-ID match for a full UUID), and caller filters across end users and workspace accounts. Identity search SHALL match accounts (including former members) and end users with live logged runs on the app.

#### Scenario: Workflow App Log filters combine run UUID or text keywords, inclusive dates, and multi-role caller filters

- **GIVEN** a Workflow app with published logs created by an end user and a workspace member across multiple timestamps
- **WHEN** a member filters Workflow App Logs by an exact run UUID versus a text keyword, applies inclusive start/end dates with combined end-user and account filters, or submits invalid filter bounds
- **THEN** the UUID matches that exact run, the text keyword matches inputs/outputs/session IDs, combined caller filters return runs from either selected identity within the inclusive date window, and invalid filter bounds fail validation

### Requirement: Mask secrets, offload large trace payloads, and expand retry and nested-tool traces

Every secret environment variable value in workflow or node inputs, process data, or outputs SHALL be masked irreversibly before storage, offloading, streaming, or archiving. Oversized node payloads SHALL offload full masked content to storage while keeping a truncated inline preview flagged as truncated. Trace listings SHALL omit nested Workflow-Tool child runs (exposing them on demand), expand prior retries ahead of the final trace, and project stopped external-agent waits as failed.

#### Scenario: Node traces mask secrets, flag offloaded outputs, expand retry attempts, and project external-agent stops

- **GIVEN** a run where a retried node consumed a secret environment variable and produced an oversized output on its second attempt, and another stopped run where an External Agent node was waiting when cancelled
- **WHEN** a member inspects the node execution traces for both runs
- **THEN** the secret appears masked in both inline previews and offloaded data, the retried node displays its retry attempt ahead of the final trace flagged as truncated, and the stopped run projects cancellation metadata onto the External Agent trace as failed without mutating finalized records

### Requirement: Compute timezone-aligned daily workflow statistics for published app runs

Workflow Statistics SHALL report daily run count, distinct callers, total tokens, and (for Workflow apps only) average interactions per caller, counting published app runs while excluding draft debugging runs. Start and end timestamps SHALL be interpreted in the authenticated Console user's profile timezone (rejecting invalid or reversed ranges), applied with an inclusive start and exclusive end, and grouped by calendar date in that timezone while omitting zero-run days.

#### Scenario: Daily workflow statistics group published runs in the viewer's profile timezone and exclude debug runs

- **GIVEN** a Workflow app with one draft debug run and two published app runs by the same end user at `2026-05-01 23:30 UTC` and `2026-05-02 01:30 UTC`
- **WHEN** a Console member whose profile timezone is `UTC+08:00` queries daily statistics for `2026-05-02` (or submits a reversed date range, or queries average workflow interactions on a Chatflow app)
- **THEN** both published runs bucket into `2026-05-02` with `2` runs, `1` distinct caller, summed tokens, and `2.0` average interactions while the debug run is excluded, reversed date ranges fail validation, and workflow-only interaction queries on Chatflow report not found

### Requirement: Preview, serialize, sanitize, cancel, retry, and deliver Workflow Log CSV exports

CSV export preview SHALL return the count of matching live logs (or `null` on timeout). Exports SHALL allow at most one active export per workspace, app, and requester and run one export at a time per workspace in FIFO order, sanitizing leading spreadsheet-formula characters and omitting system fields from user inputs. Requesters MAY cancel their own queued task before processing starts, toggle email notifications, and idempotently retry failed exports. Ready CSVs expire after 7 days.

#### Scenario: Workflow Log CSV export limits active tasks, sanitizes spreadsheet formulas, rejects late cancel, and expires after 7 days

- **GIVEN** a workspace `admin` exporting filtered Workflow App Logs containing an output starting with `"=CMD()"`
- **WHEN** the `admin` starts an export, submits a duplicate export while the first is active, attempts to cancel after processing begins, downloads the completed CSV, and requests the file again after 7 days
- **THEN** the duplicate export and late cancellation are rejected as conflicts, the downloaded CSV escapes `"=CMD()"` against formula execution and omits system keys from user inputs, and downloads after 7 days report not found

### Requirement: Purge expired ended workflow runs on free plans with Cloud downgrade grace periods

Free-plan retention cleanup SHALL delete only ended workflow runs (`succeeded`, `failed`, `partial-succeeded`, and `stopped`, never `running` or `paused`) older than the retention window (default 30 days) along with their associated log, node-execution, offload, pause, and trigger records. On Cloud, cleanup SHALL skip whitelisted workspaces, fail closed when billing cannot be verified, target only `sandbox` workspaces, and honor a 21-day grace period after paid plan expiration.

#### Scenario: Free-plan cleanup deletes ended Sandbox runs past 30 days while sparing paused runs and recently downgraded workspaces

- **GIVEN** 45-day-old runs across Cloud Workspace A (`sandbox`, one `succeeded` and one `paused` run), Workspace B (paid plan), and Workspace C (downgraded from paid to `sandbox` 10 days ago)
- **WHEN** free-plan retention cleanup runs
- **THEN** Workspace A's ended `succeeded` run is purged while its `paused` run is kept, and all runs in Workspace B, Workspace C, and any workspace with unverified billing remain intact

### Requirement: Archive paid-plan workflow runs into verified monthly bundles and manage restoration

Paid-plan archiving (default 90-day cutoff) SHALL bundle ended Workflow and RAG-pipeline runs (excluding Chatflow and `running`/`paused` runs, and skipping Cloud `sandbox` or unverified-billing workspaces) by workspace and month without deleting live records during archiving. A separate cleanup pass SHALL remove live records only after verifying bundle integrity and confirming no deletion or restoration is active. Operator restoration SHALL idempotently reinsert missing archived records.

#### Scenario: Paid-plan archiving verifies bundles before live cleanup and preserves paused and Chatflow runs

- **GIVEN** a Cloud paid-plan workspace with 100-day-old ended Workflow runs, 100-day-old `paused` Workflow runs, and 100-day-old Chatflow runs
- **WHEN** archiving and verified live cleanup run, and an operator later runs archive restoration
- **THEN** only the ended Workflow runs move out of live log views into Workflow Log Archives (leaving `paused` and Chatflow runs live), log filters older than 3 months show the archived-logs notice, and operator restoration idempotently reinserts missing archived records without overwriting live data

### Requirement: Serve deduplicated monthly archive ZIP downloads and support permanent archive deletion

Monthly archive listing SHALL summarize archived months for the workspace. Requesting a download SHALL deduplicate concurrent preparation for the same month's bundles, verify bundle integrity before generating formula-sanitized CSVs in a ZIP archive, and reject months undergoing deletion as conflicts. Permanent monthly archive deletion (Cloud paid-plan `owner` only) SHALL remove the month's archive bundles and temporary ZIPs without altering live runs, marking partial errors retryable.

#### Scenario: Monthly archive downloads deduplicate ZIP preparation and yield to owner-only permanent deletion

- **GIVEN** a Cloud paid-plan workspace with archived monthly workflow runs
- **WHEN** an `admin` requests the month's archive ZIP twice, downloads the completed ZIP, and the `owner` later triggers permanent deletion of that monthly archive while another download is attempted
- **THEN** the two download requests share one verified CSV ZIP preparation task, downloads during or after deletion start are rejected, and permanent deletion removes the archived bundles and temporary ZIPs without affecting live runs
