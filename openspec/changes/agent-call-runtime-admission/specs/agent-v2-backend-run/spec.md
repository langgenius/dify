## ADDED Requirements

### Requirement: Scope Agent Call Admission to the Actual Parent

The platform SHALL admit a new delegated Call only under a live Agent App or Workflow node execution with verified identity and effective delegation configuration. Named targets SHALL be configured for that execution, and temporary creation SHALL require an explicit grant. A failed admission SHALL return a reason without creating a Call or attempting dispatch.

#### Scenario: A target is available but absent from the running Parent configuration

- **GIVEN** an otherwise available Agent can be found by the actor
- **WHEN** the actor requests that target from a Parent whose execution did not configure it
- **THEN** no Call is created and the target receives no request

#### Scenario: A different draft is saved after a Parent starts

- **GIVEN** the Parent is running an earlier effective configuration
- **WHEN** its editable draft changes
- **THEN** that draft does not change the running Parent's configured targets or temporary creation grant

### Requirement: Reauthorize a Queued Agent Call Before Dispatch

The platform SHALL recheck execution ownership, actor and target authorization, exact applicable version and selected materials before dispatch. A failed check SHALL preserve the accepted Call and expose it as Not executed with a reason. An upload reference SHALL be explicitly authorized for the Parent execution and satisfy applicable receiving constraints. External material disclosure SHALL require independent authorization for its receiver.

#### Scenario: A queued target is disabled

- **GIVEN** a Call passed admission while the target was available
- **WHEN** the target is disabled before dispatch
- **THEN** the original Call is retained as Not executed and the receiver gets no request

#### Scenario: A native target is republished

- **GIVEN** a Call was accepted against a usable native version
- **WHEN** the native target is republished before dispatch
- **THEN** the Call stays on the previously authorized version if it is still usable
- **AND** an unavailable pin causes Not executed

#### Scenario: An App's API surface is disabled with Calls queued

- **GIVEN** an App-scoped API execution has an accepted Call
- **WHEN** the App API surface is disabled before dispatch
- **THEN** the Call is retained as Not executed and the receiver gets no request

#### Scenario: A new External Call is dispatched after the connection changes

- **GIVEN** a new External Call passed preflight without a pinned connection
- **WHEN** a different connection is current at dispatch
- **THEN** the platform evaluates and selects that live connection before accepting dispatch

#### Scenario: A readable file is selected for a receiver without external disclosure approval

- **WHEN** an External Call includes that file
- **THEN** the platform refuses disclosure without sending the file or starting the task
