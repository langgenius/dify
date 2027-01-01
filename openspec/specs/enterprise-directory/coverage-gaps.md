# Coverage gaps: enterprise-directory

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                                | Status   | Note                                                                                       |
| ----------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------ |
| EE - An exhausted seat limit prevents adding a member                   | untested | Check rejection before creation and retry with available capacity.                         |
| EE - An equivalent email is already taken                               | untested | Test a provider alias and a case-only variant against the organization directory.          |
| EE - Transfer outstanding ownership before deleting an account          | untested | Compare account and role visibility in two workspaces before and after ownership transfer. |
| EE - A failed role cleanup leaves the account in the directory          | untested | Force one workspace cleanup to fail and check that the account remains.                    |
| EE - A group may keep its own name but cannot take another name in use  | untested | Compare duplicate creation, conflicting rename and an unchanged name.                      |
| EE - Deleting a group clears only its relationships                     | untested | Inspect directory and remaining group membership after deletion.                           |
| EE - A repeated provisioning request reports a duplicate even when full | untested | Check error precedence for repeated and new SCIM identities at capacity.                   |
| EE - Deactivation preserves the synchronized account                    | untested | Distinguish deactivation from removal in the member directory.                             |
| EE - Remove members by list or identity filter                          | untested | Compare filtered removal with single and multiple explicit selections.                     |
| EE - An empty selection on a remove operation clears the group          | untested | Check whole-attribute and empty-list removal independently.                                |
