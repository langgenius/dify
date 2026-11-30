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
