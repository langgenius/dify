# Studio evaluation runs

## Purpose

Define evaluation of Workflow apps, snippets and Agents on deployments with evaluation enabled. The rules for publishing an evaluator are in [workflow authoring](../workflow-authoring/spec.md).

## Requirements

### Requirement: Evaluate the published target

Evaluation SHALL be available only when enabled on Enterprise or paid Cloud workspaces. A run SHALL use the published Workflow or snippet version or the active published Agent configuration selected at admission. A missing publication or a trigger entry on the target workflow SHALL prevent a run from starting.

#### Scenario: Keep the admitted version throughout the run

- **GIVEN** the target has a published version and different draft edits
- **WHEN** a member starts an evaluation and publishes the edits before all rows finish
- **THEN** the run continues to evaluate the original published snapshot

#### Scenario: Reject an ineligible workflow before creating a run

- **GIVEN** an editor selects an unpublished target or a published workflow containing a trigger
- **WHEN** the editor starts an evaluation
- **THEN** the request is rejected without creating a run or starting target work

#### Scenario: Reject unavailable evaluation access

- **GIVEN** evaluation is disabled, the deployment is Community, or the Cloud workspace is on Sandbox
- **WHEN** a member attempts to start an evaluation
- **THEN** the feature is unavailable on the disabled or Community deployment and the Sandbox workspace lacks the required plan

### Requirement: Retry a failed evaluation using the original inputs

Only a failed evaluation SHALL be retryable. Retry SHALL recheck the caller's right to run any custom evaluator, preserve the original snapshots and completed row checkpoints, and restart incomplete Agent work. A refused retry SHALL leave the failed run unchanged.

#### Scenario: Resume completed and unfinished rows correctly

- **GIVEN** a failed Agent evaluation has one completed row and one interrupted Agent call, and an editor has since changed the evaluation settings
- **WHEN** an authorized member retries the evaluation
- **THEN** the completed checkpoint is kept and the interrupted row restarts using the original Agent and evaluation settings

#### Scenario: EE - Revoke custom evaluator access before retry

- **GIVEN** an evaluation used a custom workflow and the caller has since lost its run permission under RBAC
- **WHEN** the caller retries the failed evaluation
- **THEN** the evaluation remains failed, its checkpoints remain intact and no new work starts

#### Scenario: Reject a second retry of an active run

- **GIVEN** a failed evaluation has already returned to pending or running
- **WHEN** a second member requests another retry
- **THEN** the request is refused without starting a second attempt

### Requirement: Cancel only pending or running evaluations

Cancellation SHALL move a pending or running evaluation to cancelled and request that related work stop. Workflow and snippet targets SHALL stop their workflow tasks. Agent targets SHALL request cancellation of outstanding Agent work and associated evaluator tasks. A terminal run SHALL reject cancellation.

#### Scenario: Stop work appropriate to the target

- **GIVEN** a running evaluation has outstanding rows
- **WHEN** a member cancels the evaluation
- **THEN** the run becomes cancelled and stop requests cover its workflow tasks for an app or snippet, or its Agent calls and custom evaluator tasks for an Agent

#### Scenario: Cancel before work starts

- **GIVEN** an evaluation is pending
- **WHEN** a member cancels it before row execution
- **THEN** the run becomes cancelled and pending rows do not start
- **AND** another cancellation is rejected without changing the final status
