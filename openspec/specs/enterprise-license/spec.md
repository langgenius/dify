# Enterprise License and Capacity

## Purpose

Define activation, renewal and recovery in the Legacy Enterprise administration dashboard. These rules concern the deployment license. Workspace creation and member invitation also follow the [workspace lifecycle](../workspace-lifecycle/spec.md) and [workspace membership](../workspace-members/spec.md) rules.

## Requirements

### Requirement: Activate and renew a license for the current cluster

The dashboard SHALL accept a valid license for the current cluster through the configured activation method. A failed update SHALL leave the previous license in place.

#### Scenario: EE - Activate or renew by the configured method

- **GIVEN** a cluster configured for online activation or for offline activation
- **WHEN** an administrator submits a valid online license identifier in online mode or a valid offline code in offline mode for that cluster
- **THEN** the license view reflects the accepted term and limits after refresh, including any changes on renewal

#### Scenario: EE - Reject an update through the wrong activation method

- **GIVEN** a deployment already has a license
- **WHEN** an administrator submits an offline code in online mode or requests online activation in offline mode
- **THEN** the dashboard reports a mode mismatch and the installed license remains unchanged

#### Scenario: EE - Reject a license issued for another cluster

- **GIVEN** an administrator has a replacement license for a different cluster
- **WHEN** the administrator attempts to apply it through the configured method
- **THEN** the update fails with a cluster mismatch and the current deployment keeps its previous license

### Requirement: Distinguish a full deployment from an over-limit deployment

For a valid license the dashboard SHALL report an over-limit state when used seats or workspaces exceed an enforced finite limit. A zero or unlimited quota SHALL NOT trigger that state. The over-limit menu SHALL offer the controls needed to restore compliance.

#### Scenario: EE - Filling the last slot preserves ordinary navigation

- **GIVEN** usage is one below an enforced seat or workspace limit and every other quota is within bounds
- **WHEN** the final available slot is used
- **THEN** the corresponding capacity is full and the normal licensed menu remains available
- **AND** a request that requires another slot is refused for lack of capacity

#### Scenario: EE - Exceeding either limit restricts the dashboard

- **GIVEN** an otherwise valid renewal lowers either the seat limit or the workspace limit below existing usage
- **WHEN** the dashboard reflects the renewed license
- **THEN** the status is over limit and the sidebar offers only Workspaces, Members and License

#### Scenario: EE - Recover after all excess usage is resolved

- **GIVEN** both seat and workspace usage exceed their licensed limits
- **WHEN** the administrator resolves only one excess and refreshes the license status
- **THEN** the restricted menu remains until both quotas are satisfied
- **AND** after the remaining excess is removed or covered by a renewal, refreshing the status restores the usual feature-dependent menu

#### Scenario: EE - Unbounded resources do not cause an excess

- **GIVEN** one quota is zero or unlimited and the other is within its limit
- **WHEN** usage of the unbounded resource increases
- **THEN** the deployment stays out of the over-limit state
