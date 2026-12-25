# Knowledge Spaces

## Purpose

Define the Agent Knowledge Base as a container: how workspace members find, create, open, monitor and delete one, and which members may do what inside it. A member who can see a knowledge base can always tell whether it is ready, what needs attention and which actions their permissions allow.

Dify decides who may see and change a knowledge base and what the pages show. What the KnowledgeFS service does for the knowledge base behind it — provisioning it once, computing its health, query figures and findings, keeping its activity history, enforcing its limits and removing its content after deletion — is specified in the KnowledgeFS repository (`knowledge-fs: openspec/specs/spaces/spec.md`).

This capability does not cover the configuration form ([Knowledge Space Settings](../knowledge-space-settings/spec.md)), document and upload handling ([Knowledge Documents](../knowledge-documents/spec.md)), data source setup and sync ([Knowledge Sources](../knowledge-sources/spec.md)), retrieval testing ([Knowledge Retrieval](../knowledge-retrieval/spec.md)), quality review ([Knowledge Quality](../knowledge-quality/spec.md)), Tidy ([Knowledge Tidy](../knowledge-tidy/spec.md)), personal agent connections ([Knowledge Agent Access](../knowledge-agent-access/spec.md)) or upgrading a Classic Knowledge Base ([Knowledge Upgrade](../knowledge-upgrade/spec.md)).

## Requirements

### Requirement: Offer the Agent view beside the Classic view

The Knowledge page SHALL let a member switch between **Classic Knowledge Base** and **Agent Knowledge Base** (labelled **Beta**) in separate tabs below the page title when Agent Knowledge Bases are enabled, and SHALL keep the selected view in the page address so that it survives reload and can be shared. Switching views SHALL NOT change or hide Classic Knowledge Bases.

#### Scenario: Open the Agent view from a shared link

- **WHEN** a member opens the Knowledge page with `view=agent` in the address
- **THEN** the Agent Knowledge Base list is shown instead of the Classic list

#### Scenario: Agent Knowledge Base is not available for the workspace

- **GIVEN** the list request is answered with "not found" or "service unavailable"
- **WHEN** the member opens the Agent view
- **THEN** the page states "Agent Knowledge Base is unavailable" and offers no retry and no create action in the content area

### Requirement: Demonstrate how to create and use an Agent Knowledge Base

The Agent list header SHALL offer a larger view of the inline guide. The guide SHALL follow the pointer and zoom in on eight steps. After creation and upload, it SHALL show Overview, navigate back to Documents and inspect automatic chunking. It SHALL then show the question, the Research steps, the answer and a cited source. Members SHALL be able to pause, resume or select any step. Playback SHALL NOT create resources, upload files or run a model.

#### Scenario: Switch lists without an interruption

- **WHEN** a member opens the Classic list and switches to the Agent tab
- **THEN** both lists open without a guide overlay and the Classic list has no announcement
- **AND** the Agent list offers a quick guide

#### Scenario: Reopen the guide from the Agent list

- **WHEN** a member opens the guide from the Agent list header, selects the answer and closes the guide
- **THEN** focus returns to the guide button and the list remains unchanged
- **AND** reopening the guide starts at the creation form

#### Scenario: Match guide captures to the interface language

- **WHEN** the interface language changes while the guide is open
- **THEN** the guide returns to the creation form and shows explanations in the new interface language
- **AND** both Chinese locales use the Chinese recording, Japanese uses the Japanese recording and all other languages use the English recording
- **AND** the guide identifies the sample knowledge base and shows query trends and recent activity in Overview
- **AND** the document chapter uses the contents to open a section of an illustrated guide, with its summary, diagram and text
- **AND** the source explanation names the citation shown in that recording
- **AND** the citation opens the same document revision and chunk shown earlier, using the results of a real Research test in that language

#### Scenario: Explore the guide without changing the workspace

- **GIVEN** the guide always shows its playback control and current explanation
- **AND** the chapter progress bar and labels appear on hover or keyboard focus and stay visible on devices without hover
- **WHEN** a member selects any part of the playing guide
- **THEN** the guide pauses at that part, marks it as selected and shows its explanation
- **AND** the member stays on the list without creating a knowledge base or uploading files

#### Scenario: Check the source of a research answer

- **WHEN** a member selects the source while the guide is playing
- **THEN** playback pauses at the source and the guide explains where to check the citation
- **AND** the member can return directly to the answer without leaving the guide

#### Scenario: Watch the guide with reduced motion

- **GIVEN** a member prefers reduced motion
- **WHEN** the member opens the empty Agent list
- **THEN** the recording starts paused at the creation form
- **AND** the member can select any part, play it and pause it again

### Requirement: List the knowledge bases a member can read

The Agent list SHALL show only the knowledge bases the current member can read, newest first, and SHALL exclude knowledge bases that are being deleted or are deleted. The list SHALL load one page at a time and offer **Load more** while more exist.

#### Scenario: A private knowledge base is hidden from other members

- **GIVEN** a knowledge base whose visibility is "Only me" and that is owned by another member
- **WHEN** a member lists Agent Knowledge Bases
- **THEN** that knowledge base is not in the list, even if the member was selected as a member of it earlier

#### Scenario: More knowledge bases than one page

- **GIVEN** the member can read more than 30 knowledge bases
- **WHEN** the member opens the Agent list
- **THEN** the 30 newest knowledge bases are shown and **Load more** loads the next 30

#### Scenario: A following page fails to load

- **GIVEN** the first 30 knowledge bases are shown
- **WHEN** loading the next page fails
- **THEN** the loaded cards stay visible and an inline **Retry** replaces **Load more**

#### Scenario: The list cannot be loaded

- **WHEN** the first list request fails for a reason other than unavailability
- **THEN** the page shows "Something went wrong" with a **Retry** action instead of an empty list

### Requirement: Show each knowledge base as a card with permitted actions

Each card in the Agent list SHALL summarize its knowledge base and SHALL open the knowledge base Overview. A card SHALL offer **Edit** only to members allowed to edit that knowledge base and **Delete** only to members allowed to delete it; a member with neither SHALL see no actions menu. Tags on a card SHALL be changeable only by members allowed to edit that knowledge base.

#### Scenario: Card contents

- **WHEN** a member looks at a card in the Agent list
- **THEN** the card shows the icon, name, description (or "No description"), tags, document count, number of linked apps and the last update time of the knowledge base

#### Scenario: A viewer sees no destructive actions

- **GIVEN** a knowledge base visible to all team members in which the member has no explicit role
- **WHEN** the member looks at its card
- **THEN** the card opens the Overview and shows no actions menu

#### Scenario: Tags without edit permission

- **GIVEN** a member who may not edit the knowledge base
- **WHEN** the member looks at the tags on its card
- **THEN** the tags are shown and cannot be changed

### Requirement: Search and filter the list

A member SHALL be able to narrow the Agent list by a search text, by creators and by tags, and the three filters SHALL be reflected in the page address and restored from it. Search SHALL match the knowledge base name or description case-insensitively. Tag filtering SHALL match a knowledge base that has any of the selected tags.

#### Scenario: Filters are restored from the address

- **WHEN** a member opens the Agent list with `query`, `creator_ids` and `tag_ids` in the page address
- **THEN** the list is narrowed by that search text, those creators and those tags, and the filter controls show them

#### Scenario: Search has no match

- **WHEN** a member searches for a text that matches no readable knowledge base
- **THEN** the page states that no knowledge was found for that text and offers **Clear**, which removes the search and shows the list again

#### Scenario: Filters without a match are not the first-run empty state

- **GIVEN** the workspace contains knowledge bases
- **WHEN** a member selects a tag or creator that matches none of them
- **THEN** the page states that there are no results and does not show the creation shortcuts

### Requirement: Bound list requests

The list API SHALL limit the number of creators, the number of tags and the length of the search text it accepts in one request. Permission filtering SHALL be applied before paging, so a page never contains fewer accessible items because inaccessible ones were removed afterwards.

#### Scenario: Filter values above the limits

- **WHEN** a list request names more than 100 creators, more than 100 tags or a search text longer than 255 characters
- **THEN** the request is not accepted

#### Scenario: Inaccessible knowledge bases do not shorten a page

- **GIVEN** a workspace in which knowledge bases the member cannot read are interleaved with more readable ones than fit on a page
- **WHEN** the member requests a page
- **THEN** the page is filled with readable knowledge bases only and is not shorter because of the unreadable ones

#### Scenario: Search across too many knowledge bases

- **GIVEN** the member can read more than 1,000 knowledge bases
- **WHEN** the member searches by text
- **THEN** the request is rejected as unavailable instead of returning a partial result

### Requirement: Guide the first knowledge base

An empty, unfiltered Agent list SHALL show the demo inline in place of filters and cards. Playback SHALL start automatically unless the member prefers reduced motion. Creators SHALL have one primary action to start creation at any time and choose how to add content during creation. Other members SHALL be told to ask a workspace editor and SHALL NOT be offered creation. The guide dialog SHALL NOT offer creation.

#### Scenario: Member allowed to create in an empty workspace

- **GIVEN** the member has no preference for reduced motion
- **WHEN** a member allowed to create opens the empty Agent list
- **THEN** the recording plays from the creation form directly on the page
- **AND** a single action opens the creation flow without waiting for playback to finish

#### Scenario: Read-only member in an empty workspace

- **GIVEN** the member lacks the permission to create knowledge bases
- **WHEN** the member opens the empty Agent list
- **THEN** the page explains who can create a knowledge base and the member can watch the guide without being offered a creation action

### Requirement: Validate the name and description at creation

Creating a knowledge base SHALL require a name of 1 to 40 characters after trimming surrounding whitespace, and SHALL accept an optional description of at most 2,000 characters. Lengths SHALL be counted in Unicode characters, not bytes. The create request SHALL NOT be sent while either field is invalid, and the same limits SHALL be enforced by the API.

#### Scenario: Name of 41 characters

- **WHEN** a member enters a 41-character name and submits
- **THEN** the name field shows a length error, the entered text is kept and no knowledge base is created

#### Scenario: Name made only of spaces

- **WHEN** a member enters only whitespace as the name and submits
- **THEN** the form shows "Enter an Agent Knowledge Base name." and no knowledge base is created

#### Scenario: Description at the boundary

- **WHEN** a member submits a valid name with a description of exactly 2,000 characters
- **THEN** the knowledge base is created with that description

### Requirement: Set initial visibility and members at creation

The creation form SHALL let the creator choose who can access the new knowledge base: only the creator, all team members, or selected members. Choosing selected members SHALL require at least one member other than the creator; the creator SHALL never be listed as a selected member. Selected members SHALL be granted read-only (viewer) access together with the creation, not in a later step. Only members of the workspace SHALL be accepted.

#### Scenario: Selected members without a selection

- **WHEN** the creator chooses selected members and selects nobody
- **THEN** the form shows "Select at least one team member." and the create button is disabled

#### Scenario: Selected members become viewers with the creation

- **WHEN** the creator selects two other members and creates the knowledge base
- **THEN** the single create request grants both members viewer access, and no separate request is needed to share the knowledge base

#### Scenario: Members that cannot be accepted

- **WHEN** a create request names an account that does not belong to the workspace, or names more than 1,000 members
- **THEN** the request is rejected and no knowledge base is created

#### Scenario: Switching back to private

- **GIVEN** the creator selected members and then switched visibility back to "only me"
- **WHEN** the knowledge base is created
- **THEN** none of the previously selected members receives access

### Requirement: Default the initial visibility from workspace access control

The default visibility of a new knowledge base SHALL depend on whether the workspace uses role-based access control. With it, the default SHALL be all team members for a creator who may configure access, and a creator who may not configure access SHALL be limited to "only me" with an explanation. Without it, the default SHALL be "only me" and the choice SHALL stay editable.

#### Scenario: Creator who may configure access under role-based access control

- **GIVEN** role-based access control is enabled and the creator holds the permission to configure knowledge access
- **WHEN** the creator opens the creation form
- **THEN** "all team members" is preselected and can be changed

#### Scenario: Creator without access-configuration permission

- **GIVEN** role-based access control is enabled and the creator lacks the permission to configure knowledge access
- **WHEN** the creator opens the creation form
- **THEN** the permission selector is fixed to "only me" and states that workspace permissions do not allow changing it

#### Scenario: Sharing is refused by the API

- **GIVEN** a caller who may create knowledge bases but may not configure knowledge access under role-based access control
- **WHEN** the caller sends a create request with visibility other than "only me"
- **THEN** the request is refused as forbidden and no knowledge base is created

#### Scenario: Workspace without role-based access control

- **GIVEN** role-based access control is not enabled
- **WHEN** a creator opens the creation form
- **THEN** "only me" is preselected and the creator can change it

### Requirement: Require complete model selections at creation

A new knowledge base SHALL be created with a system reasoning model, an embedding model and a rerank model. The form SHALL preselect the workspace default for each and keep the **Model settings** section collapsed unless the creator opens it. Creation SHALL be blocked while a selection is missing, unavailable or still loading, and the form SHALL name the affected model and the reason. It SHALL start with default retrieval settings.

#### Scenario: Workspace has no default rerank model

- **GIVEN** the workspace has no default rerank model
- **WHEN** the creator submits the form without opening Model settings
- **THEN** Model settings opens with "Select a rerank model." on the rerank field, focus moves to that field and no knowledge base is created

#### Scenario: A selected model is unavailable

- **WHEN** a selected model cannot be used, for example because it is disabled, its credits are exhausted, its API key is unavailable, it is not configured or the member has no permission to use it
- **THEN** the form names that model and the reason, and creation stays blocked

#### Scenario: Model catalogue fails to load

- **WHEN** the model list for one model type cannot be loaded
- **THEN** that field shows "Model settings could not be loaded." with **Retry**, the entered name and description are kept, and creation stays blocked until the load succeeds

#### Scenario: Retrieval settings of a new knowledge base

- **WHEN** a knowledge base has been created
- **THEN** it starts with the **Fast** retrieval depth, rerank enabled, the score threshold off and a Top K of 10

### Requirement: Start a knowledge base empty, from a source or from uploads

The creation form SHALL offer three start modes — **Start empty**, **Connect a source** and **Upload files** — and SHALL state that more sources or documents can be added at any time. The knowledge base SHALL be created first and content SHALL be added to it afterwards, as defined in [Knowledge Sources](../knowledge-sources/spec.md) and [Knowledge Documents](../knowledge-documents/spec.md). After a successful creation the member SHALL land inside it.

#### Scenario: Create an empty knowledge base

- **WHEN** a member submits a valid form in the **Start empty** mode
- **THEN** the knowledge base is created, the list is refreshed and the member lands on its Sources page

#### Scenario: Landing page per start mode

- **WHEN** creation succeeds
- **THEN** the member lands on the Sources page in the empty and source modes and on the Documents page in the upload mode

#### Scenario: Upload start requested where upload is unavailable

- **GIVEN** file upload for Agent Knowledge Bases is not available in this deployment
- **WHEN** a member opens the creation form asking for the upload start mode
- **THEN** the form opens in **Start empty** and the **Upload files** option is disabled

#### Scenario: Closing after the knowledge base exists

- **GIVEN** the knowledge base was created but a later upload step failed
- **WHEN** the member closes the creation form
- **THEN** the member lands on the Sources page of the created knowledge base rather than back on the list, and no second knowledge base is created

### Requirement: Gate submission on the chosen start mode

The submit action of the creation form SHALL be disabled in source mode until a source selection is complete and in upload mode until at least one valid file has been staged. In upload mode the form SHALL announce model usage and costs beside the submit action before anything is processed, and SHALL NOT submit files for processing while the new knowledge base still requires model setup.

#### Scenario: Source mode without a complete selection

- **WHEN** a member chooses **Connect a source** and has not completed a source selection
- **THEN** the submit action is disabled

#### Scenario: Upload mode without a valid file

- **WHEN** a member chooses **Upload files** and no valid file has been staged
- **THEN** the submit action is disabled

#### Scenario: Upload mode with staged files

- **GIVEN** a member chose **Upload files** and staged valid files
- **WHEN** the member looks at the submit action
- **THEN** the button reads **Create and process documents** and a "Model usage and costs" notice with the number of files to process is shown beside it, and nothing has been processed yet

#### Scenario: Models need setup before the first upload

- **GIVEN** the created knowledge base reports that model setup is still required
- **WHEN** creation in upload mode succeeds
- **THEN** no file is submitted for processing, a model setup prompt is shown, and choosing to configure opens the Settings page of the new knowledge base

### Requirement: Make creation safe to retry

A creation attempt SHALL create at most one knowledge base, however often it is submitted. While a submission is pending the form SHALL ignore further submissions and SHALL NOT be closable. Replaying a creation with the same idempotency key SHALL return the knowledge base created the first time, and SHALL be refused as a conflict if the replay asks for different initial visibility or members.

#### Scenario: The response to a successful creation is lost

- **GIVEN** the server created the knowledge base but the browser did not receive the response
- **WHEN** the member submits the locked form again
- **THEN** the same knowledge base is returned and the workspace contains exactly one knowledge base for this attempt

#### Scenario: Double submission

- **WHEN** the member activates the create button twice before the first request returns
- **THEN** only one create request is sent

#### Scenario: Replay with different access

- **GIVEN** a creation with a given idempotency key that asked for "only me"
- **WHEN** the same key is replayed asking for selected members
- **THEN** the request is refused as a conflict and the access of the existing knowledge base is unchanged

### Requirement: Lock a submitted creation form

After a submission has been sent, the creation form SHALL lock the fields that define the request so that a retry repeats the same request. A failure that is a definitive rejection SHALL unlock the form for correction; any other failure SHALL keep the form locked and retryable.

#### Scenario: Fields are locked after submission

- **WHEN** a create request has been sent
- **THEN** the name, description, visibility, start mode and model fields can no longer be changed

#### Scenario: Definitive rejection

- **WHEN** the create request fails because the input is invalid, the member is not signed in or the request is forbidden
- **THEN** the form is unlocked so that the member can correct it

#### Scenario: Other failure

- **WHEN** the create request fails for any other reason
- **THEN** the form stays locked, shows "We couldn't create this Agent Knowledge Base. Check your access and try again." and can be submitted again

### Requirement: Authorize creation

Creating a knowledge base SHALL be allowed only for workspace owners, admins, editors and dataset operators, and — when role-based access control is enabled — only for members holding the permission to create and manage knowledge. The creator SHALL become the owner of the new knowledge base. A new knowledge base SHALL start with its external access channels open (see [Knowledge Space Settings](../knowledge-space-settings/spec.md)).

#### Scenario: A member without the create permission calls the API

- **WHEN** a member whose role or permissions do not allow creation sends a create request
- **THEN** the request is refused as forbidden and no knowledge base is created

#### Scenario: Creator is the owner

- **WHEN** a member creates a knowledge base
- **THEN** that member can edit, configure access to and delete it regardless of its visibility

#### Scenario: Access channels of a new knowledge base

- **WHEN** a knowledge base has been created
- **THEN** API access and Workflow access are turned on and personal agents are allowed

### Requirement: Resolve what a member may do in a knowledge base

Every knowledge base SHALL report to the current member the set of actions that member may perform, and the user interface and the API SHALL gate actions on that same set. The set SHALL be the actions granted by the member's role in the knowledge base — owner, editor or viewer — further limited by the member's workspace knowledge permissions when role-based access control is enabled.

#### Scenario: Actions granted by each role

- **GIVEN** workspace knowledge permissions do not limit the member
- **WHEN** the knowledge base reports the member's actions
- **THEN** the **owner** may read, query, write documents, edit, configure access and delete; an **editor** may read, query, write documents and edit; a **viewer** may read and query

#### Scenario: Viewer attempts a write

- **GIVEN** a member who is a viewer of a knowledge base
- **WHEN** the member sends a request that changes its settings or documents
- **THEN** the request is refused as forbidden and nothing is changed

#### Scenario: Role-based access control removes the edit permission

- **GIVEN** role-based access control is enabled and an editor of the knowledge base holds only the read-only knowledge permission in the workspace
- **WHEN** the editor opens the knowledge base
- **THEN** the reported actions contain read but not edit, and edit controls are disabled

### Requirement: Derive access from visibility

A member with no explicit role SHALL be a viewer when the knowledge base is visible to all team members and SHALL have no access otherwise. While visibility is "only me", only the owner SHALL have access, and earlier member selections SHALL be retained without granting access.

#### Scenario: Member without a role in a team-visible knowledge base

- **GIVEN** a knowledge base visible to all team members
- **WHEN** a member without an explicit role opens it
- **THEN** the member can read and query it and cannot change it

#### Scenario: Earlier selection under "only me"

- **GIVEN** a knowledge base whose visibility was changed to "only me" after members had been selected
- **WHEN** one of those members requests it
- **THEN** the member has no access, and the selection is still stored

### Requirement: Conceal knowledge bases a member cannot read

A member who cannot read a knowledge base SHALL be told it was not found, exactly as for a knowledge base that does not exist; a member who can read it but lacks the specific permission SHALL be told the action is forbidden. If the permission service cannot be reached, access SHALL be denied rather than assumed.

#### Scenario: Non-member probes a knowledge base by ID

- **GIVEN** a knowledge base the member cannot read
- **WHEN** the member requests it by its identifier
- **THEN** the answer is "not found" and reveals nothing about whether it exists

#### Scenario: Permission service is unreachable

- **WHEN** the permission service cannot be reached while a member lists or opens knowledge bases
- **THEN** no knowledge base is disclosed to that member

### Requirement: Present the knowledge base workspace

Opening a knowledge base SHALL show a workspace with its icon and name, a way back to the Agent list, and navigation to its sections with the current section marked. The side navigation SHALL be collapsible to icons, and the browser title SHALL name the current section and the knowledge base.

#### Scenario: Sections of the workspace

- **WHEN** a member opens a knowledge base
- **THEN** the navigation offers **Overview**, **Source**, **Document**, **Retrieval Test**, **Quality**, **Tidy** and **Settings**, and the browser title is "<section> · <knowledge base name>"

#### Scenario: Collapsing the side navigation

- **WHEN** a member collapses the side navigation and expands it again
- **THEN** the sections are shown as icons while collapsed and with their names afterwards

### Requirement: Show loading and failure states of the workspace

While the knowledge base is still being provisioned the workspace SHALL show a loading state and SHALL NOT show any section until provisioning has finished. A knowledge base that is missing or not readable by the member SHALL show "Agent Knowledge Base not found" with a link back to the list and no retry; any other load failure SHALL show an error with both **Retry** and the link back.

#### Scenario: Opening a knowledge base right after creation

- **GIVEN** a knowledge base whose provisioning has not finished
- **WHEN** a member opens any of its sections
- **THEN** a loading state is shown until provisioning finishes, and only then is the section rendered

#### Scenario: Access was removed while the page was open

- **GIVEN** a member who had the knowledge base open
- **WHEN** the member's access is removed and the page reloads its data
- **THEN** the workspace is replaced by "Agent Knowledge Base not found" even though earlier data was on screen

#### Scenario: Temporary load failure

- **WHEN** loading the knowledge base fails for a reason other than missing access
- **THEN** the error page offers **Retry**, and a successful retry shows the workspace

### Requirement: Show how to reach the knowledge base over the API

The workspace SHALL offer an **API Access** entry that opens a dialog with the copyable Service API endpoint of the knowledge base, a link to the API reference, and the current API access status. The status SHALL be disclosed only to members allowed to configure access to the knowledge base. Managing API keys from this dialog SHALL be offered only when API access is active and the member holds the workspace permission to manage knowledge API keys.

#### Scenario: Member allowed to configure access

- **WHEN** a member allowed to configure access to the knowledge base looks at the API access status
- **THEN** the status indicator shows **Active** or **Inactive** according to the API access setting

#### Scenario: Member not allowed to configure access

- **WHEN** a member who may not configure access to the knowledge base looks at the API access status
- **THEN** the status indicator is shown as unavailable and does not reveal whether API access is on

#### Scenario: API access is turned off

- **GIVEN** API access is turned off for the knowledge base
- **WHEN** a member allowed to configure access opens the dialog
- **THEN** the dialog shows the endpoint and "Inactive" and offers no API key management

#### Scenario: Member cannot manage API keys

- **GIVEN** API access is active and the member lacks the permission to manage knowledge API keys
- **WHEN** the member opens the dialog
- **THEN** the endpoint stays visible and copyable, a view-only notice is shown and no API key action is offered

#### Scenario: The API base address cannot be loaded

- **WHEN** the endpoint address cannot be determined
- **THEN** the endpoint field shows the reason instead of an address and offers nothing to copy

### Requirement: Guide an empty knowledge base from the Overview

When a knowledge base has no source and no document, the Overview SHALL show "Add your first source" with **Connect a source** and, where upload is available, **Upload files**. Both SHALL be offered only to members allowed to write documents; other members SHALL see "Read-only Agent Knowledge Base" with no action. In this state the time-range selector SHALL be hidden.

#### Scenario: Read-only member opens an empty knowledge base

- **GIVEN** an empty knowledge base and a member who may not write documents
- **WHEN** the member opens the Overview
- **THEN** no onboarding action is offered and the page states that the knowledge base is read-only

#### Scenario: Starting an onboarding action twice

- **WHEN** a member activates **Connect a source** and then **Upload files** before the first navigation completes
- **THEN** only the first navigation happens

### Requirement: Show first-indexing progress on the Overview

While the first source or upload is being processed and nothing is indexed yet, the Overview SHALL show first-indexing progress instead of the onboarding actions, and SHALL show the progress as indeterminate until the total is known. In this state the time-range selector SHALL be hidden.

#### Scenario: First source is being indexed

- **GIVEN** the first source of a knowledge base is being processed and no document is indexed yet
- **WHEN** a member opens the Overview
- **THEN** the page shows the source name (when known) and "<indexed> of <total> documents indexed"

#### Scenario: Total is not known yet

- **WHEN** first indexing has started and the total number of documents is not yet known
- **THEN** the progress is shown as indeterminate

#### Scenario: First upload fails

- **GIVEN** the only processing task of a new knowledge base has failed
- **WHEN** the member opens the Overview
- **THEN** **Needs attention** shows "Document processing failed" with **View documents**, and the panel does not claim that nothing needs attention

### Requirement: Summarize health and activity on the Overview

For a knowledge base with content, the Overview SHALL show key figures, a query-outcomes chart, a **Needs attention** list, recent activity and a knowledge inventory by source type, for a selectable time range that is kept in the page address. A section whose data cannot be loaded SHALL show an error with a retry, never a zero or "all good" value.

#### Scenario: Figures and chart

- **WHEN** a member opens the Overview of a knowledge base with content
- **THEN** it shows the number of queries and its change, the answer rate and its change, the document count, the number of linked apps and the freshness (time since the last successful source sync), and the query-outcomes chart distinguishes answered, low confidence and no evidence

#### Scenario: Time range

- **GIVEN** the Overview shows the default range of 24 hours
- **WHEN** a member selects 7 days or 30 days
- **THEN** the figures are loaded for that range, and the range is kept in the page address and restored from it

#### Scenario: A section fails to load

- **WHEN** the attention list cannot be loaded while the other sections load
- **THEN** **Needs attention** shows an error with a retry and does not show "Nothing needs attention"

### Requirement: List what needs attention

The **Needs attention** list on the Overview SHALL present the findings of the knowledge base page by page, each with a severity and one action that leads to where the finding can be fixed.

#### Scenario: More findings than one page

- **GIVEN** a knowledge base with more than four findings
- **WHEN** a member looks at **Needs attention**
- **THEN** four findings are shown per page, each with the severity **Blocker**, **Serious** or **Review** and one action that leads to model settings, Sources, Documents or Retrieval Test

#### Scenario: Models are not configured

- **GIVEN** the knowledge base has no usable model configuration
- **WHEN** a member opens the Overview
- **THEN** **Needs attention** shows "Model configuration is incomplete" with **Configure models** leading to Settings

### Requirement: Open the full activity history

The full activity history SHALL open in a drawer that can be filtered by member and by date range and that loads a fixed number of entries at a time. On Dify Cloud the history SHALL be limited to the most recent 90 days.

#### Scenario: Filtering the history

- **WHEN** a member opens the full activity history
- **THEN** the drawer loads 20 entries at a time and can be filtered by member and by the date range today, 7, 30 or 90 days, all time, or custom

#### Scenario: Cloud history limit

- **GIVEN** the deployment is Dify Cloud
- **WHEN** a member opens the full activity history
- **THEN** dates older than 90 days cannot be selected and "all time" returns at most the last 90 days

### Requirement: Keep the Overview current while tasks run

While background tasks are running, the Overview SHALL refresh periodically and SHALL stop refreshing once the shown figures reflect the last finished task.

#### Scenario: A task is running

- **GIVEN** a background task of the knowledge base is running
- **WHEN** a member keeps the Overview open
- **THEN** the Overview refreshes every 2 seconds

#### Scenario: A task finishes while the Overview is open

- **GIVEN** a document processing task is running
- **WHEN** the task finishes
- **THEN** the figures are refreshed without a reload and the periodic refresh stops afterwards

### Requirement: Delete a knowledge base only after typed confirmation

Deleting a knowledge base SHALL be offered — from its card in the list and from the Danger zone of its Settings — only to members allowed to delete it. Deletion SHALL require typing the exact knowledge base name into a confirmation dialog that states the consequences, and the confirm action SHALL stay disabled until the typed text equals the name exactly.

#### Scenario: Confirmation states the consequences

- **WHEN** a member allowed to delete opens the confirmation dialog
- **THEN** the dialog states that all documents, sources and indexes are permanently removed, that apps and workflows using the knowledge base will stop retrieving, and that the action cannot be undone

#### Scenario: The typed name differs in case

- **GIVEN** a knowledge base named "Support Handbook"
- **WHEN** the member types "support handbook" into the confirmation
- **THEN** the confirm action stays disabled and nothing is deleted

#### Scenario: A member without delete permission calls the API

- **GIVEN** an editor of the knowledge base
- **WHEN** the editor sends a delete request
- **THEN** the request is refused as forbidden and the knowledge base remains

### Requirement: Remove a deleted knowledge base immediately and permanently

Once deletion is confirmed, the knowledge base SHALL disappear from every member's list immediately, even though removal of its content completes in the background. It SHALL NOT be restorable, and API keys that were scoped only to this knowledge base SHALL stop working.

#### Scenario: Deletion is confirmed from Settings

- **WHEN** a member allowed to delete types the exact name and confirms
- **THEN** the member is returned to the Agent list and the knowledge base is no longer listed

#### Scenario: Listing after deletion was confirmed

- **GIVEN** a knowledge base whose deletion was confirmed
- **WHEN** any member requests it from the list
- **THEN** it is not returned, whether or not background removal has finished

#### Scenario: API key scoped only to the deleted knowledge base

- **GIVEN** an API key that was scoped only to a knowledge base whose deletion was confirmed
- **WHEN** a request is made with that key
- **THEN** the key no longer works

### Requirement: Keep a pending or failed deletion recoverable

While the deletion request is pending the confirmation dialog SHALL NOT be dismissible. If the request fails, the dialog SHALL stay open with the error and SHALL allow retrying without typing the name again.

#### Scenario: Dismissing while the deletion is pending

- **WHEN** a member tries to close the confirmation dialog before the deletion request has returned
- **THEN** the dialog stays open

#### Scenario: Deletion fails

- **WHEN** the deletion request fails
- **THEN** the dialog stays open, shows the failure, keeps the typed name and lets the member confirm again

## Verification References

- [Coverage gaps](./coverage-gaps.md) lists the scenarios that no test fully verifies; every other scenario is referenced by the test that verifies it (`python scripts/check_openspec_coverage.py --report`).
