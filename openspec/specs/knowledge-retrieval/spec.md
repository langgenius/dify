# Knowledge Retrieval Test

## Purpose

Define the Retrieval Test page of an Agent Knowledge Base: how a workspace member asks a real question (text, images, or both), which retrieval mode answers it, what comes back as evidence, and how runs are kept, reopened and shared by link. It guarantees that what the tester sees is what the knowledge base would actually return for that question, and that every run leaves a record that can be reopened or turned into quality data. What the KnowledgeFS service retrieves for a query — the pipeline of each mode, how query images are searched, ranking, research tasks, and what a stored record still discloses — is specified in the KnowledgeFS repository (`knowledge-fs: openspec/specs/retrieval/spec.md`); this capability specifies the page and the console API around it. It does not cover the tools that agents use to search over MCP ([knowledge-agent-access](../knowledge-agent-access/spec.md)), retrieval and model settings or who holds which role ([knowledge-spaces](../knowledge-spaces/spec.md)), document content and the document viewer ([knowledge-documents](../knowledge-documents/spec.md)), or the management of golden questions, bad cases and evaluations ([knowledge-quality](../knowledge-quality/spec.md)).

## Requirements

### Requirement: Compose a Query From Text, Images, or Both

The Retrieval Test page SHALL let a user with query permission compose a query of up to 2,000 characters of text, attached images, or both, and run it with the **Run** button or with Ctrl/Cmd+Enter in the query field. A run SHALL require non-blank text or at least one attached image; the text SHALL be sent with leading and trailing whitespace removed. The console API SHALL reject a query that carries neither text nor an image, or whose text exceeds 16,000 characters.

#### Scenario: Run an image-only query

- **GIVEN** the query field is empty and one image has finished uploading
- **WHEN** the user selects **Run**
- **THEN** the query is sent with the image and no text, and its record is listed under the label "Query images"

#### Scenario: Nothing to ask

- **GIVEN** the query field contains only spaces and no image is attached
- **WHEN** the user looks at the composer or presses Ctrl/Cmd+Enter
- **THEN** **Run** is disabled and no query is sent

### Requirement: Open admitted streams behind a console access gateway

The console SHALL preserve same-origin browser access to the gateway when opening an admitted query or research stream. It SHALL NOT send browser credentials to another origin. The short-lived capability bound to the request remains mandatory, even for a signed-in member.

#### Scenario: Open a stream through the console gateway

- **GIVEN** a member has passed the console access gateway and received a stream capability
- **WHEN** the member runs a query or resumes research on the same origin
- **THEN** the stream uses the existing gateway session and the issued capability together

#### Scenario: Open a stream on a different origin

- **WHEN** an admitted stream is hosted on a different origin
- **THEN** the console presents the stream capability without sending browser credentials

### Requirement: Filter an Interactive Query by Metadata

The console and service APIs SHALL accept optional metadata filters on interactive text and image queries, scoped to the authorised knowledge base and current request. Filters MAY constrain creation dates, document types, entities, freshness, languages, node kinds, sources, tags and custom metadata. Each list SHALL contain at most 100 values and a custom metadata group SHALL contain at most 50 typed conditions combined by AND or OR.

#### Scenario: Pass filters through admission and streaming

- **GIVEN** a caller supplies tags and a custom metadata condition
- **WHEN** the caller requests admission and opens the resulting stream
- **THEN** the normalised filters accompany the query in the authorised knowledge base
- **AND** a later query without filters in the same session carries no filters

#### Scenario: Reject an invalid query filter

- **WHEN** a caller supplies an internal node selector, permission override, oversized list or invalid custom comparison
- **THEN** admission is refused without issuing a capability and a direct attempt to open the stream is rejected without forwarding the query

### Requirement: Set Custom Metadata Conditions in the Composer

For **Fast** and **Deep**, the composer SHALL let a user filter by existing metadata fields using typed comparisons. Applying conditions SHALL keep them visible when switching between these modes. **Research** tasks cannot accept filters, so selecting **Research** SHALL require clearing any active filters. Closing an unfinished edit SHALL leave the previous selection intact.

#### Scenario: Apply and clear a metadata condition

- **GIVEN** a user has selected a numeric metadata field
- **WHEN** the user applies a comparison against zero, switches to **Deep** and runs the query
- **THEN** the query includes the numeric comparison and **Research** stays unavailable until the user clears the condition
- **AND** the next query after clearing has no metadata filters

### Requirement: Bound Query Images

A query SHALL carry at most 4 images, each a GIF, JPEG, PNG or WebP file of at most 10 MB, with at most 32 MB in total. The composer SHALL refuse files outside these bounds before uploading them and SHALL explain why. The console API SHALL enforce the same bounds again when the query is admitted and SHALL additionally reject an image reference that is repeated, that does not exist, or that was not uploaded by the calling user.

#### Scenario: Attach a fifth image

- **GIVEN** three images are already attached
- **WHEN** the user picks two more images
- **THEN** only one is added, the message "You can attach up to 4 images." is shown, and **Add images** becomes disabled

#### Scenario: Pick an unsupported or oversized file

- **WHEN** the user picks a 12 MB PNG or a PDF file
- **THEN** the file is not uploaded and the composer shows "Only GIF, JPEG, PNG, or WebP images up to 10 MB each and 32 MB total are supported."

#### Scenario: Reference another user's upload through the API

- **WHEN** an API caller admits a query whose image reference belongs to a different user
- **THEN** the request is rejected as not found and no query runs

### Requirement: Upload Each Query Image Independently

Each selected image SHALL appear in the composer immediately with its own upload progress, its own retry action if the upload fails, and its own remove action. **Run** and the keyboard shortcut SHALL stay disabled while any selected image is still uploading or has failed, so that no selected image is silently left out of a run. A removed image SHALL never attach to the query, even if its upload finishes later.

#### Scenario: One upload fails

- **GIVEN** two images were selected and one upload failed
- **WHEN** the user looks at the composer
- **THEN** the successful image stays attached, the failed one offers a retry, "Image upload failed. Try again." is shown, and **Run** is disabled until the failed image is retried successfully or removed

#### Scenario: Remove an image mid-upload

- **GIVEN** an image is still uploading
- **WHEN** the user removes it and the upload completes afterwards
- **THEN** the image is not attached to the query

### Requirement: Offer Fast, Deep and Research Retrieval Modes

The composer SHALL offer exactly three retrieval modes, named **Fast**, **Deep** and **Research**, with **Fast** selected by default; the automatic mode selector available to other callers SHALL NOT be offered on this page. For a **Fast** or **Deep** run the result panel SHALL show the retrieved chunks and no generated answer; for a **Research** run it SHALL show the generated answer followed by the evidence it cites.

#### Scenario: Fast returns chunks without an answer

- **WHEN** the user runs a query in **Fast** mode
- **THEN** the result panel is titled "Retrieval result", lists the retrieved chunks, and shows no generated answer

#### Scenario: Research returns an answer with evidence

- **WHEN** the user runs a query in **Research** mode and the task completes
- **THEN** the result panel is titled "Research result" and shows a generated answer followed by the chunks it was based on

#### Scenario: Open the composer

- **WHEN** a user opens the Retrieval Test page
- **THEN** the mode control offers **Fast**, **Deep** and **Research** only, **Fast** is selected, and no automatic mode is offered

### Requirement: Require the Models the Selected Mode Needs

Before sending a run, the page SHALL check that the knowledge base's models are ready for the selected mode. When they are not, the page SHALL open the model setup dialog instead of sending anything, and SHALL show a banner linking to the model settings while the configuration is incomplete. Model configuration itself is defined in [knowledge-spaces](../knowledge-spaces/spec.md).

#### Scenario: Models are not ready for the selected mode

- **GIVEN** the knowledge base's models are not ready for **Research**
- **WHEN** the user runs a query in **Research** mode
- **THEN** the model setup dialog opens, and no research plan or task is requested

### Requirement: Run One Fast or Deep Query at a Time

A **Fast** or **Deep** run SHALL stream its results into the result panel as they arrive. While it is running the composer SHALL be locked and the result panel SHALL show a loading state; a second trigger SHALL NOT start a second run. When the run completes it SHALL be saved as a record, selected, and shown with the number of chunks and the time it took. On Dify Cloud, a workspace over its knowledge request rate limit SHALL have the run rejected with the rate-limit message.

#### Scenario: Run is triggered twice

- **GIVEN** a **Fast** run has been triggered and has not yet been admitted
- **WHEN** the user triggers **Run** again
- **THEN** exactly one query is admitted

#### Scenario: A run takes a long time

- **GIVEN** a **Fast** run is still streaming
- **WHEN** the user tries to edit the query, change the mode, add an image, or press Ctrl/Cmd+Enter
- **THEN** the composer stays disabled and no additional query is sent

### Requirement: Present Retrieved Chunks as Evidence

Each retrieved chunk SHALL be shown as an evidence card with its title, its full text, its relevance score, its source document name, and, when known, the document revision and page. A card SHALL show a bounded number of image thumbnails and a count for the rest. The panel SHALL initially show only the first chunks of a result, SHALL offer to show all of them, and SHALL then offer **Load more** while further pages remain.

#### Scenario: Expand the chunk list

- **GIVEN** a completed **Fast** run returned 8 chunks
- **WHEN** the user selects "Show all 8 chunks"
- **THEN** all 8 evidence cards are shown

#### Scenario: A later page of evidence fails to load

- **GIVEN** the first page of a record's evidence is shown
- **WHEN** loading the next page fails
- **THEN** the chunks already loaded stay visible, a "Retrieval failed" notice is shown with **Retry**, and **Retry** requests only the failed page again

#### Scenario: Read an evidence card

- **WHEN** an evidence card is shown
- **THEN** its score is a number between 0 and 1 shown to two decimals, a positive score below 0.01 is shown as "<0.01", and the document revision and page, when known, read "Rev n" and "Page n"

#### Scenario: A chunk carries more than four images

- **WHEN** an evidence card is shown for a chunk with more than 4 images
- **THEN** the card shows 4 image thumbnails and a "+N" count for the rest

#### Scenario: See the first chunks of a result

- **WHEN** a result with more chunks than the initial number is first shown
- **THEN** the panel shows the first 3 chunks, or the first 5 for a **Research** result, and offers "Show all N chunks"

#### Scenario: Load further pages of evidence

- **GIVEN** all chunks loaded so far are shown and further pages remain
- **WHEN** the user selects **Load more**
- **THEN** the next page of up to 100 chunks is added, and **Load more** stays offered while further pages of 100 remain

### Requirement: Open Evidence in Its Source Document

An evidence card SHALL offer **Open**, which takes the user to the source document positioned at that chunk and at the revision the chunk came from; the document view itself is defined in [knowledge-documents](../knowledge-documents/spec.md). Evidence the service returns as unavailable, because its document was deleted or the user may no longer view it, SHALL stay in the result as an unavailable card that shows neither the old text nor **Open**, without hiding the rest of the result.

#### Scenario: Open a chunk

- **WHEN** the user selects **Open** on an evidence card
- **THEN** the source document opens at that chunk and revision

#### Scenario: One cited document was deleted

- **GIVEN** a saved record cites two documents and one of them has been deleted
- **WHEN** the user reopens the record
- **THEN** the chunk from the remaining document is shown normally and the other card states that the evidence passage is no longer available, with no **Open** action

#### Scenario: The source document cannot be resolved

- **GIVEN** an evidence card whose source document has to be looked up before it can be opened
- **WHEN** the user selects **Open** and the document can no longer be found
- **THEN** the user stays on the page and is told the document may have been removed or that they may not have access

### Requirement: Distinguish Empty, No-Result and Failed Outcomes

The result panel SHALL distinguish four situations, each with its own message: no run exists yet, a run completed without any chunk, a run failed, and a saved record could not be loaded. A knowledge base that has no published content yet SHALL be presented as "No chunks retrieved" rather than as a failure. A failed **Fast** or **Deep** run SHALL remain in the record list, marked as failed.

#### Scenario: Query a knowledge base with nothing published

- **GIVEN** the knowledge base has no published content
- **WHEN** the user runs a query
- **THEN** the panel shows "No chunks retrieved" and no error

#### Scenario: A run fails

- **WHEN** a **Fast** run fails with a server-provided reason
- **THEN** the panel shows "Retrieval failed" with that reason and **Retry**, the run appears in Records as failed, and **Retry** sends the query again

#### Scenario: A run returns no chunk

- **WHEN** a run completes without any chunk
- **THEN** the panel shows "No chunks retrieved" with advice to reword the query or record a bad case

#### Scenario: A saved record cannot be loaded

- **WHEN** the user selects a saved record and it cannot be loaded
- **THEN** the panel shows "Retrieval failed" with **Retry**, and **Retry** reloads the record

### Requirement: Run Research as a Background Task

Starting a **Research** run SHALL first request a plan and then create a task using the planned budget and result count; only one task SHALL be created per trigger. The task runs in the KnowledgeFS service independently of the page; the page SHALL make it addressable by link and SHALL show its current state when that link is opened again. While the selected task is running the composer SHALL be locked and the panel SHALL show the task's stages and the chunks found so far.

#### Scenario: Start a research task

- **WHEN** the user runs a query in **Research** mode
- **THEN** a task is created with the planned budget and result count, the page address changes to identify that task, and the record list shows the task with its active stage and position, for example "Retrieving sources… · 2/4"

#### Scenario: Run is triggered twice while the task is being created

- **GIVEN** a **Research** run has been triggered and its task has not been created yet
- **WHEN** the user triggers **Run** again
- **THEN** exactly one task is created

#### Scenario: Try to run another query during research

- **GIVEN** the selected research task is still running
- **WHEN** the user presses Ctrl/Cmd+Enter in the query field
- **THEN** no new query or task is started

#### Scenario: Watch a running research task

- **GIVEN** the selected research task is running
- **WHEN** the user looks at the result panel
- **THEN** the panel shows "Researching…" with the elapsed time, a process log lists the four stages in order — planning, retrieving sources, analyzing findings, generating the result — with the active stage marked and each finished stage's duration, and the chunks found so far are listed under "Found so far (N)" before the task finishes

#### Scenario: Leave the page during research

- **GIVEN** a research task is running
- **WHEN** the user leaves the page and later opens the task's link
- **THEN** the page shows the task in the state the service now reports, and does not start a new task

### Requirement: Stream Research Progress and the Answer

While a research task is selected the page SHALL follow its progress live: stage changes SHALL update the process log, and the answer SHALL appear incrementally as it is written. If the live connection ends before the task finishes, the page SHALL ask for the progress after the last event it received, and it SHALL fall back to periodic refreshing when live progress is unavailable. A completed task SHALL show its saved final answer and evidence, also when it is reopened later.

#### Scenario: Watch the answer being written

- **GIVEN** a research task has reached the generating stage
- **WHEN** answer fragments arrive
- **THEN** the answer grows in place under "Generating result…" and the chunks already retrieved remain listed

#### Scenario: The live connection drops

- **GIVEN** a research task is running and its live progress connection times out
- **WHEN** the page reconnects
- **THEN** the page requests the events after the last one it received, and the process log shows each stage once

#### Scenario: Reopen a finished task

- **WHEN** the user opens a completed research record from history
- **THEN** the saved final answer and its evidence are shown, and the process log is collapsed

#### Scenario: Live progress is unavailable

- **GIVEN** a research task is running and live progress cannot be used
- **WHEN** the user keeps the task selected
- **THEN** the page refreshes the task every second until it finishes

#### Scenario: The task completes while it is watched

- **GIVEN** a research task's answer is being streamed
- **WHEN** the task completes
- **THEN** the process log collapses to "Completed in {duration}" and the saved final answer replaces the streamed text

### Requirement: Link Research Citations to Evidence

Numbered citations in a research answer, written as `[n]`, SHALL be links when `n` is between 1 and the number of evidence chunks shown for the task. Selecting a citation SHALL expand the evidence list if needed, scroll to the n-th evidence card and highlight it. A number outside that range, or one inside a code span or code block, SHALL be left as plain text.

#### Scenario: Jump from a citation to its chunk

- **GIVEN** a research answer cites `[4]` and only the first 5 chunks are expanded out of 7
- **WHEN** the user selects the `[4]` citation
- **THEN** the evidence list is fully expanded and the fourth evidence card is scrolled into view and highlighted

#### Scenario: Citation number has no matching chunk

- **GIVEN** a research answer contains `[12]` and 7 chunks are shown
- **WHEN** the answer is rendered
- **THEN** `[12]` is plain text and not a link

### Requirement: Cancel, Fail and Retry Research Tasks

A user with query permission SHALL be able to cancel a running research task with **Cancel**; a canceled task SHALL stay listed in history. When the service refuses a cancel, the page SHALL show an error and keep the state the service reports. A failed task SHALL keep the evidence found before the failure visible, and SHALL offer **Retry** only when the failure can be retried; when the failure requires a change first, it SHALL instead offer a link to where it can be fixed.

#### Scenario: Retry a failed research task

- **GIVEN** a research task that was run with one image has failed with a retryable error
- **WHEN** the user selects **Retry**
- **THEN** a new research task starts with the failed task's own query and image, not with whatever the composer currently holds, and **Retry** shows a pending state until it has started

#### Scenario: Failure needs configuration

- **GIVEN** a research task failed for a reason that requires a change first, for example because a model must be reconfigured
- **WHEN** the user opens the task
- **THEN** the failure offers a link to where it can be fixed (model settings, the source, or adding the document again) and no **Retry** button

#### Scenario: Cancel fails

- **WHEN** the user selects **Cancel** and the task can no longer be canceled
- **THEN** an error message is shown and the task keeps the state reported by the server

#### Scenario: Cancel a running task

- **GIVEN** a running research task that has already found some evidence
- **WHEN** a user with query permission selects **Cancel**
- **THEN** the task is kept in history, marked "Canceled", with whatever evidence it had found

#### Scenario: A task fails after finding evidence

- **WHEN** a research task fails after some chunks were found
- **THEN** the panel shows "Retrieval failed" with a reason, and the evidence found before the failure stays visible

### Requirement: Keep a History of Records

The page SHALL list the records visible to the member under **Records**, newest first, combining single-query runs and research tasks. **Load more** SHALL fetch older records. The list SHALL label queries by origin and offer a filter by origin. Opening the page without a selection SHALL select the newest record. The knowledge service determines which private tests and shared records the member can see (`knowledge-fs: openspec/specs/retrieval/spec.md`).

#### Scenario: Filter to workflow queries

- **GIVEN** the history contains console tests and workflow queries
- **WHEN** the user selects the **Workflow** filter
- **THEN** only workflow records remain, each labelled "Workflow"

#### Scenario: First visit to a new knowledge base

- **GIVEN** no query has ever been run against the knowledge base
- **WHEN** the user opens the page
- **THEN** the result panel shows "No test runs yet" and Records shows "Your retrieval runs will appear here."

#### Scenario: Queries from other callers

- **GIVEN** the member has access to records from workflow nodes, the service API, agents and MCP clients
- **WHEN** the user opens Records
- **THEN** those queries are listed together with the console's own runs, each labelled with its origin, and the filter offers the options **All**, **Retrieval tests** and **Workflow**

#### Scenario: Read a record row

- **WHEN** the user looks at a record in the list
- **THEN** it shows its query, or "Query images" for an image-only query, and the number of attached images
- **AND** a completed query with both count and duration shows "N chunks in {duration}", an active research task shows its stage and a failed run shows its failure

#### Scenario: Read a workflow record without timing data

- **GIVEN** a completed workflow record has a known chunk count but no reliable elapsed time
- **WHEN** the member opens Records
- **THEN** the row shows the count, including zero, and omits the duration

#### Scenario: A measured duration is zero

- **GIVEN** the service reports a completed workflow query with no matches and a measured duration of zero milliseconds
- **WHEN** the member opens Records
- **THEN** the row displays both the zero chunk count and the zero duration

#### Scenario: Open the page with existing records

- **GIVEN** single-query runs and research tasks exist and the page address selects none of them
- **WHEN** the user opens the page
- **THEN** both kinds are listed together newest first and the newest record is selected

#### Scenario: Load older records

- **GIVEN** more records exist than the list has loaded
- **WHEN** the user selects **Load more**
- **THEN** older single-query runs and research tasks are added to the list

### Requirement: Restore a Record Into the Composer

Selecting a record SHALL show its result and SHALL load its query text, mode and query images into the composer so that it can be re-run or adjusted. A saved record's query image SHALL be previewed only while the viewing user still owns the uploaded file; otherwise a named placeholder SHALL be shown in its place. Once the user has started editing the composer, records that load or refresh afterwards SHALL NOT replace the unsent draft.

#### Scenario: Reopen a record that had an image

- **GIVEN** a saved record was run with text and one image the user uploaded
- **WHEN** the user selects that record
- **THEN** the composer shows the same text, mode and image, and the result panel shows the image above the result

#### Scenario: The record's image file no longer belongs to the viewer

- **GIVEN** a saved record was run with an image whose uploaded file the viewing user does not own or that has been removed
- **WHEN** the user selects that record
- **THEN** a placeholder carrying the image's name is shown instead of the picture

#### Scenario: History arrives after the user started typing

- **GIVEN** the user began typing a new query before the history finished loading
- **WHEN** the history loads
- **THEN** the typed draft is kept and is not replaced by the newest record's query

#### Scenario: Select another record during an upload

- **GIVEN** an image upload is still in progress in the composer
- **WHEN** the user selects another record and the upload finishes afterwards
- **THEN** the upload is dropped and the image is not attached to the composer

### Requirement: Address Records by Link

The page address SHALL identify the selected record, so that a link reopens the same single-query record or research task, including one older than the first page of history. Browser back and forward SHALL move between previously selected records. A link MAY additionally ask for a re-test of a single-query record, which the page SHALL run exactly once. A linked record that cannot be loaded SHALL show a failure with **Retry** instead of an empty result.

#### Scenario: Open a link to an old research task

- **GIVEN** a link identifies a research task that is not among the most recent records
- **WHEN** the user opens the link
- **THEN** the task loads with its answer and evidence, showing a loading state until it arrives

#### Scenario: Open a re-test link

- **WHEN** the user opens a link that asks to re-test a saved single-query record
- **THEN** that record's query is run exactly once with its original mode and images, the new run is selected, and the run is not repeated when the page re-renders

#### Scenario: The linked record fails to load

- **WHEN** the detail of a linked research task cannot be loaded
- **THEN** the panel shows "Retrieval failed" with **Retry**, and **Retry** loads it again

### Requirement: Turn a Result Into Quality Data

For a completed result, a user with edit permission SHALL be offered **Make bad case** and **Keep golden question**, and after either action the panel SHALL show that the result was saved, with **View in Quality**. A record that already has an unresolved bad case SHALL show "Saved as bad case" instead of the actions. What happens to golden questions and bad cases afterwards is defined in [knowledge-quality](../knowledge-quality/spec.md).

#### Scenario: Flag a poor result

- **GIVEN** a completed record whose chunks do not answer the question
- **WHEN** an editor selects **Make bad case** and then **Retrieval miss**
- **THEN** a bad case is recorded for that record and the panel shows "Saved as bad case" with **View in Quality** leading to the Bad cases tab

#### Scenario: The record was flagged in the meantime

- **GIVEN** another editor has already recorded an unresolved bad case for the same record
- **WHEN** an editor selects **Make bad case**
- **THEN** no second bad case is created and the panel shows "Saved as bad case"

#### Scenario: Saving the golden question fails

- **WHEN** an editor confirms the golden-question dialog and the save is rejected
- **THEN** the dialog stays open with the reason shown next to its buttons, and the result is not marked as saved

#### Scenario: Choose a bad case reason

- **WHEN** an editor selects **Make bad case** on a completed result
- **THEN** the reasons **Low score** and **Retrieval miss** are offered

#### Scenario: Keep a result as a golden question

- **GIVEN** a completed result with retrieved chunks
- **WHEN** an editor selects **Keep golden question** and saves the dialog
- **THEN** the golden-question dialog opened pre-filled with the query and with the retrieved chunks offered as expected evidence, and after saving the panel shows "Saved as golden question" with **View in Quality**

#### Scenario: The result has no saved single-query record

- **WHEN** an editor looks at a completed result that has no saved single-query record
- **THEN** **Make bad case** is not offered

#### Scenario: The result has no chunks

- **WHEN** an editor looks at a completed result that has no chunks
- **THEN** **Keep golden question** is not offered

### Requirement: Separate Query Permission From Quality Editing

Running queries, starting and canceling research tasks, and opening a record's detail and evidence SHALL require query permission on the knowledge base; listing records SHALL require read permission; recording a bad case or a golden question SHALL require edit permission. The console API SHALL enforce the same rules regardless of what the page shows. Roles and their permissions are defined in [knowledge-spaces](../knowledge-spaces/spec.md).

#### Scenario: Member without query permission

- **GIVEN** a user who can read the knowledge base but has no query permission
- **WHEN** the user opens the Retrieval Test page
- **THEN** past records are listed, a restriction notice is shown, the composer is disabled, and no query, plan or research task is requested

#### Scenario: Viewer inspects a result

- **GIVEN** a user with query permission and without edit permission, for example with the Viewer role
- **WHEN** the user runs a test and opens the completed record
- **THEN** the test runs, the chunks are shown and can be inspected, and neither **Make bad case** nor **Keep golden question** is offered

## Verification References

- [coverage-gaps.md](./coverage-gaps.md) lists the scenarios that no test fully verifies; every other scenario is referenced by the test that verifies it (`python scripts/check_openspec_coverage.py --report`).
