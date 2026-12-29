# Coverage gaps for Cloud Operations Access

These scenarios have no linked test in this repository. The notes describe what to verify when linking existing checks or adding coverage.

| Scenario                                             | Status   | Note                                                                   |
| ---------------------------------------------------- | -------- | ---------------------------------------------------------------------- |
| Missing or invalid credentials cannot open a case    | untested | Try absent and invalid credentials and check the case list.            |
| A valid identity alone cannot create cases           | untested | Separate successful authentication from authorization.                 |
| Authorized creation records the operator             | untested | Match the created case to its operator in the audit history.           |
| Case readers cannot authorize financial actions      | untested | Compare permitted usage review with the two protected refund actions.  |
| Export and reopening require independent grants      | untested | Try the two actions with only the export grant added.                  |
| An audit write failure preserves the action outcome  | untested | Interrupt audit recording on both a successful and a failed operation. |
| A role can grant a known permission once             | untested | Read the resulting grant list after normalization.                     |
| Unknown or absent permissions invalidate a role      | untested | Compare state after an empty set and a mixed valid and invalid set.    |
| Built-in roles cannot be customized in place         | untested | Check the role and its assignees after each rejected action.           |
| Replacing roles replaces effective permissions       | untested | Compare the effective permission list with subsequent action results.  |
| A replacement containing a missing role fails intact | untested | Verify the previous roles after the failed replacement.                |
| Removing a role revokes only its grants              | untested | Delete an assigned custom role and retry all three operations.         |
| An empty assignment revokes role access              | untested | Check both the assignment list and an attempted protected action.      |
