# Enterprise Application Environments

## Purpose

Define environment management in the Legacy Enterprise administration dashboard, including CPU allocation, app undeployment and removal of environment data. The built-in application environment is outside this management lifecycle.

## Requirements

### Requirement: Gate the environment menu and enforce platform CPU capacity

The dashboard SHALL offer environment management only with the Kubernetes backend. An environment’s allocated CPU SHALL count against licensed platform capacity even when idle, excluding failed and deleting environments. Creation SHALL reject an allocation above the remaining capacity.

#### Scenario: EE - Show management only for a supported backend

- **GIVEN** an administrator can use the ordinary dashboard menu
- **WHEN** the dashboard determines the environment backend
- **THEN** the Environments entry appears for Kubernetes and remains absent for an unsupported or unknown backend

#### Scenario: EE - Idle allocations count until failure or deletion

- **GIVEN** a ready environment has no deployed apps and two other environments have failed or entered deletion
- **WHEN** an administrator checks CPU availability
- **THEN** the idle environment still consumes its allocation and the failed and deleting environments consume none of the displayed allowance

#### Scenario: EE - The last available CPU allocation can be used exactly

- **GIVEN** the platform has some unallocated CPU and all other creation inputs are valid
- **WHEN** the administrator requests more than the available amount and then retries with exactly the remaining amount
- **THEN** the first request is rejected without creating an environment and the retry is accepted

### Requirement: Allocate isolated capacity per application

An isolated environment SHALL allocate CPU to individual apps from its own pool. A shared environment SHALL share its CPU among apps. App allocations SHALL NOT deduct the same capacity from the platform a second time.

#### Scenario: EE - Isolated apps share a finite allocation budget

- **GIVEN** an isolated environment already allocates part of its pool to one app
- **WHEN** the administrator assigns the remaining available CPU to another app
- **THEN** the environment has no free CPU left and the platform allowance is unchanged
- **AND** an attempt to increase either allocation beyond the pool fails

#### Scenario: EE - A shared environment has no per-app CPU allocation

- **GIVEN** the environment uses shared mode
- **WHEN** an administrator inspects its deployed apps
- **THEN** the apps share the environment allocation and the isolated per-app allocation control is unavailable

### Requirement: Scope undeployment and check every blocking app before deletion

An administrator SHALL undeploy an app only within its own environment. The deletion check SHALL cover all pages of deployed apps, distinguish those needing undeployment from those stopping and refresh while transitions remain. Deletion SHALL be blocked until deployments have cleared.

#### Scenario: EE - The wrong environment cannot undeploy an app

- **GIVEN** a deployment belongs to a different environment from the one selected
- **WHEN** an administrator requests its undeployment in the selected environment
- **THEN** the deployment is reported as missing in that environment and its actual deployment remains unchanged

#### Scenario: EE - Later pages and starting apps still block deletion

- **GIVEN** a deployment is stopping on the first page and another is starting on a later page
- **WHEN** an administrator opens the environment deletion confirmation
- **THEN** the dashboard counts the stopping deployment separately and includes the starting app among those requiring undeployment
- **AND** deletion remains blocked and the check refreshes while either app is in transition

#### Scenario: EE - Wait for the last undeployment and retry

- **GIVEN** the only remaining deployment is stopping
- **WHEN** the administrator checks whether the environment can be deleted
- **THEN** the dashboard requires waiting until the deployment is fully undeployed
- **AND** once the refreshed check finds no blockers, the administrator can request deletion

### Requirement: Remove only the deleted environment’s data

Completing environment deletion SHALL retire the environment’s API keys and remove its Web App settings, access rules, API settings and conversation records. A repeated deletion request for the same deleting or absent environment SHALL succeed without further effect.

#### Scenario: EE - Deletion isolates settings and conversations by environment

- **GIVEN** two environments have separate API keys, Web App and API settings and prior conversations, and the first has no remaining deployments
- **WHEN** the administrator deletes the first environment and deletion completes
- **THEN** its keys no longer work and its settings, access rules and conversations are gone
- **AND** the second environment retains its own keys, settings and conversations

#### Scenario: EE - Repeated environment deletion is safe

- **GIVEN** a valid deletion has been accepted
- **WHEN** the same deletion is requested while in progress and again after completion
- **THEN** neither retry reports an error for the existing deletion or recreates the environment
