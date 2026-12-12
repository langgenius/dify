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

#### Executable Scenarios

```gherkin
@agent-v2 @authenticated @build
Feature: Agent v2 build draft
  @core
  Scenario: Build chat is blocked until a model is configured
    Given I am signed in as the default E2E admin
    And an Agent v2 test agent has been created via API
    And the Agent v2 composer draft uses the normal E2E prompt
    When I open the Agent v2 configure page
    And I try to generate an Agent v2 Build draft without a model
    Then Agent v2 Build chat should be blocked until a model is configured
    And the Agent v2 Build draft should not be checked out

  @external-model @agent-backend-runtime @agent-decision-model
  Scenario: Generating a Build note draft leaves the normal Agent configuration unchanged
    Given I am signed in as the default E2E admin
    And the Agent Builder agent-decision chat model is available
    And the Agent v2 runtime backend is available
    And a runnable Agent v2 test agent using the agent-decision model has been created via API
    When I open the Agent v2 configure page
    And I generate an Agent v2 Build draft from the fixed instruction
    Then I should see the Agent v2 Build draft pending changes
    And I should see the Agent v2 Build mode confirmation state
    And the Agent v2 Build draft should include the generated build note
    And I should see the generated Agent v2 build note in Configure
    And the normal Agent v2 draft should still use the normal E2E prompt
    And the normal Agent v2 draft should not include the generated build note

  @core
  Scenario: Discarding a Build draft keeps the original Agent configuration
    Given I am signed in as the default E2E admin
    And an Agent v2 test agent has been created via API
    And the Agent v2 composer draft uses the normal E2E prompt
    And an Agent v2 Build draft uses the updated E2E prompt
    When I open the Agent v2 configure page
    Then I should see the Agent v2 Build draft pending changes
    And I should see the updated E2E prompt in the Agent v2 prompt editor
    And the normal Agent v2 draft should still use the normal E2E prompt
    When I discard the Agent v2 Build draft
    Then I should see the normal E2E prompt in the Agent v2 prompt editor
    And the Agent v2 Build draft should no longer be active
    When I refresh the current page
    Then I should see the normal E2E prompt in the Agent v2 prompt editor
    And the Agent v2 Build draft should no longer be active

  @core @skill-fixture
  Scenario: Discarding a Build draft does not apply supported configuration changes
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    And an Agent v2 Build draft adds the supported E2E files, skills, and env
    When I open the Agent v2 configure page
    Then I should see the Agent v2 Build draft pending changes
    And I should see the small Agent v2 file in the Files section
    And the normal Agent v2 draft should still use the normal E2E prompt
    When I discard the Agent v2 Build draft
    Then the Agent v2 draft should not include the supported Build draft config
    And the Agent v2 Build draft should no longer be active
    When I refresh the current page
    Then I should see the normal E2E prompt in the Agent v2 prompt editor
    And I should not see the small Agent v2 file in the Files section
    And I should not see the e2e-summary-skill Skill in the Skills section
    And I should not see the supported E2E environment variable in Advanced Settings

  @external-model @agent-backend-runtime @stable-model
  Scenario: Applying a pending Build draft updates the normal Agent configuration
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And the Agent v2 runtime backend is available
    And a runnable Agent v2 test agent has been created via API
    And an Agent v2 Build draft uses the updated E2E prompt with the stable E2E model
    When I open the Agent v2 configure page
    Then I should see the Agent v2 Build draft pending changes
    And I should see the updated E2E prompt in the Agent v2 prompt editor
    And the normal Agent v2 draft should still use the normal E2E prompt
    When I apply the Agent v2 Build draft
    Then I should see the updated E2E prompt in the Agent v2 prompt editor
    And the normal Agent v2 draft should use the updated E2E prompt
    And the Agent v2 Build draft should no longer be active
    When I refresh the current page
    Then I should see the updated E2E prompt in the Agent v2 prompt editor
    And the Agent v2 Build draft should no longer be active

  @core @external-model @stable-model @skill-fixture
  Scenario: Applying a Build draft updates configuration without duplicating an existing Skill
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And a basic configured Agent v2 test agent has been created via API
    And an Agent v2 Build draft adds supported E2E files and env while retaining the existing Skill
    When I open the Agent v2 configure page
    Then I should see the Agent v2 Build draft pending changes
    And I should see the updated E2E prompt in the Agent v2 prompt editor
    And I should see one e2e-summary-skill Skill in the Skills section
    And the normal Agent v2 draft should still use the normal E2E prompt
    And the Agent v2 draft should include one e2e-summary-skill Skill
    When I apply the Agent v2 Build draft
    Then the Agent v2 draft should include the supported Build draft config
    And the Agent v2 draft should include one e2e-summary-skill Skill
    When I refresh the current page
    Then I should see the updated E2E prompt in the Agent v2 prompt editor
    And I should see the small Agent v2 file in the Files section
    And I should see one e2e-summary-skill Skill in the Skills section
    And the Agent v2 draft should include one e2e-summary-skill Skill
    And I should see the supported E2E environment variable in Advanced Settings
    And the Agent v2 Build draft should no longer be active

  @core
  Scenario: Pending Build draft remains protected after leaving Configure
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    And an Agent v2 Build draft uses the updated E2E prompt
    When I open the Agent v2 configure page
    Then I should see the Agent v2 Build draft pending changes
    And I should see the updated E2E prompt in the Agent v2 prompt editor
    And the normal Agent v2 draft should still use the normal E2E prompt
    When I switch to the Agent v2 Access Point section
    And I switch to the Agent v2 Configure section
    Then I should see the Agent v2 Build draft pending changes
    And I should see the updated E2E prompt in the Agent v2 prompt editor
    And the normal Agent v2 draft should still use the normal E2E prompt
```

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

#### Executable Scenarios

```gherkin
@agent-v2 @authenticated @publish
Feature: Agent v2 publish
  Background:
    Given I am signed in as the default E2E admin

  @core @prepared @stable-model
  Scenario: Publish a configured Agent v2 draft
    Given the Agent Builder stable chat model is available
    And a runnable Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I publish the Agent v2 draft
    Then the Agent v2 first publication should succeed

  @core @prepared @stable-model
  Scenario: Publish guidance opens Agent v2 access methods
    Given the Agent Builder stable chat model is available
    And a runnable Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I publish the Agent v2 draft
    And I follow the access methods link in the Agent v2 publish guidance
    Then the Agent v2 Access Point should open

  @core @prepared @stable-model @published-web-app
  Scenario: Publish guidance opens the Agent v2 Web app
    Given the Agent Builder stable chat model is available
    And a runnable Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I publish the Agent v2 draft
    And I follow the Web app link in the Agent v2 publish guidance
    Then the Agent v2 Web app should open in a new tab

  @core @prepared @stable-model
  Scenario: Editing a published Agent v2 enables Publish update
    Given the Agent Builder stable chat model is available
    And a runnable Agent v2 test agent has been created via API
    And the Agent v2 draft has been published via API
    When I open the Agent v2 configure page
    And I fill the Agent v2 prompt editor with the updated E2E prompt
    Then the Agent v2 Publish update action should be available

  @core @prepared @stable-model
  Scenario: Publishing Agent v2 draft changes shows update guidance
    Given the Agent Builder stable chat model is available
    And a runnable Agent v2 test agent has been created via API
    And the Agent v2 draft has been published via API
    When I open the Agent v2 configure page
    And I fill the Agent v2 prompt editor with the updated E2E prompt
    And I publish the Agent v2 draft
    Then the Agent v2 update publication should succeed

  @core @prepared @stable-model
  Scenario: Viewing a published Agent v2 version is read-only
    Given the Agent Builder stable chat model is available
    And an Agent v2 has original and updated published prompts
    When I view the original Agent v2 published version in version history
    Then the original Agent v2 version should be view-only

  @web-app-runtime @external-model @agent-backend-runtime @published-web-app @stable-model
  Scenario: Published Agent v2 answers through Web app
    Given the Agent Builder stable chat model is available
    And the Agent v2 runtime backend is available
    And a runnable Agent v2 test agent has been created via API
    And the Agent v2 draft has been published via API
    When I open the Agent v2 Web app URL
    And I send an E2E message in the Agent v2 Web app
    Then the Agent v2 Web app response should include the normal E2E marker

  @web-app-runtime @external-model @agent-backend-runtime @published-web-app @stable-model
  Scenario: Published Web app remains isolated from unpublished Agent v2 draft edits
    Given the Agent Builder stable chat model is available
    And the Agent v2 runtime backend is available
    And a runnable Agent v2 test agent has been created via API
    And the Agent v2 draft has been published via API
    And the Agent v2 draft has unpublished updated prompt changes
    When I open the Agent v2 Web app URL
    And I send an E2E message in the Agent v2 Web app
    Then the Agent v2 Web app response should include the normal E2E marker
    And the Agent v2 Web app response should not include the updated E2E marker

  @web-app-runtime @external-model @agent-backend-runtime @published-web-app @stable-model
  Scenario: Published Web app uses the latest Agent v2 published configuration
    Given the Agent Builder stable chat model is available
    And the Agent v2 runtime backend is available
    And an Agent v2 has original and updated published prompts
    When I open the Agent v2 Web app URL
    And I send an E2E message in the Agent v2 Web app
    Then the Agent v2 Web app response should include the updated E2E marker
```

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

#### Executable Scenarios

```gherkin
@agent-v2 @authenticated @agent-create @core
Feature: Agent v2 Roster creation
  Scenario: Create an Agent from the Agent Roster
    Given I am signed in as the default E2E admin
    When I create an Agent v2 test agent from the Agent Roster
    Then the created Agent v2 should open in Configure
    And I should see the Agent v2 configure workspace
```

```gherkin
@agent-v2 @authenticated @core @agent-lifecycle
Feature: Agent v2 roster lifecycle
  Scenario: Editing a copy of a published Agent leaves the source configuration unchanged
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    And the Agent v2 draft has been published via API
    When I duplicate the configured Agent v2 from the Agent Roster
    And I open the Agent v2 configure page
    Then the copied Agent v2 should start with an unpublished configuration
    And I should see the normal E2E prompt in the Agent v2 prompt editor
    When I fill the Agent v2 prompt editor with the updated E2E prompt
    Then the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the updated E2E prompt in the Agent v2 prompt editor
    And the normal Agent v2 draft should use the updated E2E prompt
    When I reopen the original Agent v2 configuration
    Then I should see the normal E2E prompt in the Agent v2 prompt editor
    And the original Agent v2 draft should remain unchanged

  Scenario: Deleting an Agent removes it from the refreshed roster
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I delete the configured Agent v2 from the Agent Roster
    Then the deleted Agent v2 should stay absent after refreshing the roster
```

## Verification References

- [Build draft API tests](../../../api/tests/unit_tests/controllers/console/agent/test_agent_build_session.py) cover account-scoped reads, forced checkout, and a concurrent save during apply.
- [Version API tests](../../../api/tests/unit_tests/controllers/console/agent/test_agent_versions.py) cover authorization, version ownership, and restoration without activation. [Version panel tests](../../../web/features/agent-v2/agent-editor/preview/__tests__/versions-panel.spec.tsx) cover the confirmation, draft refresh, and failed pre-restore save.
- [Console Agent API tests](../../../api/tests/unit_tests/controllers/console/agent/test_api_access.py) cover the server-side publication conflict. This is distinct from the editor retaining newer local edits in [Authoring](../agent-v2-authoring/spec.md).
