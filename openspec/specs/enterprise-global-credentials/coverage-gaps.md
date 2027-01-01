# Coverage gaps: enterprise-global-credentials

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                                | Status   | Note                                                                                               |
| ----------------------------------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------- |
| EE - Assignment controls which workspaces can use the global credential | untested | Compare initial assignment and visibility in a recipient and a nonrecipient.                       |
| EE - Revoking one assignment keeps the other assignment                 | untested | Compare the scope of an individual revocation with subsequent global deletion.                     |
| EE - Tool impact follows the planned removal scope                      | untested | Compare both impact lists and confirm cancellation leaves assignments intact.                      |
| EE - Model impact identifies the workspace                              | untested | Check model impact granularity for revocation and deletion.                                        |
| EE - An unknown exception prevents a policy change                      | untested | Check the policy before failure and after retry with a valid exception.                            |
| EE - A provider restriction removes the creation control                | untested | Compare provider controls for the same authorized member.                                          |
| EE - A stored credential can be denied at invocation                    | untested | Test successful storage followed by invocation with runtime enforcement both enabled and disabled. |
