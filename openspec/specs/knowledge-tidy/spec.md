# Knowledge Tidy

## Purpose

Tidy (内容体检) lets the editors of an Agent Knowledge Base opt in to a background check that finds exact copies, largely overlapping documents and possible factual conflicts between documents, and gives them one page to review and settle what it found. It guarantees that nothing is changed without a reviewer's explicit decision, that the source files are never modified, and that model cost is incurred only after explicit consent. It does not cover how documents are uploaded, disabled, reindexed or published ([knowledge-documents](../knowledge-documents/spec.md)), retrieval behaviour ([knowledge-retrieval](../knowledge-retrieval/spec.md)), the knowledge base's models and permissions ([knowledge-spaces](../knowledge-spaces/spec.md)), or reading findings from a personal agent ([knowledge-agent-access](../knowledge-agent-access/spec.md)).

## Requirements

### Requirement: Opt in with two switches and explicit cost consent

Tidy SHALL be off for every knowledge base until an editor turns on "Enable Tidy". Detecting duplicates and overlap SHALL make no model calls and SHALL need no cost consent. Turning on "Detect factual conflicts", a separate switch that uses the knowledge base's reasoning model, SHALL require the editor to confirm a notice that it consumes billable tokens, and the API SHALL refuse a request that enables it without that acknowledgment.

#### Scenario: Enable duplicate detection only

- **GIVEN** Tidy is off
- **WHEN** an editor turns on "Enable Tidy", unticks "Also detect factual conflicts (consumes billable tokens)" in the dialog and confirms
- **THEN** the dialog shows the notice that Tidy makes no model calls and incurs no charges, Tidy is saved as on with conflict detection off, and no token acknowledgment is sent

#### Scenario: Enable with conflict detection

- **GIVEN** Tidy is off
- **WHEN** an editor turns on "Enable Tidy" and leaves conflict detection ticked
- **THEN** the dialog shows the billable-token notice, and nothing is saved until the editor confirms

#### Scenario: Add conflict detection later

- **GIVEN** Tidy is on with conflict detection off
- **WHEN** an editor turns on "Detect factual conflicts"
- **THEN** a dialog with the billable-token notice is shown, and the switch is saved only after the editor confirms

#### Scenario: Conflict detection requested without acknowledgment

- **WHEN** an API caller enables Tidy with conflict detection and does not acknowledge token usage
- **THEN** the request is rejected as invalid (HTTP 400) and the settings are unchanged

#### Scenario: Settings changed by someone else

- **GIVEN** two editors have the Tidy page open, and every settings change carries the settings revision its editor last saw
- **WHEN** the second editor saves a switch after the first one already changed the settings
- **THEN** the second save is refused as a conflict (HTTP 409) because the settings changed in the meantime, and the page says the evidence or document changed and asks to refresh

#### Scenario: Saving fails in the consent dialog

- **WHEN** saving from the consent dialog fails
- **THEN** the dialog stays open and shows the error in the dialog, the page behind it shows no error, and the editor can confirm again

#### Scenario: No quota or budget to set

- **WHEN** an editor opens the Tidy settings or the consent dialog
- **THEN** there is no token quota or budget input

#### Scenario: Turn a switch off

- **WHEN** an editor turns "Enable Tidy" or "Detect factual conflicts" off
- **THEN** the change is saved without asking for confirmation

### Requirement: Scan published documents in the background and show progress

When Tidy is on, the system SHALL scan the enabled, published documents of the knowledge base in the background without blocking document processing or retrieval, and SHALL keep looking for new document revisions once it is idle. While Tidy is on the page SHALL show how many documents are scanned, the model calls made so far, the document being scanned, and a "Scan progress" list with the state of each document.

#### Scenario: A long document is being scanned

- **GIVEN** Tidy is on and one document of several is being scanned
- **WHEN** an editor opens the Tidy page
- **THEN** the page shows how many documents are scanned and, because documents are waiting or being scanned, a progress bar plus the title of the current document with "passage {done} of {total}"

#### Scenario: A lone document costs no model calls

- **GIVEN** conflict detection is on and the knowledge base holds one document
- **WHEN** the scan of that document completes
- **THEN** no model call was made, because no other document covers the same passages

#### Scenario: Tidy is off

- **WHEN** a member opens the Tidy page of a knowledge base whose Tidy is off
- **THEN** the settings card shows only the "Enable Tidy" switch and its schedule note; the conflict switch, the progress line and any pause notice are not shown

#### Scenario: Idle scanner

- **GIVEN** Tidy is on and every document is scanned
- **WHEN** the scanner is idle
- **THEN** it looks for new document revisions about every 5 minutes

#### Scenario: Progress line

- **WHEN** a member opens the Tidy page while Tidy is on
- **THEN** the page shows "{done} of {total} documents scanned", counting failed documents as done, and the number of model calls made so far only when it is above zero

#### Scenario: Scan progress list

- **WHEN** a member opens "Scan progress"
- **THEN** it lists each document with its state (Pending, Scanning, Scanned or Scan failed), its number of windows and its completed model calls, 25 documents per page

### Requirement: Explain why scanning paused and let editors retry

A failure that is not caused by one document SHALL pause scanning for the whole knowledge base, and the page SHALL show the reason as a warning with a Retry button for editors. A document whose own scan keeps failing SHALL be marked "Scan failed" while the other documents continue. Retry SHALL resume failed documents, clear the pause reason and renew the scanner's authorization, and SHALL be refused while Tidy is off.

#### Scenario: Authorization expired

- **GIVEN** scanning is paused because its authorization expired
- **WHEN** an editor presses Retry
- **THEN** the pause notice disappears and scanning resumes with that editor's authorization

#### Scenario: Model unavailable

- **GIVEN** conflict detection is on and the reasoning model cannot be used
- **WHEN** an editor opens the Tidy page
- **THEN** the page says scanning is paused because the selected model is unavailable and suggests checking the model settings or turning off factual conflict detection; no document is marked as failed for this reason

#### Scenario: Documents failed

- **GIVEN** two documents failed to scan
- **WHEN** an editor presses Retry in "Scan progress"
- **THEN** both documents are queued again and the response reports that 2 scans were resumed

#### Scenario: Retry while Tidy is off

- **WHEN** Tidy is off
- **THEN** the Retry button in "Scan progress" is disabled, and a retry sent to the API is refused as a conflict (HTTP 409)

#### Scenario: A reader sees the pause

- **WHEN** a member with read-only permission opens the page while scanning is paused
- **THEN** the pause reason is shown without a Retry button

#### Scenario: Three pause reasons

- **WHEN** scanning is paused for the whole knowledge base
- **THEN** the warning gives one of three reasons: the scanner's authorization expired, the selected model is unavailable, or a scan error that is retried automatically

#### Scenario: A document keeps failing

- **GIVEN** the scan of one document fails 3 consecutive times for a reason of its own
- **WHEN** the scanner continues
- **THEN** that document is marked "Scan failed", the other documents are still scanned, and the page says how many documents could not be scanned

#### Scenario: One press resumes up to 100 documents

- **WHEN** an editor presses Retry
- **THEN** up to 100 failed documents are resumed by that press

#### Scenario: A review action renews the authorization

- **GIVEN** the scanner's authorization expired
- **WHEN** an editor takes any review action on a finding
- **THEN** the scanner's authorization is renewed with that editor's authorization

### Requirement: Rescan only what changed

Completed scans SHALL be reused: a document SHALL be scanned again only when its published content, its index or what Tidy has to check for it changed, or when an editor retries its failed scan. Turning conflict detection off and on again SHALL NOT repeat model work already paid for. When the new revision of a document is scanned, open findings that quote an older revision of it SHALL become "Outdated".

#### Scenario: New revision

- **GIVEN** an open finding quotes revision 1 of a document
- **WHEN** revision 2 of that document is published and scanned
- **THEN** the old finding is listed under the "Outdated" status and no longer under "To review"

#### Scenario: Conflict detection toggled

- **GIVEN** all documents were scanned with conflict detection on
- **WHEN** an editor turns conflict detection off and later on again
- **THEN** the documents remain scanned and no fact extraction or comparison is repeated for them

#### Scenario: Turning Tidy off mid-scan

- **WHEN** an editor turns Tidy off while a model request is in flight
- **THEN** no new work starts and the result of the in-flight request is not saved, although that request may still be charged by the provider

#### Scenario: What causes a rescan

- **WHEN** a scanned document gets a new published revision, is reindexed, has conflict detection turned on after it was scanned for text only, or has its failed scan retried by an editor
- **THEN** that document is scanned again, and a document to which none of this happened and none of whose passages was rewritten in place is not scanned again

#### Scenario: A passage was rewritten in place

- **GIVEN** one passage of a scanned document was rewritten in place by "Use this statement"
- **WHEN** the scanner runs
- **THEN** only the rewritten passage is checked again

#### Scenario: Too many passages wait for a recheck

- **GIVEN** more than 64 passages of one document are waiting to be rechecked
- **WHEN** the scanner runs
- **THEN** the whole document is rescanned instead

### Requirement: Detect three kinds of findings without choosing a winner

Tidy SHALL report three kinds of findings, Duplicate, Similar text and Possible conflict, each between two documents with a quoted passage from both. The system SHALL NOT decide which side is right, merge documents, rewrite content or delete sources on its own, and the page SHALL state that suggestions require review and that no findings does not prove there are no conflicts.

#### Scenario: Reworded copy

- **GIVEN** two documents say the same thing in different words
- **WHEN** they are scanned with conflict detection off
- **THEN** one Similar text finding for the pair is reported with "{percent}% of passages match in meaning", and no model call was made

#### Scenario: Records from one template

- **GIVEN** two documents share a template but differ in their numbers and codes
- **WHEN** they are scanned
- **THEN** they are not reported as saying the same thing

#### Scenario: Overlap is never shown as identical

- **WHEN** a textual-overlap finding has a similarity that rounds to 100%
- **THEN** the card shows at most "99% overlap"; only Duplicate findings are labelled "Identical"

#### Scenario: What each kind means

- **WHEN** two documents are scanned
- **THEN** identical content is reported as Duplicate; substantial textual overlap, or passages that say the same thing in different words, as Similar text; and different values for the same fact as Possible conflict, with a short reason

#### Scenario: One finding per document pair

- **GIVEN** two documents overlap in several passages
- **WHEN** they are scanned
- **THEN** Duplicate and Similar text are each reported once for the document pair

### Requirement: Review queue with type tabs and a status filter

The review queue SHALL offer type tabs, each with the count of findings in the selected status, and a status filter, and SHALL keep the tab, the status and the position in the list in the page URL. Counts and lists SHALL only include findings whose two documents the viewer may read. An empty list SHALL say there are no results on this page and point to scan progress and the next page.

#### Scenario: Filter by type

- **WHEN** a reviewer selects "Copies & overlap"
- **THEN** only Duplicate and Similar text findings are listed, exact copies before overlapping documents, and overlapping documents are ordered from most to least overlap

#### Scenario: Outdated decisions stay reachable

- **WHEN** a reviewer selects the "Outdated" status
- **THEN** the findings retired by a newer document revision are listed, without an Undo button

#### Scenario: A document the viewer cannot read

- **GIVEN** a finding quotes a document the viewer has no permission to read
- **WHEN** the viewer opens the queue
- **THEN** the finding, its document card and its count are absent

#### Scenario: Loading fails

- **WHEN** the findings cannot be loaded
- **THEN** the queue shows "Unable to complete this action. Refresh and try again." instead of an empty list

#### Scenario: Tabs and statuses

- **WHEN** a reviewer opens the review queue
- **THEN** it offers the three type tabs "All types", "Possible conflict" and "Copies & overlap", and a status filter with "To review" (default), "Dismissed", "Reviewed", "Disabled" and "Outdated"

#### Scenario: Two headings

- **WHEN** findings of both groups are listed
- **THEN** they are shown under the two headings "Conflict · Different answers to the same thing" and "Copies & overlap · Documents that repeat each other"

#### Scenario: Empty list

- **WHEN** the selected tab and status have no findings on the current page
- **THEN** the list says there are no results on this page and points to scan progress and the next page

### Requirement: Group open findings into one card per decision

Among findings awaiting review, the page SHALL show one card per decision: one copy group per set of identical documents, however many pairwise findings link them; one card for all open conflicts between the same two documents; and one card for each remaining overlapping pair. Findings that are already handled SHALL be shown one per card with their review status.

#### Scenario: Three identical files

- **GIVEN** three identical documents produce several pairwise Duplicate findings
- **WHEN** a reviewer opens "To review"
- **THEN** one card titled in the form "{count} copies of “{title}”" (here "3 copies of …") lists the three documents with the newest preselected to keep

#### Scenario: Several disagreements in one pair

- **GIVEN** two documents disagree in two places and a Similar text finding also exists for the pair
- **WHEN** a reviewer opens "To review"
- **THEN** one conflict card titled in the form "“A” and “B” disagree in {count} places" lists both differences side by side and notes that the two documents also share large passages

#### Scenario: The kept choice leaves the group

- **GIVEN** a reviewer chose a copy to keep in a group
- **WHEN** that copy is handled elsewhere and the list refreshes without it
- **THEN** the choice falls back to the newest remaining copy

#### Scenario: Document tiles

- **WHEN** a group card is shown
- **THEN** each document tile shows its file type, and the most recently published document of the group is marked "Latest"

#### Scenario: Handled findings

- **WHEN** a reviewer selects a status other than "To review"
- **THEN** each finding is shown as a card of its own with its review status

### Requirement: Load whole groups across pages and say when the list is capped

So that a group is never built from part of its findings, the page SHALL load the open findings of a list across API pages up to a cap and SHALL show the resulting cards page by page in the browser without further requests. When a list is longer than the cap, the page SHALL say that it is too long to load in full and SHALL withhold, for the affected kinds, every action that speaks for a whole group; per-finding actions SHALL remain available.

#### Scenario: Copies spread over two API pages

- **GIVEN** the findings of one copy group are returned on two API pages
- **WHEN** a reviewer opens the queue
- **THEN** one group with all copies is shown and "Keep newest · Disable the rest" disables every other copy in a single request

#### Scenario: More findings than the cap

- **GIVEN** the open Duplicate list is longer than 20 API pages
- **WHEN** a reviewer opens "Copies & overlap"
- **THEN** the incomplete-list notice is shown, copy groups offer only "Keep all (dismiss)", and no copy is marked "Latest"

#### Scenario: Only the neighbouring list is capped

- **GIVEN** the open Similar text list is longer than the cap and the Duplicate list is not
- **WHEN** a reviewer opens "Copies & overlap"
- **THEN** the notice is shown and copy groups still offer the keep-one merge

#### Scenario: Page sizes and the cap

- **WHEN** the page loads a list of open findings
- **THEN** it requests API pages of 25 findings each, up to 20 pages per finding kind, and shows the resulting cards 20 per page in the browser without further requests

#### Scenario: Whole-group actions withheld

- **GIVEN** a list of open findings is longer than the cap
- **WHEN** a reviewer opens a card of an affected kind
- **THEN** the keep-one merge, the "Latest" marker of a copy group and disabling a document on behalf of a conflict pair are withheld, while per-finding actions remain available

#### Scenario: Handled findings are not loaded ahead

- **WHEN** a reviewer lists handled findings
- **THEN** they are listed one API page at a time

### Requirement: Settle findings with reversible review decisions

For each finding awaiting review, an editor SHALL be able to dismiss it, mark it reviewed, or disable one of its two documents. A decision SHALL be accepted only for a finding that is still awaiting review, at the revision the reviewer saw, and whose quoted documents have not changed; otherwise it SHALL be refused as a conflict and the page SHALL ask the reviewer to refresh.

#### Scenario: Not a conflict

- **WHEN** an editor presses "Not a conflict" on one difference of a conflict card
- **THEN** that difference leaves "To review" and is listed under "Dismissed"; the other differences of the pair stay open

#### Scenario: Keep both

- **WHEN** an editor presses "Keep both" on an overlapping pair
- **THEN** the finding is listed under "Reviewed" and both documents remain enabled

#### Scenario: Two reviewers act on the same finding

- **GIVEN** two editors see the same open finding
- **WHEN** the second one acts after the first one's decision was saved
- **THEN** the second action is refused (HTTP 409), nothing changes, and the page says the evidence or document changed and asks to refresh

#### Scenario: Stale evidence

- **GIVEN** a document quoted by an open finding changed since the finding was found: it has a newer revision that Tidy has not scanned yet
- **WHEN** an editor views the finding
- **THEN** it carries the "Document updated" badge and shows no action buttons, and an action sent to the API for it is refused

#### Scenario: Decisions and the status they give

- **WHEN** an editor settles a finding awaiting review
- **THEN** marking a conflict "Not a conflict" or dismissing a card gives the status Dismissed
- **AND** "Mark handled" on a conflict, "Mark reviewed" on a copy pair or "Keep both" on overlapping documents gives the status Reviewed
- **AND** disabling one of the two documents gives the status Disabled

#### Scenario: Dismiss a grouped card

- **WHEN** an editor dismisses a grouped card
- **THEN** every finding of the group is dismissed

### Requirement: Disable a document only after confirmation

Disabling a document from Tidy SHALL always ask for confirmation in a dialog that names the document and explains the effect. Disabling SHALL only change the document's availability; it SHALL NOT delete or alter the document. When the card holds other open findings about the same pair, those findings SHALL be marked Reviewed in the same request. What disabling means for retrieval is defined in [knowledge-documents](../knowledge-documents/spec.md).

#### Scenario: Disable the older of two overlapping documents

- **WHEN** an editor selects the document to keep on an overlap card, presses "Keep selected · Disable the other" and confirms
- **THEN** the other document is disabled, the finding is listed under "Disabled", and the kept document is unchanged

#### Scenario: A whole document is out of date

- **GIVEN** a conflict card with three differences between documents A and B
- **WHEN** an editor presses "Disable “A”" and confirms
- **THEN** the dialog said how many other open findings about the pair are marked reviewed, and A is disabled and all three differences leave "To review" (one as Disabled, the others as Reviewed), all or none

#### Scenario: The document changed in between

- **GIVEN** the document was edited, disabled or re-published after the finding was loaded
- **WHEN** the editor confirms disabling it
- **THEN** the request is refused as a conflict, the document's availability is unchanged, and the error is shown inside the dialog

#### Scenario: Cancel

- **WHEN** the editor cancels the confirmation dialog
- **THEN** nothing is sent and the card stays as it was

#### Scenario: What the confirmation says

- **WHEN** the confirmation dialog for disabling a document opens
- **THEN** it names the document and states that the entire document stops appearing in retrieval, including Deep, that the original is preserved, and that the action can be undone if the document has not changed

### Requirement: Keep one copy and disable the rest as one request

For a complete copy group, an editor SHALL be able to choose the copy to keep (the newest by default) and, after confirmation, disable every other copy with a single all-or-nothing request: each other copy is disabled exactly once and every finding of the group ends up handled, or nothing changes. The editor SHALL alternatively be able to keep every copy with "Keep all (dismiss)".

#### Scenario: Keep the newest

- **GIVEN** a group of three identical documents
- **WHEN** an editor presses "Keep newest · Disable the rest" and confirms "Keep “{title}” and disable the rest?"
- **THEN** the two other copies are disabled, the kept copy stays enabled, and the group leaves "To review"

#### Scenario: Keep another copy

- **WHEN** an editor selects a copy that is not the newest
- **THEN** the button reads "Keep selected · Disable the rest" and the confirmation names the selected copy

#### Scenario: One copy cannot be disabled

- **GIVEN** one copy of the group changed after the list was loaded
- **WHEN** the editor confirms the merge
- **THEN** the whole request is refused and no copy is disabled

#### Scenario: Group larger than one request

- **GIVEN** a copy group with more than 64 findings
- **WHEN** the editor confirms the merge
- **THEN** it is sent as several requests, each settling at most 64 findings and each all-or-nothing on its own

### Requirement: Undo a decision while it is still safe

A finding that was dismissed, reviewed or disabled by a recorded decision SHALL offer Undo to editors, which returns it to "To review"; undoing a Disabled decision SHALL also re-enable the document. Undo SHALL be refused when the finding or the disabled document changed after the decision, and SHALL be applied to one finding per request. Undo SHALL NOT be offered for Outdated findings or for a conflict settled with "Use this statement".

#### Scenario: Undo a disable

- **GIVEN** a document was disabled from Tidy and has not changed since
- **WHEN** an editor presses Undo on the finding
- **THEN** the document is enabled again and the finding is back under "To review"

#### Scenario: Undo after the document changed

- **GIVEN** a document disabled from Tidy was changed afterwards: it got a new revision, was edited, or was enabled or disabled elsewhere
- **WHEN** an editor presses Undo
- **THEN** the request is refused as a conflict, the document stays as it is, and the page says the evidence or document changed

#### Scenario: Undo combined with other actions

- **WHEN** an API caller sends an undo together with further findings in the same request
- **THEN** the request is rejected and nothing is changed

#### Scenario: Adopted statement

- **WHEN** a reviewer opens a conflict that was settled with "Use this statement"
- **THEN** it is shown as Reviewed without an Undo button, because a rewritten passage cannot be put back by Tidy

### Requirement: Adopt one side of a conflict by rewriting the other passage in place

On each side of an open conflict, an editor SHALL be able to press "Use this statement" and, after confirming the edit in a dialog, have the system replace the passage in the other document's indexed content, for a document of any file type, so that retrieval returns the new wording. The source file SHALL NOT be modified, the conflict SHALL be marked Reviewed with the finding quoting the new wording, and only one conflict SHALL be adopted per request.

#### Scenario: Adopt the left statement

- **GIVEN** documents A and B disagree about one value
- **WHEN** an editor presses "Use this statement" under A's passage and confirms "Rewrite"
- **THEN** B's passage reads as the replacement in the knowledge base, B's source file is unchanged, and the conflict is listed under "Reviewed"

#### Scenario: Edit the wording before rewriting

- **WHEN** the editor changes the prefilled replacement text before confirming
- **THEN** the edited text, not the quoted statement, replaces the passage

#### Scenario: Blank or over-long replacement

- **WHEN** the replacement is blank or longer than 20,000 characters, that is, not 1 to 20,000 characters of non-blank text
- **THEN** "Rewrite" is disabled in the dialog, and the API rejects such a request as invalid

#### Scenario: Other conflicts with the rewritten passage

- **GIVEN** a third document had an open conflict with the passage that was rewritten
- **WHEN** the rewrite succeeds
- **THEN** that open conflict is removed and the rewritten passage is checked again by the scanner, which reports any conflict that is still true

#### Scenario: What the dialog shows

- **WHEN** an editor presses "Use this statement"
- **THEN** a dialog shows the passage of the other document that will be replaced and an editable replacement prefilled with the chosen statement
- **AND** it states that only the data in the knowledge base changes, that the source file is not modified, and that a later reindex or data-source sync overwrites the edit

#### Scenario: Confirmation after the rewrite

- **WHEN** the editor presses "Rewrite" and the rewrite succeeds
- **THEN** the page confirms with "Updated this passage in “{title}”." and the finding, now Reviewed, quotes the new wording

### Requirement: Refuse a rewrite with a reason and change nothing

When a passage cannot be rewritten the request SHALL be refused as a conflict that carries a machine-readable status, nothing SHALL be changed, the finding SHALL stay open, and the dialog SHALL stay open with a message for the reason.

#### Scenario: Document is being processed

- **GIVEN** the target document is still being processed or has a newer revision
- **WHEN** an editor confirms a rewrite
- **THEN** the refusal carries the status `document_busy`, the dialog says the document is still being processed and to try again once it is ready, and the passage is unchanged

#### Scenario: Ambiguous passage

- **GIVEN** the quoted passage occurs more than once in its chunk and its recorded position no longer matches
- **WHEN** an editor confirms a rewrite
- **THEN** the refusal carries the status `passage_ambiguous`, and the dialog says it is unclear which occurrence to change and advises correcting the source file and uploading it again

#### Scenario: Deployment without in-place edits

- **WHEN** an editor confirms a rewrite on a deployment that cannot edit passages in place
- **THEN** the refusal carries the status `unsupported`, and the dialog says passages cannot be edited directly in this environment and advises correcting the source file, uploading it again, then marking the conflict as handled

#### Scenario: Passage no longer there

- **GIVEN** the passage can no longer be found, or the document was reindexed
- **WHEN** an editor confirms a rewrite
- **THEN** the refusal carries the status `passage_not_found` or `not_indexed`, and nothing is changed

#### Scenario: Replacement equals the current text

- **WHEN** an editor confirms a rewrite whose replacement equals the current text
- **THEN** the refusal carries the status `no_change`, and nothing is changed

#### Scenario: Edited chunk would be too long

- **WHEN** an editor confirms a rewrite after which the edited chunk would exceed the chunk length limit
- **THEN** the refusal carries the status `too_long`, and nothing is changed

### Requirement: Make rewrites safe to retry and safe between reviewers

A rewrite SHALL be applied at most once: if an attempt rewrote the passage but failed before the decision was recorded, the next attempt on the same conflict SHALL record the decision instead of editing again. When two reviewers adopt opposite sides of the same conflict at the same time, only the first SHALL rewrite a passage. Any other decision on the finding SHALL withdraw a rewrite that was announced but not applied.

#### Scenario: Retry after a lost response

- **GIVEN** a rewrite was applied but the response never reached the browser
- **WHEN** the editor confirms the same rewrite again
- **THEN** the passage is not edited a second time and the conflict is reported as Reviewed

#### Scenario: Opposite sides at once

- **GIVEN** reviewer 1 adopts document A's statement and reviewer 2 adopts document B's statement for the same conflict
- **WHEN** both requests arrive together
- **THEN** exactly one document is rewritten, and the other reviewer is refused because the finding changed, with a conflict response asking to refresh

#### Scenario: A different request after a half-finished rewrite

- **GIVEN** an earlier attempt rewrote B's passage but was not recorded
- **WHEN** a later request asks for a different side or wording, for example to adopt B's statement instead
- **THEN** the already applied rewrite is recorded as the outcome and the caller is told the conflict was already settled

#### Scenario: Another decision after an announced rewrite

- **GIVEN** a rewrite of a finding was announced but not applied
- **WHEN** an editor takes any other decision on that finding
- **THEN** the announced rewrite is withdrawn and the other decision is recorded

### Requirement: Let the source win again after a reindex

A rewrite made by Tidy lives only in the indexed content. When the rewritten document is reindexed, or its data source syncs new content, the passage SHALL return to what the source says and the document SHALL be scanned again so that a conflict that is true again is reported afresh. Decisions a reviewer made by judgement SHALL survive the reindex. Reindex itself is defined in [knowledge-documents](../knowledge-documents/spec.md).

#### Scenario: Reindex after adopting a statement

- **GIVEN** B's passage was rewritten with "Use this statement" and B's source file still holds the old value
- **WHEN** B is reindexed and scanned again
- **THEN** B's indexed passage shows the source's value and the conflict with A is reported under "To review" again

#### Scenario: Reindex after a dismissal

- **GIVEN** a conflict between A and B was marked "Not a conflict"
- **WHEN** B is reindexed without a change to the quoted statements
- **THEN** the conflict stays Dismissed

#### Scenario: Findings forgotten by a reindex

- **GIVEN** a conflict of document B was settled by rewriting B's passage, and B has other open conflicts
- **WHEN** B is reindexed or its data source syncs new content
- **THEN** the conflict settled by that rewrite is forgotten together with B's open conflicts, and B is scanned again

#### Scenario: Reindex after marking handled

- **GIVEN** a conflict between A and B was settled with "Mark handled" (Reviewed), a decision by judgement like Dismissed
- **WHEN** B is reindexed without a change to the quoted statements
- **THEN** the conflict stays Reviewed

### Requirement: Carry decisions about unchanged statements to the next revision

When a document gets a new revision and the same finding is detected again, a previous Dismissed or Reviewed decision about the same two documents SHALL be applied to the new finding instead of reopening it: for Duplicate and Similar text by document pair, for conflicts only when both quoted passages read the same as before. Disabling a document SHALL NOT be carried over. A carried decision SHALL be undoable like any other.

#### Scenario: Unchanged statements in a new revision

- **GIVEN** a conflict between A and B was marked "Not a conflict"
- **WHEN** A gets a new revision that still contains the same statement and is scanned
- **THEN** the conflict detected for the new revision is listed under "Dismissed", not "To review"

#### Scenario: The statement changed

- **GIVEN** a conflict between A and B was marked "Not a conflict"
- **WHEN** A's new revision states a different value in that passage
- **THEN** the new conflict is listed under "To review"

#### Scenario: Reopen a carried decision

- **WHEN** an editor presses Undo on a finding whose decision was carried over
- **THEN** the finding returns to "To review"

### Requirement: Poll only while the page can change by itself

The page SHALL re-read everything it shows when it is opened, when a tab, status or page is selected, when the browser window regains focus, and after the reviewer's own actions. On a timer it SHALL poll only while the page can change by itself: everything while documents are waiting or being scanned, only the summary while Tidy is on with nothing to scan, and nothing while Tidy is off.

#### Scenario: Idle page

- **GIVEN** Tidy is on and every document is scanned
- **WHEN** the page stays open
- **THEN** only the summary is requested, once per minute, until it reports a document waiting or being scanned

#### Scenario: Scan in progress with a long list

- **GIVEN** a scan is running and the open findings span several API pages
- **WHEN** a 15-second poll finds the first page and the summary count unchanged
- **THEN** only the first page of that list was requested (exactly one findings request), and the pages behind it and the cards are kept as they are

#### Scenario: Tidy off

- **WHEN** the page stays open with Tidy off
- **THEN** no request is repeated on a timer

#### Scenario: Scan in progress

- **GIVEN** documents are waiting or being scanned
- **WHEN** the page stays open
- **THEN** it re-reads the settings, the summary, the scan list and the findings every 15 seconds

#### Scenario: A scan ends

- **GIVEN** the page is open with Tidy on
- **WHEN** the summary reports that a scan ended
- **THEN** the lists are read once more, and after that only the summary is polled

### Requirement: Separate what readers and editors can do

Members who can read the knowledge base SHALL be able to open Tidy, see the settings, progress, scan list and the findings with both quoted passages, and open each quoted document. Changing the switches, retrying scans and every review action SHALL require edit permission on the knowledge base, both in the page and in the API. Every Tidy endpoint SHALL answer not found while the Agent Knowledge Base feature is off.

#### Scenario: Reader

- **WHEN** a member with read-only permission opens the Tidy page
- **THEN** the review cards show both passages and the document links, the switches are disabled, and no Dismiss, Mark handled, Use this statement, Disable, Keep, Undo or Retry control is offered

#### Scenario: Reader calls the API

- **WHEN** a member without edit permission sends a settings change, a retry or a review action
- **THEN** the request is refused and nothing changes

#### Scenario: Feature off

- **WHEN** any Tidy endpoint is called while Agent Knowledge Base is disabled for the deployment
- **THEN** it answers 404

#### Scenario: Finding outside the addressed knowledge base

- **WHEN** an action names a finding that does not exist in the addressed knowledge base
- **THEN** it is refused and nothing is changed

### Requirement: Bound work and inputs with observable limits

The API SHALL refuse unknown query parameters and malformed cursors on the findings and scan lists, SHALL page findings and scans forward only, and SHALL bound how many findings one action request settles, how long a replacement text is and how many failed documents one retry resumes. Conflict detection SHALL bound the model calls it spends on one passage window and the identical documents it reports for each document.

#### Scenario: Unknown query parameter

- **WHEN** an API caller lists findings with a query parameter the endpoint does not define, or with a malformed cursor
- **THEN** the request is answered 400 and nothing is forwarded to the knowledge service

#### Scenario: Linked deeper page

- **GIVEN** findings and scans are paged 25 per page, forward only, and the page keeps the way back in memory
- **WHEN** a link to the second page of handled findings is opened in a new browser tab and the reviewer presses Back
- **THEN** the list returns to the first page

#### Scenario: More than 100 failed documents

- **GIVEN** 150 documents failed to scan
- **WHEN** an editor presses Retry once
- **THEN** 100 scans are resumed, and pressing Retry again resumes the rest

#### Scenario: Action and replacement bounds

- **WHEN** an editor settles findings or rewrites a passage
- **THEN** one action request settles at most 64 findings and a replacement text is at most 20,000 characters

#### Scenario: Conflict detection per window

- **WHEN** conflict detection checks one passage window
- **THEN** it spends at most 8 model calls on it and compares only statements about the same thing whose values differ

#### Scenario: Many identical documents

- **GIVEN** a document has more than 5 other identical documents
- **WHEN** it is scanned
- **THEN** at most 5 other identical documents are reported for it
