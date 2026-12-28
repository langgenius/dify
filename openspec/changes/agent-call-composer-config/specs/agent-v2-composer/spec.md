## ADDED Requirements

### Requirement: Persist Call Agent configuration on both Parent surfaces

Agent App and Workflow Agent editors SHALL save typed, unique Call Agent candidates and the temporary creation setting in Agent configuration. Draft reads, published snapshots, and version reads SHALL preserve these values. Older configurations without the fields SHALL read with an empty list and temporary creation disabled.

#### Scenario: Edit an older Workflow Agent configuration

- **GIVEN** a Workflow node uses an Agent configuration saved before delegation was supported
- **WHEN** the editor reads its configuration and updates the node task
- **THEN** the candidate list is empty, temporary creation is disabled, and the node task remains independently editable

### Requirement: Keep candidate additions and prompt references distinct

An authorized candidate add SHALL leave the prompt unchanged. Inserting a new Agent prompt reference SHALL add that eligible target to the candidate list in the same save. The candidate SHALL appear once even when the prompt references it repeatedly. Removing a candidate SHALL preserve its prompt references and mark them unresolved. Removing a reference SHALL preserve its candidate.

#### Scenario: Remove a candidate that the prompt references twice

- **GIVEN** a draft contains a candidate and two prompt references to that target
- **WHEN** the editor removes the candidate
- **THEN** both prompt references remain in the saved text and are reported as unresolved

### Requirement: Preserve later changes when recovering a candidate addition

Composer SHALL apply a candidate addition against the current draft while preserving other fields. For a previously committed operation, replay SHALL return the original outcome and the current draft even when the target was subsequently removed. Unconfirmed additions with stale revisions and stale full writes on managed drafts SHALL report a recoverable conflict without changing the draft.

#### Scenario: Recover an addition after explicit removal

- **GIVEN** an authorized editor added an External Agent and lost the response
- **AND** a second editor removed that candidate and changed the prompt
- **WHEN** the original editor retries the same operation
- **THEN** the original receipt is returned, the subsequent edits remain, and the candidate stays removed

### Requirement: Protect delegation configuration in Agent Builder

Agent Builder SHALL preserve delegation settings and existing Agent prompt references when applying ordinary edits. Requests that try to insert, replace, or delete Agent prompt references through Builder SHALL be rejected. Applying a Builder draft SHALL preserve newer delegation edits made in Composer.

#### Scenario: Try to replace an Agent prompt reference in Builder

- **GIVEN** an Agent prompt contains a configured Agent reference
- **WHEN** a Builder save attempts to replace it with a reference to another Agent
- **THEN** the save is rejected and the originally persisted reference remains
