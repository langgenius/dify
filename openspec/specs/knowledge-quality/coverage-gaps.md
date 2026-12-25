# Coverage gaps: Knowledge Quality

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-quality/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario                                                   | Status   | Note                                                                                                                                                 |
| ---------------------------------------------------------- | -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Return from a report with browser back                     | partial  | Real browser history is not exercised                                                                                                                |
| A list fails to load                                       | untested | Error and retry states of the three lists are untested                                                                                               |
| Create a question with only the required field             | partial  | Resulting Draft status is not asserted                                                                                                               |
| The save is rejected                                       | partial  | Field length limits are untested                                                                                                                     |
| Fill in the golden-question dialog                         | partial  | The 4,000 / 2,000 character limits and the 50-passage limit are untested                                                                             |
| Enter tags                                                 | partial  | The 50-tag limit is untested                                                                                                                         |
| Select a matched passage                                   | partial  | Saving the selected passage is asserted; the selected-count text is not                                                                              |
| Nothing matches                                            | partial  | The successful-but-empty result branch is untested                                                                                                   |
| Evidence is cleared                                        | untested | The draft warning and the resulting status are untested here                                                                                         |
| Import a mixed file                                        | partial  | The counts shown come from a mocked response; a file with exactly the three rows of the scenario is not used                                         |
| The file has too many rows                                 | partial  | The 1 MB file limit is untested                                                                                                                      |
| A row lacks evidence                                       | partial  | Parser only; the message shown in the dialog is not asserted                                                                                         |
| Choose a valid file                                        | partial  | The 5-row preview and the total row count are not asserted                                                                                           |
| Several tags in one cell                                   | partial  | Not every separator is asserted                                                                                                                      |
| The file is outside the bounds                             | partial  | The 1 MB file limit and the empty-file case are untested                                                                                             |
| Confirm a bulk deletion                                    | partial  | Confirmation is exercised only in the partial-failure test; the all-succeed path and its "N golden questions deleted." notification are not asserted |
| A flagged retrieval appears in the list                    | partial  | The reason label of an automatically captured bad case is not asserted                                                                               |
| Read a bad case row                                        | partial  | The **Replaying** and **Fixed** statuses are not rendered in a test                                                                                  |
| Nothing to review                                          | partial  | Covers hiding ignored rows; the "No bad cases recorded" text is not asserted                                                                         |
| Replay a bad case                                          | partial  | The two halves are tested separately, never as one navigation                                                                                        |
| The original record is gone                                | partial  | Covers the success path; the error path is untested                                                                                                  |
| Replay depends on the status                               | untested | Replay availability per status is untested                                                                                                           |
| The bad case cannot be closed after promotion              | partial  | Covers the case where the withdrawal also fails; a successful withdrawal is not asserted                                                             |
| Someone else already resolved the bad case                 | untested | Concurrent resolution by another editor is untested                                                                                                  |
| No active golden question exists                           | partial  | A generic refusal is asserted; the message for this specific refusal is not                                                                          |
| Read the list of runs                                      | partial  | Not every status is rendered in a test                                                                                                               |
| A listed run is still in progress                          | partial  | The one-second refresh is not asserted with timers                                                                                                   |
| Load older runs                                            | untested | Paging of the run list is untested                                                                                                                   |
| Follow a running evaluation                                | partial  | The one-second refresh is not asserted with timers                                                                                                   |
| The run cannot be executed                                 | untested | The execution-failure banner is untested                                                                                                             |
| A report fails to load                                     | untested | Report error state is untested                                                                                                                       |
| One question misses its evidence                           | partial  | The rendered numbers come from a mocked run; the 90% figure of the scenario is not used                                                              |
| A group has no passages                                    | untested | The empty-group text is untested                                                                                                                     |
| The details cannot be loaded                               | untested | The detail load error and **Reload** are untested                                                                                                    |
| A viewer calls the API directly                            | untested | No console API test asserts that the quality write endpoints refuse a user without edit permission                                                   |
| A viewer opens an evaluation report                        | untested | A viewer on an evaluation report (inert re-run control) is untested                                                                                  |
| Search for evidence                                        | partial  | The 8,000-character input limit and the request for 5 candidates at 70% are not asserted                                                             |
| A stale question shows its reason                          | partial  | The console API mapping to Stale with its reason is asserted; the reason shown next to the status in the list is not                                 |
| A paused question shows its reason                         | partial  | The console API mapping to Paused with its reason is asserted; the reason shown next to the status in the list is not                                |
| An expected passage is no longer available                 | untested | The unavailable-passage notice is untested                                                                                                           |
| An empty workflow retrieval is reported for classification | partial  | Queuing the request and swallowing a queue failure are asserted; the bad case appearing in the list is not                                           |
