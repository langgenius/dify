# Coverage gaps: enterprise-admin-authentication

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                                | Status   | Note                                                                             |
| ----------------------------------------------------------------------- | -------- | -------------------------------------------------------------------------------- |
| EE - An existing administrator email cannot be registered twice         | untested | Check the duplicate error and the resulting system-user list.                    |
| EE - A disabled administrator cannot sign in                            | untested | Attempt valid sign-in after disabling an administrator.                          |
| EE - Concurrent incorrect passwords cannot exceed the attempt limit     | untested | Check the two concurrent outcomes and the next attempt at the limit.             |
| EE - Internal sign-in errors do not count as incorrect passwords        | untested | Distinguish a transient service error from the last permitted incorrect attempt. |
| EE - Successful authentication and password reset clear failed attempts | untested | Compare client-specific success with the account-wide effect of a reset.         |
| EE - SSO-only sign-in bypasses the local change prompt                  | untested | Check SSO-only sign-in with a local password that would require a change.        |
| EE - A temporary password takes precedence over expiry and strength     | untested | Exercise missing assessment and temporary status with another failing rule.      |
| EE - Expiry takes precedence over insufficient strength                 | untested | Compare the reason shown before and after disabling expiry.                      |
| EE - A rejected change preserves the previous password                  | untested | Verify each rejection and subsequent sign-in with the previous password.         |
| EE - Replace a temporary password on first use                          | untested | Check first-use replacement and the following password sign-in.                  |
| EE - Turning off the organization requirement restores personal choice  | untested | Compare both personal settings across a global policy change.                    |
| EE - Reject an invalid authenticator code and allow a valid retry       | untested | Verify denial and success on the same active challenge.                          |
| EE - A used backup code cannot complete a second sign-in                | untested | Check replay across two separate sign-in challenges.                             |
| EE - Refreshing backup codes replaces the previous set                  | untested | Try an unused code from each side of a refresh.                                  |
| EE - Removing personal verification retires the enrollment              | untested | Verify the enrollment, recovery options and next sign-in after removal.          |
| EE - Reject disabling the last administrator sign-in option             | untested | Check both directions of the switch and recovery by enabling the alternative.    |
| EE - Changing a provider preserves the other sign-in configurations     | untested | Check all three entry points for isolation and masking after an edit.            |
| EE - An empty external session cannot complete Web App sign-in          | untested | Verify the failure when app-specific external sign-in has an empty session.      |
