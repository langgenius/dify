## ADDED Requirements

### Requirement: Retain available Apps and Roster Agents on effective Cloud downgrade

A workspace SHALL retain the first N currently available, counted resources in one pool, by last production start (nulls last), last edit, creation time, then ascending resource ID. Disablement SHALL preserve edit timestamps, configuration and quota usage. Only a committed lower entitlement with a tighter finite cap may disable resources.

#### Scenario: A Roster Agent wins the last slot

- **GIVEN** an ordinary App, a recently run unbacked Roster Agent and an older ordinary App
- **WHEN** the new limit of two takes effect
- **THEN** the two most recent available resources remain available, independently of backing Apps

#### Scenario: Duplicate delivery after a retention decision

- **WHEN** the same downgrade is delivered again after manual confirmation
- **THEN** the original result and seven-day deadline are unchanged and the selected resources are not rewritten

#### Scenario: Pending or superseded change

- **WHEN** a lower plan is only scheduled or a newer effective entitlement has superseded the command
- **THEN** no App or Agent is disabled by that request

#### Scenario: Creation overlaps the change

- **GIVEN** an editor has started creating an App with the previously unlimited allowance
- **WHEN** a downgrade takes effect concurrently
- **THEN** the App is included in the retention decision if creation commits first, or creation observes the new limit if the downgrade commits first

#### Scenario: Preview or no excess

- **WHEN** the change is previewed, or no currently available resource exceeds the limit
- **THEN** no adjustment window opens; preview leaves the workspace unchanged, and retrying a completed zero-change downgrade does not select new resources
