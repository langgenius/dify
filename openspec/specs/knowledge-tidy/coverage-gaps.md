# Coverage gaps: Knowledge Tidy

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-tidy/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario | Status | Note |
|---|---|---|
| Settings changed by someone else | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "defaults off, requires token acknowledgment and CAS, and fences revoked permissions". No web test of the 409 message on a switch |
| Turn a switch off | partial | No web test asserts that turning a switch off opens no dialog |
| A lone document costs no model calls | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "calls no model for a lone document and extracts both sides once another says the same thing". |
| Tidy is off | untested | No test asserts what the settings card hides while Tidy is off |
| Idle scanner | untested | The idle schedule of about 5 minutes is not tested |
| Progress line | partial | Counting failed documents as done and hiding a zero model-call count are not asserted on their own |
| Scan progress list | partial | The four state labels are not asserted in the web tests |
| Authorization expired | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "pauses the space with a specific reason, without failing documents, when the cause is not the document"; `tidy-repository.test.ts` › "renews the scanner's authorization whenever an editor acts on a finding". Web shows the reason (see next row) but no test presses Retry for this reason |
| Retry while Tidy is off | untested | Neither the disabled button nor the 409 is tested |
| A reader sees the pause | partial | Does not assert the pause notice specifically |
| Three pause reasons | partial | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "pauses the space with a specific reason, without failing documents, when the cause is not the document". The web warning text is not asserted for each of the three reasons |
| A document keeps failing | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "gives up on a document whose first step keeps failing, and scans the others". The page's count of documents that could not be scanned is not asserted |
| One press resumes up to 100 documents | partial | The bound of 100 per press is not tested |
| A review action renews the authorization | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "renews the scanner's authorization whenever an editor acts on a finding". |
| Conflict detection toggled | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "preserves completed paid work when conflict detection is switched off and back on". |
| Turning Tidy off mid-scan | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "does not persist in-flight model output after the feature is disabled". |
| What causes a rescan | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "scans incrementally, reuses saved work and retires findings about replaced revisions"; `tidy-repository.test.ts` › "adds missing facts for free-only documents without redoing earlier paid scans". No single test walks all four triggers; a rescan after a reindex is asserted only for a rewritten document |
| A passage was rewritten in place | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "pays only for the edited chunk of a finished document, and finds the conflict the edit made". |
| Too many passages wait for a recheck | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "queues only chunks the walk has passed, drops the stale window in hand, and rescans past the limit". |
| Records from one template | upstream | Verified in the knowledge-fs repository: `tidy-detection.test.ts` › "tells rewrites and new versions apart from records sharing one template". |
| Overlap is never shown as identical | untested | The 99% cap on overlap cards is not asserted |
| What each kind means | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "detects duplicates and near overlaps once per document pair"; `tidy-repository.test.ts` › "compares facts in passages close in meaning even when the model names them differently". |
| One finding per document pair | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "detects duplicates and near overlaps once per document pair". |
| A document the viewer cannot read | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "filters both evidence sides by current access, rejects stale evidence and cascades derived data on deletion"; `tidy-repository.test.ts` › "returns a card for every document a page of findings quotes, and only those the caller may read". |
| Loading fails | untested | Error state of the findings list is not tested |
| Tabs and statuses | partial | The default status and the per-tab counts are not asserted on their own |
| Two headings | untested | The two headings are not asserted |
| Empty list | untested | The empty state is not tested |
| Whole-group actions withheld | partial | Withholding the document disable of a conflict pair is not asserted on its own |
| Two reviewers act on the same finding | partial | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "commits disable and undo atomically and refuses to overwrite a later document edit". No test with two real sessions |
| Stale evidence | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "filters both evidence sides by current access, rejects stale evidence and cascades derived data on deletion". Web badge and hidden actions for a stale finding are not asserted |
| Decisions and the status they give | partial | "Mark reviewed" on a copy pair is not asserted on its own |
| Dismiss a grouped card | upstream | Verified in the knowledge-fs repository: `tidy-handlers.test.ts` › "settles several findings in one request and keeps internal bookkeeping out of lists". Dismissing a whole group from the web card is not asserted |
| The document changed in between | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "commits disable and undo atomically and refuses to overwrite a later document edit". Dialog error for this case not asserted in web |
| Cancel | untested | Cancelling a disable confirmation is not tested |
| What the confirmation says | partial | The dialog's statements about Deep, the preserved original and undo are not asserted |
| One copy cannot be disabled | partial | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "applies a keep-one merge to every finding at once, or to none". A group above 64 findings is split (`WEB/review.spec.ts` › "starts another request once one is full") and is then not atomic as a whole |
| Group larger than one request | partial | Such a merge is not atomic as a whole, and no backend test covers a partly applied one |
| Undo a disable | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "commits disable and undo atomically and refuses to overwrite a later document edit". |
| Adopted statement | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "announces an adopted side before the rewrite and records it once, with nothing to undo". Web absence of Undo for an adopted conflict not asserted |
| Adopt the left statement | partial | Verified in the knowledge-fs repository: `tidy-handlers.test.ts` › "settles a conflict by rewriting the other document's passage"; `document-chunk-edit.test.ts` › "replaces the passage in every store a reader of the chunk uses, and nothing else". No full-stack test that retrieval returns the new wording |
| Other conflicts with the rewritten passage | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "pays only for the edited chunk of a finished document, and finds the conflict the edit made". |
| What the dialog shows | partial | The notice about a later reindex or data-source sync is not asserted |
| Confirmation after the rewrite | upstream | Verified in the knowledge-fs repository: `tidy-handlers.test.ts` › "settles a conflict by rewriting the other document's passage". The confirmation message is not asserted in the web tests |
| Document is being processed | upstream | Verified in the knowledge-fs repository: `document-chunk-edit.test.ts` › "refuses and changes nothing while %s". Web message per refusal status is not asserted |
| Ambiguous passage | upstream | Verified in the knowledge-fs repository: `document-chunk-edit.test.ts` › "refuses an edit it cannot apply exactly: %j". Web message not asserted |
| Deployment without in-place edits | upstream | Verified in the knowledge-fs repository: `document-chunk-edit.test.ts` › "refuses when %s"; `tidy-handlers.test.ts` › "cannot adopt a side when passages cannot be edited". Web message not asserted |
| Passage no longer there | upstream | Verified in the knowledge-fs repository: `document-chunk-edit.test.ts` › "refuses an edit it cannot apply exactly: %j"; `document-chunk-edit.test.ts` › "refuses when %s". Web message not asserted |
| Replacement equals the current text | upstream | Verified in the knowledge-fs repository: `document-chunk-edit.test.ts` › "refuses an edit it cannot apply exactly: %j". Web message not asserted |
| Edited chunk would be too long | upstream | Verified in the knowledge-fs repository: `document-chunk-edit.test.ts` › "refuses an edit it cannot apply exactly: %j". Web message not asserted |
| Retry after a lost response | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "finishes an adopt whose rewrite went through but was never recorded, instead of applying it twice". |
| Opposite sides at once | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "announces an adopted side before the rewrite and records it once, with nothing to undo". No test with two concurrent HTTP requests |
| A different request after a half-finished rewrite | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "records the rewrite that happened when a later request asks for a different one". |
| Another decision after an announced rewrite | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "announces an adopted side before the rewrite and records it once, with nothing to undo". |
| Reindex after adopting a statement | upstream | Verified in the knowledge-fs repository: `document-chunk-edit.test.ts` › "replaces the revision's chunks with the source's when a reindex republishes the document". The re-reported conflict after the rescan is not asserted end to end |
| Reindex after a dismissal | untested | No test that a dismissal survives a reindex |
| Findings forgotten by a reindex | upstream | Verified in the knowledge-fs repository: `document-chunk-edit.test.ts` › "replaces the revision's chunks with the source's when a reindex republishes the document". Forgetting the settled and the open conflicts is not asserted end to end |
| Reindex after marking handled | untested | No test that a "Mark handled" decision survives a reindex |
| Unchanged statements in a new revision | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "keeps a reviewer's decision about unchanged statements when a document gets a new revision". |
| The statement changed | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "keeps a reviewer's decision about unchanged statements when a document gets a new revision". |
| Reopen a carried decision | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "lets a reviewer reopen a decision that was carried over to a new revision". |
| Scan in progress | partial | The 15-second re-read is not asserted for each of the four reads |
| A scan ends | partial | The one extra read of the lists when a scan ends is not asserted on its own |
| More than 100 failed documents | untested | The 100-per-retry bound is not tested |
| Conflict detection per window | upstream | Verified in the knowledge-fs repository: `tidy-repository.test.ts` › "asks the model only about the same attribute of the same entity, and at most a few times per window". |
| Many identical documents | untested | The bound of 5 identical documents per scanned document is not tested |
