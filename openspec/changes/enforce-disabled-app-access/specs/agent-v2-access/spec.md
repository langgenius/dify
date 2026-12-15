## ADDED Requirements

### Requirement: Honor Roster availability independently of publication

A quota-disabled non-external Roster Agent SHALL be unavailable for direct use and preview whether or not it has a backing App. Disablement SHALL NOT alter publication, external connection settings or ownership.

#### Scenario: Console distinguishes a disabled Agent from a missing Agent

- **WHEN** an authorized Console user opens the detail or editor of a quota-disabled Agent
- **THEN** the response is `403 agent_disabled`; a missing or foreign Agent retains its existing not-found response

#### Scenario: A normal backing App does not grant access to a disabled Agent

- **WHEN** a caller uses the App identity instead of the disabled Roster Agent identity
- **THEN** the caller cannot open, modify, preview or execute the Agent; existing management permissions still govern export and deletion

#### Scenario: Restore an Agent whose public access was off

- **WHEN** the workspace restores that Agent
- **THEN** public access remains off until explicitly enabled
