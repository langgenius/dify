# Console Features and Personalization

## Purpose

Describe what a signed-in member sees after setup, a workspace switch or a return visit. Account preferences and tour progress belong to the person. Resource discovery and plan benefits depend on the current workspace.

## Requirements

### Requirement: Combine deployment policy with the current workspace's benefits

The console SHALL respect deployment switches and obtain plan-specific limits for the active Cloud workspace. Missing or invalid values SHALL follow the rule for the particular feature.

#### Scenario: Community installation

- **GIVEN** a self-hosted Community installation has configured sign-in methods and a local workflow publication limit
- **WHEN** a member opens the console
- **THEN** the available methods reflect the local configuration and publication uses the local limit without a Cloud subscription

#### Scenario: Switch between Cloud plans

- **GIVEN** two workspaces have different subscription benefits and collaboration is enabled for the deployment
- **WHEN** a member switches from the eligible workspace to the ineligible one
- **THEN** collaboration shows the new workspace's upgrade requirement and usage reflects its own limits

#### Scenario: A subscription lookup fails

- **GIVEN** a Cloud workspace needs a plan check to install a local plugin
- **WHEN** the plan service fails during the check
- **THEN** the operation reports a failed check and does not silently grant installation rights

#### Scenario: Unknown storage usage

- **GIVEN** the Cloud subscription does not supply vector storage usage
- **WHEN** a member views the combined feature summary
- **THEN** the summary uses zero for the unknown usage while the dedicated usage lookup can still report it as unknown

#### Scenario: EE - Missing workspace creation policy

- **GIVEN** an Enterprise policy response omits the workspace creation setting
- **WHEN** the console determines whether to offer workspace creation
- **THEN** the deployment's configured workspace creation policy applies

#### Scenario: EE - Invalid plugin policy

- **GIVEN** the Enterprise installation policy is unrecognized
- **WHEN** a member tries to install a plugin
- **THEN** the console grants no installation method under the invalid policy

### Requirement: Resume the Cloud tour by account

The Cloud tour SHALL remember completed tasks per account. The first eligible workspace and explicit workspace choices SHALL govern where the tour appears. Skipping SHALL preserve completed tasks.

#### Scenario: First visit to Studio

- **GIVEN** a new eligible account has the tour enabled
- **WHEN** the member first enters Studio
- **THEN** the tour starts in that workspace with no completed tasks and identifies the first available task

#### Scenario: Resume partial progress

- **GIVEN** a member completes one task twice and another member uses the same workspace
- **WHEN** both return to Studio
- **THEN** the first member sees the task completed once and the next unfinished task selected
- **AND** the other member's progress is unchanged

#### Scenario: Skip and enable again

- **GIVEN** the tour has some completed tasks
- **WHEN** the member skips it and returns to Studio
- **THEN** the tour stays hidden until enabled again and reopening it preserves those completed tasks

#### Scenario: Finish the available tasks

- **GIVEN** every task available to the member is complete and no guide is active
- **WHEN** the member returns to Studio with the tour still enabled
- **THEN** the completion prompt appears instead of restarting the first task

#### Scenario: Choose a different workspace

- **GIVEN** a tour is visible in the first workspace
- **WHEN** the member switches to a second workspace and explicitly enables it there
- **THEN** the second workspace uses the same completed tasks and disabling it there leaves the original workspace choice intact

### Requirement: Keep a member's profile across visits

Personal preferences SHALL follow the account across console visits and remain separate from workspace settings.

#### Scenario: Reload a customized profile

- **GIVEN** a member saves an available avatar, interface language and time zone
- **WHEN** the member signs in again and opens the profile
- **THEN** the saved avatar, language and time zone are restored for that member

### Requirement: Find accessible resources and commands

Global search SHALL use the active workspace and each resource's visibility rules. The console SHALL keep successful result groups usable when a search provider fails.

#### Scenario: Search across types or within one type

- **GIVEN** the member can see an app and a knowledge base with similar names
- **WHEN** the member searches for the common term and then narrows the scope to apps
- **THEN** both types appear in separate groups initially and only accessible apps appear after narrowing

#### Scenario: Start fresh after a workspace switch

- **GIVEN** a search in one workspace highlighted an app unavailable in the next workspace
- **WHEN** the member closes search, changes workspace and opens search again
- **THEN** the previous selection and scope are cleared and a repeated search cannot open the old app through its prior grant

#### Scenario: One result group fails

- **GIVEN** search returns matching apps but cannot load knowledge results
- **WHEN** the member views the palette
- **THEN** the palette reports the failure and the matching apps remain selectable
