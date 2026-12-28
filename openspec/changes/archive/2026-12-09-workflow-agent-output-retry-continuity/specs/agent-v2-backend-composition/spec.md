## MODIFIED Requirements

### Requirement: Limit Dispatch Per Tool Operation

A configured plugin or core tool limit SHALL apply to the underlying operation within a run, not each alias. Calls rejected by local validation before dispatch SHALL NOT consume allowance; dispatched calls SHALL consume allowance even on failure. The backend SHALL deny over-limit calls without dispatching them, including calls generated in one batch. Exhausted operations SHALL remain visible and return structured nonexecution feedback.

#### Scenario: Two aliases compete for the final call

- **GIVEN** two aliases target the same limited operation and one call remains
- **WHEN** the model requests valid calls through both aliases in the same batch
- **THEN** at most one is dispatched, and the denied call does not prevent the model from using other available tools or producing a final result

## ADDED Requirements

### Requirement: Explicitly Continue Tool Reservations

An explicitly supplied reservation summary SHALL carry its original limit and committed call reservations into the new run. The backend SHALL reject invalid summaries and incompatible limits rather than reset or increase the allowance. A terminal summary SHALL retain inherited reservations even when no additional calls are made. Without an explicit summary, restoring session history SHALL NOT inherit reservations.

#### Scenario: Continue an exhausted operation explicitly

- **GIVEN** the caller supplies three committed reservations for an operation limited to three calls
- **WHEN** the model requests another call
- **THEN** the operation remains visible but is not dispatched, and the feedback reports three of three calls used

#### Scenario: No additional dispatch

- **WHEN** a run inherits two of three calls and produces an output without using that tool
- **THEN** its terminal summary still reports two of three calls used

#### Scenario: Independent run restores history

- **WHEN** a run restores session history without an explicit reservation summary
- **THEN** its configured tool allowance starts unused

#### Scenario: Reject an incompatible inherited limit

- **GIVEN** a reservation summary records two of three allowed calls to a configured operation
- **WHEN** a new run supplies that summary with a different limit for the same operation
- **THEN** the run fails validation without invoking the model or dispatching the tool
