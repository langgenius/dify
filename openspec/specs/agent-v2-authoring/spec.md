# Agent V2 Authoring

## Purpose

Define how editors open and configure Agent V2, and how model, prompt, tools, knowledge, files, and advanced settings remain available after saving. This capability also covers speech input when configured.

See [Backend Composition](../agent-v2-backend-composition/spec.md) for how the standalone backend uses the configured model, tools, and knowledge during a run.

See [Agent V2 Skills](../agent-v2-skills/spec.md) for Skill package validation and runtime selection.

See [Agent V2 Composer](../agent-v2-composer/spec.md) and [Agent V2 Configuration Assets](../agent-v2-config-assets/spec.md) for product-side save and asset behavior.

## Requirements

### Requirement: Preserve Newer Edits During Publication

The editor SHALL preserve changes made after a publication begins as draft edits, rather than including them in that publication or discarding them. Saved Agent configuration SHALL be available when the editor is reopened.

#### Scenario: Edit while publication is pending

- **WHEN** an editor changes instructions while a publication request is pending
- **THEN** those changes remain draft edits and are not included in the in-flight publication

#### Scenario: Publication fails with newer edits pending

- **GIVEN** an editor makes further local changes while publication is pending
- **WHEN** the publication request fails
- **THEN** the editor reports the failure instead of showing publication success
- **AND** the newer edits remain in the editor and are eligible for autosave

### Requirement: Configure Call agents within a Workflow node

The Workflow editor SHALL show the published Call agents of a linked Agent read-only. A new inline Agent or a copy SHALL own its callable Agents and temporary Agent setting independently of the source.

#### Scenario: Inspect a linked Agent

- **GIVEN** a linked Agent has unpublished changes
- **WHEN** the editor opens the Agent from the node
- **THEN** the editor shows the published configuration and its callable Agents without controls to change them

#### Scenario: Edit a copy without changing its source

- **WHEN** an editor removes a callable Agent and changes the temporary Agent setting on a copy
- **THEN** reopening the node shows the saved settings and preserves existing prompt mentions
- **AND** the source Agent remains unchanged

#### Scenario: Mention a callable Agent in a Workflow

- **WHEN** the editor selects an Agent from the node's prompt suggestions
- **THEN** the prompt contains the mention and the node includes the callable Agent once

### Requirement: Recover from a failed Agent detail request

The editor SHALL distinguish a transient detail request failure from an unavailable Agent or an explicit access denial.

#### Scenario: Retry loading a configured Agent

- **GIVEN** loading a configured Dify or external Agent fails temporarily
- **WHEN** the user retries after service recovers
- **THEN** the same dialog shows the published Agent Card without changing the configuration

#### Scenario: Access to an Agent Card is denied

- **WHEN** the editor receives an explicit access denial for a configured Agent Card
- **THEN** the dialog indicates the lack of access without offering a network retry

### Requirement: Warn about disabled Agents in the prompt

The prompt editor SHALL give a disabled external Agent reference the same warning appearance as a reference missing from Call agents, with an explanation specific to its disabled state.

#### Scenario: Warn about a disabled external Agent in the prompt

- **GIVEN** the prompt references an external Agent that remains in Call agents
- **WHEN** the editor learns that the Agent is disabled
- **THEN** the reference shows a warning and hovering over it explains that the Agent is disabled
- **AND** the warning clears when the Agent becomes available again without changing the prompt

### Requirement: Identify invalid Agent references on publication

The editor SHALL check prompt references before submitting a publication. If an Agent is missing from Call agents or an external Agent is disabled, the editor SHALL stop publication and show one notice with each affected Agent’s available name and reason. When the editor cannot confirm the current state, it SHALL allow the publication check to proceed and report the same failures if publication is rejected.

#### Scenario: Publish with a prompt reference removed from Call agents

- **GIVEN** a prompt still mentions an Agent removed from Call agents
- **WHEN** the editor tries to publish
- **THEN** the failure notice identifies the Agent by its prompt label and says it is missing from Call agents

#### Scenario: Publish with a disabled external Agent

- **GIVEN** an external Agent referenced by the prompt has been disabled
- **WHEN** the editor tries to publish
- **THEN** the failure notice identifies the external Agent and says it is disabled

### Requirement: Authorize Agent speech input before accessing runtime state

Agent speech input SHALL use an existing runtime application and SHALL NOT create or rebind one. When resource permissions apply, running audio requires the Agent's run permission.

#### Scenario: EE - Agent speech input rejects unauthorized callers without provisioning

- **GIVEN** a workflow Agent without a runtime application and an editor without Agent run permission
- **WHEN** the editor requests transcription
- **THEN** access is denied without creating an application or invoking the model

#### Scenario: EE - Revoked run permission blocks Agent audio

- **GIVEN** an editor has started a transcription or speech preview
- **WHEN** the editor loses Agent run permission before execution
- **THEN** the model is not invoked

#### Scenario: Invalid Agent speech data stays private

- **WHEN** a caller submits an invalid draft type or the stored Agent configuration cannot be decoded
- **THEN** the response identifies the invalid request field or reports an unavailable application
- **AND** the response excludes submitted values and stored configuration details

### Requirement: Model-aware image upload settings

When image uploads are enabled in Agent V2 Chat Features, the system SHALL indicate when the configured model is known not to support vision. For a vision-capable model, the system SHALL expose high and low image resolution choices and preserve the selected resolution across reopening and loading the saved configuration. This configuration SHALL retain other attachment settings and SHALL remain read-only while viewing a read-only configuration.

#### Scenario: Configure a vision-capable model

- **GIVEN** image uploads are enabled and the configured model supports vision
- **WHEN** the author changes image resolution and reopens the saved configuration
- **THEN** the selected resolution is restored and other attachment settings are preserved

#### Scenario: Switch away from an incompatible model

- **GIVEN** image uploads are enabled and the configured model is known not to support vision
- **WHEN** the author opens Chat Features
- **THEN** an image-specific compatibility advisory is displayed without disabling generic uploads
- **WHEN** the author switches to a vision-capable model
- **THEN** the advisory is replaced with resolution choices

#### Scenario: Unavailable model metadata

- **WHEN** image uploads are enabled but the configured model's metadata is unavailable
- **THEN** the system does not claim that the model lacks vision support

#### Scenario: Document-only uploads

- **WHEN** only document uploads are enabled
- **THEN** generic file uploads remain available without image compatibility warnings or resolution controls

#### Scenario: Workspace default model

- **GIVEN** the Agent has no explicit model and image uploads are enabled
- **WHEN** a workspace default model is available
- **THEN** image settings reflect that model's vision capability

#### Scenario: Read-only image configuration

- **WHEN** an author views a read-only configuration with a saved image resolution
- **THEN** that resolution is displayed without allowing changes to the editable draft

#### Scenario: Unset image resolution

- **WHEN** image uploads are enabled for a vision-capable model without a saved resolution
- **THEN** the control displays the low resolution used by the preview default

## Verification References

- [Editor synchronization tests](../../../web/features/agent-v2/agent-editor/__tests__/use-agent-configure-sync.spec.tsx) cover autosave after publication success and failure. For a concurrent save that has already reached the server, see the publication conflict in [Lifecycle](../agent-v2-lifecycle/spec.md).
