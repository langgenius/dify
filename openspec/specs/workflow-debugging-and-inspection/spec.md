# Workflow Debugging, Draft Variables, and Output Inspection

## Purpose

Define the observable Console debugging and inspection behavior for Workflow and Chatflow applications in Dify: scoped test-credential verification, single-node and isolated container (`Iteration` / `Loop`) debug runs, latest node-run lookup, per-member draft variable capture, large-value truncation and download, manual variable editing, resetting, and clearing, isolation between draft variables and live Chatflow preview conversations, and read-only per-run node output inspection with live updates. Graph runtime rules are owned by [Workflow and Chatflow Execution](../workflow-execution/spec.md); draft authoring and versioning are owned by [Workflow and Chatflow Authoring](../workflow-authoring/spec.md); trigger debug polling is owned by [Trigger Workflow Execution](../trigger-workflow-execution/spec.md); workspace credentials are owned by [Credential Management](../credential-management/spec.md); and Human Input draft form preview, test submission, and delivery/template testing are owned by the dedicated Human Input specification. Tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Authorize draft debugging, draft variable management, and node output inspection

Debugging and inspection SHALL scope to active Workflow and Chatflow apps in the active workspace, hiding missing, cross-workspace, wrong-mode, or internal apps as not found. Without RBAC, debug runs, credential preflight, workflow task stop, and draft variables SHALL require `owner`, `admin`, or `editor`, while latest-run lookup, live conversation variables, self-owned chat stop, and the Node Output Inspector admit any member. With RBAC, per-app permissions govern access.

#### Scenario: Non-editing workspace member can inspect node outputs and latest runs but cannot run debug steps without RBAC

- **GIVEN** a workspace with Enterprise RBAC disabled and a member holding the `normal` role
- **WHEN** the member views a node's latest draft run or inspects a run's node outputs versus running a single-node debug step or listing draft variables
- **THEN** latest-run and node output inspection succeed, while single-node execution and draft variable access are rejected as forbidden

#### Scenario: EE - Per-app RBAC separates layout-view variable inspection from test-and-run execution

- **GIVEN** an Enterprise workspace with RBAC enabled and a non-maintainer member holding layout-view permission without test-and-run permission
- **WHEN** the member inspects draft variables and run node outputs versus starting a draft run, single-node run, or test-credential preflight
- **THEN** draft variable and node output inspection succeed, while draft runs, single-node runs, and credential preflight are rejected as forbidden (and the app maintainer is permitted across both)

### Requirement: Verify scoped test credentials before draft, single-node, and container runs

Before executing a full draft run, single-node run, or single-container (`Iteration` / `Loop`) run—and during test-credential preflight—the system SHALL verify end-user-authenticated `Tool` nodes within the targeted execution scope only. Each required credential root SHALL resolve to a caller-visible, provider-compatible workspace test credential in a connected state, blocking runs whose target scope is unready while ignoring unconfigured tools outside a targeted single-node or container scope.

#### Scenario: Targeted node and container debug runs ignore unconfigured tools outside their scope

- **GIVEN** a draft containing an unconfigured end-user-authenticated `Tool A` on one branch and a connected `Tool B` inside an `Iteration` on another branch
- **WHEN** an editor triggers a full draft run versus running `Tool B` or its enclosing `Iteration` directly
- **THEN** the full draft run fails credential readiness naming `Tool A` (refreshing expiring OAuth credentials or flagging expired/revoked credentials for reconnection), whereas running `Tool B` or its enclosing `Iteration` succeeds

### Requirement: Execute single-node debug runs using stored draft variables and caller overrides

Single-node debug runs SHALL execute one non-container node synchronously against the saved draft, rejecting `Iteration` and `Loop` nodes. Variable setup SHALL seed missing Chatflow conversation defaults, load system and environment variables from the draft (ignoring caller environment overrides), load referenced upstream values at full fidelity from the caller's draft variables, merge caller inputs, and save completed outputs while skipping paused external-agent waits.

#### Scenario: Single-node debug merges nested overrides with stored draft variables and blocks environment overrides

- **GIVEN** a saved draft with environment variable `ENDPOINT = "https://prod.example.com"` and stored draft variable `upstream.profile = {"name": "Ada", "role": "admin"}` for the calling editor
- **WHEN** the editor runs a downstream node overriding `upstream.profile.role` to `"owner"` while attempting to override `ENDPOINT`, runs an `Iteration` node via single-node debugging, or runs a node missing a required input
- **THEN** the downstream node executes with `profile = {"name": "Ada", "role": "owner"}` and `ENDPOINT = "https://prod.example.com"` and updates the editor's draft variables, while the `Iteration` and missing-input calls are rejected

### Requirement: Execute isolated container debug runs and inspect latest node runs

Single-`Iteration` and single-`Loop` debug runs SHALL execute only the target container subgraph, loading external references from caller inputs and draft variables while computing child outputs live without resetting active Chatflow preview conversations, and persisting only outer container outputs plus inner conversation updates to draft variables. Latest-run lookup SHALL return the node's most recent non-tool draft execution (excluding non-agent-wait paused runs), or not found.

#### Scenario: Container debug run computes child outputs live and preserves active Chatflow preview conversations

- **GIVEN** a Chatflow draft with an active preview conversation and a `Loop` container containing a `Code` node and a `Variable Assigner` updating `conversation.stage`
- **WHEN** an editor runs the `Loop` container via container debugging
- **THEN** the container streams to completion without resetting the active Chatflow preview conversation, inner `Code` outputs do not create top-level node draft variables, `conversation.stage` and the outer `Loop` outputs update in the editor's draft variables, and latest-run lookup returns the node's most recent draft execution

### Requirement: Capture, isolate, and offload per-member draft variables

Draft variables SHALL be isolated per app and per member across node, system (only `query` and `files` visible and editable), and conversation categories, while environment variables remain shared on the draft with secrets masked. Debug runs SHALL overwrite draft variables for completed or error-handled nodes while skipping failed or paused nodes. Oversized values SHALL show a truncated read-only preview, offload full content for signed download, and supply untruncated values at runtime.

#### Scenario: Debug runs isolate draft variables per editor and offload oversized outputs without losing runtime fidelity

- **GIVEN** Editor A and Editor B debugging the same draft where a node produces an oversized text output and a workspace file output while a sibling node fails unhandled
- **WHEN** Editor A runs the draft, views the node's draft variables, attempts to inline-edit the oversized variable, and runs a downstream single-node step consuming that oversized variable
- **THEN** Editor B's draft variables remain untouched, the failed sibling writes nothing, the file variable validates workspace ownership and returns a signed link, the oversized variable displays a truncated preview with inline editing disabled and a signed full-content download link, and the downstream single-node run receives the full untruncated text

### Requirement: Edit, reset, and clear draft variables

Editing an editable draft variable SHALL validate the value against its type, reject concurrent type changes as conflicts, and mark it edited. Resetting SHALL reject read-only system variables and removed-node variables, reject secret outputs as conflicts requiring a rerun, restore defined conversation variables to defaults (deleting removed ones), and restore node or editable system variables from linked execution outputs (or delete sourceless ones). Clearing variables affects only the caller.

#### Scenario: Resetting draft variables restores defaults or prior outputs, removes sourceless entries, and rejects secrets

- **GIVEN** an edited node variable backed by a prior execution, a manually populated variable with no prior execution, a secret output variable, a defined conversation variable, and a deleted conversation variable definition
- **WHEN** the editor resets each variable (and attempts to save an edit whose variable type changed concurrently)
- **THEN** the execution-backed variable restores its last execution output, the sourceless variable and deleted conversation variable are removed, the defined conversation variable restores its default, and both the secret reset and stale-type edit are rejected as conflicts

### Requirement: Isolate Chatflow multi-turn preview conversation state from manual draft variable edits

Multi-turn Chatflow preview conversations SHALL keep per-conversation variable state separate from per-member draft variables. Running a `Variable Assigner` in a preview turn SHALL update both stores, whereas editing or resetting conversation variables in the Draft Variable Inspector SHALL affect single-node and container runs without mutating active preview conversations. Restarting the preview SHALL retire debug agent workspaces and reset the next conversation while keeping draft variables.

#### Scenario: Manual conversation draft-variable edits stay isolated from ongoing Chatflow preview conversations

- **GIVEN** an editor mid-conversation in Chatflow Debug & Preview where `conversation.count` is `2`
- **WHEN** the editor edits `conversation.count` to `99` in the Draft Variable Inspector, sends the next message in the active preview conversation versus running a single-node debug step, and then restarts the Chatflow preview
- **THEN** the single-node debug step reads `99`, the ongoing preview conversation continues from `2`, and restarting the preview retires active debug agent workspaces and resets the next conversation turn to defaults while leaving `99` in the Draft Variable Inspector

### Requirement: Expose read-only per-run node output snapshots, previews, validation states, and live updates

For draft and published runs, the Node Output Inspector SHALL expose a read-only view over the run's frozen graph snapshot and latest non-tool node executions, pre-listing declared Agent V2 outputs and inferring other nodes' outputs. It SHALL report readiness, validation statuses, retry counts, truncated inline previews, untruncated full previews with signed links on declared file outputs, distinct not-found errors, and a live update stream from initial snapshot to completion.

#### Scenario: Node Output Inspector serves frozen-graph outputs, check results, signed file previews, and live updates

- **GIVEN** a running Workflow with an Agent V2 node declaring a long text output, a file output, and an optional unproduced output, while a new node is added to the draft after the run started
- **WHEN** a viewer subscribes to live inspector updates and queries the run snapshot, full output preview, and the newly added draft node
- **THEN** the stream delivers the initial snapshot, live node updates, and run completion (or closes immediately if the run already ended); snapshot previews truncate long text while full preview returns the complete text; the declared file output includes a signed preview link; the unproduced output reports `not_produced` (or check-failure status when validation fails); and the post-run draft node is reported as not in the workflow run
