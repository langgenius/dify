## ADDED Requirements

### Requirement: Share Cloud Apps capacity with Roster Agents

A Cloud workspace SHALL count each ordinary App and each non-archived, non-external Roster Agent once, including quota-disabled resources. A backing App, Universal App, or workflow-local Agent SHALL NOT consume another slot. Creating, copying, importing, or saving a new non-external Roster Agent SHALL require one available slot regardless of the presence of a backing App.

#### Scenario: Reject growth but allow reuse at the limit

- **GIVEN** a workspace at its finite Apps limit
- **WHEN** an authorized editor requests another Roster Agent
- **THEN** the operation is rejected without creating the Agent, while referencing an existing Agent consumes no additional slot

#### Scenario: External A2A Agents are exempt

- **WHEN** an authorized member creates an External A2A Agent in a full workspace
- **THEN** Apps capacity does not prevent creation, the Agent adds no slot, and Apps quota transitions do not change its status

#### Scenario: A disabled Roster Agent retains its name and quota slot

- **WHEN** an unbacked Roster Agent is disabled by quota and then archived
- **THEN** disablement preserves its name reservation, publication and slot; archival releases the name and exactly one slot

#### Scenario: A stale restore cannot revive an archived Roster Agent

- **GIVEN** a quota-disabled Roster Agent
- **WHEN** quota restoration and archival are both requested
- **THEN** the final state is archived, and retrying the restore does not recreate the Agent or consume a slot
