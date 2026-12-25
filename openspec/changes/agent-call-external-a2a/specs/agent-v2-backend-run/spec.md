## ADDED Requirements

### Requirement: Bind External Calls to Their Own BYOA Invocation

An external Call SHALL select the current authorized connection revision at dispatch and retain a trusted Invocation association. Queries, supplements and cancellation SHALL address the exact recorded Task and use that connection revision. A direct Message SHALL be retained without inferring a Task identity.

#### Scenario: A BYOA connection changes during an active Call

- **WHEN** the asset saves a newer connection revision
- **THEN** the original Invocation continues addressing its stored Task with the original revision
- **AND** an explicitly new Call can use the new revision
- **AND** an unresolved dispatch cannot be replayed automatically

### Requirement: Deliver the Matching External Task's Actionable State

A Parent waiting on a live Call SHALL receive its scoped input or authorization request with available safe partial content. A supplement SHALL address the same verified active Task. Only provider observation SHALL establish a changed remote state.

#### Scenario: An active Task cannot receive the requested authorization

- **WHEN** the verified Task reports authorization required
- **THEN** the Parent receives a sanitized actionable reason and any confirmed safe path
- **AND** local waiting ends and a cancellation of the original Task is attempted
- **AND** the later actual provider terminal remains separate from the stop receipt

### Requirement: Continue Only a Confirmed Owned External Context

Explicit continuation SHALL require the same actor, scope, delegation epoch and connection revision, and a matching authoritative terminal for the preceding Task. Unknown, potentially active or unidentified Task outcomes SHALL retain their original Call identity and cannot be used as a continuation source.

#### Scenario: A stopped Task has no confirmed provider terminal

- **WHEN** the authorized Parent requests continuation of the unresolved Call
- **THEN** the backend rejects the continuation before sending another task
- **AND** the original Invocation and remote state remain available under their existing scope
