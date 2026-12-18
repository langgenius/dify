## ADDED Requirements

### Requirement: Check direct delegation references on publication

The system SHALL check all direct saved Call Agent references and any Agent prompt references whose candidate was removed before publishing an Agent configuration or Workflow. A Workflow SHALL check an inline node's selected configuration and a roster node's effective published source configuration. Direct publication requests SHALL enforce the same gate. The check SHALL use stored target facts and SHALL NOT traverse nested delegation.

#### Scenario: Publish a Workflow that references a source with unsubmitted edits

- **GIVEN** a Workflow references a published Agent and only that Agent's unpublished draft has an invalid reference
- **WHEN** the editor checks and publishes the Workflow
- **THEN** the reference check uses the published configuration and does not fail because of the unpublished edit

### Requirement: Provide safely actionable reference findings

Workflow Checklist SHALL return structured findings for the affected node, source configuration and direct reference. It SHALL offer node or source configuration location only within the caller's edit authorization and otherwise identify the need to contact a maintainer. Agent publication errors SHALL provide structured findings suitable for the existing error notification.

#### Scenario: A Workflow editor cannot edit the source Agent

- **WHEN** the editor checks a node whose published source has an invalid direct reference
- **THEN** the finding identifies the affected node and indicates that the editor should contact a maintainer

### Requirement: Fail closed when a publication check is incomplete

The publication service SHALL reject an attempt when authoritative reference reads fail or do not complete. The error SHALL identify a retryable incomplete check separately from confirmed target defects. A failed check SHALL preserve the active published configuration.

#### Scenario: Retry after a dependency read timeout

- **WHEN** the reference lookup times out during publication
- **THEN** the attempt returns an incomplete check and leaves the prior published version active
- **AND** a later successful check permits publication when the remaining validation passes
