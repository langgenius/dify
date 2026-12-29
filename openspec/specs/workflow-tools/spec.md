# Workflow Tools

## Purpose

Define the observable contract for publishing a Dify workflow app as a reusable tool (Workflow-as-Tool): authoring lifecycle and role/RBAC enforcement, workflow publication/deletion compatibility constraints, start/end schema projection and drift detection, and nested workflow tool execution semantics. Shared tool discovery, label catalog metadata, and output message transformation are owned by [Tool Execution](../tool-execution/spec.md). Note: deleting a workflow tool currently succeeds silently when the identifier is absent and leaves label bindings behind, and parameter-count sync checking is not enforced during save validation (code-alignment TODOs tracked separately).

## Requirements

### Requirement: Gate and manage workflow-as-tool provider bindings

Mutating workflow tools SHALL require workspace owner or admin when RBAC is disabled or the tool-management RBAC permission when RBAC is enabled, while reads SHALL allow any workspace member. Tool names SHALL match `^[a-zA-Z0-9_]+$` and be unique per workspace, with at most one workflow tool per workflow app. Creating or updating SHALL serialize with workflow publication, pin the published version, validate parameters, and bind labels.

#### Scenario: Duplicate app binding or non-alphanumeric tool name is rejected

- **GIVEN** a workflow app that is already published as a workflow tool in the workspace
- **WHEN** a permitted member attempts to create a second workflow tool for that workflow app, or supplies a name containing spaces or hyphens such as `my-tool`
- **THEN** creation is rejected and no duplicate workflow tool is stored

#### Scenario: Unpublished workflow app cannot be published as a tool

- **GIVEN** an existing workflow app with only a draft workflow and no published workflow version
- **WHEN** a permitted member attempts to publish it as a workflow tool
- **THEN** creation fails with a workflow-not-found error

### Requirement: Enforce end-user credential, version-deletion, and human-input constraints

Creating or updating a workflow tool SHALL reject workflows containing any tool node configured with `end_user` credential authentication. Once an app is published as a workflow tool, republishing that workflow with an `end_user` tool node SHALL be rejected, and deleting the published workflow version pinned by the workflow tool SHALL be rejected as in use. Loading a nested workflow tool for execution SHALL reject Human Input v2 nodes and any Human Input nodes when human input is disabled.

#### Scenario: End-user tool credentials block workflow-as-tool creation and republishing

- **GIVEN** a published workflow containing a tool node with `end_user` credential authentication, or an existing workflow tool whose backing app adds an `end_user` tool node in its draft
- **WHEN** a member creates the workflow tool or publishes the updated workflow
- **THEN** the operation fails with an end-user-credentials-not-supported error without creating or republishing the conflicting configuration

#### Scenario: Pinned workflow version cannot be deleted while referenced by a workflow tool

- **GIVEN** a workflow tool pinned to published workflow version `v1`
- **WHEN** a member attempts to delete workflow version `v1`
- **THEN** deletion fails because the workflow version is published as a tool

### Requirement: Project workflow inputs and outputs and report sync status

Workflow tools SHALL map supported Start variables (`text-input`, `paragraph`, `select`, `number`, `checkbox`, `file`, `file-list`, `json_object`) to tool parameters and reject unsupported types; unfound parameters SHALL map to optional `system_files` only when file upload is enabled. End outputs SHALL form the output schema excluding `json`, `text`, and `files`, and `synced` SHALL be `true` only when pinned to the latest published version.

#### Scenario: Republishing the backing workflow marks the workflow tool out of sync

- **GIVEN** a workflow tool pinned to published workflow version `v1`
- **WHEN** an editor publishes a new workflow version `v2` on that app and reads the workflow tool details
- **THEN** `synced` is reported as `false` while the workflow tool continues executing against pinned version `v1` until updated

#### Scenario: Reserved output keys are omitted from output schema

- **GIVEN** a workflow End node declaring outputs `result`, `text`, `json`, and `files`
- **WHEN** the workflow tool schema is constructed
- **THEN** the output schema includes `result` and omits reserved keys `text`, `json`, and `files`

### Requirement: Execute pinned workflow tools with isolation and structured outputs

A workflow tool SHALL run the pinned published workflow as the resolved workspace account or end user with incremented call depth and parent trace metadata isolated from user inputs. Completed runs SHALL emit file outputs, variable outputs (excluding `json`, `text`, and `files`), text and suppressed JSON outputs, and usage metrics.

#### Scenario: Workflow tool execution isolates trace metadata and emits typed outputs

- **GIVEN** a pinned workflow tool invoked with user input `_parent_trace_context` and producing an output file plus output variable `answer`
- **WHEN** the workflow tool completes
- **THEN** the caller's trace metadata is preserved outside workflow inputs, a file output, a variable output for `answer`, a text output, and a suppressed JSON output are emitted, and accumulated usage is recorded

### Requirement: Handle pauses according to the workflow tool execution mode

Direct invocation SHALL run without streaming, pause support or Human Input and SHALL fail on a paused result or an execution error. When the workflow engine manages a nested tool with legacy Human Input enabled, the parent workflow SHALL pause while awaiting input and resume from the pending form after submission.

#### Scenario: Direct invocation disables pauses and Human Input

- **WHEN** a caller invokes a workflow tool directly
- **THEN** the workflow runs with pausing and Human Input disabled

#### Scenario: Paused workflow tool execution fails cleanly

- **GIVEN** a direct workflow tool invocation whose underlying execution returns status `paused`
- **WHEN** the workflow tool processes the execution result
- **THEN** invocation fails with a tool invocation error stating that paused execution requires engine-managed execution

#### Scenario: Engine-managed workflow tools resume after legacy Human Input

- **GIVEN** a parent workflow invoking a nested workflow tool with legacy Human Input enabled
- **WHEN** the nested workflow requests approval
- **THEN** the parent pauses and one approval form is created
- **AND** after approval the workflow resumes and returns `decision` set to `approve` without creating another form
