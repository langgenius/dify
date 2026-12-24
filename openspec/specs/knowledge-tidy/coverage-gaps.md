# Coverage gaps: Knowledge Tidy

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-tidy/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario                                            | Status   | Note                                                                                                       |
| --------------------------------------------------- | -------- | ---------------------------------------------------------------------------------------------------------- |
| Settings changed by someone else                    | untested | No web test of the conflict message on a switch                                                            |
| Turn a switch off                                   | untested | Console rewrite baseline snapshot removed; no web test asserts that turning a switch off opens no dialog   |
| Tidy is off                                         | untested | No test asserts what the settings card hides while Tidy is off                                             |
| Progress line                                       | partial  | Counting failed documents as done and hiding a zero model-call count are not asserted on their own         |
| Scan progress list                                  | partial  | The four state labels are not asserted in the web tests                                                    |
| Authorization expired                               | untested | No test presses Retry for this reason and asserts that the pause notice disappears                         |
| Retry while Tidy is off                             | untested | The disabled Retry button is not tested                                                                    |
| A reader sees the pause                             | partial  | Does not assert the pause notice specifically                                                              |
| Three pause reasons                                 | partial  | The web warning text is not asserted for each of the three reasons                                         |
| A document keeps failing                            | untested | The "Scan failed" rows and the page's count of documents that could not be scanned are not asserted        |
| Loading fails                                       | untested | Error state of the findings list is not tested                                                             |
| Tabs and statuses                                   | partial  | The default status and the per-tab counts are not asserted on their own                                    |
| Two headings                                        | untested | The two headings are not asserted                                                                          |
| Empty list                                          | untested | The empty state is not tested                                                                              |
| Whole-group actions withheld                        | partial  | Withholding the document disable of a conflict pair is not asserted on its own                             |
| Two reviewers act on the same finding               | untested | Console rewrite baseline snapshot removed; the page message for this case is not asserted                  |
| Stale evidence                                      | untested | The "Document updated" badge and the hidden actions of a stale finding are not asserted                    |
| Decisions and the status they give                  | partial  | "Mark reviewed" on a copy pair is not asserted on its own                                                  |
| Dismiss a grouped card                              | untested | Dismissing a whole group from the web card is not asserted                                                 |
| The document changed in between                     | untested | The dialog error for a refused disable is not asserted                                                     |
| Cancel                                              | untested | Cancelling a disable confirmation is not tested                                                            |
| What the confirmation says                          | partial  | The dialog's statements about Deep, the preserved original and undo are not asserted                       |
| Group larger than one request                       | partial  | Such a merge is not atomic as a whole; what the page shows when a later request is refused is not asserted |
| Adopted statement                                   | untested | The absence of Undo for an adopted conflict is not asserted                                                |
| Adopt the left statement                            | partial  | That the conflict is then listed under "Reviewed" is not asserted                                          |
| What the dialog shows                               | partial  | The notice about a later reindex or data-source sync is not asserted                                       |
| Confirmation after the rewrite                      | untested | The confirmation message is not asserted in the web tests                                                  |
| Document is being processed                         | untested | The dialog message for this status is not asserted                                                         |
| Ambiguous passage                                   | untested | The dialog message for this status is not asserted                                                         |
| Deployment without in-place edits                   | untested | The dialog message for this status is not asserted                                                         |
| Passage no longer there                             | untested | The dialog message for these statuses is not asserted                                                      |
| Replacement equals the current text                 | untested | The dialog message for this status is not asserted                                                         |
| Scan in progress                                    | partial  | The 15-second re-read is not asserted for each of the four reads                                           |
| A scan ends                                         | partial  | The one extra read of the lists when a scan ends is not asserted on its own                                |
| Conflict detection requested without acknowledgment | untested | Console rewrite baseline snapshot removed; no standalone test asserts this console validation branch       |
| Feature off                                         | untested | Console rewrite baseline snapshot removed; no standalone test asserts the feature-off console response     |
| Finding outside the addressed knowledge base        | untested | Console rewrite baseline snapshot removed; no standalone test asserts cross-space finding refusal          |
| Unknown query parameter                             | untested | Console rewrite baseline snapshot removed; no standalone test asserts unknown query parameter rejection    |
