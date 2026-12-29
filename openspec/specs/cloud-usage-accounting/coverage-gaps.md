# Coverage gaps for Cloud Usage and Balances

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                      | Status   | Note                                                                        |
| ------------------------------------------------------------- | -------- | --------------------------------------------------------------------------- |
| A reservation retry leaves one hold                           | untested | Compare the outstanding and available amounts after both attempts.          |
| A hold must fit the unreserved balance                        | untested | Attempt to reserve more than the free balance while another hold is active. |
| Settling below the estimate returns the difference            | untested | Check available, reserved and consumed amounts after both settlements.      |
| Releasing an unused reservation is repeatable                 | untested | Observe the second release with a separate hold still active.               |
| Open reservations survive renewal                             | untested | Commit and release different reservations across a period boundary.         |
| Late historical usage stays in its own period                 | untested | Delay recording a prior charge until after the next reset.                  |
| The selected pool follows the workspace plan                  | untested | Compare pool selection and displayed remaining amounts in both workspaces.  |
| An unlimited credit pool has no finite remainder              | untested | Check the unlimited indicator with nonzero usage.                           |
| Unavailable credit data preserves confirmed plan facts        | untested | Fail the balance read after a successful plan read.                         |
| Unavailable plan data does not select a pool                  | untested | Compare unavailable subscription data with an exhausted paid pool.          |
| Zero has distinct meanings for counts and periodic allowances | untested | Compare both zero limits at zero usage.                                     |
| Only a finite periodic allowance can be exhausted             | untested | Check the unlimited and equality cases on the same screen.                  |
