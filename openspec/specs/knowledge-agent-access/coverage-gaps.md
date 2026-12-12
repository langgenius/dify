# Coverage gaps: Knowledge Agent Access

Scenarios of this capability that no test in this repository fully verifies. A scenario that is
not listed here is referenced by at least one test (`spec: knowledge-agent-access/<scenario>`);
`scripts/check_openspec_coverage.py` fails when this list and the tests disagree, and
`--report` prints the full scenario-to-test table.

- `untested`: no automated test. The note says what is missing.
- `upstream`: verified only by tests in the knowledge-fs repository, which this check cannot see.
- `partial`: a test references the scenario but does not assert the part named in the note.

| Scenario                                   | Status   | Note                                                                                    |
| ------------------------------------------ | -------- | --------------------------------------------------------------------------------------- |
| No connections yet                         | untested | Empty state text not asserted                                                           |
| Approve chosen knowledge bases             | partial  | No test with a real agent and browser                                                   |
| Not signed in                              | untested | The sign-in detour and return are not tested                                            |
| What the consent page says                 | partial  | The may and may-not sentences are not asserted                                          |
| Nothing chosen yet                         | partial  | The disabled state before a choice is not asserted on its own                           |
| Member of one workspace                    | untested | Neither the workspace selector nor switching workspace on the consent page is tested    |
| Pick another workspace                     | untested | Switching workspace on the consent page is not tested                                   |
| A chosen knowledge base became unavailable | partial  | The consent page's own rendering of the refusal is not asserted                         |
| Same agent in another workspace            | untested | Not tested                                                                              |
| Name and expiration choices                | partial  | The 1-day and 7-day choices are not asserted                                            |
| The token dialog                           | partial  | That a click outside does not close the dialog is not asserted                          |
| Connection ended while being edited        | partial  | Web message for this failure not asserted                                               |
| What a connection shows                    | partial  | The newest-first order is not asserted                                                  |
| Non-admin                                  | partial  | Web hiding of the section for non-admins not asserted on its own                        |
| Same answer whatever the reason            | partial  | No single test compares the error for all four reasons                                  |
| Condition restored                         | partial  | Restoring sharing after it was withdrawn is not asserted on its own                     |
| Refresh rotates both tokens                | partial  | The 1-hour and 30-day lifetimes are not asserted by advancing a clock                   |
| Token lifetimes                            | untested | The 1-hour and 30-day lifetimes are not asserted by advancing a clock                   |
| Authorization code limits                  | partial  | The 60-second lifetime is not asserted                                                  |
| Refresh token lapsed unused                | untested | A lapsed refresh token and the listing of its connection are not tested                 |
| Number of redirect addresses               | untested | The bound of 1 to 10 redirect addresses is not tested                                   |
| Deployment ceiling                         | partial  | Forgetting a client idle for 30 days is not tested                                      |
| A connection exceeds its minute budget     | untested | No test drives the MCP endpoint past the per-token limit or asserts 429 + `Retry-After` |
| One busy connection does not slow another  | untested | Same gap; the bucket key is the token hash (`api/libs/rate_limit.py`)                   |
| Default limit and switching it off         | partial  | The default of 500 is not asserted, and nothing is tested through the MCP endpoint      |
| Revoked or unknown token                   | partial  | Not tested through the MCP endpoint                                                     |
| Out-of-range limit                         | partial  | No test calls a tool with a number above its maximum                                    |
| Path outside the readable roots            | partial  | A path under another root (for example `/workspaces`) is not tested as refused          |
| Search arguments                           | partial  | The length bound of `query` is not exercised by a call                                  |
| Grep, browse and read_path arguments       | partial  | The numeric bounds are not each exercised by a call                                     |
| Document tool arguments                    | partial  | The numeric bounds are not each exercised by a call                                     |
| Reading a long document                    | partial  | Following `nextCursor` across two real pages is not tested                              |
| Successful and failed calls                | partial  | Audit records for connection created and ended are not asserted                         |
| Never used                                 | untested | "Not used yet" label and the 5-minute last-use granularity are not tested               |
| Why a connection ended                     | untested | Audit records for a connection being created and ended are not asserted                 |
| Last use is updated sparingly              | untested | The 5-minute granularity of the last-used time is not tested                            |
