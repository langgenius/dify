# Coverage gaps for Cloud App Run Limits

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                     | Status   | Note                                                                           |
| ------------------------------------------------------------ | -------- | ------------------------------------------------------------------------------ |
| Apps and channels draw from the same allowance               | untested | Use two apps and different channels at the shared limit.                       |
| MCP discovery leaves the allowance intact                    | untested | Compare the balance after metadata operations and after execution.             |
| A run stays charged after forwarding                         | untested | Compare the balance before and after each failure following admission.         |
| A missing quota decision differs from an exhausted allowance | untested | Contrast an unavailable decision and an explicit refusal on consecutive calls. |
| An upgrade carries consumption forward                       | untested | Inspect usage immediately after upgrade and after another run.                 |
| Repeating a downgrade cannot erase new usage                 | untested | Replay a downgrade after usage and an allowance change.                        |
| A new calendar month restores monthly capacity               | untested | Compare the assigned limit across the UTC month boundary.                      |
| A different app cannot bypass the rolling window             | untested | Retry across apps just before and after the oldest call leaves the window.     |
| A lower limit respects recent activity                       | untested | Refresh the plan mid-window and verify the effect of earlier calls.            |
| Zero and unlimited RPM have opposite outcomes                | untested | Compare admission and monthly consumption for both signs.                      |
| A failed RPM lookup leaves monthly limits in force           | untested | Fail the rolling policy read while retaining a valid monthly decision.         |
| Later failures do not return a rolling slot                  | untested | Check available slots after each downstream failure.                           |
| Several apps generate one owner alert                        | untested | Check the recipient and notification count across apps.                        |
| A failed alert cannot authorize a request                    | untested | Fail alert delivery and compare the admission and monthly balance.             |
