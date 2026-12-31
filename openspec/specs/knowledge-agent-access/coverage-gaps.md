# Coverage gaps: Knowledge Agent Access

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-agent-access/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario                                   | Status   | Note                                                                                       |
| ------------------------------------------ | -------- | ------------------------------------------------------------------------------------------ |
| No connections yet                         | untested | Empty state text not asserted                                                              |
| Approve chosen knowledge bases             | partial  | No test with a real agent and browser                                                      |
| What the consent page says                 | partial  | That the workspace is shown is not asserted                                                |
| Nothing chosen yet                         | partial  | The disabled state before a choice is not asserted on its own                              |
| Member of one workspace                    | untested | Neither the workspace selector nor switching workspace on the consent page is tested       |
| Pick another workspace                     | untested | Switching workspace on the consent page is not tested                                      |
| A chosen knowledge base became unavailable | partial  | The consent page's own rendering of the refusal is not asserted                            |
| Authorize again with a different choice    | partial  | The new choice and the first token's refusal are not asserted for a knowledge connection   |
| Same agent in another workspace            | untested | Not tested                                                                                 |
| Name and expiration choices                | partial  | The 1-day and 7-day choices are not asserted                                               |
| The token dialog                           | partial  | That a click outside does not close the dialog is not asserted                             |
| Connection ended while being edited        | partial  | Web message for this failure not asserted                                                  |
| What a connection shows                    | partial  | The newest-first order is not asserted                                                     |
| Non-admin                                  | partial  | Web hiding of the section for non-admins not asserted on its own                           |
| Same answer whatever the reason            | partial  | No single test compares the error for all four reasons                                     |
| Condition restored                         | partial  | Turning personal agents back on is not asserted on its own                                 |
| Token lifetimes                            | partial  | The 1-hour lifetime is not asserted by advancing a clock                                   |
| Authorization code limits                  | partial  | The 60-second lifetime is not asserted                                                     |
| A connection exceeds its minute budget     | untested | No test drives the MCP endpoint past the per-token limit or asserts 429 + `Retry-After`    |
| One busy connection does not slow another  | untested | Same gap; the bucket key is the token hash (`api/controllers/common/bearer_rate_limit.py`) |
| Default limit and switching it off         | partial  | The default of 500 is not asserted, and nothing is tested through the MCP endpoint         |
| Out-of-range limit                         | partial  | No test calls a tool with a number above its maximum                                       |
| Path outside the readable roots            | partial  | A path under another root (for example `/workspaces`) is not tested as refused             |
| Search arguments                           | partial  | The length bound of `query` is not exercised by a call                                     |
| Grep, browse and read_path arguments       | partial  | The numeric bounds are not each exercised by a call                                        |
| Document tool arguments                    | partial  | The numeric bounds are not each exercised by a call                                        |
| Reading a long document                    | partial  | Following `nextCursor` across two real pages is not tested                                 |
| Successful and failed calls                | partial  | Audit records for connection created and ended are not asserted                            |
| Never used                                 | untested | "Not used yet" label not asserted                                                          |
| Why a connection ended                     | untested | Audit records for a connection being created and ended are not asserted                    |
| Search rate limits and deadlines           | untested | Check both refusals, the Fast suggestion and the absence of a second search.               |
| Conflicts and oversized requests           | untested | Compare the guidance for an outdated request with the guidance for an oversized one.       |
