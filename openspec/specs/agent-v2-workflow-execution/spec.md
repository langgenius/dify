# Agent V2 Workflow Execution

## Purpose

Define how the Workflow and Chatflow editors offer the Agent V2 node, and how execution selects an Agent configuration, scopes session continuity, and exposes node results. This capability does not define the legacy Agent strategy or the standalone Agent runtime protocol.

See [Agent V2 Lifecycle terminology](../agent-v2-lifecycle/spec.md#terminology) for draft and snapshot definitions.

For standalone backend behavior, see [Backend Run](../agent-v2-backend-run/spec.md) and [Backend Session](../agent-v2-backend-session/spec.md).

See [Agent V2 Composer](../agent-v2-composer/spec.md) for draft editing and binding conversion.

## Requirements

### Requirement: Agent V2 Node Identity and Availability

The Agent V2 node SHALL use the `dify_agent` node-kind discriminator and version `2`. In both Workflow and Chatflow, the editor SHALL offer New Agent when the global New Agent setting is enabled and Classic Agent when it is disabled.

#### Scenario: Validate an Agent V2 payload

- **WHEN** the Agent V2 node schema receives a payload with `agent_node_kind: dify_agent` but a version other than `2`
- **THEN** validation rejects the payload

#### Scenario: Agent V2 is enabled without Chatflow opt-in

- **WHEN** the global New Agent setting is enabled and the former Chatflow-specific setting is absent or disabled
- **THEN** users can add a New Agent node from the node selector in both Workflow and Chatflow

#### Scenario: New Agent is disabled

- **WHEN** the global New Agent setting is disabled
- **THEN** the node selector offers Classic Agent in both Workflow and Chatflow

### Requirement: Resolve an Owned Configuration Snapshot

Execution SHALL resolve a binding owned by the workspace, app, Workflow version, and node. Without a pinned configuration, a roster binding SHALL use the Agent's active Workflow-callable snapshot, and an inline binding SHALL use its current bound snapshot. Execution SHALL fail instead of falling back to a draft or another snapshot when the required binding or snapshot is unavailable.

#### Scenario: A roster Agent has no Workflow-callable active snapshot

- **WHEN** a node references a roster Agent whose active configuration is not callable from Workflow
- **THEN** the node fails before starting an Agent backend run

#### Scenario: The shared draft changes after publication

- **WHEN** a node starts with no pinned configuration and the bound roster Agent has a Workflow-callable active snapshot and newer unpublished draft edits
- **THEN** the node runs with the active snapshot, not the edited draft

#### Scenario: A pinned snapshot cannot be resolved

- **WHEN** a resumed execution identifies a binding and snapshot but the snapshot is no longer available to that binding's Agent
- **THEN** the node fails rather than substituting the current active snapshot

### Requirement: Keep Workflow Version Bindings Separate

Publishing a Workflow SHALL give the published version its own Agent node bindings. Publishing a subsequent Workflow version SHALL NOT reassign the bindings of an earlier published version to make them belong to the new version. For a roster binding, the owned binding identifies the Agent; the snapshot selection rules above still apply.

#### Scenario: Publish a new version with an inline Agent

- **GIVEN** an existing published Workflow has its own Agent node bindings and the Workflow draft has an inline Agent node
- **WHEN** the editor publishes that Workflow draft
- **THEN** the new published version has its own binding for the inline Agent node
- **AND** the previous published version retains its own bindings

### Requirement: Scope Session Continuity to the Run Policy

The node SHALL apply the session policy frozen for the run and SHALL retain the persisted binding and configuration generation when resuming a paused execution. If Chatflow session continuation is disabled, the node SHALL NOT inherit the previous message's Agent session.

#### Scenario: Continue an eligible Chatflow session

- **WHEN** continuation is enabled and a Chatflow message executes the node with an existing eligible participant in the same conversation and session generation
- **THEN** the node resolves the participant's pinned configuration and can reuse its persisted session state

#### Scenario: Start another message with continuation disabled

- **WHEN** a new Chatflow run reaches the same Agent node with session continuation disabled
- **THEN** the node does not reuse the previous message's Agent session or its configuration pin

### Requirement: Keep Workflow Agent Sessions Within an Iteration Item

In a Workflow run outside a Workflow Tool invocation, each Agent node SHALL keep its own session and working files across Loop steps. Every enclosing Iteration item SHALL isolate that session, whether items execute sequentially or in parallel. Resuming an existing execution SHALL retain its original session scope. The run SHALL release all its Agent workspaces when it ends.

#### Scenario: Reenter a Workflow Agent after human input

- **GIVEN** a Loop ran an Agent node and the Workflow paused for human input
- **WHEN** a new Agent version is published and the next Loop step reaches the node
- **THEN** it keeps its original configuration, Home, working files and last saved session state

#### Scenario: Reenter a Workflow Agent without saved history

- **WHEN** a Loop returns to an Agent that acquired a workspace but failed before saving session state
- **THEN** the Agent starts with fresh history in the same workspace

#### Scenario: Isolate Workflow Iteration items

- **WHEN** an Agent executes in different sequential or parallel Iteration items, including nested items
- **THEN** each item gets independent working files and history even if another item failed
- **AND** repeating the same item path across Loop steps preserves its own session

#### Scenario: Release all Workflow Iteration workspaces

- **WHEN** a Workflow with multiple Agent workspaces pauses and later reaches a terminal outcome
- **THEN** all its workspaces remain available during the pause and are retired for collection at termination

### Requirement: Isolate Parallel Iteration Sessions

When Workflow Agent sessions are scoped within a continuing Chatflow conversation, parallel iteration items SHALL have separate Agent sessions. Nested parallel scopes SHALL preserve isolation across the full parallel ancestry. Sequential containers alone SHALL NOT split a session.

#### Scenario: Continue through nested iteration items

- **GIVEN** an Agent node is inside a sequential loop inside a parallel iteration
- **WHEN** the Agent executes in two loop steps of the same parallel item and in a different parallel item
- **THEN** the loop steps in the same parallel item share a session scope
- **AND** the different parallel item does not reuse that scope

### Requirement: Expose Workflow Node Outcomes

The node SHALL expose successful plain-text output as `text` and SHALL validate custom outputs against their declared types. It SHALL NOT expose intermediate text chunks for runs with declared custom outputs, enabled output routing, or the default-value error strategy. If the backend event stream ends without a terminal event, the node SHALL report a stream failure rather than treating partial output as success.

#### Scenario: Stream a plain-text result

- **WHEN** a plain-text run has no custom outputs, output routing is disabled, and the error strategy is not the default-value strategy
- **THEN** backend text deltas are emitted as node text chunks and the successful result exposes the final `text`

#### Scenario: Reject a custom output of the wrong type

- **WHEN** the backend returns a value that does not match a declared custom output type and no configured fallback handles the mismatch
- **THEN** the node reports an output type check failure rather than a successful result

#### Scenario: The backend stream ends early

- **WHEN** the backend stream closes before a terminal event arrives
- **THEN** the node reports a backend stream error instead of a successful completion

### Requirement: Resolve Output Failures Before Selecting a Route

The node SHALL retry the entire Agent attempt while any failed custom output has retry budget. Otherwise terminal strategies take precedence: failure branch, stop, then defaults. Defaults SHALL replace only failed values. A routed result SHALL supply a `switch` equal to a configured route ID. Missing or invalid selections SHALL fail route selection without choosing a successful route.

#### Scenario: Only the successful retry selects a route

- **GIVEN** a Workflow passes an upstream value to a routed Agent that declares a numeric output with one retry, and routes A and B have downstream connections
- **WHEN** the first Agent attempt returns a non-numeric value and selects A, and the retry returns a number and selects B
- **THEN** both attempts receive the upstream value, and only the downstream nodes connected to B execute
- **AND** the downstream nodes receive the numeric result from the retry

#### Scenario: Reject an unknown route ID

- **WHEN** an otherwise successful routed Agent attempt returns a `switch` that is not a configured route ID
- **THEN** the node reports `output_route_selection_failed` and selects no successful route

### Requirement: Preserve Local Inline Configuration During Editing

The Workflow editor SHALL preserve unsaved inline Agent edits when newer server configuration becomes available.

#### Scenario: A newer inline snapshot arrives during editing

- **WHEN** an editor has unsaved inline Agent instructions and receives a newer server snapshot
- **THEN** the editor retains the unsaved instructions rather than replacing them with the incoming snapshot

### Requirement: Persist Agent Node Output Declarations and References

The Workflow editor SHALL persist Agent node output declarations as part of the editable Workflow configuration and SHALL keep task references to those outputs synchronized when an output is renamed.

#### Scenario: Output declarations survive a refresh

- **WHEN** an editor adds custom output declarations to an Agent node and refreshes after the draft is saved
- **THEN** the editor shows the same output declarations

#### Scenario: Renaming an output updates its task reference

- **WHEN** an editor renames a custom output that a task prompt references
- **THEN** the task prompt references the new output name and retains it after a refresh

#### Executable Scenarios

```gherkin
@agent-v2 @authenticated @output-variables
Feature: Agent v2 output variables
  @core @prepared @stable-model
  Scenario: Workflow Agent v2 output variables persist after refresh
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And a workflow app with an Agent v2 node has been created via API
    When I open the app from the app list
    And I open the Agent v2 workflow node panel
    And I add these Agent v2 workflow node output variables
      | name           | type          |
      | e2e_summary    | string        |
      | e2e_report_pdf | file          |
      | e2e_topics     | array[string] |
    Then the Agent v2 workflow node output variables should be saved in the workflow draft
    When I refresh the current page
    And I open the Agent v2 workflow node panel
    Then I should see the Agent v2 workflow node output variables

  @core @prepared @stable-model
  Scenario: Workflow Agent v2 nested object output variables persist after refresh
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And a workflow app with an Agent v2 node has been created via API
    When I open the app from the app list
    And I open the Agent v2 workflow node panel
    And I add a required Agent v2 workflow node object output variable with text and analysis fields
    Then the Agent v2 workflow node nested object output variable should be saved in the workflow draft
    When I refresh the current page
    And I open the Agent v2 workflow node panel
    Then I should see the Agent v2 workflow node nested object output variable

  @core @prepared @stable-model
  Scenario: Workflow Agent v2 prompt output reference stays synced when renamed
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And a workflow app with an Agent v2 node has been created via API
    When I open the app from the app list
    And I open the Agent v2 workflow node panel
    And I insert an output reference from the Agent v2 workflow node task editor
    Then the Agent v2 workflow node task should reference the output
    When I rename the Agent v2 workflow node task output reference
    Then the Agent v2 workflow node task should reference the renamed output
    When I refresh the current page
    And I open the Agent v2 workflow node panel
    Then the Agent v2 workflow node task should reference the renamed output
```

### Requirement: Preserve Agent Node Output Routes and Connections

The Workflow editor SHALL persist Agent node output routes and their downstream connections as part of the editable Workflow configuration. It SHALL retain route order and SHALL restore routes and connections when an edit is undone.

#### Scenario: Route order survives a refresh

- **WHEN** an editor reorders Agent output routes and refreshes after the draft is saved
- **THEN** the editor shows the routes in the saved order

#### Scenario: Undoing route removal restores connections

- **WHEN** an editor disables Agent output routes and undoes that change once
- **THEN** the routes and their successful connections are restored

#### Executable Scenarios

```gherkin
@agent-v2 @authenticated @core @output-routes
Feature: Agent v2 output routes across workflow surfaces
  @output-route-sort
  Scenario: Dragging output routes preserves their saved order
    Given I am signed in as the default E2E admin
    And a workflow with two Agent v2 output routes and a failure branch has been created via API
    When I open the app from the app list
    And I open the Agent v2 workflow node panel
    And I drag the Rejected Agent output route above Accepted
    Then the Agent output route order should be saved as Rejected then Accepted
    When I refresh the current page
    And I open the Agent v2 workflow node panel
    Then the Agent output route editor should show Rejected before Accepted

  @output-route-snippet
  Scenario: Inserting a routed Agent snippet leaves its route destinations for the user to choose
    Given I am signed in as the default E2E admin
    And a published snippet ending in an Agent v2 with output routes has been created via API
    And a "workflow" app has been created via API
    And a minimal runnable workflow draft has been synced
    When I open the app from the app list
    And I insert the routed Agent snippet between Start and End
    Then the inserted Agent should receive the Start connection and leave its output routes unconnected

  @output-route-undo
  Scenario: One undo restores output routes and their connections after disabling them
    Given I am signed in as the default E2E admin
    And a workflow with two Agent v2 output routes and a failure branch has been created via API
    When I open the app from the app list
    And I open the Agent v2 workflow node panel
    And I disable the Agent output routes and undo the saved change once
    And I open the Agent v2 workflow node panel
    Then the Agent output routes and both successful connections should be restored
```

### Requirement: Preserve Context and Quota During Output Retry

Each output-validation retry within the same node execution SHALL reuse the latest available session state and cumulative per-operation dispatch allowance at its original limit. The node SHALL provide failed field names, expected types and safe reasons without including raw invalid values in the correction feedback. A new independent node execution SHALL receive a fresh allowance.

#### Scenario: Retain reservations across an attempt with no calls

- **GIVEN** an Agent node uses two of three allowed calls and fails output validation
- **WHEN** a retry makes no calls and fails validation again
- **THEN** the next retry receives the latest context and failure feedback and may dispatch at most one additional call to that operation
- **AND** the node reports the cumulative usage against the original limit

## Verification References

- [Workflow publication service tests](../../../api/tests/unit_tests/services/agent/test_workflow_publish_service.py) cover ownership across published versions.
- [Agent node tests](../../../api/tests/unit_tests/core/workflow/nodes/agent_v2/test_agent_node.py) cover branch scopes, paused execution, streaming, and output handling. The existing retry test verifies that the node returns the successful retry's numeric output and the scheduler selects only its route; it does not verify replay of upstream input or downstream execution. The fenced Cucumber scenarios above exercise editor behavior, not Workflow node execution.
