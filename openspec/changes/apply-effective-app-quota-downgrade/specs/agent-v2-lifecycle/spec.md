## ADDED Requirements

### Requirement: Retain available Apps and Roster Agents on effective Cloud downgrade

A workspace SHALL retain the first N currently available, counted resources in one pool, by last production start (nulls last), last edit, creation time, then ascending resource ID. Disablement SHALL preserve edit timestamps, configuration and quota usage. Only a committed lower entitlement with a tighter finite cap may disable resources.

#### Scenario: A Roster Agent wins the last slot

- **GIVEN** an ordinary App, a recently run unbacked Roster Agent and an older ordinary App
- **WHEN** the new limit of two takes effect
- **THEN** the two most recent available resources remain available, independently of backing Apps

#### Scenario: Duplicate delivery after a retention decision

- **WHEN** the same downgrade is delivered again after manual confirmation
- **THEN** the selected resources are not rewritten and the retry does not start an adjustment period

#### Scenario: Pending or superseded change

- **WHEN** a lower plan is only scheduled or a newer effective entitlement has superseded the command
- **THEN** no App or Agent is disabled by that request

#### Scenario: Preview or no excess

- **WHEN** the change is previewed, or no currently available resource exceeds the limit
- **THEN** no adjustment window opens; preview leaves the workspace unchanged, and a retry makes no changes while available resources remain within the limit
