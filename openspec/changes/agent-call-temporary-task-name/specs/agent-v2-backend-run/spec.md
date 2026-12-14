## ADDED Requirements

### Requirement: Preserve the Parent's Optional Temporary Task Name

The Parent MAY supply a short task name when starting a temporary child. Thinking updates and authorized Call log lists and details SHALL carry the same name on Agent App and Workflow. The name SHALL be trimmed, limited to 64 characters, and subject to the existing protections for log content.

#### Scenario: Multiple temporary children run and one continues

- **GIVEN** a Parent names two temporary assignments independently
- **WHEN** the Parent continues one of the finished assignments in its authorized context
- **THEN** the new Call inherits the first name of that context
- **AND** each original Call keeps its own name in history

#### Scenario: An assignment has no usable name

- **WHEN** a temporary task name is absent or blank, including on a Call recorded before the feature
- **THEN** the Call and any continuations remain readable and omit the task name

#### Scenario: The Parent names a configured target

- **WHEN** a Parent supplies a task name for an existing Dify or External Agent
- **THEN** the name is ignored and the target keeps its configured identity
