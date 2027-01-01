# Enterprise Application Inventory

## Purpose

Define the read-only cross-workspace app list and deployment details in the Legacy Enterprise administration dashboard. This view reports the version serving each environment. Editing and publishing remain Studio operations.

## Requirements

### Requirement: Show deployments across environments

The application inventory SHALL match an app when any environment has a selected status and retain the other environments for comparison. A version still serving traffic SHALL remain visible during replacement.

#### Scenario: EE - One matching environment keeps the whole app visible

- **GIVEN** an app runs in one environment and its first deployment failed in another
- **WHEN** an administrator filters the inventory for failed deployments
- **THEN** the app appears once and its environment details show both the running deployment and the failed deployment

#### Scenario: EE - A replacement in progress preserves the serving status

- **GIVEN** a version is serving requests and another version is being deployed to that environment
- **WHEN** an administrator inspects the app before the replacement serves traffic
- **THEN** the environment remains Running with the serving version
- **AND** a first deployment still starting with no serving version instead appears as Deploying

#### Scenario: EE - A failed deployment differs from an undeployed app

- **GIVEN** one environment has no serving version after a failed initial deployment and another completed undeployment
- **WHEN** an administrator compares their statuses
- **THEN** the first shows a deployment failure and the second shows no deployment

### Requirement: Rank apps by calls across environments

The dashboard SHALL default to descending calls over the last 24 hours across environments. For either direction of call-count sorting, undeployed apps SHALL come last and ties SHALL favor newer apps. If counts cannot be read, the list SHALL fall back to newest first.

#### Scenario: EE - Call ranking includes each environment and keeps undeployed apps last

- **GIVEN** one app has calls in multiple environments, another deployed app has no calls and a third app is undeployed
- **WHEN** an administrator views the default order and reverses call-count sorting
- **THEN** the first app’s total includes each environment and it leads by default
- **AND** the deployed app with zero calls leads in ascending order and the undeployed app stays last in both orders

#### Scenario: EE - A call-count tie spans pages without changing order

- **GIVEN** two deployed apps have the same count, different creation times and straddle a page boundary
- **WHEN** an administrator opens adjacent pages while counts remain unchanged
- **THEN** the newer app precedes the older one and each appears exactly once

#### Scenario: EE - Unavailable counts leave the inventory usable

- **GIVEN** the administrator has selected call-count sorting and call statistics cannot be retrieved
- **WHEN** the administrator opens the filtered list
- **THEN** matching apps remain available in newest-first order
