# Agent V2 Workflow Execution

## Purpose

Define how the Workflow and Chatflow editors offer the Agent V2 node, and how execution selects an Agent configuration, scopes session continuity, and exposes node results. This capability does not define the legacy Agent strategy or the standalone Agent runtime protocol.

See [Agent V2 Lifecycle terminology](../agent-v2-lifecycle/spec.md#terminology) for draft and snapshot definitions.

## Requirements

### Requirement: Agent V2 Node Identity and Availability

The Agent V2 node SHALL use the `dify_agent` node-kind discriminator and version `2`. The editor SHALL offer Agent V2 in the Workflow node catalog only when Agent V2 is enabled, and SHALL additionally require the Chatflow-specific flag in Chatflow.

#### Scenario: Validate an Agent V2 payload

- **WHEN** the Agent V2 node schema receives a payload with `agent_node_kind: dify_agent` but a version other than `2`
- **THEN** validation rejects the payload

#### Scenario: Agent V2 is enabled without Chatflow opt-in

- **WHEN** `NEXT_PUBLIC_ENABLE_AGENT_V2` is enabled and `NEXT_PUBLIC_ENABLE_AGENT_V2_IN_CHATFLOW` is disabled
- **THEN** the Workflow node catalog offers Agent V2
- **AND** the Chatflow node catalog does not offer Agent V2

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

### Requirement: Scope Session Continuity to the Run Policy

The node SHALL apply the session policy frozen for the run and SHALL retain the persisted binding and configuration generation when resuming a paused execution. If Chatflow session continuation is disabled, the node SHALL NOT inherit the previous message's Agent session.

#### Scenario: Continue an eligible Chatflow session

- **WHEN** continuation is enabled and a Chatflow message executes the node with an existing eligible participant in the same conversation and session generation
- **THEN** the node resolves the participant's pinned configuration and can reuse its persisted session state

#### Scenario: Start another message with continuation disabled

- **WHEN** a new Chatflow run reaches the same Agent node with session continuation disabled
- **THEN** the node does not reuse the previous message's Agent session or its configuration pin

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

### Requirement: Preserve Local Inline Configuration During Editing

The Workflow editor SHALL preserve unsaved inline Agent edits when newer server configuration becomes available. It SHALL persist Agent node output declarations and routes as part of the editable Workflow configuration.

#### Scenario: A newer inline snapshot arrives during editing

- **WHEN** an editor has unsaved inline Agent instructions and receives a newer server snapshot
- **THEN** the editor retains the unsaved instructions rather than replacing them with the incoming snapshot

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
