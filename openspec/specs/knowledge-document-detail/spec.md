# Knowledge Document Detail

## Purpose

Define the single-document view of an Agent Knowledge Base: what a member can read about one document (its outline, chunks, extracted images, facts and index figures), which revision is shown, how custom metadata is edited, and how a re-index is started, followed and cancelled from that view. It guarantees that the content shown is the content retrieval uses for that revision, and that a failed or interrupted re-index never hides the last ready revision. It does not cover the document list, upload, bulk actions or the tasks panel rules ([knowledge-documents](../knowledge-documents/spec.md)), source synchronisation ([knowledge-sources](../knowledge-sources/spec.md)), or editing passages to resolve conflicts ([knowledge-tidy](../knowledge-tidy/spec.md)). What the KnowledgeFS service serves and enforces for a document — its chunks, revisions, metadata rules, re-indexing and tasks — is specified in the knowledge-fs repository (knowledge-fs: `openspec/specs/document-ingestion/spec.md`); this capability covers the view.

## Requirements

### Requirement: Open a document and distinguish missing, restricted and failed loads

The system SHALL open a document's detail view from its title in the document list. A document that does not exist, was removed, or that the member may not read SHALL be shown as "Document not found" without revealing which of these applies and without a retry action. Any other load failure SHALL be shown as "Document couldn't load" with a Retry action. Previously shown content SHALL NOT remain visible once a reload reports the document as missing or forbidden.

#### Scenario: Document removed by someone else

- **GIVEN** a member is viewing a document that another member then removes
- **WHEN** the view refreshes
- **THEN** the content is replaced by "Document not found" and the re-index action is no longer offered

#### Scenario: Temporary load failure

- **WHEN** the document request fails with a server or network error
- **THEN** "Document couldn't load" is shown with Retry, and retrying loads the document

#### Scenario: Member without read access

- **WHEN** a member who cannot read the knowledge base opens a document link
- **THEN** the view shows "Document not found"

#### Scenario: Document opens from the list

- **WHEN** a member follows a document's title in the document list
- **THEN** the detail view opens with a link back to Documents and the document's display name as the page heading and browser title

### Requirement: Show the active revision, or a specific revision named in the link

The system SHALL show the document's active (published) revision by default, falling back to the newest available revision when none is active. A link that names a revision SHALL show that revision instead. The view SHALL display which revision is shown but SHALL NOT offer controls for switching, restoring or deleting revisions. When a document has no ready revision the view SHALL say so and SHALL still offer the document's actions.

#### Scenario: Document still processing for the first time

- **GIVEN** a document that has never been published
- **WHEN** a member opens it
- **THEN** the view shows "No revision available" with "This document doesn't have a ready revision yet. Check back after processing finishes."

#### Scenario: Link names a revision that does not exist

- **WHEN** a member opens a link naming revision 9 of a document that has three revisions
- **THEN** "Document not found" is shown in the content area while the page heading and re-index action remain available

#### Scenario: Revision history cannot be loaded

- **WHEN** loading the revision history fails while a revision is already shown
- **THEN** the shown content stays, with the notice "We couldn't load revision history. The current revision remains available." and a Retry action

### Requirement: Present the outline and chunks of the shown revision

The system SHALL present the shown revision as a navigable outline beside a reading pane that shows every chunk of the revision in order. All chunks of the revision SHALL be loaded without the member asking for more. A link that names a chunk SHALL open the view scrolled to and selecting that chunk. The view SHALL NOT offer editing of chunk text.

#### Scenario: Revision has no chunks

- **WHEN** the shown revision produced no chunks
- **THEN** the outline shows "No chunks are available for this revision yet."

#### Scenario: Deep link to a chunk far into a long document

- **GIVEN** a document with several hundred chunks
- **WHEN** a member opens a link naming a chunk near the end
- **THEN** the remaining chunks are loaded automatically and the named chunk is selected in the outline and brought to the top of the reading pane

#### Scenario: Loading further chunks fails

- **WHEN** a later portion of the chunks fails to load
- **THEN** the chunks already shown stay, and "We couldn't load more chunks. Try again." is shown with a retry action

#### Scenario: Empty chunk

- **WHEN** a chunk has no text
- **THEN** it is shown as "Empty chunk" and labelled by its position

#### Scenario: Outline structure

- **WHEN** the outline of a revision is shown
- **THEN** it follows the document's section structure, nests child chunks under their parent chunk, and remains usable by keyboard and for very long documents

#### Scenario: Reading pane presentation

- **WHEN** the reading pane shows the chunks of a revision
- **THEN** section headings are shown once, section summaries are collapsible, text is formatted (links, lists, tables) rather than shown as raw markup, and each chunk has a copy action that copies the chunk's complete text

### Requirement: Show images extracted from the document

The system SHALL show images extracted from the document next to the chunk they belong to, and SHALL list images whose position is unknown in a "Document images" section after the last chunk. An image SHALL be shown only to members who can read the document. An image that cannot be loaded, or that is larger than 25 MB, SHALL be replaced by "This image could not be displayed." without affecting the surrounding text.

#### Scenario: Image without position information

- **WHEN** an extracted image cannot be matched to a chunk
- **THEN** it appears under "Document images" after the chunks

#### Scenario: Image fails to load

- **WHEN** an extracted image cannot be retrieved
- **THEN** "This image could not be displayed." is shown in its place and the chunk text remains readable

### Requirement: Show document facts and index figures

The system SHALL show facts about the document and the shown revision, and index figures for the shown revision. The source SHALL be shown by name and never as an internal source identifier. Figures that depend on all chunks SHALL be shown as "—" until every chunk has been loaded, rather than as a partial number.

#### Scenario: Chunks are still loading

- **WHEN** only part of a long document's chunks has been loaded
- **THEN** chunk count and average chunk length show "—"

#### Scenario: Document with parent and child chunks

- **WHEN** the revision contains 12 parent chunks and 48 child chunks
- **THEN** the chunk count reads "12 parents / 48 children"

#### Scenario: Retrieval count unknown

- **WHEN** no retrieval count is recorded for the document
- **THEN** the retrieval count shows "—"

#### Scenario: Document facts

- **WHEN** a member views the facts of a document
- **THEN** they show the source (the source's name, or "Manual upload" for uploaded files), file size, the date the document was added, when the shown revision was last indexed, and the revision number

#### Scenario: Index figures

- **WHEN** a member views the index figures of the shown revision
- **THEN** they show the chunk count (as parents and children when the document has child chunks), the average chunk length in characters, and the retrieval count for the last 7 days when known

### Requirement: Edit custom metadata of a document

The system SHALL let a member with document-write permission add, change and remove custom metadata values on a document, choosing each value from the knowledge base's metadata fields or creating a new field in place. Changes SHALL be saved together on Save and discarded on Cancel. Each save SHALL name the document version the editor opened with, so that the service can refuse a stale save (knowledge-fs: `openspec/specs/document-ingestion/spec.md`). The editor SHALL NOT start a re-index.

#### Scenario: Nothing changed

- **WHEN** a member opens the editor and presses Save without changing a value
- **THEN** edit mode closes and nothing is sent

#### Scenario: Field list cannot be loaded

- **WHEN** the knowledge base's metadata fields fail to load
- **THEN** the document's existing values remain editable and a Retry action for the field list is offered

#### Scenario: Creating a field fails

- **WHEN** creating a new field is rejected by the server
- **THEN** the create form stays open with the typed name and an error message, and no value is added to the document

#### Scenario: Member without write permission

- **WHEN** a member without document-write permission views a document's metadata
- **THEN** the metadata values are shown without edit controls

### Requirement: Validate metadata field types and names

The web app SHALL offer the field types text, number and time, and SHALL validate a field name before sending it: well-formed, unique in the knowledge base and not a reserved name. The service enforces its own type and name rules (knowledge-fs: `openspec/specs/document-ingestion/spec.md`).

#### Scenario: Invalid field name

- **WHEN** a member tries to create a field named `Team Name`, or a name that already exists
- **THEN** the field is not created and the reason (invalid or duplicate name) is shown

#### Scenario: Field name rules

- **WHEN** a member enters a name for a new field
- **THEN** the name is accepted only when it starts with a lowercase letter, contains only lowercase letters, digits and underscores, is at most 255 characters, and is unique in the knowledge base

#### Scenario: Reserved field name

- **WHEN** a member tries to create a field named `displayName`, `provenance`, `retrievalCount`, `sourceName` or `system`
- **THEN** the field is not created because the name is reserved

### Requirement: Manage the knowledge base's metadata fields

The system SHALL let a member with document-write permission create, rename and delete metadata fields for the whole knowledge base from the Meta Data panel of the Documents page, applying the same naming rules as for a single document. Deleting a field SHALL require confirmation. A rename or delete SHALL name the field version that was loaded; the service's rules for stale versions and for documents are in knowledge-fs: `openspec/specs/document-ingestion/spec.md`.

#### Scenario: Delete a field

- **WHEN** a member chooses to delete a field
- **THEN** a confirmation is shown and the field is deleted only after the member confirms

#### Scenario: Rename fails

- **WHEN** a rename request is rejected
- **THEN** the rename dialog stays open with the typed name and an error message

#### Scenario: Read-only member

- **WHEN** a member without document-write permission opens the Meta Data panel
- **THEN** the fields are listed and creating, renaming and deleting are unavailable

### Requirement: Re-index from the document view

The system SHALL offer a Re-index action in the document header that asks for the same confirmation and sends the same re-index request as re-indexing from the list (see [knowledge-documents](../knowledge-documents/spec.md)); what a re-index does to the document is specified in knowledge-fs: `openspec/specs/document-ingestion/spec.md`. The action SHALL be unavailable to members without write permission and whenever the document's state does not allow a re-index or cannot be determined.

#### Scenario: Re-index a disabled document

- **GIVEN** a disabled document
- **WHEN** a member opens its detail view
- **THEN** the Re-index action is unavailable

#### Scenario: Rapid repeated confirmation

- **WHEN** the member confirms a re-index and immediately tries to start another
- **THEN** exactly one re-index is started and the action shows as busy until the task is known

#### Scenario: Document removed during re-index request

- **WHEN** the document was removed by someone else just before the member confirms
- **THEN** "Document not found" is reported and no task is created

#### Scenario: Models are not configured

- **WHEN** the member confirms a re-index in a knowledge base whose models are not ready
- **THEN** the model setup prompt (see [knowledge-space-settings](../knowledge-space-settings/spec.md)) is shown and no re-index starts

#### Scenario: When Re-index is unavailable

- **WHEN** a member opens the detail view
- **THEN** the Re-index action is unavailable when the member lacks write permission, when the document is disabled or being removed, while a task for the document is active, and while the document's task state cannot be read

### Requirement: Follow and cancel a re-index from the document view

While a re-index is running the view SHALL say so, SHALL keep showing the current revision, and SHALL turn the header action into "Cancel re-index". An accepted re-index SHALL still be shown as in progress after the member leaves and returns to the page in the same browser session. When the re-index finishes, the view SHALL switch to the newly published content without a manual reload.

#### Scenario: Re-index is running

- **WHEN** a re-index of the shown document is running
- **THEN** the view states "Re-indexing this document — the current index keeps serving until the new one is ready." and still shows the current revision

#### Scenario: Cancel a running re-index

- **WHEN** the member presses "Cancel re-index" while the rebuild is running
- **THEN** one cancel request is sent for the re-index task, the previously published revision stays shown, and the action returns to Re-index

#### Scenario: Cancel is rejected

- **WHEN** the cancel request is rejected by the server
- **THEN** one error message with the server's reason is shown and the re-index continues

#### Scenario: Member leaves and returns

- **GIVEN** an accepted re-index that has not finished
- **WHEN** the member leaves the page and returns to it in the same browser session
- **THEN** the re-index is still shown as in progress

#### Scenario: Re-index finishes

- **WHEN** a running re-index finishes while the view is open
- **THEN** the view switches to the newly published content without a manual reload

### Requirement: Keep the last ready revision available after a failure

When the latest processing of a document failed, the system SHALL show "Re-indexing failed. The last ready revision remains available." with a link to the task, SHALL keep displaying the last ready revision's content, and SHALL label the header action "Re-index again". For a legacy publication with separate graph work, the view SHALL identify the searchable text and distinguish an unfinished graph from a failed repair.

#### Scenario: Re-index fails

- **GIVEN** a document with a published revision 2
- **WHEN** a re-index of that document fails
- **THEN** the failure notice is shown, revision 2 content is still displayed, and the action reads "Re-index again"

#### Scenario: A separate graph repair finishes

- **GIVEN** a published document reports a successful task with graph work still pending
- **WHEN** the member opens the document
- **THEN** the view shows the pending graph notice without offering to cancel a re-index
- **AND** when the service reports the graph ready, the notice disappears

#### Scenario: Write permission revoked during an action

- **WHEN** a re-index, cancel or metadata save is rejected as forbidden
- **THEN** write actions in the view are locked, "Your workspace permissions don't allow document or task actions." is shown with a Retry action, and the actions return only if the re-check confirms the permission

### Requirement: Give access to background tasks from the document view

The system SHALL give the document view access to the same background task list as the Documents page, with the same interrupt, retry and failure-explanation rules, and SHALL refresh an active task about every 5 seconds only while it is needed.

#### Scenario: Task state cannot be read

- **WHEN** the document's task state fails to load
- **THEN** "We couldn't load background tasks. Try again." is shown with Retry and the Re-index action is unavailable until it loads
