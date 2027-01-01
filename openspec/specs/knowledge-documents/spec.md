# Knowledge Documents

## Purpose

Define how workspace members add files to an Agent Knowledge Base, follow their processing, and manage the resulting documents from the Documents page: the list with statuses, filters, selection and bulk actions, per-document actions, re-indexing, and the background tasks panel. The outcome it guarantees is that a member always knows whether a document is searchable, why it is not, and what a destructive or overwriting action will do before it happens. It does not cover the single-document view ([knowledge-document-detail](../knowledge-document-detail/spec.md)), documents brought in by data sources ([knowledge-sources](../knowledge-sources/spec.md)), creating knowledge bases ([knowledge-spaces](../knowledge-spaces/spec.md)), model setup and other settings ([knowledge-space-settings](../knowledge-space-settings/spec.md)), or editing passages to resolve conflicts ([knowledge-tidy](../knowledge-tidy/spec.md)). How the KnowledgeFS service admits, processes, publishes, re-indexes, disables and deletes documents, and what it enforces on its own (quotas, limits, conflicts, task rules), is specified in the knowledge-fs repository (knowledge-fs: `openspec/specs/document-ingestion/spec.md`); this capability covers what Dify's pages and console API do with those outcomes.

## Requirements

### Requirement: Gate document actions by permission

The system SHALL let any member who can read the knowledge base see its documents, sources and tasks, and SHALL allow document and task write actions only for members who hold the knowledge base's document-write permission. Downloading SHALL depend on the workspace's document-download permission and SHALL NOT require document-write permission. When a write is rejected as forbidden, the system SHALL lock every write action on the page until a permission re-check confirms the permission.

#### Scenario: Read-only member opens the Documents page

- **GIVEN** a member who can read the knowledge base but lacks document-write permission
- **WHEN** the member opens the Documents page
- **THEN** the list is shown with the notice "Your workspace permissions don't allow document or task actions." and uploading (Add document), renaming, enabling, disabling, removing, re-indexing, retrying and interrupting are unavailable

#### Scenario: Download without write permission

- **GIVEN** a member who holds document-download permission but not document-write permission
- **WHEN** the member selects ready documents
- **THEN** the bulk bar offers Download and offers no Re-index, Disable/Enable or Remove action

#### Scenario: Permission revoked while the page is open

- **GIVEN** a member whose document-write permission was revoked after the page loaded
- **WHEN** the member starts an upload, a re-index or a task action and the server answers forbidden
- **THEN** all write actions become unavailable, the open upload form is closed and its staged files are discarded, the member's permission is re-checked, and the actions are unlocked only if the permission is confirmed

#### Scenario: Read access is lost

- **WHEN** loading documents, sources or tasks is rejected as forbidden
- **THEN** already loaded rows are hidden, the task panel is closed, and the page shows "Documents are restricted" with "You don't have permission to view documents in this Agent Knowledge Base."

### Requirement: Accept only supported, non-empty files within the size limit

The system SHALL accept for upload only non-empty files of a supported type within the per-file size limit. A file that fails a check SHALL stay visible in the selection with its reason and SHALL NOT be uploaded; the remaining valid files SHALL still be uploadable. Upload SHALL be offered only when the deployment reports that knowledge base uploads are enabled.

#### Scenario: Mixed selection

- **WHEN** a member selects a 2 MB PDF, an empty text file, a 20 MB PDF and a `.zip` file
- **THEN** the list is titled "Selected files (1 of 4 valid)", the empty file shows "File is empty", the large file shows "Exceeds 15 MB limit", the archive is marked as an unsupported type, and only the 2 MB PDF is counted in "Files to process"

#### Scenario: Nothing valid was selected

- **WHEN** every selected file is empty, too large or unsupported
- **THEN** the "Start processing" button is unavailable and no document is created

#### Scenario: Uploads are not enabled for the deployment

- **WHEN** the deployment reports uploads as unavailable
- **THEN** Add document is unavailable, the page shows an "unavailable" marker, the empty state shows no drop hint, and dropping files does nothing

#### Scenario: Which files are accepted

- **WHEN** a member selects a file
- **THEN** it is accepted only when its extension is one of csv, doc, docx, eml, epub, htm, html, json, jsonl, markdown, md, mdx, msg, odt, pdf, ppt, pptx, properties, rtf, text, txt, vtt, xls, xlsx or xml, it is not empty, and it is at most 15 MB

#### Scenario: Same file selected twice

- **WHEN** a member selects a file that is already in the selection with the same name, size and modification time
- **THEN** the file is added once

### Requirement: Limit the number of files per upload by plan

On Dify Cloud the system SHALL allow one file per upload for workspaces on the Sandbox plan and multiple files for workspaces on the Professional or Team plan; while the plan cannot be read it SHALL apply the single-file limit. On other editions it SHALL allow multiple files. The limit SHALL apply equally to the file picker, dropping files on the page, and dropping files on the open upload form.

#### Scenario: Sandbox workspace selects two files

- **GIVEN** a Cloud workspace on the Sandbox plan
- **WHEN** a member selects or drops two files, or adds a second file to a form that already holds one
- **THEN** the files are not added and the message "You have reached the batch upload limit of 1." is shown, together with an upgrade notice on the form

#### Scenario: Paid workspace selects several files

- **GIVEN** a Cloud workspace on the Professional or Team plan
- **WHEN** a member selects several valid files
- **THEN** all of them are listed and can be processed in one upload

### Requirement: Stage files before processing and discard what is not confirmed

The system SHALL upload each valid file to the workspace as soon as it is added to the upload form, and SHALL create documents only when the member presses "Start processing". Staged files that are not turned into documents SHALL be discarded. The form SHALL show a notice about what will be processed, and SHALL let files a browser can display be previewed before processing.

#### Scenario: Member cancels the form

- **GIVEN** three files are staged in the upload form
- **WHEN** the member presses Cancel
- **THEN** no document is created, the staged files are discarded, and the form closes

#### Scenario: Member confirms the upload

- **WHEN** the member presses "Start processing" and every file is accepted
- **THEN** the form closes, the message "Document processing started." is shown, and each file appears in the list as a document that is queued or processing

#### Scenario: Confirmation is repeated for an already accepted file

- **WHEN** the confirmation for a staged file is sent again after it was accepted
- **THEN** the same document is reported and no second document is created

#### Scenario: Upload fails part-way

- **GIVEN** a five-file upload in which two files were accepted before a request failed
- **WHEN** the failure is reported
- **THEN** the message reads "2 files added; 3 not added." followed by the reason, the two accepted documents appear in the list, the form stays open, and the button becomes "Retry remaining files", which sends only the three files that were not added

#### Scenario: Member removes a file or leaves the page

- **WHEN** the member removes a staged file from the form, or leaves the page while files are staged
- **THEN** the staged files that were not turned into documents are discarded

#### Scenario: Processing notice

- **WHEN** the upload form holds files to process
- **THEN** it shows a notice that processing consumes model tokens and how many files will be processed

#### Scenario: Preview before processing

- **WHEN** a staged file is a PDF, plain text, Markdown, HTML, CSV or JSON/JSONL file
- **THEN** the member can preview it from the form before processing

#### Scenario: Staged file is never confirmed

- **WHEN** 24 hours have passed since a file was staged and it was never confirmed
- **THEN** the staged file can no longer be claimed

### Requirement: Check plan quota and model setup before processing

Before sending files for processing the Documents page SHALL verify that the knowledge base's models are ready for ingestion (see [knowledge-space-settings](../knowledge-space-settings/spec.md)) and, on Dify Cloud, that the workspace has remaining document count and vector storage. If a check fails or cannot be completed the page SHALL NOT send any file. Quota SHALL be re-read at the moment of confirmation. Service-side admission: knowledge-fs: `openspec/specs/document-ingestion/spec.md`.

#### Scenario: Document limit reached

- **GIVEN** a Cloud workspace that has used its document quota
- **WHEN** a member adds files or presses "Start processing"
- **THEN** no document is created and the message "The workspace document limit has been reached. Delete documents or upgrade the plan before adding more." is shown

#### Scenario: Quota cannot be verified

- **WHEN** the quota or vector storage usage cannot be read, or vector usage is reported as unknown
- **THEN** no document is created and the member is told the quota could not be verified and to try again later

#### Scenario: Models are not configured

- **GIVEN** a knowledge base whose required models are not set up
- **WHEN** a member presses "Start processing"
- **THEN** the model setup prompt is shown instead of creating documents, and nothing is processed until setup is complete

### Requirement: Report malware scan outcomes per file

When malware scanning applies to the knowledge base, the system SHALL scan each file before it becomes a document and SHALL NOT pass a rejected file on for processing. A rejection SHALL be shown under the affected file with its reason and SHALL NOT stop the other files of the same upload from being processed. A Retry action SHALL be offered for a file only when trying again can succeed.

#### Scenario: Malware detected in one of three files

- **WHEN** the scanner reports a threat in one file of a three-file upload
- **THEN** the other two files become documents, the form stays open, and the infected file shows that it was blocked, the detected threat names, the scanner name and that the original file has been deleted, with no Retry action

#### Scenario: Scanner is temporarily unavailable

- **WHEN** the scanner cannot be reached for a file
- **THEN** that file shows that the scanner is temporarily unavailable and that it was not processed, and offers Retry for that file alone

#### Scenario: Scan does not finish in time

- **WHEN** a scan is still running after 40 result checks
- **THEN** the file shows that it is still being scanned and can be retried later, and no document is created for it

#### Scenario: File cannot be scanned

- **WHEN** the scanner reports a file as encrypted or password-protected, too large for the scanning service, or unsupported
- **THEN** the file is not processed and the specific reason is shown under it

#### Scenario: Scan is still running

- **WHEN** the scan of a file has not finished
- **THEN** the file shows "Scanning for malware…" and the system keeps asking for the result every 3 seconds for up to 40 attempts

### Requirement: List documents with their source, revision, status and last update

The system SHALL list the knowledge base's documents with title, active revision number, source name, status and last update time, each title linking to the document's detail view. Each document SHALL show exactly one status: Ready, Queued, Processing, Failed or Disabled. The page SHALL state that failed processing never interrupts retrieval because the last ready revision stays available.

#### Scenario: Failed document shows its reason

- **GIVEN** a document whose processing failed
- **WHEN** a member inspects its Failed status
- **THEN** a plain-language reason is shown (for example that the parser could not read the file) without internal identifiers or provider error text

#### Scenario: Text is ready but the knowledge graph is not

- **GIVEN** a legacy task reported successful publication with separate graph processing still pending or failed
- **WHEN** the list is shown
- **THEN** the document is Ready and additionally shows "Text is searchable. The knowledge graph is being completed." or, after a failure, "Text is searchable. The knowledge graph is incomplete because graph processing failed."

#### Scenario: Empty knowledge base

- **WHEN** the knowledge base has no documents
- **THEN** the page shows "No documents yet" with guidance to upload files or connect a source, and no Tasks entry point

#### Scenario: Documents cannot be loaded

- **WHEN** the document list fails to load for a reason other than permission
- **THEN** the page shows "Documents couldn't load" with a Retry action; if rows were already loaded they stay visible beside the error

#### Scenario: Uploaded document

- **WHEN** a document was uploaded rather than brought in by a source
- **THEN** its source reads "Manual upload"

#### Scenario: How the status is determined

- **WHEN** the list shows a document
- **THEN** its status is Disabled when the document is turned off or is being removed; otherwise the status is derived from the latest processing task of the newest revision, falling back to the document's own state

#### Scenario: Later re-index is interrupted

- **GIVEN** a document whose earlier revision is still published
- **WHEN** a later re-index of the document is interrupted
- **THEN** the document remains Ready

### Requirement: Filter, search and page through documents

The system SHALL let members filter the list by status and search it by text, and SHALL keep both in the page address so that a link or reload restores them. Results SHALL be loaded page by page with a "Load more" action. While a filter or search is active and more matching pages may exist, the system SHALL say so and SHALL NOT allow selecting documents until the results are complete.

#### Scenario: No match

- **WHEN** a search or filter matches no document and all pages have been read
- **THEN** the list shows "No documents match this search."

#### Scenario: Filtered results are incomplete

- **GIVEN** a status filter is active and further result pages have not been loaded
- **WHEN** the member looks at the list
- **THEN** "More documents may match. Load more to continue searching." is shown and row and select-all checkboxes are unavailable until the remaining pages are loaded

#### Scenario: Loading the next page fails

- **WHEN** a "Load more" request fails
- **THEN** the already loaded rows stay, an error with Retry replaces "Load more", and selection stays unavailable while a filter is active

#### Scenario: Status filter options

- **WHEN** a member opens the status filter
- **THEN** it offers All status, Ready, Queued, Processing, Failed and Disabled

#### Scenario: Search while typing

- **WHEN** a member types in the search field
- **THEN** the search is sent to the server 300 ms after typing stops

### Requirement: Select documents and act on up to 100 at once

The system SHALL let members with write or download permission select documents individually or all loaded matches at once, and SHALL show a bulk bar with the selected count and the bulk actions. Bulk re-index, availability change and removal SHALL be refused for more than 100 documents. Documents that are being removed SHALL NOT be selectable. After a bulk action, documents the action could not be applied to SHALL remain selected and the rest SHALL be deselected.

#### Scenario: More than 100 documents selected

- **WHEN** a member selects 101 documents
- **THEN** the explanation "Select up to 100 documents to re-index or remove." is shown, Re-index, Download, Disable/Enable and Remove are unavailable, and no request is sent

#### Scenario: Selection contains a processing document

- **GIVEN** a selection that includes a queued or processing document
- **WHEN** the bulk bar is shown
- **THEN** Re-index, Download and Disable/Enable are unavailable

#### Scenario: Bulk availability target

- **WHEN** every selected document is disabled
- **THEN** the availability action reads Enable; otherwise it reads Disable, and it is not offered at all when a failed document is selected

#### Scenario: Another member changed a selected document

- **GIVEN** one of the selected documents was changed or removed by someone else after the list loaded
- **WHEN** the member applies a bulk Disable
- **THEN** the other documents are disabled, the changed document stays selected, and a warning asks the member to try again

#### Scenario: Bulk bar actions

- **WHEN** one or more documents are selected
- **THEN** the bulk bar shows the selected count and, in this order, Re-index, Download, Disable or Enable, Remove, and a clear-selection control

### Requirement: Rename a document

The system SHALL let a member with write permission change a document's display name from its row menu. The new name SHALL be trimmed and SHALL be saved only when it is non-empty and differs from the current name. Renaming SHALL NOT start processing or change the document's content.

#### Scenario: Unchanged or blank name

- **WHEN** the name field is empty, contains only spaces, or equals the current name
- **THEN** Save is unavailable

#### Scenario: Save fails

- **WHEN** the rename request fails for a reason other than permission
- **THEN** the dialog stays open with the typed name and an error message is shown

### Requirement: Download original files

The system SHALL let a member with document-download permission download the original file of a document from its row menu, and several selected documents as one ZIP archive named `knowledge-documents.zip`. Download SHALL be available for documents with a published revision and for failed documents, and SHALL NOT be available while a document is queued or processing. A ZIP download SHALL be refused when it covers more than 100 documents or more than 500 MB in total.

#### Scenario: Failed document

- **GIVEN** a document whose processing failed before any revision was published
- **WHEN** a member chooses Download
- **THEN** the originally uploaded file is downloaded

#### Scenario: Selection contains a document that cannot be downloaded

- **WHEN** any selected document is queued or processing
- **THEN** the bulk Download action is unavailable

#### Scenario: Member lacks download permission

- **WHEN** a member without document-download permission opens a row menu or requests a download directly
- **THEN** Download is unavailable in the menu and a direct request is rejected as forbidden

### Requirement: Enable and disable documents

The system SHALL let a member with write permission disable a ready document and enable a disabled one, from the row menu or for a selection. A disabled document SHALL show the status Disabled and SHALL NOT be offered Re-index until it is enabled. A document's status SHALL NOT be derived from the status of its data source. What disabling means for processing and source syncs: knowledge-fs: `openspec/specs/document-ingestion/spec.md` and `openspec/specs/sources/spec.md`.

#### Scenario: Disable and re-enable

- **WHEN** a member disables a ready document and later enables it from the same menu entry
- **THEN** each action sends one availability change for that document, and its status reads Disabled and then Ready again

#### Scenario: Document changed since it was loaded

- **GIVEN** another member changed the document after the list loaded
- **WHEN** the member toggles its availability
- **THEN** the change is not applied, the list refreshes, and the message "We couldn't update this task. Refresh and try again." is shown

#### Scenario: Document is queued, processing or failed

- **WHEN** a document is queued, processing or failed
- **THEN** the enable/disable action is unavailable while the document is queued or processing, and is not offered for a failed document

### Requirement: Remove documents permanently after confirmation

The system SHALL remove a document, or the selected documents, only after the member confirms a "Delete?" prompt, and SHALL offer no undo. While a removal is in progress the prompt SHALL NOT be dismissible. Each removal SHALL name the revision of the document the page loaded, so that the service can refuse to delete a newer state (knowledge-fs: `openspec/specs/document-ingestion/spec.md`).

#### Scenario: Member cancels the prompt

- **WHEN** the member opens the delete prompt and cancels
- **THEN** the document remains and nothing is sent

#### Scenario: Document was already removed elsewhere

- **GIVEN** the delete prompt is open for a document another member has just removed
- **WHEN** the member confirms
- **THEN** the prompt closes without an error and the document is no longer listed

#### Scenario: Partial bulk removal

- **WHEN** a bulk removal succeeds for some documents and is rejected for others
- **THEN** the message reports how many were removed and how many could not be removed, and the rejected documents stay selected

### Requirement: Confirm re-indexing and overwrite in-place passage edits

The system SHALL ask for confirmation before every re-index started from a row, from a selection, or from the document detail view, and SHALL warn in that confirmation that the source file's content will overwrite edits made to chunks inside the knowledge base. Re-index SHALL be unavailable for queued, processing and disabled documents, and SHALL first require ready models (see [knowledge-space-settings](../knowledge-space-settings/spec.md)).

#### Scenario: Member cancels the confirmation

- **WHEN** the member opens the re-index confirmation and presses Cancel
- **THEN** the confirmation closes and no re-index request is sent

#### Scenario: Confirm pressed twice

- **WHEN** the member presses the confirm button twice in quick succession
- **THEN** exactly one re-index is started

#### Scenario: Re-index becomes impossible while the confirmation is open

- **GIVEN** the confirmation is open
- **WHEN** the document starts processing, the selection stops being re-indexable, or write permission is lost
- **THEN** the confirmation closes and does not reopen by itself

#### Scenario: Some selected documents cannot be re-indexed

- **WHEN** a bulk re-index is accepted for some documents while others no longer exist, are disabled, or are refused for quota
- **THEN** the accepted documents are queued, a warning explains the rest (for example "3 documents queued; 1 no longer exist."), and the documents that were not queued stay selected

#### Scenario: What the confirmation says

- **WHEN** the re-index confirmation is shown
- **THEN** it is titled "Reindex from the source file?" and states that re-indexing rebuilds every chunk and index entry from the source file, that edits made to chunks inside the knowledge base (such as adopting another document's statement when resolving a conflict in [knowledge-tidy](../knowledge-tidy/spec.md)) will be overwritten by the source file's content, and that search keeps using the current index until re-indexing finishes; for a selection, it names the number of selected documents

### Requirement: Distinguish the latest processing status from the published revision

The Documents page SHALL report the state of the latest applicable document task separately from the availability of a published revision. It SHALL NOT treat intermediate text as a new publication. A failure from an older revision SHALL NOT override the active revision. The publication rules for new builds and the compatibility rules for earlier graph tasks are in `knowledge-fs: openspec/specs/document-ingestion/spec.md`.

#### Scenario: A new document is still being built

- **GIVEN** an enabled document has no published revision
- **WHEN** its first processing task is still running, including any required graph work
- **THEN** the document is Processing and has no separate notice claiming its text is already searchable

#### Scenario: Rebuild fails or is interrupted

- **GIVEN** a confirmed re-index of a document with a published revision
- **WHEN** the service reports the rebuild as failed or interrupted
- **THEN** an interrupted rebuild leaves the document Ready, while a failed task for the newest revision shows Failed
- **AND** the previously published revision remains available in either case

#### Scenario: Retry a separate graph repair

- **GIVEN** a legacy task succeeded with searchable text and reports a retryable failure for its separate graph work
- **WHEN** an editor retries that graph task from the Tasks panel
- **THEN** the document stays Ready and the graph notice changes from failed to pending
- **AND** the pending repair offers neither another retry nor an interrupt action

### Requirement: Show background tasks and what needs attention

The system SHALL provide a Tasks panel listing the knowledge base's background tasks with what they act on, their state and their progress. The Tasks button SHALL show the number of tasks needing attention. Task and document states SHALL update without a page reload while work is active.

#### Scenario: No tasks

- **WHEN** the panel is opened and the knowledge base has no background tasks
- **THEN** it shows "No background tasks yet."

#### Scenario: Long task history

- **GIVEN** more than 100 tasks, most of them completed
- **WHEN** the panel is opened
- **THEN** it shows up to 100 tasks at a time, always including the newest failed, interrupted and active tasks so that they remain actionable, and offers to load more

#### Scenario: Tasks cannot be loaded

- **WHEN** the task list fails to load
- **THEN** the document list stays usable and the page shows "We couldn't load background tasks. Try again." with a Retry action

#### Scenario: Panel description and task states

- **WHEN** a member opens the Tasks panel
- **THEN** it is described as "Document adds, source syncs, and re-index jobs." and each task shows one of the states Preparing, Queued, Processing with percentage, Waiting to retry, Completed, Failed, Interrupted or Superseded

#### Scenario: What counts as needing attention

- **WHEN** the Tasks button shows its count
- **THEN** the count covers active tasks, failed tasks, interrupted tasks, and published documents whose knowledge graph is incomplete

#### Scenario: States update while work is active

- **WHEN** a task is active and its state changes on the server
- **THEN** the task and document states shown are at most about 5 seconds behind the server, without a page reload

### Requirement: Dismiss finished tasks

The system SHALL let a member dismiss a finished task and SHALL offer an Undo immediately afterwards. Dismissals SHALL be remembered in the member's browser for that knowledge base. An active task SHALL NOT be dismissible.

#### Scenario: Dismiss and undo

- **WHEN** a member dismisses a failed task and then presses Undo
- **THEN** the task leaves the panel and the attention count, then returns to both

#### Scenario: Dismissal is remembered

- **WHEN** a member dismisses a finished task and later opens the same knowledge base again in the same browser
- **THEN** the task is still dismissed

#### Scenario: Active task

- **WHEN** a task is still active
- **THEN** it offers no dismiss action

### Requirement: Explain task failures in plain language

For a failed task the system SHALL show a plain-language explanation chosen from the failure's code or category, the stage at which processing stopped when known, and a support reference when available, and SHALL NOT show raw provider or internal error text.

#### Scenario: Failed task with a known stage

- **WHEN** a member looks at a failed task whose failing stage is known
- **THEN** the task shows a plain-language explanation and the stage, for example "Failed while parsing the document", plus a support reference when one is available, and no raw provider or internal error text

### Requirement: Offer retry, interrupt and recovery for tasks

The system SHALL let a member with write permission interrupt an active task that allows it and retry a failed or interrupted task that is retryable, from the Tasks panel; a failed document's row menu SHALL offer Retry in place of Re-index. When a failure requires another action, the panel SHALL link to that action instead. A failed interrupt or retry SHALL be reported next to that task.

#### Scenario: The embedding model changed during processing

- **GIVEN** the service reports that the embedding model changed while a document was processing and allows a manual retry
- **WHEN** an editor examines the failure
- **THEN** the explanation asks the editor to retry so the document's vectors can be rebuilt with the current model
- **AND** the recovery action is Retry without a link to change model settings

#### Scenario: Original file is missing

- **WHEN** a task failed because the stored original file no longer exists
- **THEN** the explanation reads "The original file is no longer available. Upload the document again." and the task links to the upload form instead of offering Retry

#### Scenario: Interrupt an active task

- **WHEN** a member presses Interrupt on a processing task
- **THEN** one interrupt request is sent, the task becomes Interrupted, and the document list refreshes; a document with an earlier published revision remains Ready

#### Scenario: Retry is rejected

- **WHEN** a retry is rejected, for example because the workspace vector storage limit has been reached
- **THEN** the reason is shown beside the task, the task stays failed, and write actions are not locked

#### Scenario: Member cannot write

- **WHEN** a member without document-write permission opens the Tasks panel
- **THEN** tasks and their failure explanations are visible, and Interrupt, Retry and recovery links are not offered

#### Scenario: Failure requires another action

- **WHEN** a task failed for a reason that Retry cannot fix
- **THEN** the panel links to knowledge base settings for a model problem, to the Sources page for a source problem, or to the upload form when the file must be uploaded again
