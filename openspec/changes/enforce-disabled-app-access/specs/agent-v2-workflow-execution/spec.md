## ADDED Requirements

### Requirement: Enforce availability of referenced resources

A Workflow SHALL respect the current availability of its called Workflow Tools and Roster Agents, including when using a pinned configuration.

#### Scenario: A published Workflow references a disabled Agent

- **WHEN** execution reaches that Agent node
- **THEN** the Agent is not invoked and its binding and published configuration are preserved

#### Scenario: A pinned Workflow Tool becomes disabled

- **WHEN** a parent Workflow starts or restores a child from a previously selected Tool version
- **THEN** the disabled Tool does not run or advance its last run time

#### Scenario: A prepared External Agent invocation becomes unavailable

- **WHEN** its owning Workflow App is quota-disabled or the external target is archived before a new request is sent
- **THEN** no new request is sent; reconciliation of an already sent request remains possible
