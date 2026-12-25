# Agent V2 Authoring

## Purpose

Define how editors open and configure Agent V2, and how model, prompt, tools, knowledge, files, and advanced settings remain available after saving. This capability also covers speech input when configured.

See [Backend Composition](../agent-v2-backend-composition/spec.md) for how the standalone backend uses the configured model, tools, and knowledge during a run.

See [Agent V2 Skills](../agent-v2-skills/spec.md) for Skill package validation and runtime selection.

See [Agent V2 Composer](../agent-v2-composer/spec.md) and [Agent V2 Configuration Assets](../agent-v2-config-assets/spec.md) for product-side save and asset behavior.

## Requirements

### Requirement: Show each connected editor tab

The header SHALL count each connected tab separately, including tabs belonging to the same account. Only a focused tab SHALL share its current editing section, Prompt caret and selection. Each section SHALL show one avatar per other account active in that section and exclude all tabs of the viewer's account. Each group SHALL show up to three avatars. Larger groups SHALL show the first two avatars and a count of the remaining entries.

#### Scenario: One account edits in two tabs

- **GIVEN** an editor has the same Agent open in two connected tabs
- **WHEN** both tabs are active in the same section
- **THEN** the editor sees both tabs in the header and neither in that section
- **AND** another account sees the editor once in that section
- **WHEN** one tab disconnects
- **THEN** the header loses one avatar and the section still shows the editor to other accounts while the remaining tab is active there

#### Scenario: A collaborator has an uploaded profile picture

- **GIVEN** another editor has uploaded a profile picture
- **WHEN** the editor joins and edits a section
- **THEN** the viewer sees that picture in the header, the section and any expanded collaborator list
- **AND** if the picture is unavailable, the viewer sees the editor's initial without an error notification

#### Scenario: An editor switches away from a tab

- **WHEN** an editor switches away from the Agent tab
- **THEN** its header avatar stays online and other accounts no longer see that tab's caret or selection
- **AND** its section avatar disappears unless another tab of that account is active there
- **WHEN** the editor returns to the same field
- **THEN** its section avatar and any current Prompt caret or selection reappear

#### Scenario: More than three tabs share an avatar group

- **GIVEN** seven tabs are connected and four other accounts are active in the viewer's section
- **THEN** the header shows two avatars and `+5`, and the section shows two avatars and `+2`
- **WHEN** an editor opens the count in either group
- **THEN** the header lists every tab and the section lists each other active account once
- **WHEN** the group shrinks to three entries
- **THEN** all three avatars appear and the count disappears

### Requirement: Show other editors' Prompt selections

The shared Prompt editor SHALL show carets and selections from other accounts in each collaborator's cursor color. It SHALL suppress collaboration indicators from every tab of the viewer's account and leave the local selection and draft unchanged.

#### Scenario: Another tab selects Prompt text

- **WHEN** another account selects text in either direction, including across lines
- **THEN** the editor highlights the selected text and shows the collaborator's caret at the moving end
- **AND** the current tab keeps its own selection without showing carets or highlights from the same account's other tabs

#### Scenario: A collaborator clears a Prompt selection

- **WHEN** a collaborator collapses the selection to a caret
- **THEN** only the caret remains for that tab
- **WHEN** a tab leaves the Prompt or disconnects
- **THEN** its selection and caret disappear without affecting other tabs

### Requirement: Report shared draft save progress

The editor SHALL show pending local edits as syncing until the server confirms them. The saved time SHALL reflect the latest confirmed shared draft, including edits by other collaborators.

#### Scenario: Another edit arrives before a save completes

- **WHEN** an editor makes a second change while the first is syncing
- **THEN** confirming only the first change leaves the draft marked as syncing
- **AND** confirming the second change shows the saved time reported by the server

#### Scenario: A pending edit loses its connection

- **WHEN** an edit cannot sync because the connection is lost or the save fails
- **THEN** the editor marks the change as unsynced
- **AND** reconnecting alone does not mark the change as saved

#### Scenario: A collaborator saves the draft

- **GIVEN** an editor has no pending changes
- **WHEN** another collaborator saves the shared draft
- **THEN** the editor shows the new saved time without a reload
- **AND** a delayed older draft cannot replace that time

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

## Verification References

- [Editor synchronization tests](../../../web/features/agent-v2/agent-editor/__tests__/use-agent-configure-sync.spec.tsx) cover autosave after publication success and failure. For a concurrent save that has already reached the server, see the publication conflict in [Lifecycle](../agent-v2-lifecycle/spec.md).
