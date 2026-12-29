# Coverage gaps: enterprise-environments

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                         | Status   | Note                                                                                                   |
| ---------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------ |
| EE - Show management only for a supported backend                | untested | Compare navigation for supported, unsupported and unavailable backend information.                     |
| EE - Idle allocations count until failure or deletion            | untested | Reconcile available CPU across idle, failed and deleting environments.                                 |
| EE - The last available CPU allocation can be used exactly       | untested | Compare an excessive request with an exact-capacity retry.                                             |
| EE - Isolated apps share a finite allocation budget              | untested | Check the remaining environment pool and unchanged platform allowance after allocation and overcommit. |
| EE - A shared environment has no per-app CPU allocation          | untested | Compare available resource controls in shared and isolated modes.                                      |
| EE - The wrong environment cannot undeploy an app                | untested | Attempt undeployment with mismatched environment and deployment selections.                            |
| EE - Later pages and starting apps still block deletion          | untested | Verify counts, grouping and refresh with transitions on different pages.                               |
| EE - Wait for the last undeployment and retry                    | untested | Check that a stopping app blocks removal until the next clear result.                                  |
| EE - Deletion isolates settings and conversations by environment | untested | Check both environments after completion, including the usability of their prior keys.                 |
| EE - Repeated environment deletion is safe                       | untested | Repeat deletion during removal and after the environment has disappeared.                              |
