# Enterprise Workspace Governance

## Purpose

Define default membership, administrative transfer and workspace deletion in the Legacy Enterprise administration dashboard. The owner-initiated email verification process belongs to [workspace membership](../workspace-members/spec.md). The [workspace lifecycle](../workspace-lifecycle/spec.md) describes workspace creation and resource cleanup.

## Requirements

### Requirement: Select a default workspace for member sign-in

An administrator SHALL be able to set or clear a default workspace. Only an existing, unarchived workspace SHALL be accepted. For a new member allowed to register through workspace SSO, the choice of initial workspace SHALL respect the personal workspace creation policy and license capacity.

#### Scenario: EE - An archived workspace cannot replace the current default

- **GIVEN** an active workspace is the default
- **WHEN** an administrator attempts to replace it with an archived or missing workspace
- **THEN** the selection fails and the active workspace is still the default
- **AND** explicitly clearing the default leaves no default workspace

#### Scenario: EE - A new member joins the default when personal creation is disabled

- **GIVEN** workspace SSO permits registration, personal workspace creation is disabled and an active default exists
- **WHEN** a new member signs in for the first time
- **THEN** the member joins the default with the normal member role and it becomes current
- **AND** no personal workspace is created, even when licensed workspace capacity remains

#### Scenario: EE - Missing default prevents first sign-in without a workspace

- **GIVEN** registration is enabled, personal workspace creation is disabled, no default exists and the workspace limit has not been reached
- **WHEN** a new workspace SSO user with no membership signs in
- **THEN** the user is told that no workspace is available and cannot enter a workspace
- **AND** after a default becomes available a retry can join it

#### Scenario: EE - A full workspace license blocks creation but permits joining

- **GIVEN** registration is enabled, an active default exists and all licensed workspaces are in use
- **WHEN** a new user signs in with personal workspace creation enabled
- **THEN** the user receives a workspace capacity error and no workspace is created
- **AND** with personal creation disabled a new user can join the existing default at the same usage level

#### Scenario: EE - Joining a default does not replace a new personal workspace

- **GIVEN** registration and personal workspace creation are enabled, capacity is available and a default exists
- **WHEN** a new workspace SSO user signs in and both creation and default membership succeed
- **THEN** the user owns the new personal workspace and also belongs to the default, with the personal workspace current

### Requirement: Transfer ownership to a different active member

An administrative transfer SHALL require the stated current owner and a different, active target member in the same workspace. With RBAC enabled the owner assignment SHALL change with the transfer. If that assignment fails, the transfer SHALL report failure and restore the prior ownership.

#### Scenario: EE - An ineligible transfer leaves the owner unchanged

- **GIVEN** a workspace has a current owner
- **WHEN** an administrator names the wrong current owner, selects that same owner as the target, or selects an inactive member or a nonmember
- **THEN** the transfer fails and the current owner retains ownership

#### Scenario: EE - Retry an administrative transfer after an RBAC failure

- **GIVEN** RBAC is enabled and the target is a different active member
- **WHEN** the RBAC owner change fails during the transfer
- **THEN** the operation reports failure and restores the original owner and the target’s prior role
- **AND** after the failure clears, retrying the same transfer makes the target the workspace and RBAC owner

### Requirement: Guard workspace deletion

The dashboard SHALL prevent deletion of the default workspace and workspaces with active app deployments. When resource cleanup on deletion is enabled, the dashboard SHALL require successful initiation of cleanup before removing the workspace.

#### Scenario: EE - A default workspace is protected until the designation is cleared

- **GIVEN** an otherwise deletable workspace is the current default
- **WHEN** an administrator requests deletion
- **THEN** the workspace remains available as the default
- **AND** clearing the default removes that restriction

#### Scenario: EE - Active deployments block deletion

- **GIVEN** a non-default workspace has an active deployment
- **WHEN** an administrator requests workspace deletion
- **THEN** deletion is refused and the workspace remains
- **AND** after the last deployment is removed, a retry can proceed if the remaining checks pass

#### Scenario: EE - An unsuccessful cleanup request preserves the workspace

- **GIVEN** cleanup on deletion is enabled and the workspace has passed the default and deployment checks
- **WHEN** the resource cleanup request fails
- **THEN** the dashboard reports failure and keeps the workspace
- **AND** on a successful retry the workspace is removed after the cleanup request is accepted
