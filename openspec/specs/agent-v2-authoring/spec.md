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

## Verification References

- [Editor synchronization tests](../../../web/features/agent-v2/agent-editor/__tests__/use-agent-configure-sync.spec.tsx) cover autosave after publication success and failure. For a concurrent save that has already reached the server, see the publication conflict in [Lifecycle](../agent-v2-lifecycle/spec.md).
