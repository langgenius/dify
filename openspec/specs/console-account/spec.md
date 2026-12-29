# Console Setup and Account Access

## Purpose

Define how a self-hosted installation gets its first administrator and how an individual enters, returns to or leaves the console. [Account email identity](../account-email-identity/spec.md) defines which addresses are equivalent. Published Web Apps have [separate visitor sessions](../webapp-auth-and-passport/spec.md).

## Requirements

### Requirement: Initialize a self-hosted installation once

Setup SHALL allow the first administrator to be created only on an empty self-hosted installation. Where an initialization password is configured the submitting session SHALL first pass that check.

#### Scenario: A password check belongs to one session

- **GIVEN** setup requires a password and one browser has passed the check
- **WHEN** a second browser submits administrator details without passing the check or after entering the wrong password
- **THEN** setup requires verification and the installation remains uninitialized

#### Scenario: Two administrators race to initialize

- **GIVEN** two validated sessions see setup as pending
- **WHEN** both submit different administrator details and one succeeds
- **THEN** only the winning account is provisioned through setup and a later attempt reports that setup is complete

#### Scenario: Return after installation

- **GIVEN** the first administrator has completed setup
- **WHEN** a visitor returns to setup
- **THEN** the installation reports completion with its setup time and refuses a second administrator through setup

#### Scenario: An existing workspace prevents bootstrapping

- **GIVEN** a workspace exists without a recorded completion time
- **WHEN** someone submits the initial setup form
- **THEN** setup refuses to provision another administrator even if the completion time is missing

### Requirement: Apply registration policy at account creation

Console sign-in SHALL distinguish proof of identity from permission to create an account. It SHALL enforce account restrictions even after successful verification.

#### Scenario: Registration is closed

- **GIVEN** email code sign-in is enabled and self-registration is disabled
- **WHEN** an unknown address requests a code and tries to complete sign-in
- **THEN** the challenge response alone does not disclose account existence and successful verification cannot enroll a new member

#### Scenario: Existing member signs in with a password

- **GIVEN** password sign-in is enabled and a signed-out member has valid credentials
- **WHEN** the member submits the form
- **THEN** the console opens on its home page

#### Scenario: An expired code cannot sign in

- **GIVEN** an existing member has requested a sign-in code
- **WHEN** the member submits it after the challenge expires
- **THEN** sign-in fails without a new session and the member must obtain a fresh challenge

#### Scenario: A banned account cannot sign in

- **GIVEN** a member has been banned
- **WHEN** the member presents a correct password or completes email verification
- **THEN** access is refused and no console session is issued

#### Scenario: First sign-in through a provider

- **GIVEN** the provider identity has no existing link and the callback is valid
- **WHEN** the provider supplies an address matching an existing account
- **THEN** the provider is linked to that account and subsequent visits resolve the link before attempting registration

#### Scenario: An unrecognized provider identity needs registration

- **GIVEN** neither a provider link nor an account matches and there is no invitation
- **WHEN** an eligible visitor completes provider sign-in with registration enabled
- **THEN** one account is registered and linked to the identity subject to workspace admission
- **AND** disabling registration prevents this path for another new visitor

### Requirement: Recover a password for the verified account

Recovery SHALL bind a verified code to the account email and require matching new passwords. A reset authorization SHALL be usable only once.

#### Scenario: Replace a forgotten password

- **GIVEN** a member has verified the recovery code for the current email
- **WHEN** the member confirms a different password and then signs in again
- **THEN** the new password works, the old password fails and replaying the same reset cannot replace the new password

#### Scenario: An email changes during recovery

- **GIVEN** an account has a verified reset in progress
- **WHEN** the account changes its email before the reset is claimed
- **THEN** the reset fails without changing the password for either address

### Requirement: Return to an authorized console destination

The console SHALL renew a refreshable session when the member returns, require sign-in if renewal is unavailable and honor only safe return destinations.

#### Scenario: Refresh on entry

- **GIVEN** the member has a session that needs refreshing
- **WHEN** the member opens the console
- **THEN** the home page appears without a sign-in prompt

#### Scenario: Stay in a protected editor after renewal

- **GIVEN** a member has a valid refresh credential and access to a workflow draft
- **WHEN** the member opens the editor after the access credential expires
- **THEN** the member can continue in the requested editor without signing in again

#### Scenario: Return after interactive sign-in

- **GIVEN** a signed-out member follows an accessible workflow editor link
- **WHEN** the member is asked to sign in and succeeds
- **THEN** the originally requested editor opens

#### Scenario: Ignore an external destination on entry

- **GIVEN** the member is authenticated
- **WHEN** the member opens sign-in with an external return address
- **THEN** the console opens its home page

#### Scenario: Ignore an external destination after sign-in

- **GIVEN** a signed-out visitor opens sign-in with an external return address
- **WHEN** the visitor signs in successfully
- **THEN** the console opens its home page

#### Scenario: Reopen the console after signing out

- **GIVEN** a member is using the apps console
- **WHEN** the member signs out and reopens the apps console
- **THEN** sign-in is required both immediately and on reopening

### Requirement: Verify both addresses before changing an email

An email change SHALL require proof of the current and proposed addresses in order, for the same account. The final confirmation SHALL apply only to the verified replacement.

#### Scenario: Complete both checks

- **GIVEN** a member verifies the current address and requests a code for a new available address
- **WHEN** the member verifies that code and confirms the same address
- **THEN** the account has the new email and the new address receives confirmation

#### Scenario: An intermediate proof expires or is reused

- **GIVEN** the member has a verification challenge for one of the two addresses
- **WHEN** the member submits an expired challenge or repeats an already completed verification
- **THEN** the challenge cannot advance the change again and the saved email is unchanged by the failed attempt

#### Scenario: Substitute a different address or account

- **GIVEN** both addresses were verified by a member
- **WHEN** another account reuses the proof or the member submits a different destination
- **THEN** the change is refused and neither profile changes

### Requirement: Schedule deletion for the verified member

A deletion request SHALL require the current member's own challenge and code. Acceptance SHALL schedule processing separately from completion.

#### Scenario: A code belongs to another member

- **GIVEN** two members have access to the same workspace
- **WHEN** one submits the other member's deletion challenge and code
- **THEN** verification fails and no deletion is scheduled

#### Scenario: EE - Membership synchronization fails

- **GIVEN** the member confirms deletion with a valid code
- **WHEN** the enterprise membership service reports a synchronization failure
- **THEN** local processing is still scheduled for the verified account

#### Scenario: Cloud retains a deletion history

- **GIVEN** a Cloud member belongs to multiple workspaces
- **WHEN** account deletion completes
- **THEN** the former account and linked sign-ins are removed while the deletion history retains the account record and prior workspace roles for follow-up
