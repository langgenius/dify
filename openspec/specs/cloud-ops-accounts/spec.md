# Cloud Account Operations

## Purpose

Define how Cloud processes self-service deletion, authorized account support actions and explicit restrictions. The rules for a member changing their own address are in [Account Email Identity](../account-email-identity/spec.md).

## Requirements

### Requirement: Verify self-service deletion and distinguish workspace ownership

Self-service Cloud account deletion SHALL require successful verification for the requesting account. It SHALL remove the account's memberships and, for workspaces it owns, attempt to archive those workspaces, remove their members and cancel subscriptions.

#### Scenario: Invalid verification cannot start deletion

- **GIVEN** an account has requested a deletion challenge
- **WHEN** the supplied verification code or token fails verification for that account
- **THEN** deletion is not scheduled and workspace memberships remain unchanged

#### Scenario: Deletion affects owned and joined workspaces differently

- **GIVEN** a verified account owns one subscribed workspace and is a regular member of another
- **WHEN** self-service deletion completes successfully
- **THEN** the owned workspace is archived, its memberships are removed and its subscription is canceled, while only the departing member's association is removed from the other workspace

#### Scenario: Self-service cleanup continues after cancellation failure

- **GIVEN** a verified account owns a subscribed workspace and the other deletion steps can complete
- **WHEN** subscription cancellation fails during self-service deletion
- **THEN** the failure is reported to operations and account deletion continues without confirming cancellation

### Requirement: Cancel active subscriptions before support-assisted deletion

For an eligible Cloud account deletion case, support SHALL attempt cancellation of identified active subscriptions before deleting the account. A cancellation failure SHALL stop this attempt and appear in the case history.

#### Scenario: A failed cancellation blocks support-assisted deletion

- **GIVEN** an authorized operator is processing a deletion case with an active subscription
- **WHEN** that subscription cannot be canceled
- **THEN** the account is retained and the case records the failed cancellation without reporting deletion success

#### Scenario: Support deletion proceeds after required cancellations

- **GIVEN** an open deletion case identifies active subscriptions for the account
- **WHEN** all required cancellations succeed and account removal completes
- **THEN** the case records the deletion and canceled subscriptions and closes

### Requirement: Restrict support changes to the matching open case

Cloud SHALL require the corresponding open case and operation permission for an assisted email change or workspace ownership transfer. A missing source account SHALL block an email change. An unused destination SHALL support an update and a destination held by another account SHALL support an explicit exchange through the assisted process.

#### Scenario: Unrelated or closed cases grant no authority

- **GIVEN** the operator has the appropriate action permission but the selected case is for a different operation, completed or canceled
- **WHEN** the operator tries to change an address or transfer a workspace
- **THEN** the action is refused and neither addresses nor workspace roles change

#### Scenario: The source account must still exist

- **GIVEN** a support case requests an address change
- **WHEN** the source address no longer identifies an account at execution time
- **THEN** the action fails without assigning the destination address

#### Scenario: An available address replaces the old address

- **GIVEN** the current account exists and the requested address is unused
- **WHEN** an authorized operator completes the email change
- **THEN** the same account has the new address and the case records an update and closes

#### Scenario: An assisted exchange preserves both accounts

- **GIVEN** two distinct accounts hold the source and requested addresses and the case qualifies for exchange
- **WHEN** an authorized operator completes the assisted change
- **THEN** the accounts exchange email addresses, both account identities are retained and the case records an exchange

### Requirement: Verify both memberships at ownership transfer

An authorized Cloud ownership transfer SHALL require the current owner to remain the owner and the proposed successor to remain a different non-owner member of the same workspace. A successful transfer SHALL promote the successor and make the former owner an administrator.

#### Scenario: The successor becomes the sole owner

- **GIVEN** a workspace has one owner and an eligible member identified in an open transfer case
- **WHEN** the authorized transfer completes
- **THEN** the member becomes owner, the former owner becomes an administrator and the case closes

#### Scenario: Changed membership invalidates a pending transfer

- **GIVEN** the current owner has changed or the nominated member has left since the case was assessed
- **WHEN** the operator tries to execute the original transfer
- **THEN** the transfer fails without a partial reassignment

### Requirement: Separate advisory signals from enforcement

Registration risk alerts on Cloud SHALL be advisory. An explicit ban of a workspace SHALL apply to that workspace. An account ban SHALL target the workspaces archived by the account action when exhausting credits.

#### Scenario: A registration alert does not ban the account

- **GIVEN** a registration signal qualifies for an operations notification
- **WHEN** the alert is raised
- **THEN** operations receives the alert without automatic registration refusal, account suspension or credit withdrawal solely because of that signal

#### Scenario: A workspace restriction is scoped to that workspace

- **GIVEN** an account belongs to two workspaces
- **WHEN** one workspace is explicitly banned and its credits are exhausted
- **THEN** the other workspace's credit balance is unchanged by that action

#### Scenario: An account restriction attempts all affected workspaces

- **GIVEN** an explicit account ban archives several workspaces and leaves a joined workspace active
- **WHEN** credit withdrawal fails for one archived workspace
- **THEN** the failure is reported, withdrawal is still attempted for the other archived workspaces and the active workspace is excluded

### Requirement: Preserve completed restrictions during credit recovery

An already applied Cloud restriction SHALL remain in effect when credit withdrawal is unsupported. Retrying a pending balance synchronization SHALL preserve the original withdrawal record without duplicating it.

#### Scenario: An unsupported withdrawal leaves the ban in place

- **GIVEN** the billing service does not support credit withdrawal for restrictions
- **WHEN** a workspace ban is applied
- **THEN** the restriction remains effective and the unsupported withdrawal is reported separately

#### Scenario: Retrying the same pending withdrawal preserves its history

- **GIVEN** a restriction and credit withdrawal have been recorded but the balance update is pending
- **WHEN** synchronization is retried successfully
- **THEN** the affected balance reflects exhaustion with one record for that withdrawal
