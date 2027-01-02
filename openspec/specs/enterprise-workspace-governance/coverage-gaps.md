# Coverage gaps: enterprise-workspace-governance

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                               | Status   | Note                                                                                  |
| ---------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------- |
| EE - An archived workspace cannot replace the current default          | untested | Check preservation on invalid selection and clearing by an explicit action.           |
| EE - A new member joins the default when personal creation is disabled | untested | Verify membership role, current selection and absence of a new personal workspace.    |
| EE - Missing default prevents first sign-in without a workspace        | untested | Check the initial error and a retry by the same member after default selection.       |
| EE - A full workspace license blocks creation but permits joining      | untested | Compare first sign-in with the creation policy enabled and disabled at capacity.      |
| EE - Joining a default does not replace a new personal workspace       | untested | Check both memberships and the selected workspace after successful provisioning.      |
| EE - An ineligible transfer leaves the owner unchanged                 | untested | Check stale source, self-transfer, inactive target and missing membership separately. |
| EE - Retry an administrative transfer after an RBAC failure            | untested | Inspect both roles after failure and after the identical retry succeeds.              |
| EE - A default workspace is protected until the designation is cleared | untested | Check the deletion guard on both sides of a change in default status.                 |
| EE - Active deployments block deletion                                 | untested | Verify the protected workspace and retry after undeployment.                          |
| EE - An unsuccessful cleanup request preserves the workspace           | untested | Check workspace presence after failure and removal after a successful retry.          |
