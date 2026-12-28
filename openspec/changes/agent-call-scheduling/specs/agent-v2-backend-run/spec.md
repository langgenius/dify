## ADDED Requirements

### Requirement: Schedule Durable Calls Within Workspace Capacity

The scheduler SHALL retain eligible calls when a workspace has no free primary capacity. It SHALL use durable admission order when primary capacity returns. A bounded descendant slot SHALL let a live owning Call delegate without waiting for its own primary slot to be released.

#### Scenario: An earlier Call frees the last primary slot

- **GIVEN** a workspace has queued eligible Calls in admission order
- **WHEN** an authoritative terminal releases a primary slot
- **THEN** the earliest eligible queued Call receives its one dispatch permit

#### Scenario: The create response is lost after acceptance

- **WHEN** a worker loses a native create receipt or restarts
- **THEN** the original Call can recover its execution through read-only admission and event observation
- **AND** the scheduler does not submit the Call a second time

### Requirement: Cancel Only the Actual Owned Call Tree

The runtime SHALL distinguish local wait expiry, stored stop intent, transport acknowledgement, remote status and confirmed cancellation. Direct stop SHALL cover the authorized Call and its descendants. Parent closure and verified Workflow termination SHALL fence their own descendants before dispatch.

#### Scenario: A Parent stops one branch

- **GIVEN** a Parent has two independent branches and the selected branch has a descendant
- **WHEN** the owning Parent stops the selected branch
- **THEN** its Call and descendant receive stop intents while the independent Call remains eligible

#### Scenario: An execution deadline expires before stop is confirmed

- **WHEN** a Call's execution deadline expires
- **THEN** the wait ends with the deadline reason and a stop is requested for an active execution
- **AND** runner evidence, rather than a transport receipt, settles the execution status
