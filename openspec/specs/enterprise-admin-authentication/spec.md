# Enterprise Administrator Sign-In and Authentication Settings

## Purpose

Define Legacy Enterprise dashboard administrator access, password changes, two-step verification and separate sign-in settings for administrators, members and Web App users. [Web App authentication](../webapp-auth-and-passport/spec.md) covers site access and Passports.

## Requirements

### Requirement: Protect administrator accounts and password sign-in

The dashboard SHALL reject duplicate administrator accounts and deny sign-in to disabled administrators. When password sign-in is enabled, the failed-attempt limit SHALL apply per email and client IP over a rolling day, including concurrent attempts.

#### Scenario: EE - An existing administrator email cannot be registered twice

- **GIVEN** an administrator account already exists
- **WHEN** another administrator tries to create a system user with the same email
- **THEN** creation fails as a duplicate and there is still only one account for that email

#### Scenario: EE - A disabled administrator cannot sign in

- **GIVEN** an administrator has been disabled
- **WHEN** the administrator submits the correct password
- **THEN** sign-in is denied because the account is disabled and no dashboard session is granted

#### Scenario: EE - Concurrent incorrect passwords cannot exceed the attempt limit

- **GIVEN** one failed attempt remains for an email and client IP
- **WHEN** two incorrect passwords are submitted concurrently for that pair
- **THEN** one attempt fails as incorrect and the other is rate limited
- **AND** subsequent attempts for that pair are rate limited while the limit remains exhausted

#### Scenario: EE - Internal sign-in errors do not count as incorrect passwords

- **GIVEN** one failed attempt remains and sign-in cannot complete due to a temporary service error
- **WHEN** the service recovers and the same client retries with an incorrect password
- **THEN** the retry is evaluated and reported as incorrect, leaving no further attempts until the limit resets or an entry expires

#### Scenario: EE - Successful authentication and password reset clear failed attempts

- **GIVEN** an active administrator has failed sign-in attempts below the limit from two client IPs
- **WHEN** the administrator successfully authenticates from the first IP
- **THEN** the first pair regains its full allowance
- **AND** a subsequent successful administrative password reset clears lockouts for that email across both IPs and issues a temporary password

### Requirement: Evaluate password policy at sign-in

When local password sign-in is enabled, the dashboard SHALL first require a change for temporary passwords or passwords with no strength assessment, then for expired passwords, then for passwords that fail the current strength policy. SSO-only administrators SHALL be exempt from local password change prompts.

#### Scenario: EE - SSO-only sign-in bypasses the local change prompt

- **GIVEN** a system user has a temporary or expired local password and only single sign-on is enabled
- **WHEN** the user signs in through SSO
- **THEN** the dashboard does not require a local password change

#### Scenario: EE - A temporary password takes precedence over expiry and strength

- **GIVEN** password sign-in is enabled and the password is temporary or has no strength assessment
- **WHEN** a system user authenticates even though the password also fails another policy check
- **THEN** the dashboard requires a change and reports the temporary-password reason

#### Scenario: EE - Expiry takes precedence over insufficient strength

- **GIVEN** a permanent password has a strength assessment and fails a newly tightened policy
- **WHEN** the administrator signs in after the password expires
- **THEN** the dashboard requires a change for expiry
- **AND** with expiry disabled the same weak password instead requires a change for policy compliance

### Requirement: Validate and complete a password change

A regular password change SHALL require the current password, matching new values, a different password and compliance with the active policy. A successful replacement SHALL clear temporary status and start a new password age.

#### Scenario: EE - A rejected change preserves the previous password

- **GIVEN** a system user has an assessed permanent password
- **WHEN** the user omits the current password, submits mismatched new values, reuses the current password or supplies a weak replacement
- **THEN** the change is rejected for the corresponding reason and the original password remains in effect

#### Scenario: EE - Replace a temporary password on first use

- **GIVEN** an administrator has just received a temporary password
- **WHEN** the administrator supplies matching, policy-compliant new values different from the temporary password
- **THEN** the change succeeds without requiring the current password again
- **AND** the next sign-in with the replacement does not prompt for a temporary-password change

### Requirement: Combine organization and personal two-step verification

A dashboard sign-in subject to two-step verification SHALL require a second factor if either the organization setting or the personal setting is enabled. A successful second step SHALL complete sign-in. Invalid codes SHALL NOT grant access.

#### Scenario: EE - Turning off the organization requirement restores personal choice

- **GIVEN** one administrator has personal verification enabled and another has it disabled
- **WHEN** the organization requires verification and both administrators complete the first sign-in step
- **THEN** both require a second step
- **AND** after the organization requirement is disabled only the administrator with personal verification enabled still requires that step

#### Scenario: EE - Reject an invalid authenticator code and allow a valid retry

- **GIVEN** an enrolled administrator is awaiting the second step
- **WHEN** the administrator submits an invalid code and then a valid code while the challenge is still active
- **THEN** the first attempt fails without dashboard access and the valid retry completes sign-in

### Requirement: Retire backup codes and authenticators

A backup code SHALL be usable once. Refreshing the set SHALL invalidate previous codes. Removing personal verification SHALL remove the enrolled authenticator and its backup codes.

#### Scenario: EE - A used backup code cannot complete a second sign-in

- **GIVEN** an administrator has an unused backup code
- **WHEN** the administrator uses the code successfully and submits it again during another sign-in
- **THEN** the second challenge rejects the used code

#### Scenario: EE - Refreshing backup codes replaces the previous set

- **GIVEN** the administrator still has an unused code
- **WHEN** the administrator refreshes backup codes and attempts verification with the old code and then a replacement
- **THEN** the old code is invalid and the unused replacement succeeds

#### Scenario: EE - Removing personal verification retires the enrollment

- **GIVEN** organization-wide verification is off and an administrator has an authenticator and backup codes
- **WHEN** the administrator successfully disables personal verification
- **THEN** there is no enrolled authenticator or remaining backup code set and the next sign-in does not require a second step

### Requirement: Keep dashboard sign-in available when changing SSO settings

The administrator login settings SHALL keep at least one of password sign-in and dashboard SSO enabled. The dashboard, member workspace and Web App settings SHALL identify their respective identity providers and mask sensitive configuration when read back.

#### Scenario: EE - Reject disabling the last administrator sign-in option

- **GIVEN** the dashboard permits exactly one sign-in method
- **WHEN** an administrator tries to disable the remaining password or SSO option
- **THEN** the update is rejected and the last method remains enabled
- **AND** enabling the alternative first allows the administrator to switch methods

#### Scenario: EE - Changing a provider preserves the other sign-in configurations

- **GIVEN** the dashboard, workspace and Web App use distinct sign-in settings
- **WHEN** an administrator changes one provider and reopens the authentication settings
- **THEN** only the selected entry shows the new provider
- **AND** configured SAML certificates and OIDC or OAuth client identifiers and secrets are masked in the readback

#### Scenario: EE - An empty external session cannot complete Web App sign-in

- **GIVEN** an app uses external Web App SSO
- **WHEN** external authentication returns no usable session identifier for the app
- **THEN** the sign-in attempt is rejected and the external user receives no authenticated app session
