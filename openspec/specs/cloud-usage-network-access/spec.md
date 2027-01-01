# Cloud Network Access Groups

## Purpose

Define the Cloud workspace controls for restricting app access by network, including what a member can inspect and how a subscription change affects saved protection.

## Requirements

### Requirement: Limit disclosure of network policy details

Cloud SHALL distinguish access to an app's protection status from permission to inspect or change its network policy. A status-only view SHALL disclose whether protection applies without revealing group identifiers or network ranges.

#### Scenario: A regular member sees protection status only

- **GIVEN** a regular member can access a protected app
- **WHEN** the member opens the app's network access entry
- **THEN** the member sees the protection status and covered channels without the network ranges or group identifier and cannot edit the policy

#### Scenario: A dataset operator cannot read app protection status

- **GIVEN** the member has only a dataset operator role
- **WHEN** the member requests the status of an app's network protection
- **THEN** access to the status is denied

### Requirement: Preserve saved policy choices through plan changes

Cloud SHALL retain a selected network group while its binding is paused or the workspace lacks the required plan. The count of apps referencing a group SHALL include paused bindings. The count enforcing it SHALL include only eligible, enabled bindings with selected access points.

#### Scenario: Pausing protection preserves a reference

- **GIVEN** a group protects a single eligible app
- **WHEN** an authorized member pauses protection without removing the selected group
- **THEN** the group still lists that app as a reference and reports no app enforcing it

#### Scenario: Losing eligibility suspends active protection

- **GIVEN** an app has an enabled network group with selected channels
- **WHEN** the workspace loses plan eligibility and later regains it without changing the binding
- **THEN** the saved group and choices survive, enforcement stops during the lapse and resumes on the selected channels when eligibility returns

#### Scenario: An upgrade does not override a manual pause

- **GIVEN** a member intentionally paused a saved binding before the workspace lost eligibility
- **WHEN** the workspace becomes eligible again
- **THEN** the selected group remains attached and protection stays paused

### Requirement: Apply the group to selected access channels

When protection is effective, Cloud SHALL evaluate the configured source networks only for the selected app access channels. Published webhook and plugin triggers SHALL both use the trigger channel.

#### Scenario: Unselected channels are unaffected by this binding

- **GIVEN** an eligible app applies a network group to Web App access alone
- **WHEN** a caller outside the allowed ranges attempts Web App and Service API access
- **THEN** the group denies Web App access and imposes no restriction on the Service API call, which still requires normal authorization

#### Scenario: Published triggers share network protection

- **GIVEN** a published app has effective protection on the trigger channel
- **WHEN** a webhook and a plugin callback arrive from outside the allowed ranges
- **THEN** both are subject to the trigger restriction and cannot invoke that protected app
