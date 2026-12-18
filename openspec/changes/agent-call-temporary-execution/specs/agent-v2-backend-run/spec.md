## ADDED Requirements

### Requirement: Run Temporary Children Within Captured Parent Authority

A temporary Call SHALL require the active Parent to opt in. The runtime SHALL inherit only the Parent's captured effective execution capabilities and the original actor's current authorized access. A temporary child SHALL receive explicit task input and selected permitted materials. It SHALL execute with its own isolated workspace and history and SHALL have no ability to delegate.

#### Scenario: Parent work contains private history and unselected files

- **GIVEN** a Parent has opted in and has an existing workspace and a private conversation
- **WHEN** the Parent delegates a task and selects permitted materials
- **THEN** the temporary run uses an independent workspace and output directory and receives the explicit input
- **AND** its execution is recorded in the Call chain without creating an independent Agent asset log

### Requirement: Continue Only the Verified Temporary Context

A continued temporary Call SHALL use its original captured configuration, independently stored history and applicable Parent ownership. At most one active Call SHALL claim that context. An authorized continuation SHALL create a distinct Call record.

#### Scenario: A temporary child fails after checkpointing useful work

- **GIVEN** a temporary context has retained a checkpoint from a recoverable failure
- **WHEN** the authorized Parent continues that context
- **THEN** a distinct Call uses the child's recovered history and original captured configuration
- **AND** the failed Call and its history remain queryable
