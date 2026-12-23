# Knowledge Tidy

## Purpose

Tidy (内容体检) lets the editors of an Agent Knowledge Base opt in to a background check that finds exact copies, largely overlapping documents and possible factual conflicts between documents, and gives them one page to review and settle what it found. It guarantees that nothing is changed without a reviewer's explicit decision, that the source files are never modified, and that model cost is incurred only after explicit consent. It does not cover how documents are uploaded, disabled, reindexed or published ([knowledge-documents](../knowledge-documents/spec.md)), retrieval behaviour ([knowledge-retrieval](../knowledge-retrieval/spec.md)), the knowledge base's models and permissions ([knowledge-spaces](../knowledge-spaces/spec.md)), or reading findings from a personal agent ([knowledge-agent-access](../knowledge-agent-access/spec.md)). This spec covers what the Dify console and its console API do. Scanning, detection, how decisions are applied and carried across revisions, model-call bounds, pausing and retry, and in-place passage rewrites are implemented by the KnowledgeFS service and specified in `knowledge-fs: openspec/specs/tidy/spec.md`.

## Requirements

### Requirement: Opt in with two switches and explicit cost consent

Tidy SHALL be off for every knowledge base until an editor turns on "Enable Tidy". Enabling the detection of duplicates and overlap alone SHALL need no cost consent, and the dialog SHALL state that it makes no model calls. Turning on "Detect factual conflicts", a separate switch that uses the knowledge base's reasoning model, SHALL require the editor to confirm a notice that it consumes billable tokens, and the API SHALL refuse a request that enables it without that acknowledgment.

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
- **THEN** the request is rejected as invalid and the settings are unchanged

#### Scenario: Settings changed by someone else

- **GIVEN** two editors have the Tidy page open, and every settings change carries the settings revision its editor last saw
- **WHEN** the second editor saves a switch and the knowledge service refuses the save as a conflict because the settings changed in the meantime
- **THEN** the switch keeps its saved value, and the page says the evidence or document changed and asks to refresh

#### Scenario: Saving fails in the consent dialog

- **WHEN** saving from the consent dialog fails
- **THEN** the dialog stays open and shows the error in the dialog, the page behind it shows no error, and the editor can confirm again

#### Scenario: No quota or budget to set

- **WHEN** an editor opens the Tidy settings or the consent dialog
- **THEN** there is no token quota or budget input

#### Scenario: Turn a switch off

- **WHEN** an editor turns "Enable Tidy" or "Detect factual conflicts" off
- **THEN** the change is saved without asking for confirmation

### Requirement: Show scan progress

While Tidy is on the page SHALL show how many documents are scanned, the model calls made so far, the document being scanned, and a "Scan progress" list with the state of each document. How documents are scanned in the background is specified in `knowledge-fs: openspec/specs/tidy/spec.md`.

#### Scenario: A long document is being scanned

- **GIVEN** Tidy is on and one document of several is being scanned
- **WHEN** an editor opens the Tidy page
- **THEN** the page shows how many documents are scanned and, because documents are waiting or being scanned, a progress bar plus the title of the current document with "passage {done} of {total}"

#### Scenario: Tidy is off

- **WHEN** a member opens the Tidy page of a knowledge base whose Tidy is off
- **THEN** the settings card shows only the "Enable Tidy" switch and its schedule note; the conflict switch, the progress line and any pause notice are not shown

#### Scenario: Progress line

- **WHEN** a member opens the Tidy page while Tidy is on
- **THEN** the page shows "{done} of {total} documents scanned", counting failed documents as done, and the number of model calls made so far only when it is above zero

#### Scenario: Scan progress list

- **WHEN** a member opens "Scan progress"
- **THEN** it lists each document with its state (Pending, Scanning, Scanned or Scan failed), its number of windows and its completed model calls, 25 documents per page

### Requirement: Explain why scanning paused and let editors retry

When the knowledge service reports that scanning is paused, the page SHALL show the reason as a warning with a Retry button for editors, and SHALL say how many documents could not be scanned. Retry SHALL be unavailable in the page while Tidy is off. When scanning pauses, which documents fail and what a retry resumes are specified in `knowledge-fs: openspec/specs/tidy/spec.md`.

#### Scenario: Authorization expired

- **GIVEN** the knowledge service reports that scanning is paused because its authorization expired
- **WHEN** an editor presses Retry and the retry succeeds
- **THEN** the page reads its data again and the pause notice disappears

#### Scenario: Model unavailable

- **GIVEN** the knowledge service reports that scanning is paused because the reasoning model cannot be used
- **WHEN** an editor opens the Tidy page
- **THEN** the page says scanning is paused because the selected model is unavailable and suggests checking the model settings or turning off factual conflict detection

#### Scenario: Documents failed

- **GIVEN** two documents failed to scan
- **WHEN** an editor presses Retry in "Scan progress"
- **THEN** the retry is forwarded to the knowledge service and the response reports that 2 scans were resumed

#### Scenario: Retry while Tidy is off

- **WHEN** Tidy is off
- **THEN** the Retry button in "Scan progress" is disabled

#### Scenario: A reader sees the pause

- **WHEN** a member with read-only permission opens the page while scanning is paused
- **THEN** the pause reason is shown without a Retry button

#### Scenario: Three pause reasons

- **WHEN** scanning is paused for the whole knowledge base
- **THEN** the warning gives one of three reasons: the scanner's authorization expired, the selected model is unavailable, or a scan error that is retried automatically

#### Scenario: A document keeps failing

- **GIVEN** the knowledge service reports documents whose scan failed
- **WHEN** an editor opens the Tidy page
- **THEN** those documents are listed as "Scan failed" in "Scan progress" and the page says how many documents could not be scanned

### Requirement: Show findings retired by a new revision as Outdated

Findings that the knowledge service retired because a newer revision of a quoted document was scanned SHALL be listed under the "Outdated" status and not under "To review". When documents are scanned again is specified in `knowledge-fs: openspec/specs/tidy/spec.md`.

#### Scenario: New revision

- **GIVEN** the knowledge service reports a finding as outdated because a newer revision of a document it quotes was scanned
- **WHEN** a reviewer opens the review queue
- **THEN** the finding is listed under the "Outdated" status and no longer under "To review"

### Requirement: Present three kinds of findings without choosing a winner

The page SHALL present the three kinds of findings the knowledge service reports, Duplicate, Similar text and Possible conflict, each between two documents with a quoted passage from both. The page SHALL NOT present one side as the right one, and SHALL state that suggestions require review and that no findings does not prove there are no conflicts. How findings are detected is specified in `knowledge-fs: openspec/specs/tidy/spec.md`.

#### Scenario: Reworded copy

- **GIVEN** the knowledge service reports a Similar text finding based on semantic matches
- **WHEN** a reviewer opens its card
- **THEN** the percentage describes the share of text in one document covered by similar passages in the other
- **AND** the reviewer is reminded that facts can differ and to check both sources before disabling a document

#### Scenario: Semantic coverage alongside a conflict

- **GIVEN** a pair has both a possible conflict and a semantic coverage finding
- **WHEN** a reviewer opens the conflict card
- **THEN** the checklist repeats the coverage percentage and reminds the reviewer to compare the facts
- **AND** the card makes no claim of identical content

#### Scenario: Read a semantic score stored as one

- **GIVEN** a saved semantic score could be full coverage or a fraction rounded up by an older scan
- **WHEN** a reviewer opens a similarity or conflict card
- **THEN** the percentage is described as approximately 100% in the text and the accessible meter label
- **AND** an exact duplicate keeps its separate identical-content label

#### Scenario: Overlap is never shown as identical

- **WHEN** textual overlap or partial semantic coverage would round up to 100%
- **THEN** the label and the meter both show at most 99%
- **AND** only Duplicate findings are labelled "Identical"

### Requirement: Review queue with type tabs and a status filter

The review queue SHALL offer type tabs, each with the count of findings in the selected status, and a status filter, and SHALL keep the tab, the status and the position in the list in the page URL. An empty list SHALL say there are no results on this page and point to scan progress and the next page.

#### Scenario: Filter by type

- **WHEN** a reviewer selects "Copies & overlap"
- **THEN** only Duplicate and Similar text findings are listed, exact copies before overlapping documents, and overlapping documents are ordered from most to least overlap

#### Scenario: Outdated decisions stay reachable

- **WHEN** a reviewer selects the "Outdated" status
- **THEN** the findings retired by a newer document revision are listed, without an Undo button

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

For each finding awaiting review, an editor SHALL be able to dismiss it, mark it reviewed, or disable one of its two documents. Every decision SHALL carry the revision of the finding the reviewer saw; when the knowledge service refuses it as a conflict, the page SHALL say the evidence or document changed and ask the reviewer to refresh. A finding the service marks as stale SHALL offer no actions.

#### Scenario: Not a conflict

- **WHEN** an editor presses "Not a conflict" on one difference of a conflict card
- **THEN** that difference leaves "To review" and is listed under "Dismissed"; the other differences of the pair stay open

#### Scenario: Keep both

- **WHEN** an editor presses "Keep both" on an overlapping pair
- **THEN** the finding is listed under "Reviewed" and both documents remain enabled

#### Scenario: Two reviewers act on the same finding

- **GIVEN** two editors see the same open finding, and every action carries the finding revision its editor saw
- **WHEN** the second one acts after the first one's decision was saved and the knowledge service refuses the action as a conflict
- **THEN** the console API answers with a conflict, and the page says the evidence or document changed and asks to refresh

#### Scenario: Stale evidence

- **GIVEN** the knowledge service marks an open finding as stale because a document it quotes has a newer revision that Tidy has not scanned yet
- **WHEN** an editor views the finding
- **THEN** it carries the "Document updated" badge and shows no action buttons

#### Scenario: Decisions and the status they give

- **WHEN** an editor settles a finding awaiting review
- **THEN** marking a conflict "Not a conflict" or dismissing a card gives the status Dismissed
- **AND** "Mark handled" on a conflict, "Mark reviewed" on a copy pair or "Keep both" on overlapping documents gives the status Reviewed
- **AND** disabling one of the two documents gives the status Disabled

#### Scenario: Dismiss a grouped card

- **WHEN** an editor dismisses a grouped card
- **THEN** one request dismisses every finding of the group

### Requirement: Disable a document only after confirmation

Disabling a document from Tidy SHALL always ask for confirmation in a dialog that names the document and explains the effect. When the card holds other open findings about the same pair, the page SHALL send them to be marked Reviewed in the same request. What disabling means for retrieval is defined in [knowledge-documents](../knowledge-documents/spec.md).

#### Scenario: Disable the older of two overlapping documents

- **WHEN** an editor selects the document to keep on an overlap card, presses "Keep selected · Disable the other" and confirms
- **THEN** the other document is disabled, the finding is listed under "Disabled", and the kept document is unchanged

#### Scenario: A whole document is out of date

- **GIVEN** a conflict card with three differences between documents A and B
- **WHEN** an editor presses "Disable “A”" and confirms
- **THEN** the dialog said how many other open findings about the pair are marked reviewed, and one request disables A for one difference and marks the others reviewed, so that all three leave "To review"

#### Scenario: The document changed in between

- **GIVEN** the knowledge service refuses the disable as a conflict because the document was edited, disabled or re-published after the finding was loaded
- **WHEN** the editor confirms disabling it
- **THEN** the error is shown inside the dialog and the card stays as it was

#### Scenario: Cancel

- **WHEN** the editor cancels the confirmation dialog
- **THEN** nothing is sent and the card stays as it was

#### Scenario: What the confirmation says

- **WHEN** the confirmation dialog for disabling a document opens
- **THEN** it names the document and states that the entire document stops appearing in retrieval, including Deep, that the original is preserved, and that the action can be undone if the document has not changed

### Requirement: Keep one copy and disable the rest as one request

For a complete copy group, an editor SHALL be able to choose the copy to keep (the newest by default) and, after confirmation, disable every other copy with a single request, which the knowledge service applies to every finding or to none (`knowledge-fs: openspec/specs/tidy/spec.md`). The editor SHALL alternatively be able to keep every copy with "Keep all (dismiss)".

#### Scenario: Keep the newest

- **GIVEN** a group of three identical documents
- **WHEN** an editor presses "Keep newest · Disable the rest" and confirms "Keep “{title}” and disable the rest?"
- **THEN** the two other copies are disabled, the kept copy stays enabled, and the group leaves "To review"

#### Scenario: Keep another copy

- **WHEN** an editor selects a copy that is not the newest
- **THEN** the button reads "Keep selected · Disable the rest" and the confirmation names the selected copy

#### Scenario: One copy cannot be disabled

- **WHEN** the editor confirms the merge of a copy group
- **THEN** the whole merge is sent as one request, which the knowledge service applies to every finding or to none

#### Scenario: Group larger than one request

- **GIVEN** a copy group with more than 64 findings
- **WHEN** the editor confirms the merge
- **THEN** it is sent as several requests, each settling at most 64 findings and each all-or-nothing on its own

### Requirement: Undo a decision while it is still safe

A finding that was dismissed, reviewed or disabled by a recorded decision SHALL offer Undo to editors, sent for one finding per request. When the knowledge service refuses an undo as a conflict, the page SHALL say the evidence or document changed. Undo SHALL NOT be offered for Outdated findings or for a conflict settled with "Use this statement".

#### Scenario: Undo after the document changed

- **GIVEN** a document disabled from Tidy was changed afterwards: it got a new revision, was edited, or was enabled or disabled elsewhere
- **WHEN** an editor presses Undo and the knowledge service refuses it as a conflict
- **THEN** the page says the evidence or document changed and the finding stays as it was

#### Scenario: Undo combined with other actions

- **WHEN** an API caller sends an undo together with further findings in the same request
- **THEN** the request is rejected and nothing is changed

#### Scenario: Adopted statement

- **WHEN** a reviewer opens a conflict that was settled with "Use this statement"
- **THEN** it is shown as Reviewed without an Undo button

### Requirement: Adopt one side of a conflict by rewriting the other passage in place

On each side of an open conflict, an editor SHALL be able to press "Use this statement" and, after confirming the edit in a dialog, send the adoption with the replacement text, one conflict per request. The dialog SHALL state that only the data in the knowledge base changes and that the source file is not modified. How the passage is rewritten, retried and overwritten by a later reindex is specified in `knowledge-fs: openspec/specs/tidy/spec.md`.

#### Scenario: Adopt the left statement

- **GIVEN** documents A and B disagree about one value
- **WHEN** an editor presses "Use this statement" under A's passage and confirms "Rewrite"
- **THEN** the adoption of A's statement is sent with the replacement text for B's passage, and once it succeeds the conflict is listed under "Reviewed"

#### Scenario: Edit the wording before rewriting

- **WHEN** the editor changes the prefilled replacement text before confirming
- **THEN** the edited text, not the quoted statement, replaces the passage

#### Scenario: Blank or over-long replacement

- **WHEN** the replacement is blank or longer than 20,000 characters, that is, not 1 to 20,000 characters of non-blank text
- **THEN** "Rewrite" is disabled in the dialog, and the API rejects such a request as invalid

#### Scenario: What the dialog shows

- **WHEN** an editor presses "Use this statement"
- **THEN** a dialog shows the passage of the other document that will be replaced and an editable replacement prefilled with the chosen statement
- **AND** it states that only the data in the knowledge base changes, that the source file is not modified, and that a later reindex or data-source sync overwrites the edit

#### Scenario: Confirmation after the rewrite

- **WHEN** the editor presses "Rewrite" and the knowledge service returns the conflict as Reviewed
- **THEN** the page confirms with "Updated this passage in “{title}”." and the finding quotes the new wording the service returned

### Requirement: Explain a refused rewrite in the dialog

When the knowledge service refuses a rewrite with a machine-readable status, the dialog SHALL stay open and show the message for that status, and the finding SHALL stay open in the page. The statuses and when each is given are specified in `knowledge-fs: openspec/specs/tidy/spec.md`.

#### Scenario: Document is being processed

- **WHEN** the knowledge service refuses a rewrite with the status `document_busy`
- **THEN** the dialog stays open and says the document is still being processed and to try again once it is ready

#### Scenario: Ambiguous passage

- **WHEN** the knowledge service refuses a rewrite with the status `passage_ambiguous`
- **THEN** the dialog stays open, says it is unclear which occurrence to change and advises correcting the source file and uploading it again

#### Scenario: Deployment without in-place edits

- **WHEN** the knowledge service refuses a rewrite with the status `unsupported`
- **THEN** the dialog stays open, says passages cannot be edited directly in this environment and advises correcting the source file, uploading it again, then marking the conflict as handled

#### Scenario: Passage no longer there

- **WHEN** the knowledge service refuses a rewrite with the status `passage_not_found` or `not_indexed`
- **THEN** the dialog stays open, says the passage has changed and the text to replace can no longer be found, and asks to refresh the page and review it again

#### Scenario: Replacement equals the current text

- **WHEN** the knowledge service refuses a rewrite with the status `no_change`
- **THEN** the dialog stays open and says the replacement is the same as the current text

#### Scenario: Edited chunk would be too long

- **WHEN** the knowledge service refuses a rewrite with the status `too_long`
- **THEN** the dialog stays open, says the edited passage exceeds the length limit for a single chunk and asks to shorten it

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
- **THEN** the request is answered as not found

#### Scenario: Finding outside the addressed knowledge base

- **WHEN** an action names a finding that does not exist in the addressed knowledge base
- **THEN** it is refused and nothing is changed

### Requirement: Bound inputs with observable limits

The console API SHALL refuse unknown query parameters and malformed cursors on the findings and scan lists, SHALL page findings and scans forward only, and SHALL bound how many findings one action request settles and how long a replacement text is. The bounds of scanning itself are specified in `knowledge-fs: openspec/specs/tidy/spec.md`.

#### Scenario: Unknown query parameter

- **WHEN** an API caller lists findings with a query parameter the endpoint does not define, or with a malformed cursor
- **THEN** the request is rejected as invalid and nothing is forwarded to the knowledge service

#### Scenario: Linked deeper page

- **GIVEN** findings and scans are paged 25 per page, forward only, and the page keeps the way back in memory
- **WHEN** a link to the second page of handled findings is opened in a new browser tab and the reviewer presses Back
- **THEN** the list returns to the first page

#### Scenario: Action and replacement bounds

- **WHEN** an editor settles findings or rewrites a passage
- **THEN** one action request settles at most 64 findings and a replacement text is at most 20,000 characters
