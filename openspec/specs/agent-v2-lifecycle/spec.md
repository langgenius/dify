# Agent V2 Lifecycle

## Purpose

Define how workspace members edit, publish, and restore the configuration of an Agent V2 app. This capability distinguishes personal build drafts, the shared draft, and the active configuration snapshot.

## Terminology

- **Personal Build Draft**: Editable configuration scoped to one account, Agent, and workspace.
- **Shared Draft**: The Agent's editable configuration shared by authorized editors. Also called the normal draft.
- **Configuration Snapshot**: An immutable version of an Agent's configuration.
- **Active Snapshot**: The Configuration Snapshot designated as active for an Agent. It can differ from the Shared Draft.

## Requirements

### Requirement: Personal Build Draft Isolation

The system SHALL scope a personal build draft to its workspace, Agent, and account. A missing personal draft SHALL NOT cause the build-draft read operation to return another account's draft or the shared draft.

#### Scenario: Read a missing personal build draft

- **WHEN** an authorized editor reads their build draft and only another account has a build draft for the Agent
- **THEN** the system reports that the editor's draft was not found

#### Scenario: Check out the shared draft

- **WHEN** an authorized editor checks out the shared draft and does not yet have a personal build draft
- **THEN** the system creates a personal build draft for that editor from the shared configuration

#### Scenario: Preserve personal edits on ordinary checkout

- **WHEN** an authorized editor checks out the shared draft while a personal build draft exists and does not request a forced checkout
- **THEN** the system returns the existing personal draft without replacing its edits

#### Scenario: Explicitly replace the caller's personal draft

- **GIVEN** the caller already has a personal build draft
- **WHEN** the caller explicitly forces checkout of the shared draft and checkout succeeds
- **THEN** the caller's personal draft reflects the shared configuration instead of the prior personal edits

### Requirement: Apply a Personal Build Draft

The system SHALL apply a valid personal build draft to the Agent's shared draft without publishing it. A successful apply SHALL consume the caller's personal build draft without consuming other accounts' drafts.

#### Scenario: Apply after a previous publication

- **WHEN** an authorized editor successfully applies their personal build draft to an Agent with an active published snapshot
- **THEN** the shared draft reflects the applied configuration
- **AND** the active snapshot remains unchanged
- **AND** other accounts' personal build drafts remain available

#### Scenario: Reject a stale apply

- **WHEN** the personal build draft changes after apply starts but before the system commits it
- **THEN** the system returns `409 agent_version_conflict_error` without replacing the shared draft
- **AND** the newer personal edits are retained

### Requirement: Publish the Shared Draft

The system SHALL publish from the shared draft, not from a personal build draft, and SHALL make the resulting configuration snapshot active on successful publication.

#### Scenario: Publish while a personal draft has different edits

- **WHEN** an authorized editor publishes an Agent with a valid shared draft and a personal build draft containing different edits
- **THEN** the system creates a version from the shared configuration and makes it the active snapshot

#### Scenario: Reject publication when a concurrent shared save wins

- **WHEN** a concurrent save changes the shared draft after the server has read it for publication and before that publication commits
- **THEN** publication returns `409 agent_version_conflict_error` without activating a new snapshot
- **AND** the newer shared draft is retained

### Requirement: Restore a Visible Version to the Shared Draft

The system SHALL allow an authorized editor in an eligible workspace to restore a visible version belonging to the Agent to its shared draft. Restoration SHALL NOT switch the active snapshot.

#### Scenario: Restore an older version without changing the active snapshot

- **GIVEN** an Agent has an earlier published version and a newer active published snapshot
- **WHEN** an authorized editor restores the earlier version to the shared draft
- **THEN** the shared draft reflects the earlier version as unpublished changes
- **AND** the newer published snapshot remains active

#### Scenario: Restore a version belonging to a different Agent

- **WHEN** an editor requests restoration using a version identifier belonging to another Agent
- **THEN** the system rejects the request without changing the target Agent's shared draft

### Requirement: Confirm and Reconcile Version Restoration in the Editor

The editor SHALL show a selected historical version read-only and SHALL require confirmation before restoring it. After a successful restore the editor SHALL load the refreshed shared draft before returning to editable mode. If the draft differs from the active snapshot, the editor SHALL show that changes are unpublished.

#### Scenario: Saving pending editor changes blocks restoration

- **GIVEN** an editor has opened the confirmation for a historical version and the editor must save pending changes before restoring
- **WHEN** the editor confirms and the pending save fails
- **THEN** the editor does not send the restore request, keeps the confirmation open, and does not switch to the restored draft

### Requirement: Manage Roster Agent Identity

Authorized editors SHALL be able to create, copy, and delete Roster Agents. A copy SHALL have its own identity so editing it does not change the source Agent.

#### Scenario: Create a Roster Agent without edit access

- **WHEN** a workspace member without permission to create Agents requests creation
- **THEN** the system rejects the request without adding a Roster Agent

### Requirement: Report Roster Agent availability in the Agent list

The Agent list SHALL report each visible Agent's own status independently of its backing App and publication state. If a listed App has no resolvable Agent identity, its Agent status SHALL be unknown rather than inferred from the App.

#### Scenario: List a disabled Agent with an available backing App

- **GIVEN** a published, quota-disabled Agent and an active draft Agent whose backing Apps are both available
- **WHEN** an authorized member lists the Agents
- **THEN** both remain visible with their respective disabled and active statuses and unchanged publication counts

#### Scenario: Preserve an unresolved list entry

- **WHEN** an existing list entry has no resolvable Agent identity
- **THEN** the entry remains in the page with an unknown Agent status

### Requirement: Replace one released Cloud Apps slot

In Cloud, deleting an available ordinary App or native Roster Agent SHALL transfer its slot to the highest-ranked eligible disabled resource, if any. External A2A Agents neither release nor receive slots. Deletion and restoration SHALL succeed or fail together and serialize with plan adjustments. Restoration SHALL preserve permissions, publication, configuration, credentials and edit time.

#### Scenario: Restore across resource kinds

- **GIVEN** a disabled ordinary App and a more recently run disabled native Roster Agent without a backing App
- **WHEN** an available App is deleted
- **THEN** only the Roster Agent becomes available

#### Scenario: Release only one slot

- **GIVEN** a workspace already below its limit with multiple disabled resources
- **WHEN** an active Roster Agent is deleted
- **THEN** at most one candidate returns, ordered by most recent run (never run last), latest edit, latest creation, ascending ID and finally resource kind

#### Scenario: Do not replace an ineligible deletion

- **WHEN** a disabled or exempt resource is deleted
- **THEN** no resource is restored

#### Scenario: Transfer a slot without a new admission check

- **GIVEN** a plan upgrade has restored some resources and one eligible disabled resource remains
- **WHEN** a user deletes an available App while subscription information is unavailable
- **THEN** the remaining candidate becomes available and the workspace keeps its post-upgrade available count

#### Scenario: Restoration fails

- **WHEN** a selected resource cannot be restored
- **THEN** the deletion is not committed and no other resource changes availability

## Verification References

- [Build draft API tests](../../../api/tests/unit_tests/controllers/console/agent/test_agent_build_session.py) cover account-scoped reads, forced checkout, and a concurrent save during apply.
- [Version API tests](../../../api/tests/unit_tests/controllers/console/agent/test_agent_versions.py) cover authorization, version ownership, and restoration without activation. [Version panel tests](../../../web/features/agent-v2/agent-editor/preview/__tests__/versions-panel.spec.tsx) cover the confirmation, draft refresh, and failed pre-restore save.
- [Console Agent API tests](../../../api/tests/unit_tests/controllers/console/agent/test_api_access.py) cover the server-side publication conflict. This is distinct from the editor retaining newer local edits in [Authoring](../agent-v2-authoring/spec.md).
