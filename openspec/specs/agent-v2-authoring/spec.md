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

#### Executable Scenarios

```gherkin
@agent-v2 @authenticated @infra
Feature: Agent v2 configure entry
  Scenario: Open the configure page for an Agent v2 test agent
    Given I am signed in as the default E2E admin
    And an Agent v2 test agent has been created via API
    And a minimal Agent v2 composer draft has been synced
    When I open the Agent v2 configure page
    Then I should be on the Agent v2 configure page
    And I should see the Agent v2 configure workspace
```

```gherkin
@agent-v2 @authenticated @core
Feature: Agent v2 configure persistence
  @prepared @configure-persistence
  Scenario: A new Agent shows the workspace default model in Configure
    Given I am signed in as the default E2E admin
    And the workspace default chat model is configured
    And an Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    Then I should see the workspace default chat model in the Agent v2 model selector

  @prepared @configure-persistence @agent-decision-model
  Scenario: Selecting a compatible model in Configure persists after refresh
    Given I am signed in as the default E2E admin
    And the Agent Builder agent-decision chat model is available
    And an Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I select the agent-decision E2E model in the Agent v2 model selector
    Then I should see the agent-decision E2E model in the Agent v2 model selector
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the agent-decision E2E model in the Agent v2 model selector

  @prepared @configure-persistence @stable-model
  Scenario: Persisted Agent v2 instructions remain visible after refresh
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And a runnable Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I fill the Agent v2 prompt editor with the normal E2E prompt
    Then the normal Agent v2 draft should use the normal E2E prompt
    And the Agent v2 draft should use the stable E2E model
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the normal E2E prompt in the Agent v2 prompt editor
    And I should see the stable E2E model in the Agent v2 model selector
    And the Agent v2 draft should use the stable E2E model

  @configure-persistence
  Scenario: Leaving Configure immediately after editing preserves prompt changes
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I fill the Agent v2 prompt editor with the updated E2E prompt
    And I leave the Agent v2 configure page immediately after editing
    When I open the Agent v2 configure page from the Agent Roster
    Then I should see the updated E2E prompt in the Agent v2 prompt editor
    And the normal Agent v2 draft should use the updated E2E prompt

  @configure-persistence
  Scenario: Concurrent Agent v2 edits converge to one clear saved draft after refresh
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I open the same Agent v2 configure page in another tab
    And I save the Agent v2 prompt from the first configure tab
    And I save the Agent v2 prompt from the second configure tab
    When I refresh both Agent v2 configure tabs
    Then both Agent v2 configure tabs and the Agent v2 draft should show one saved concurrent prompt
```

```gherkin
@agent-v2 @authenticated @agent-edit
Feature: Agent v2 Agent Edit page
  @core @prepared @stable-model @full-config-agent
  Scenario: Saved orchestration sections are visible on the Agent Edit page
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And the Agent Builder preseeded Agent "E2E New Agent Builder Full Config" is available
    And the Agent Builder preseeded Agent "E2E New Agent Builder Full Config" includes the core fixture configuration
    When I open the preseeded Agent v2 configure page for "E2E New Agent Builder Full Config" from the Agent Roster
    Then I should see the Agent v2 full-config fixture sections

  @core @prepared @stable-model @full-config-agent
  Scenario: Duplicated Agent inherits configuration without changing the original Agent
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And the Agent Builder preseeded Agent "E2E New Agent Builder Full Config" is available
    And the Agent Builder preseeded Agent "E2E New Agent Builder Full Config" includes the core fixture configuration
    And the preseeded Agent v2 "E2E New Agent Builder Full Config" has been published via API
    When I duplicate the preseeded Agent v2 "E2E New Agent Builder Full Config" from the Agent Roster
    Then the duplicated Agent v2 should inherit the full-config fixture from "E2E New Agent Builder Full Config" without inheriting its publication state
    When I open the Agent v2 configure page
    And I fill the Agent v2 prompt editor with the updated E2E prompt
    Then the Agent v2 configuration should be saved automatically
    And the normal Agent v2 draft should use the updated E2E prompt
    And the preseeded Agent v2 "E2E New Agent Builder Full Config" should still use the normal E2E prompt

  @core @prepared @tool-states-agent
  Scenario: Tool states are visible on the Agent Edit page
    Given I am signed in as the default E2E admin
    And the Agent Builder preseeded Agent "E2E New Agent Builder Tool States" is available
    And the Agent Builder preseeded Agent "E2E New Agent Builder Tool States" includes the tool state fixture configuration
    When I open the preseeded Agent v2 configure page for "E2E New Agent Builder Tool States" from the Agent Roster
    Then I should see the Agent v2 tool state fixture tools

  @core @prepared @dual-retrieval-fixture
  Scenario: Dual Knowledge Retrieval settings are visible on the Agent Edit page
    Given I am signed in as the default E2E admin
    And the Agent Builder preseeded Agent "E2E Agent With Dual Retrieval" is available
    And the Agent Builder preseeded Agent "E2E Agent With Dual Retrieval" includes the dual retrieval fixture configuration
    When I open the preseeded Agent v2 configure page for "E2E Agent With Dual Retrieval" from the Agent Roster
    Then I should see the Agent v2 dual retrieval fixture settings

  @core @prepared @stable-model
  Scenario: Agent Edit opens the same Agent in Agents
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And a workflow app with an Agent v2 node has been created via API
    When I open the app from the app list
    And I open the Agent v2 workflow node panel
    And I open the Agent v2 workflow Agent details
    Then I should see the Agent v2 workflow Agent details for the created Agent
    When I open the Agent v2 workflow Agent in Agents
    Then the Agent v2 Agents page should open for the same workflow Agent
```

```gherkin
@agent-v2 @authenticated @advanced-settings
Feature: Agent v2 advanced settings
  @core
  Scenario: Advanced Settings exposes supported configuration entries
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    Then Agent v2 Advanced Settings should describe supported entries while collapsed
    When I expand Agent v2 Advanced Settings
    Then I should see the supported Agent v2 Advanced Settings entries
    When I collapse Agent v2 Advanced Settings
    Then Agent v2 Advanced Settings should describe supported entries while collapsed

  @core
  Scenario: Plain environment variables are saved and restored
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I add the plain Agent v2 environment variable from Advanced Settings
    Then the plain Agent v2 environment variable should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the plain Agent v2 environment variable in Advanced Settings

  @core
  Scenario: Valid environment imports are saved and restored
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I import the valid Agent v2 environment file from Advanced Settings
    Then the valid Agent v2 environment import should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the Agent v2 environment variables from the valid import in Advanced Settings

  @core
  Scenario: Deleted environment variables are removed after refresh
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I add the plain Agent v2 environment variable from Advanced Settings
    And I add the secondary plain Agent v2 environment variable from Advanced Settings
    Then the Agent v2 environment variables for deletion should be saved in the Agent v2 draft
    When I delete the plain Agent v2 environment variable from Advanced Settings
    Then the plain Agent v2 environment variable should be removed from the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should not see the deleted Agent v2 environment variable in Advanced Settings

  @core
  Scenario: Invalid environment imports report skipped lines and keep existing variables
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I add the plain Agent v2 environment variable from Advanced Settings
    Then the plain Agent v2 environment variable should be saved in the Agent v2 draft
    When I import the invalid Agent v2 environment file from Advanced Settings
    Then the invalid Agent v2 environment import should report skipped lines
    And the Agent v2 environment variables from the invalid import should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the Agent v2 environment variables from the invalid import in Advanced Settings
```

```gherkin
@agent-v2 @authenticated @files
Feature: Agent v2 files
  @core
  Scenario: Uploading a small file keeps it in the Agent configuration
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I upload the small Agent v2 file from the Files section
    Then I should see the small Agent v2 file in the Files section
    And the small Agent v2 file should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the small Agent v2 file in the Files section

  @core
  Scenario: Uploading an empty file keeps a zero-byte file in the Agent configuration
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I upload the empty Agent v2 file from the Files section
    Then I should see the empty Agent v2 file in the Files section
    And the empty Agent v2 file should be saved as a zero-byte file in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the empty Agent v2 file in the Files section

  @core
  Scenario: Uploading a special-name file keeps the filename readable
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I upload the special-name Agent v2 file from the Files section
    Then I should see the special-name Agent v2 file in the Files section
    And the special-name Agent v2 file should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the special-name Agent v2 file in the Files section

  @core @files-limits
  Scenario: Dropping multiple Agent v2 files uploads and preserves every file
    Given I am signed in as the default E2E admin
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I drop multiple Agent v2 files into the Files upload dialog
    Then the Agent v2 Files upload dialog should queue every dropped file
    When I upload the dropped Agent v2 files
    Then I should see the small Agent v2 file in the Files section
    And I should see the empty Agent v2 file in the Files section
    And the small Agent v2 file should be saved in the Agent v2 draft
    And the empty Agent v2 file should be saved as a zero-byte file in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the small Agent v2 file in the Files section
    And I should see the empty Agent v2 file in the Files section
```

```gherkin
@agent-v2 @authenticated @knowledge @knowledge-fixture
Feature: Agent v2 Knowledge Retrieval
  @core @prepared
  Scenario: Agent decide Knowledge Retrieval settings are saved and restored
    Given I am signed in as the default E2E admin
    And the Agent Builder preseeded dataset "E2E Agent Knowledge Base" is indexed and ready
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I add the Agent Builder knowledge base as an Agent decide Knowledge Retrieval
    Then the Agent v2 Agent decide Knowledge Retrieval should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the Agent v2 Agent decide Knowledge Retrieval settings

  @core @prepared
  Scenario: Custom query Knowledge Retrieval settings are saved and restored
    Given I am signed in as the default E2E admin
    And the Agent Builder preseeded dataset "E2E Agent Knowledge Base" is indexed and ready
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I add the Agent Builder knowledge base as a Custom query Knowledge Retrieval
    Then the Agent v2 Custom query Knowledge Retrieval should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the Agent v2 Custom query Knowledge Retrieval settings

  @service-api-runtime @external-model @agent-backend-runtime @agent-decision-model @backend-api-access
  Scenario: Agent decide Knowledge Retrieval answers through Backend service API
    Given I am signed in as the default E2E admin
    And the Agent Builder agent-decision chat model is available
    And the Agent v2 runtime backend is available
    And the Agent Builder preseeded dataset "E2E Agent Knowledge Base" is indexed and ready
    And a runnable Agent v2 test agent using the agent-decision model has been created via API
    When I open the Agent v2 configure page
    And I add the Agent Builder knowledge base as an Agent decide Knowledge Retrieval
    Then the Agent v2 Agent decide Knowledge Retrieval should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I publish the Agent v2 draft
    Then the Agent v2 first publication should succeed
    Given an Agent v2 Backend service API key has been created via API
    When I send the Agent v2 Backend service API knowledge request
    Then the Agent v2 Backend service API response should include the knowledge E2E marker

  @service-api-runtime @external-model @agent-backend-runtime @stable-model @backend-api-access
  Scenario: Custom query Knowledge Retrieval answers through Backend service API
    Given I am signed in as the default E2E admin
    And the Agent Builder stable chat model is available
    And the Agent v2 runtime backend is available
    And the Agent Builder preseeded dataset "E2E Agent Knowledge Base" is indexed and ready
    And a runnable Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I add the Agent Builder knowledge base as a Custom query Knowledge Retrieval
    Then the Agent v2 Custom query Knowledge Retrieval should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I publish the Agent v2 draft
    Then the Agent v2 first publication should succeed
    Given an Agent v2 Backend service API key has been created via API
    When I send the Agent v2 Backend service API knowledge request
    Then the Agent v2 Backend service API response should include the knowledge E2E marker

  @core @prepared
  Scenario: Removing Knowledge Retrieval clears the saved dataset reference
    Given I am signed in as the default E2E admin
    And the Agent Builder preseeded dataset "E2E Agent Knowledge Base" is indexed and ready
    And a knowledge-backed Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    Then I should see the Agent v2 Knowledge Retrieval "Retrieval 1"
    When I remove the Agent v2 Knowledge Retrieval "Retrieval 1"
    Then the Agent v2 configuration should be saved automatically
    And the Agent v2 draft should no longer reference the Agent Builder knowledge base
    And I should not see the Agent v2 Knowledge Retrieval "Retrieval 1"
    When I refresh the current page
    Then I should not see the Agent v2 Knowledge Retrieval "Retrieval 1"
    And the Agent v2 draft should no longer reference the Agent Builder knowledge base
```

```gherkin
@agent-v2 @authenticated @tools
Feature: Agent v2 tools
  @core @prepared @tool-fixture
  Scenario: JSON Replace tool is saved after adding it from the Tools selector
    Given I am signed in as the default E2E admin
    And the Agent Builder preseeded tool "JSON Process / JSON Replace" is available
    And a basic configured Agent v2 test agent has been created via API
    When I open the Agent v2 configure page
    And I add the Agent Builder JSON Replace tool from the Tools selector
    Then the Agent v2 JSON Replace tool should be saved in the Agent v2 draft
    And the Agent v2 configuration should be saved automatically
    When I refresh the current page
    Then I should see the Agent v2 JSON Replace tool in the Tools section

  @service-api-runtime @external-model @agent-backend-runtime @stable-model @tool-fixture
  Scenario: JSON Replace tool runtime returns the replacement marker
    Given I am signed in as the default E2E admin
    And the Agent v2 runtime backend is available
    And the Agent Builder stable chat model is available
    And the Agent Builder preseeded tool "JSON Process / JSON Replace" is available
    And a runnable Agent v2 test agent with the JSON Replace tool has been created via API
    When I open the Agent v2 configure page
    Then the Agent v2 JSON Replace tool should be saved in the Agent v2 draft
    When I publish the Agent v2 draft
    Then the Agent v2 first publication should succeed
    Given an Agent v2 Backend service API key has been created via API
    When I send the Agent v2 Backend service API JSON Replace request
    Then the Agent v2 Backend service API response should include the JSON Replace E2E marker
```

```gherkin
@agent-v2 @authenticated
Feature: Agent v2 speech-to-text
  @build @speech-to-text @microphone @external-model @speech-to-text-model
  Scenario: Recorded speech is transcribed into the current Agent input
    Given I am signed in as the default E2E admin
    And the workspace default speech-to-text model is active
    And an Agent v2 test agent with speech-to-text enabled has been created via API
    When I open the Agent v2 configure page
    And I start Agent v2 voice input
    And I stop Agent v2 voice input after the fixture speech has played
    Then the Agent v2 speech-to-text request should succeed
    And the transcribed fixture phrase "Purple elephant seven" should appear in the Agent v2 input
    And the Agent v2 input should regain focus after transcription
```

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
