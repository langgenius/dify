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

### Requirement: Apply a Personal Build Draft

The system SHALL apply a valid personal build draft to the Agent's shared draft without publishing it. A successful apply SHALL consume the caller's personal build draft without consuming other accounts' drafts.

#### Scenario: Apply after a previous publication

- **WHEN** an authorized editor successfully applies their personal build draft to an Agent with an active published snapshot
- **THEN** the shared draft reflects the applied configuration
- **AND** the active snapshot remains unchanged
- **AND** other accounts' personal build drafts remain available

#### Scenario: Reject a stale apply

- **WHEN** the personal build draft changes after apply starts but before the system commits it
- **THEN** the system rejects the stale apply without replacing the shared draft

### Requirement: Publish the Shared Draft

The system SHALL publish from the shared draft, not from a personal build draft, and SHALL make the resulting configuration snapshot active on successful publication.

#### Scenario: Publish while a personal draft has different edits

- **WHEN** an authorized editor publishes an Agent with a valid shared draft and a personal build draft containing different edits
- **THEN** the system creates a version from the shared configuration and makes it the active snapshot

### Requirement: Restore a Visible Version to the Shared Draft

The system SHALL allow an authorized editor in an eligible workspace to restore a visible version belonging to the Agent to its shared draft. Restoration SHALL NOT switch the active snapshot.

#### Executable Scenario

```gherkin
@agent-v2 @authenticated @publish
Feature: Agent V2 version restoration
  Rule: Restoring an older version updates the shared draft without changing the active snapshot
    @core @prepared @stable-model @agent-v2-restore-spec
    Scenario: Restore an older version and keep the newer snapshot active
      Given I am signed in as the default E2E admin
      And the Agent Builder stable chat model is available
      And an Agent v2 has original and updated published prompts
      When I view the original Agent v2 published version in version history
      And I restore the selected Agent v2 version
      Then the original Agent v2 configuration should be an unpublished draft
      And the newer Agent v2 published snapshot should remain active
```

#### Scenario: Restore a version belonging to a different Agent

- **WHEN** an editor requests restoration using a version identifier belonging to another Agent
- **THEN** the system rejects the request without changing the target Agent's shared draft
