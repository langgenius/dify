# Classic Agent Workflow Bridge

## Purpose

Let a Workflow or Chatflow call a published classic ReAct or Function Calling Agent
application while preserving its application runtime, conversations and logs. Agent V2
roster bindings remain governed by their existing capabilities.

## Requirements

### Requirement: Choose an Existing Classic Agent

New Agent nodes SHALL default to strategy mode. Editors MAY instead select a published
classic Agent they can access in the same workspace. The node SHALL reference the
application and map its declared inputs without copying its model, prompt, knowledge
or tools. Existing strategy nodes SHALL retain their current behavior.

#### Scenario: Select an existing published classic Agent

- **WHEN** an editor selects a published classic Agent accessible in the current workspace
- **THEN** the node references that application and exposes its declared inputs
- **AND** the application retains ownership of its runtime configuration

#### Scenario: Open an existing strategy node

- **WHEN** an existing graph has no classic application reference
- **THEN** its Agent node continues to use its configured strategy

### Requirement: Revalidate the Target Before Execution

Each invocation SHALL check workspace, caller access, application type and the current
published configuration. Draft edits SHALL have no effect. A missing, unpublished,
inaccessible or incompatible target SHALL fail before starting the child Agent. The
bridge SHALL NOT accept a graph-supplied credential, user identity or conversation
identifier as authorization.

#### Scenario: Follow the published configuration

- **GIVEN** the target has a new published prompt and a later unpublished edit
- **WHEN** the node starts a new child conversation
- **THEN** the Agent uses the published prompt and the mapped input values

#### Scenario: Reject a target from another workspace

- **WHEN** a graph references an Agent belonging to another workspace
- **THEN** execution fails without invoking or revealing that Agent

#### Scenario: Revoke access after the parent is published

- **GIVEN** an editor could select a target when the parent was published
- **WHEN** the current caller no longer has permission to invoke it
- **THEN** execution fails without revealing the target or starting a child conversation

#### Scenario: Target becomes unavailable after publication

- **WHEN** a referenced application is deleted or loses its published configuration
- **THEN** the node fails explicitly rather than invoking a template or draft

### Requirement: Preserve the Classic Runtime and Logs

The child SHALL execute through the classic application's normal runtime, including
prompt composition, knowledge retrieval, tool execution, memory and application logs.
The parent execution SHALL expose the resulting text, child conversation and message
references, and retain a link to the child's logs. Viewing those logs SHALL require
the target's log access permission. A failed child run SHALL fail the node.

#### Scenario: Restrict child log access

- **WHEN** a caller can invoke the target but cannot read its logs
- **THEN** the caller receives the answer without access to the child log contents

#### Scenario: Inspect a bridged Agent run

- **WHEN** a node successfully calls a classic Agent
- **THEN** its child message is visible in the target Agent's application logs
- **AND** the parent identifies the child conversation and message

### Requirement: Scope Child Conversation Continuity

Conversation ownership SHALL include workspace, target application, parent
application, parent conversation, caller and node. Chatflow continuity SHALL be off by
default. When enabled, only a later turn in that same scope SHALL reuse the child
conversation. Workflow runs and parallel items SHALL remain isolated. Child identity
and history SHALL belong to the target application.

#### Scenario: Continue an eligible Chatflow child conversation

- **WHEN** the same authorized caller reaches the same node in a later turn with continuity enabled
- **THEN** the bridge reuses that node's authorized child conversation
- **AND** the target Agent's memory remains available

#### Scenario: Start with fresh history by default

- **WHEN** the same caller starts another Workflow run or reaches the same Chatflow node with continuity off
- **THEN** the Agent starts a new child conversation without earlier turns

#### Scenario: Isolate users and parallel items

- **WHEN** different callers or parallel iteration items invoke the same target
- **THEN** they receive distinct child conversation scopes

### Requirement: Do Not Restart the Child to Recover a Model Request

The target Agent SHALL control recovery of a failed model request. The node
SHALL NOT restart the Agent or the parent workflow to recover a provider failure.

#### Scenario: A provider fails after a tool has completed

- **GIVEN** the child Agent has created a ticket
- **WHEN** a later model request fails and the child cannot recover
- **THEN** the node reports failure and the ticket tool has run exactly once
