# Coverage gaps: enterprise-plugin-administration

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                                 | Status   | Note                                                                               |
| ------------------------------------------------------------------------ | -------- | ---------------------------------------------------------------------------------- |
| EE - Apply the same version to workspaces with different starting states | untested | Compare installation actions and final versions across the three initial states.   |
| EE - Retry distribution after a workspace fails                          | untested | Isolate one failed installation and check the next application of the policy.      |
| EE - Turning off automatic installation preserves existing workspaces    | untested | Check the installed workspace list before and after disabling distribution.        |
| EE - Switching instances discards pending replica changes                | untested | Switch with a pending edit and verify both displayed count and absence of scaling. |
| EE - Refreshing the same instance preserves a resource draft             | untested | Compare the same-instance refresh with an instance change.                         |
| EE - Discarding or completing a resource edit clears pending values      | untested | Check the saved values after discard and the clean state after confirmation.       |
