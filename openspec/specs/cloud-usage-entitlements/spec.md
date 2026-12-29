# Cloud Feature and Education Entitlements

## Purpose

Define which Cloud plan features are available to a workspace and when an account can redeem an education discount. Workspace permissions still apply to every feature.

## Requirements

### Requirement: Determine education eligibility per account

Cloud SHALL withhold a verification credential from an ineligible applicant. A current, unclaimed education identity SHALL qualify the account for an annual Professional education discount across its workspaces. That eligibility SHALL be consumed by successful redemption and can be renewed by completing a new verification when permitted.

#### Scenario: An ineligible applicant cannot activate the discount

- **GIVEN** the account does not meet education verification criteria
- **WHEN** the applicant requests verification
- **THEN** the application reports ineligibility and supplies no credential for activation

#### Scenario: An active education identity applies to annual Professional

- **GIVEN** an account has an unexpired education identity with no prior redemption
- **WHEN** the member compares a new annual Professional purchase with monthly Professional and Team purchases
- **THEN** only the annual Professional purchase qualifies for the education discount

#### Scenario: Opening checkout does not claim a discount

- **GIVEN** a verified member belongs to two workspaces
- **WHEN** the member starts a qualifying purchase in the first workspace without completing payment and checks eligibility in the second
- **THEN** the account is still eligible in the second workspace

#### Scenario: Completed redemption follows the account

- **GIVEN** an eligible member completes the discounted purchase in one workspace
- **WHEN** the member checks education status from another workspace before the identity expires
- **THEN** the identity remains verified but a second discount is unavailable

#### Scenario: Reverification renews eligibility

- **GIVEN** the previous identity has expired and the member is eligible to verify again
- **WHEN** the member checks eligibility before and after completing a new education verification
- **THEN** the expired identity grants no discount and the newly verified identity can be used for a qualifying purchase

### Requirement: Report plan access consistently for plugin installation and debugging

Cloud SHALL derive local installation and remote debugging availability from the same workspace plan. A paid plan SHALL NOT grant a member permissions they lack. [Plugin Management](../plugin-management/spec.md) defines enforcement for each plugin operation.

#### Scenario: A Sandbox plan excludes both plugin features

- **GIVEN** a member has permission to install and debug plugins in a Sandbox workspace
- **WHEN** the member reads the workspace capabilities
- **THEN** both local package installation and remote debugging are unavailable under the reported plan

#### Scenario: Member permissions still apply after a paid upgrade

- **GIVEN** the refreshed workspace plan is Professional or Team and a member lacks the relevant plugin permissions
- **WHEN** the member tries local installation and remote debugging
- **THEN** both features are available at workspace level but neither action is authorized for that member

### Requirement: Distinguish an upgrade opportunity from an unavailable feature

For workflow collaboration and evaluations, Cloud SHALL report an upgrade opportunity only when the feature is offered but the current plan excludes it. A feature that is switched off SHALL remain unavailable regardless of plan.

#### Scenario: Enabled features distinguish Sandbox from paid plans

- **GIVEN** workflow collaboration and evaluations are offered on Cloud
- **WHEN** a Sandbox workspace upgrades to Professional or Team and reloads its capabilities
- **THEN** each feature changes from unavailable with an upgrade option to available without that prompt

#### Scenario: Turning off a feature removes its upgrade offer

- **GIVEN** collaboration or evaluations have been switched off
- **WHEN** members of Sandbox and paid workspaces inspect that feature
- **THEN** the feature is unavailable to both and neither workspace is offered an upgrade for it
