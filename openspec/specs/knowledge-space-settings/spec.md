# Knowledge Space Settings

## Purpose

Define how members configure one Agent Knowledge Base: its basic information, who can access it, which external channels may read it, and the models and retrieval defaults it uses — including what a model change does to documents that are already indexed and how the product keeps model-dependent actions from starting before the models are ready. A member always knows which of their edits were saved, and a change made elsewhere is never silently overwritten.

This capability does not cover creation, the access model itself or deletion ([Knowledge Spaces](../knowledge-spaces/spec.md)), how personal agents connect ([Knowledge Agent Access](../knowledge-agent-access/spec.md)), how retrieval modes behave at query time ([Knowledge Retrieval](../knowledge-retrieval/spec.md)), or document processing and re-indexing of individual documents ([Knowledge Documents](../knowledge-documents/spec.md)).

## Requirements

### Requirement: Gate settings by permission

The Settings page SHALL be readable by every member who can read the knowledge base and SHALL enable each section only for members holding the permission that section requires. A member holding none of these permissions SHALL see the page as view-only. The API SHALL enforce the same permissions regardless of what the page shows.

#### Scenario: Permission required by each section

- **WHEN** a member opens Settings
- **THEN** basic information and retrieval settings are enabled only with the edit permission; visibility, members and access channels only with the access-configuration permission (changing visibility requires both); and the Danger zone is shown only with the delete permission

#### Scenario: Viewer opens Settings

- **GIVEN** a member who can only read and query the knowledge base
- **WHEN** the member opens Settings
- **THEN** the current values are shown, every control is disabled, the notice "View-only access — settings are read-only" is shown and there is no **Save changes** or **Cancel** action and no Danger zone

#### Scenario: Member who may only configure access

- **GIVEN** a member holding the access-configuration permission but not the edit permission
- **WHEN** the member changes the selected members and an access channel and saves
- **THEN** both changes are saved, while the name, description, visibility and retrieval controls stay disabled

#### Scenario: Editor tries to change access through the API

- **GIVEN** an editor without the access-configuration permission
- **WHEN** the editor sends a request that replaces members or changes an access channel
- **THEN** the request is refused as forbidden and access is unchanged

#### Scenario: Settings cannot be loaded

- **WHEN** loading the settings fails
- **THEN** the page shows a failure message with **Retry** and no editable form

### Requirement: Edit basic information

A member with the edit permission SHALL be able to change the name, description and emoji icon (including its background colour). The name SHALL be 1 to 40 characters after trimming and the description at most 2,000 characters. Uploading an image as the icon SHALL NOT be offered. A saved change SHALL be reflected on the knowledge base card in every list.

#### Scenario: Empty name

- **WHEN** a member clears the name and leaves the field
- **THEN** "Agent Knowledge Base name is required." is shown and **Save changes** is disabled

#### Scenario: Name at the length limit

- **GIVEN** a name of 40 characters
- **WHEN** the member types another character
- **THEN** the name field does not accept a 41st character, and a counter is shown because the name is within 10% of the limit

#### Scenario: Description of 2,001 characters

- **WHEN** a member enters a 2,001-character description
- **THEN** the field shows a length error and the change cannot be saved; shortening it to 2,000 characters makes it savable

#### Scenario: Only the description changes

- **WHEN** a member changes only the description and saves
- **THEN** the description is updated and the name and icon are not rewritten

### Requirement: Control visibility and members

A member with the access-configuration permission SHALL be able to set visibility to only the owner, all team members, or selected members, and to choose the selected members. Selected-member visibility SHALL require at least one member other than the owner; the owner SHALL never appear as a selectable member and always keeps access. Newly selected members SHALL receive read-only (viewer) access and members who already hold a role SHALL keep it.

#### Scenario: Selected members with nobody selected

- **WHEN** a member sets visibility to selected members and removes every member
- **THEN** "Select at least one team member." is shown and **Save changes** is disabled

#### Scenario: A member is added beside an existing editor

- **GIVEN** a knowledge base whose selected members include an editor
- **WHEN** an access manager selects one more member and saves
- **THEN** the new member becomes a viewer and the editor remains an editor

### Requirement: Accept only workspace members

A request that replaces the members of a knowledge base SHALL accept only current workspace members and SHALL limit the number of members in one request.

#### Scenario: A non-member account is submitted

- **WHEN** a request replaces members with an account that does not belong to the workspace
- **THEN** the request is rejected and the existing members are unchanged

#### Scenario: Too many members in one request

- **WHEN** a request replaces members with more than 1,000 accounts
- **THEN** the request is rejected and the existing members are unchanged

### Requirement: Revoke access when it is narrowed

Removing a member, lowering a member's role, or narrowing visibility SHALL take effect for that member's next request and SHALL also end access already handed out to their interactive sessions. Switching to "only me" SHALL keep the member selection for later without granting those members access.

#### Scenario: A member is removed

- **GIVEN** a knowledge base visible to selected members
- **WHEN** an access manager removes one member and saves
- **THEN** that member no longer sees the knowledge base in the list and receives "not found" when opening it

#### Scenario: A member's role is lowered

- **GIVEN** an editor of the knowledge base with an open interactive session
- **WHEN** an access manager lowers that member to viewer
- **THEN** the member's next write request is refused, including from the session that was already open

#### Scenario: Visibility is narrowed to the owner and widened again

- **GIVEN** a knowledge base visible to selected members A and B
- **WHEN** visibility is changed to "only me" and later back to selected members
- **THEN** A and B lose access in between and are still selected afterwards

### Requirement: Control external access channels

A member with the access-configuration permission SHALL be able to turn three channels on or off independently: **API access**, **Workflow access** and **Personal agents**. API access SHALL read as on when either of its two underlying channels is enabled, and switching it SHALL set both. Changing one channel SHALL NOT change the others. Turning a channel off SHALL end access already granted through that channel; turning Personal agents off SHALL only affect personal agents.

#### Scenario: What each channel admits

- **WHEN** a channel is turned on
- **THEN** API access admits the Service API and agent access through apps, Workflow access admits published workflows and workflow debugging, and Personal agents admits members' own agents reading the knowledge base with the member's permissions (see [Knowledge Agent Access](../knowledge-agent-access/spec.md))

#### Scenario: API access is turned off

- **GIVEN** API access and Workflow access are both on
- **WHEN** an access manager turns API access off and saves
- **THEN** Service API requests for this knowledge base are refused, the API Access indicator shows **Inactive**, and Workflow access stays on

#### Scenario: Partially enabled API access

- **GIVEN** only one of the two channels behind API access is enabled
- **WHEN** an access manager opens Settings
- **THEN** API access is shown as on, and turning it off disables both

#### Scenario: Personal agents are turned off

- **GIVEN** all three channels are on
- **WHEN** an access manager turns Personal agents off and saves
- **THEN** personal agents can no longer read the knowledge base, and API access and Workflow access are unchanged

#### Scenario: Saving a channel change fails

- **WHEN** saving a changed channel fails
- **THEN** an error is shown, the switch keeps the member's intended position as an unsaved edit, and the stored setting is unchanged

### Requirement: Configure the models

A member with the edit permission SHALL be able to choose the **System reasoning model**, the **Embedding model** and the **Rerank model**. All three models SHALL be required; a missing one SHALL be marked on its field and SHALL block saving a change to these settings. A rerank model is mandatory, so rerank SHALL always be saved as enabled.

#### Scenario: Rerank model is missing

- **GIVEN** a knowledge base whose settings contain no rerank model
- **WHEN** a member changes the retrieval depth and tries to save
- **THEN** "Select a rerank model." is shown and the change cannot be saved until a rerank model is chosen

### Requirement: Configure retrieval defaults

A member with the edit permission SHALL be able to set the default **Retrieval depth**, **Top K** and an optional **Score threshold**, each within its supported range. These values SHALL be the defaults used by apps and workflows that retrieve from the knowledge base.

#### Scenario: Retrieval depth choices

- **WHEN** a member opens the **Retrieval depth** setting
- **THEN** the member can choose **Fast**, **Deep** or **Research**

#### Scenario: Top K outside the range

- **GIVEN** Top K is a whole number from 1 to 10 in the Settings page, while the API accepts 1 to 100
- **WHEN** a member types 25 into Top K
- **THEN** the value is limited to 10 before it can be saved

#### Scenario: Score threshold

- **WHEN** a member switches the score threshold on
- **THEN** it can be set from 0.00 to 1.00 in steps of 0.01, and it is not editable again once it is switched off

#### Scenario: Retrieval settings are rejected

- **WHEN** the server rejects a retrieval settings change
- **THEN** an error is shown, the member's values stay in the form as unsaved edits and basic information is not rewritten

### Requirement: Confirm embedding model changes that re-index documents

Changing the embedding model of a knowledge base that contains documents SHALL require an explicit confirmation that warns about re-indexing, and the same warning SHALL stay visible beside the field until the change is saved or cancelled. Confirming SHALL only stage the change; nothing SHALL be re-indexed until **Save changes**.

#### Scenario: Embedding model changed with documents present

- **GIVEN** a knowledge base with at least one document
- **WHEN** a member selects a different embedding model
- **THEN** a confirmation stating "Changing the embedding model re-indexes all documents (time + token cost)" appears, and cancelling it leaves the previous model selected

#### Scenario: Confirmed change is only staged

- **GIVEN** a knowledge base with at least one document
- **WHEN** a member confirms a different embedding model and has not yet chosen **Save changes**
- **THEN** the warning stays beside the field, the new model is an unsaved edit and no document is re-indexed

#### Scenario: Embedding model changed in an empty knowledge base

- **GIVEN** a knowledge base without documents
- **WHEN** a member selects a different embedding model
- **THEN** the selection is staged without a confirmation

### Requirement: Re-index in the background and report the save on activation

Saving a changed embedding model SHALL rebuild the index of every document with the new model in the background. The previously published index SHALL keep serving retrieval until the rebuilt index is activated, and the save SHALL be reported as successful only after activation. If the rebuild fails or is cancelled, the save SHALL be reported as failed and the previous embedding model SHALL remain in effect.

#### Scenario: Re-index fails

- **GIVEN** a member saved a new embedding model
- **WHEN** the background rebuild ends as failed
- **THEN** the page reports that saving failed, and retrieval keeps using the previous index

#### Scenario: Save is pending during the rebuild

- **WHEN** a save that changed the embedding model is waiting for activation
- **THEN** every settings control and the delete action are disabled and **Save changes** shows progress until activation or failure

### Requirement: Apply other model and retrieval changes without re-indexing

Changing the reasoning model, rerank model, depth, Top K or score threshold SHALL NOT ask for confirmation and SHALL NOT re-index documents, but SHALL likewise be reported as saved only once the new retrieval configuration is active.

#### Scenario: Reasoning model is changed

- **GIVEN** a knowledge base with documents
- **WHEN** a member selects a different reasoning model and saves
- **THEN** no confirmation is asked, no document is re-indexed, and the save is reported once the new configuration is active

### Requirement: Save all edits together

Edits in every section SHALL remain unsaved drafts until the member chooses **Save changes** at the bottom of the page, and one save SHALL apply every changed section exactly once, in a fixed order, with all controls locked while saving. Unchanged sections SHALL NOT be written. If one step fails, the steps already applied SHALL stay saved, the remaining edits SHALL stay in the form as drafts, the error SHALL be shown, and saving again SHALL apply only what is still unsaved.

#### Scenario: Several sections edited

- **WHEN** a member changes the name, the selected members, an access channel and Top K and chooses **Save changes**
- **THEN** each of the four changes is written once and a single success message is shown

#### Scenario: Order of a save

- **WHEN** a save contains changes in several sections
- **THEN** model and retrieval settings are applied first, then basic information, then members, then access channels

#### Scenario: Controls while saving

- **WHEN** a save is in progress
- **THEN** every control on the page is locked until the whole save has finished

#### Scenario: A later step fails

- **GIVEN** a member changed the name and an access channel
- **WHEN** the name is saved and the access channel change fails
- **THEN** the new name stays saved, the channel edit remains as a draft, and a second save submits only the channel change

#### Scenario: Nothing has changed

- **WHEN** a member restores every edited field to its saved value
- **THEN** **Save changes** and **Cancel** are disabled again

### Requirement: Cancel or abandon unsaved edits

**Cancel** SHALL discard all drafts and reload the latest saved values; if that reload fails, the drafts SHALL be kept. Leaving the page SHALL NOT ask for confirmation, and unsaved drafts SHALL be lost.

#### Scenario: Cancel discards every draft

- **GIVEN** a member edited basic information, members, an access channel, a model and a retrieval value
- **WHEN** the member chooses **Cancel**
- **THEN** nothing is written and the form shows the latest saved values

#### Scenario: Cancel cannot reach the server

- **WHEN** the member chooses **Cancel** and reloading the saved values fails
- **THEN** an error is shown and the drafts are still in the form

#### Scenario: Leaving the page with drafts

- **GIVEN** a member has unsaved drafts
- **WHEN** the member leaves the Settings page
- **THEN** no confirmation is asked and the drafts are lost

### Requirement: Protect against concurrent settings changes

A settings save SHALL apply only against the version the member was editing. If the knowledge base settings, members, access channels or the member's own permissions changed elsewhere after editing began, the page SHALL show a conflict notice, lock all controls and offer **Reload latest settings**; it SHALL NOT overwrite the newer version and SHALL NOT retry automatically. The API SHALL refuse a model or retrieval update that names an outdated settings revision as a conflict.

#### Scenario: Another member saved first

- **GIVEN** member A is editing retrieval settings
- **WHEN** member B saves a retrieval change and member A then saves
- **THEN** member A's save is refused, member B's values are kept and the notice "These settings changed elsewhere. Cancel your edits to load the latest version before saving again." is shown

#### Scenario: Reloading after a conflict

- **GIVEN** the conflict notice is shown
- **WHEN** the member chooses **Reload latest settings**
- **THEN** the form shows the latest saved values, the member's drafts are discarded and editing is possible again

#### Scenario: Background refresh without a real change

- **GIVEN** a member edited a field and then restored its saved value
- **WHEN** the page refreshes its data in the background
- **THEN** no conflict notice is shown

### Requirement: Report model readiness

The knowledge base SHALL report whether its model configuration is usable, which of the embedding, reasoning and rerank models (or the published index) has a problem, and which model-dependent capabilities are currently available. A complete configuration that has not yet processed a first document SHALL NOT be presented as a problem. A failed replacement of a working configuration SHALL NOT disable the working configuration.

#### Scenario: Capabilities reported

- **WHEN** the readiness of a knowledge base is read
- **THEN** it states for each of these capabilities whether it is currently available: ingesting documents, building the index, syncing sources, querying, Deep retrieval and Research retrieval

#### Scenario: Complete configuration before the first document

- **GIVEN** a knowledge base with a complete model configuration and no processed document
- **WHEN** a member opens a page that depends on models
- **THEN** no model problem is shown

#### Scenario: A replacement model fails validation

- **GIVEN** a knowledge base that already answers queries
- **WHEN** a newly selected model fails validation
- **THEN** Settings shows the failure for that model and stays editable, and querying with the previous configuration remains available

### Requirement: Show model readiness to members

When the configuration is incomplete the Settings page SHALL show a warning naming the affected models; when validation of the selected models failed it SHALL show an error naming them. Pages whose main action depends on models SHALL show a banner with **Configure models** when the configuration is incomplete or failed, and a banner with **Retry** when readiness cannot be determined.

#### Scenario: Models were never configured

- **GIVEN** a knowledge base without an embedding or retrieval configuration
- **WHEN** a member opens a page that depends on models
- **THEN** a warning states that the model configuration is incomplete and offers **Configure models**

#### Scenario: Model validation failed

- **GIVEN** validation of the selected models failed
- **WHEN** a member opens Settings
- **THEN** an error names the models that failed validation

#### Scenario: Readiness cannot be loaded

- **WHEN** the readiness request fails
- **THEN** the banner shows a failure with **Retry**, and a successful retry removes it if the configuration is complete

### Requirement: Guard model-dependent actions

Before an action that needs models starts, the product SHALL re-check readiness for the capability that action needs. If the capability is unavailable, the action SHALL NOT start and a dialog SHALL list the affected models with **Configure**, which opens Settings. If readiness cannot be checked, the action SHALL NOT start and an error SHALL be shown.

#### Scenario: Actions that are guarded

- **WHEN** a member starts uploading documents, re-indexing, syncing a source or running a retrieval test
- **THEN** readiness for the capability that action needs is checked again before the action starts

#### Scenario: Upload with missing models

- **GIVEN** a knowledge base whose model configuration is incomplete
- **WHEN** a member starts an upload
- **THEN** no file is submitted and a dialog names the missing models and offers **Configure**

#### Scenario: Explicit re-index before the index is available

- **GIVEN** a complete model selection is saved and ingestion is available, but the index capability is not yet available
- **WHEN** a member starts an explicit re-index
- **THEN** the re-index is allowed to start

#### Scenario: Readiness check fails

- **WHEN** the readiness check itself fails as the member starts a retrieval test
- **THEN** the test is not started and an error message is shown

### Requirement: Return the member after model configuration

When **Configure** opens Settings from a blocked action, Settings SHALL remember the page the member came from. When the blocked capability becomes available and no edit is pending, the member SHALL be returned to that page automatically. The remembered page SHALL be accepted only if it belongs to the same knowledge base.

#### Scenario: Returning after configuration

- **GIVEN** a member was sent to Settings from the Sources page because source sync was unavailable
- **WHEN** the member saves a complete model configuration and source sync becomes available
- **THEN** the member is returned to the Sources page

#### Scenario: An edit is still pending

- **GIVEN** a member was sent to Settings from a blocked action and has an unsaved edit
- **WHEN** the blocked capability becomes available
- **THEN** the member stays on Settings

#### Scenario: Tampered return address

- **WHEN** Settings is opened with a return address that points outside this knowledge base
- **THEN** the return address is ignored and the member stays on Settings after saving

### Requirement: Offer deletion from the Danger zone

For members with the delete permission, Settings SHALL end with a **Danger zone** stating "All documents, sources, and indexes will be permanently removed." and a **Delete** action that opens the typed-name confirmation defined in [Knowledge Spaces](../knowledge-spaces/spec.md). The **Delete** action SHALL be disabled while a settings save is in progress. Members without the delete permission SHALL NOT see the Danger zone.

#### Scenario: Member who may only delete

- **GIVEN** a member holding the delete permission but neither the edit nor the access-configuration permission
- **WHEN** the member opens Settings
- **THEN** the form is read-only without a save action, and the Danger zone with **Delete** is shown

#### Scenario: Deleting during a save

- **WHEN** a settings save is still in progress
- **THEN** **Delete** cannot be activated until the save has finished

## Verification References

- [Coverage gaps](./coverage-gaps.md) lists the scenarios that no test fully verifies; every other scenario is referenced by the test that verifies it (`python scripts/check_openspec_coverage.py --report`).
