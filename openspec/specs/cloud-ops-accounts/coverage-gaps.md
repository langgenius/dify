# Coverage gaps for Cloud Account Operations

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                                   | Status   | Note                                                                             |
| ---------------------------------------------------------- | -------- | -------------------------------------------------------------------------------- |
| Invalid verification cannot start deletion                 | untested | Check the rejected request and absence of scheduled deletion.                    |
| Deletion affects owned and joined workspaces differently   | untested | Inspect both workspaces and both subscriptions after one deletion.               |
| Self-service cleanup continues after cancellation failure  | untested | Fail cancellation independently and check the account and subscription outcomes. |
| A failed cancellation blocks support-assisted deletion     | untested | Observe case history and account existence when cancellation fails.              |
| Support deletion proceeds after required cancellations     | untested | Check the completed case and the subscriptions included in the action.           |
| Unrelated or closed cases grant no authority               | untested | Check both actions with mismatched and closed cases.                             |
| The source account must still exist                        | untested | Remove the source account before execution and check the destination.            |
| An available address replaces the old address              | untested | Compare the account identity and case outcome across the change.                 |
| An assisted exchange preserves both accounts               | untested | Read both accounts and distinguish the exchange from a single update.            |
| The successor becomes the sole owner                       | untested | Read both roles and the completed transfer case.                                 |
| Changed membership invalidates a pending transfer          | untested | Change each membership in turn between review and execution.                     |
| A registration alert does not ban the account              | untested | Observe registration and account state independently of notification delivery.   |
| A workspace restriction is scoped to that workspace        | untested | Compare the target and another workspace sharing the same member.                |
| An account restriction attempts all affected workspaces    | untested | Fail one withdrawal and check the complete set of attempted workspaces.          |
| An unsupported withdrawal leaves the ban in place          | untested | Check the ban when withdrawal is explicitly unsupported.                         |
| Retrying the same pending withdrawal preserves its history | untested | Retry after recording the action but before the balance is synchronized.         |
