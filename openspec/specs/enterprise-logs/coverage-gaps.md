# Coverage gaps: enterprise-logs

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                       | Status   | Note                                                                                               |
| -------------------------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------- |
| EE - Local calendar boundaries govern the audit list           | untested | Exercise both day boundaries with a browser time zone different from UTC.                          |
| EE - Download a range spanning the archive boundary            | untested | Check the downloaded rows and time zone across the archive boundary.                               |
| EE - Represent session and key operators safely                | untested | Compare operator fields in both views and check the entire key-authenticated event for disclosure. |
| EE - A nonpositive interval is invalid                         | untested | Check equal and reversed time bounds independently.                                                |
| EE - A named environment excludes built-in calls               | untested | Compare scoped and combined rows and counts for a single app.                                      |
| EE - Calls sharing a timestamp remain individually reachable   | untested | Traverse tied timestamps in both directions and check the distinct invocation identities.          |
| EE - Age out built-in and deployed invocations differently     | untested | Compare dashboard visibility and actual retention for both sources.                                |
| EE - Cleanup stops after a failed batch and can continue later | untested | Interrupt a multi-batch cleanup and verify the result of the next successful pass.                 |
