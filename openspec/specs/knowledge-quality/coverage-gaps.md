# Coverage gaps: Knowledge Quality

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-quality/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario                                              | Status   | Note                                                                                                                                                 |
| ----------------------------------------------------- | -------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Return from a report with browser back                | partial  | Real browser history is not exercised                                                                                                                |
| A list fails to load                                  | untested | Error and retry states of the three lists are untested                                                                                               |
| Create a question with only the required field        | partial  | Resulting Draft status is not asserted                                                                                                               |
| The save is rejected                                  | partial  | Field length limits are untested                                                                                                                     |
| Fill in the golden-question dialog                    | partial  | The 4,000 / 2,000 character limits and the 50-passage limit are untested                                                                             |
| Enter tags                                            | partial  | The 50-tag limit is untested                                                                                                                         |
| Select a matched passage                              | partial  | The 5-candidate and 70% thresholds are defaults in the API model and are not asserted                                                                |
| Nothing matches                                       | partial  | The successful-but-empty result branch is untested                                                                                                   |
| Search for evidence                                   | partial  | The 8,000-character input limit, the 5-candidate cap and the 70% threshold are not asserted                                                          |
| A draft becomes active                                | untested | Covers how a status is read, not the transition on save (backend repository only)                                                                    |
| Evidence is cleared                                   | untested | The draft warning and the resulting status are untested here                                                                                         |
| The source document is deleted                        | untested | Only the mapping to Stale and its reason; the deletion itself is tested in the backend repository; the status reason tooltip has no web test         |
| The source document is disabled and re-enabled        | untested | Only the mapping to Paused; no test spans disable → re-enable                                                                                        |
| Evaluate while a source is unavailable                | untested | Eligibility is decided and tested in the backend repository only                                                                                     |
| The bound passage is carried over into a new revision | untested | Decided and tested in the backend repository only                                                                                                    |
| An update removes the bound passage                   | untested | Decided and tested in the backend repository only                                                                                                    |
| A stale question waits for new evidence               | untested | Decided and tested in the backend repository only                                                                                                    |
| Import a mixed file                                   | partial  | Active/draft split comes from a mocked response                                                                                                      |
| The file has too many rows                            | partial  | The 1 MB file limit is untested                                                                                                                      |
| A row lacks evidence                                  | partial  | Parser only; the message shown in the dialog is not asserted                                                                                         |
| Choose a valid file                                   | partial  | The 5-row preview and the total row count are not asserted                                                                                           |
| Several tags in one cell                              | partial  | Not every separator is asserted                                                                                                                      |
| The file is outside the bounds                        | partial  | The 1 MB file limit and the empty-file case are untested                                                                                             |
| A row's evidence matches no passage                   | untested | Matching happens in the backend service; the console only shows the mocked counts                                                                    |
| Confirm a bulk deletion                               | partial  | Confirmation is exercised only in the partial-failure test; the all-succeed path and its "N golden questions deleted." notification are not asserted |
| A flagged retrieval appears in the list               | partial  | Automatic capture from workflows and agents is tested only in the backend repository                                                                 |
| Flag the same record twice                            | partial  | The conflict itself is produced by the backend service and mocked here                                                                               |
| A retrieval finds nothing although the answer exists  | untested | Automatic capture is tested in the backend repository only                                                                                           |
| Read a bad case row                                   | partial  | The **Replaying** and **Fixed** statuses are not rendered in a test                                                                                  |
| Nothing to review                                     | partial  | Covers hiding ignored rows; the "No bad cases recorded" text is not asserted                                                                         |
| Replay a bad case                                     | partial  | The two halves are tested separately, never as one navigation                                                                                        |
| The original record is gone                           | partial  | Covers the success path; the error path is untested                                                                                                  |
| Replay depends on the status                          | untested | Replay availability per status is untested                                                                                                           |
| The bad case cannot be closed after promotion         | partial  | Covers the case where the withdrawal also fails; a successful withdrawal is not asserted                                                             |
| Someone else already resolved the bad case            | untested | Concurrent resolution by another editor is untested                                                                                                  |
| No active golden question exists                      | partial  | Generic failure only; the no-active and over-1,000 refusals are produced by the backend service                                                      |
| The start request times out and is retried            | partial  | Deduplication itself happens in the backend service                                                                                                  |
| Too many active golden questions                      | untested | The over-1,000 refusal is produced by the backend service                                                                                            |
| The knowledge base is not ready for the chosen mode   | untested | The readiness refusal is produced by the backend service                                                                                             |
| Read the list of runs                                 | partial  | Not every status is rendered in a test                                                                                                               |
| A listed run is still in progress                     | partial  | The one-second refresh is not asserted with timers                                                                                                   |
| Load older runs                                       | untested | Paging of the run list is untested                                                                                                                   |
| Follow a running evaluation                           | partial  | The one-second refresh is not asserted with timers                                                                                                   |
| The run cannot be executed                            | untested | The execution-failure banner is untested                                                                                                             |
| A report fails to load                                | untested | Report error state is untested                                                                                                                       |
| One question misses its evidence                      | partial  | Renders mocked numbers; hit-rate and pass/fail arithmetic is tested in the backend repository only                                                   |
| Require all and Require any                           | untested | Decided and tested in the backend repository only                                                                                                    |
| Every question is hit                                 | untested | Decided and tested in the backend repository only                                                                                                    |
| An expected passage was deleted after the run         | untested | The unavailable-passage notice is untested                                                                                                           |
| A group has no passages                               | untested | The empty-group text is untested                                                                                                                     |
| The details cannot be loaded                          | untested | The detail load error and **Reload** are untested                                                                                                    |
| A viewer calls the API directly                       | untested | No console API test asserts that the quality write endpoints refuse a user without edit permission                                                   |
| A viewer opens an evaluation report                   | untested | A viewer on an evaluation report (inert re-run control) is untested                                                                                  |
| Publish after a failed evaluation                     | untested | Absence of a gate is not asserted anywhere                                                                                                           |
| Documents are synced                                  | untested | Absence of an automatic evaluation is not asserted anywhere                                                                                          |
