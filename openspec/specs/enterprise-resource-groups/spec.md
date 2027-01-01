# Enterprise Resource Group Limits

## Purpose

Define Usage Control in the Legacy Enterprise administration dashboard and its effect on applications when resource groups are enabled. Resource group thresholds apply to member apps independently of subscription billing.

## Requirements

### Requirement: Keep membership and app-specific quota aligned

The dashboard SHALL display Usage Control when the resource group feature is enabled and the ordinary licensed menu is available. Successful removal of an app SHALL clear its quota for that group. If membership removal fails, the quota SHALL remain in effect.

#### Scenario: EE - Usage Control follows the deployment feature

- **GIVEN** an administrator can use the ordinary licensed menu
- **WHEN** the administrator opens the dashboard with resource groups disabled and then with them enabled
- **THEN** Usage Control is absent while disabled and available while enabled

#### Scenario: EE - Failed membership removal preserves the app quota

- **GIVEN** an app has a quota in a resource group
- **WHEN** an administrator tries to remove it and the membership change fails
- **THEN** the app remains in the group with its quota
- **AND** a successful retry removes the membership and the app-specific quota for that group

### Requirement: Apply the configured enforcement action to requests

Applications in an enabled group SHALL share its limits. A blocking rate limit SHALL refuse requests above the permitted rate. A tracking limit SHALL record the threshold crossing without refusing the request. Completed requests SHALL release their concurrency slots.

#### Scenario: EE - Compare blocking and tracking at the request limit

- **GIVEN** an app’s group has reached its requests-per-minute threshold and no other limit prevents a call
- **WHEN** another request arrives before the rate falls
- **THEN** the blocking action refuses the request
- **AND** under the tracking action the request is admitted and the limit is recorded as triggered

#### Scenario: EE - A completed request frees capacity for another app

- **GIVEN** two apps share a group and a running request occupies its final permitted concurrency slot
- **WHEN** the other app requests a slot before and after the running request completes
- **THEN** the first attempt is blocked and the retry can proceed after completion

#### Scenario: EE - Token exhaustion does not consume request-rate capacity

- **GIVEN** a group has reached its blocking token threshold but still has request-rate capacity
- **WHEN** an app makes another request
- **THEN** the token limit blocks the call and the group’s request count does not increase
