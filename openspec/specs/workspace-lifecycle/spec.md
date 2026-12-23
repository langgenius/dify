# Workspace Lifecycle

## Purpose

Define the observable behavior of creating, activating, listing, switching, renaming, branding, and cleaning up workspaces in Dify. Encryption keys are specified in [Tenant Key Management and Encryption/Decryption](../tenant-key-management/spec.md), member management in [Workspace Members](../workspace-members/spec.md), and custom RBAC in [Workspace RBAC](../workspace-rbac/spec.md). Tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Provision a workspace with defaults

Creating a workspace SHALL initialize its encryption key and default plugin auto-upgrade settings. When an owner is assigned, the system SHALL also create their owner membership, provision their contact identity, and record when their first workspace was created.

#### Scenario: Initial registration or setup creates an owner workspace

- **GIVEN** a new user completing registration or initial deployment setup
- **WHEN** their workspace is created without an explicit name
- **THEN** the workspace is named `<owner-name>'s Workspace`
- **AND** the user becomes the workspace owner, encryption and plugin auto-upgrade defaults are initialized, and the account records its first-workspace creation time

#### Scenario: Downstream notification failure does not undo completed registration

- **GIVEN** registration has already created the account, its owner workspace, and owner membership
- **WHEN** a follow-up notification or Enterprise default-workspace join fails
- **THEN** the account and workspace remain intact and the completed registration cannot be replayed

### Requirement: Enforce workspace creation policies and Enterprise license capacity

Outside initial setup, creating an owned workspace SHALL respect the deployment's workspace-creation policy and Enterprise workspace-count license limits. Enterprise deployments SHALL also support creating a workspace by owner email or without an initial owner.

#### Scenario: Workspace creation is blocked when policy disallows it

- **GIVEN** workspace creation is disabled by deployment policy
- **WHEN** an account attempts to create a new owned workspace outside initial setup
- **THEN** creation is rejected and no workspace or membership is created

#### Scenario: EE - Enterprise workspace creation enforces license limits and owner lookup

- **GIVEN** an Enterprise deployment with a licensed workspace limit
- **WHEN** workspace creation references an unknown owner email, or concurrent owned creations would exceed the limit
- **THEN** the unknown-email request and any creation beyond capacity are rejected

#### Scenario: EE - Enterprise ownerless creation bypasses owner assignment

- **GIVEN** an Enterprise deployment
- **WHEN** an internal caller creates a workspace without specifying an owner
- **THEN** the workspace is created without an initial owner membership

#### Scenario: EE - Owner creation binds the built-in RBAC owner role

- **GIVEN** an Enterprise deployment with RBAC enabled
- **WHEN** a workspace is created with an owner
- **THEN** the owner is also bound to the workspace's built-in RBAC owner role

#### Scenario: EE - Owned workspace creation uses the internal caller's assigned ID

- **GIVEN** an internal enterprise caller starts an owned workspace creation with a fresh workspace UUID
- **WHEN** the workspace and its owner membership commit
- **THEN** both use that UUID, so the caller can confirm the specific result even if the creation response is lost

### Requirement: Activate a Cloud account's first workspace

Cloud activation SHALL require a workspace name of 1 to 255 characters that is not blank after trimming. It SHALL create a workspace only if the account has no active workspace membership, activate an uninitialized account atomically, and treat retries as idempotent.

#### Scenario: Cloud activation creates a first workspace and activates the account

- **GIVEN** an uninitialized Cloud account with no active workspace membership
- **WHEN** the account activates a workspace with a valid name (or via automatic activation, which defaults to `<owner-name>'s Workspace` truncated to 255 characters)
- **THEN** the workspace and owner membership are created, the account becomes active, and its first-workspace creation time is recorded

#### Scenario: Repeated Cloud activation reuses the existing workspace

- **GIVEN** a Cloud account that already has an active workspace
- **WHEN** activation is called again
- **THEN** the existing active workspace is returned without creating a second workspace or changing the first-workspace creation time

#### Scenario: Cloud activation rejects invalid names and closed accounts

- **GIVEN** a closed account, or a workspace name that is empty, longer than 255 characters, or blank after trimming
- **WHEN** Cloud activation is attempted
- **THEN** activation is rejected with no changes persisted

### Requirement: Self-create a Sandbox workspace when no usable workspace exists

An initialized active account without any non-archived workspace whose member seat is active SHALL be able to create a Sandbox workspace with a trimmed 1-to-255-character name as its sole current owner workspace, re-checking eligibility atomically under the account lock alongside creation policy and capacity limits. Accounts with only disabled memberships SHALL still sign in via password, email code, or OAuth without auto-provisioning so they can reach recovery.

#### Scenario: Account without a usable workspace creates a Sandbox and switches to it

- **GIVEN** an initialized active account whose memberships are all disabled or archived (or that has no workspace memberships) and workspace creation is allowed
- **WHEN** the account submits a valid workspace name to self-create a workspace
- **THEN** a new Sandbox workspace is created with the caller as an active owner and marked as the sole current workspace, clearing any previous current selection while preserving any recorded first-workspace creation time

#### Scenario: Self-service Sandbox creation is rejected when an active workspace exists or races

- **GIVEN** an account that already has at least one non-archived workspace with an active seat, or two concurrent self-create requests for an eligible account
- **WHEN** self-service workspace creation is attempted
- **THEN** at most one workspace is created and any request observing an existing usable workspace is rejected without creating an extra workspace or running post-creation side effects

#### Scenario: Disabled-only members can still sign in to reach workspace recovery

- **GIVEN** an active account whose only non-archived workspace memberships have disabled seats
- **WHEN** the user signs in with password, email verification code, or OAuth
- **THEN** sign-in succeeds and issues an account session without automatically creating a workspace, allowing the account to inspect its restricted status and self-create a Sandbox workspace

### Requirement: Save personal preferences without a usable workspace

An authenticated active account SHALL be able to update its own language, theme and time zone without a usable workspace. Saving preferences SHALL NOT provision or select a workspace, change a seat, or grant workspace access. Other profile changes SHALL still require an available seat.

#### Scenario: Disabled current workspace opens recovery in an existing Console session

- **GIVEN** an active account already using the Console
- **WHEN** a workspace request is denied because its seat was disabled
- **THEN** the Console verifies the account's current workspace seat and opens recovery if that seat is disabled

#### Scenario: Disabled current workspace opens available alternatives after sign-in

- **GIVEN** an account signs in with a disabled current workspace seat and another active workspace membership
- **WHEN** recovery displays the workspace choices
- **THEN** the page explains that plan limits disabled access to the current workspace
- **AND** the workspace chooser opens with the current workspace unavailable and the active workspace selectable

#### Scenario: Restored current workspace returns from recovery

- **WHEN** workspace recovery verifies that the current workspace seat is available again
- **THEN** the account returns to the Console for the restored workspace

#### Scenario: Recovery refreshes choices when a usable workspace already exists

- **WHEN** workspace creation in recovery is rejected because a usable workspace already exists
- **THEN** recovery refreshes the current workspace status and available choices
- **AND** a usable current workspace returns to the Console while other usable workspaces remain available to select

#### Scenario: Save preferences with a disabled seat

- **WHEN** an active account saves preferences while its current seat is disabled
- **THEN** the preferences persist and access to that workspace remains disabled

#### Scenario: Save preferences without a workspace

- **WHEN** an active account without a workspace saves preferences
- **THEN** the account retains the preferences without acquiring a workspace

#### Scenario: Reject mixed profile edits without seat access

- **WHEN** a restricted member submits preferences together with a name or avatar change
- **THEN** the entire update is rejected and all profile fields remain unchanged

### Requirement: Provision a personal workspace after invitation acceptance

When configured, accepting an invitation SHALL attempt to create the invitee's first owned personal workspace only if the account is active, has never created a workspace before, and currently belongs only to the joined workspace.

#### Scenario: Personal workspace is created without switching away from the joined workspace

- **GIVEN** an active user who just accepted an invitation, has no prior owned workspace, and belongs only to the joined workspace
- **WHEN** post-invitation provisioning runs and creation is allowed
- **THEN** a personal workspace is created while the joined workspace remains the user's current workspace

#### Scenario: Policy or capacity denial does not fail invitation acceptance

- **GIVEN** an eligible invitee whose personal workspace cannot be created due to policy or capacity limits
- **WHEN** post-invitation provisioning runs
- **THEN** the personal workspace is skipped and the invitation acceptance remains successful

### Requirement: List workspaces and inspect active workspace summary

Console workspace listing SHALL return the account's active workspaces oldest-first, marking the selected workspace as current and including each workspace's last-opened time and plan (defaulting to `sandbox` on non-Cloud and Enterprise deployments). The active workspace summary SHALL report ID, name, caller role, plan, and remaining credits (`-1` for unlimited) and SHALL reject archived workspaces.

#### Scenario: Console listing excludes archived workspaces and marks the current workspace

- **GIVEN** an account belonging to two active workspaces and one archived workspace
- **WHEN** the account lists workspaces in the console
- **THEN** only the two active workspaces are returned in creation order, with the selected one marked current

#### Scenario: Active workspace summary reports credits and rejects archived workspaces

- **GIVEN** an account inspecting its active workspace summary
- **WHEN** the workspace is active versus archived
- **THEN** an active workspace returns its ID, name, role, plan, and remaining credits (`-1` when unlimited), while an archived workspace is rejected as a conflict

#### Scenario: Administrative listing paginates all workspaces newest-first

- **GIVEN** a platform administrator listing all workspaces
- **WHEN** a page of workspaces is requested
- **THEN** workspaces are returned newest-first with pagination metadata

#### Scenario: Token-scoped discovery respects bearer type

- **GIVEN** a resource-access token bound to one workspace and an account token scoped to specific workspaces
- **WHEN** each token lists accessible workspaces
- **THEN** the resource-access token sees only its bound workspace with no account role, and the account token sees only workspaces allowed by its scope

### Requirement: Switch the active workspace

Switching workspaces SHALL require membership in an active target workspace, mark only that workspace as current, update its last-opened time, and return its details. Unlinked or archived targets SHALL be rejected.

#### Scenario: Switching changes the current workspace and updates last-opened time

- **GIVEN** an account belonging to two active workspaces
- **WHEN** the account switches to the non-current workspace
- **THEN** the target becomes current, the previous workspace is no longer current, and the target's last-opened time is updated
- **AND** custom branding details are included in the response only when logo replacement is enabled and the workspace has an owner or admin

#### Scenario: Switching to an unlinked or archived workspace is rejected

- **GIVEN** a workspace the account does not belong to, or a workspace that is archived
- **WHEN** the account attempts to switch to it
- **THEN** the request is rejected and the previously current workspace remains selected

### Requirement: Rename a workspace and configure Web App branding

Workspace members SHALL be able to rename the active workspace. Custom branding updates and logo uploads SHALL require the workspace customization entitlement, preserve unspecified settings on partial updates, verify workspace ownership of referenced logo files, and accept only a single in-size `.svg` or `.png` file (case-insensitive).

#### Scenario: Renaming the active workspace persists the updated name

- **GIVEN** an authenticated member in an active workspace
- **WHEN** the member renames the active workspace
- **THEN** the updated workspace name is persisted and shown when workspace settings are reopened

#### Scenario: Partial branding update preserves existing settings and checks logo ownership

- **GIVEN** a workspace entitled to custom branding with an existing brand-visibility setting and custom logo
- **WHEN** a member updates only one setting, or references a logo file owned by another workspace
- **THEN** the partial update preserves the untouched setting, while the foreign logo reference is rejected

#### Scenario: Logo upload accepts SVG or PNG and rejects invalid uploads

- **GIVEN** a workspace entitled to custom branding
- **WHEN** a member uploads a single in-size `.svg` or `.png` file versus no file, multiple files, a nameless file, an oversized file, or an unsupported file type
- **THEN** the valid SVG or PNG is stored and returns a workspace-owned logo ID, while every invalid upload is rejected

### Requirement: Expose Enterprise workspace permission flags

Enterprise deployments SHALL expose whether member invitations and ownership transfers are allowed in the active workspace. Non-Enterprise deployments SHALL reject this query.

#### Scenario: EE - Enterprise workspace reports invite and transfer flags

- **GIVEN** an Enterprise workspace with configured member-invite and owner-transfer settings
- **WHEN** a member queries the workspace's permission flags
- **THEN** the workspace ID and both permission flags are returned

#### Scenario: Non-Enterprise deployments reject the permission-flag query

- **GIVEN** a Community or Cloud deployment
- **WHEN** a member queries Enterprise workspace permission flags
- **THEN** the request is rejected as unsupported

### Requirement: Clean up Enterprise workspace resources without deleting the workspace

Enterprise workspace cleanup SHALL schedule deletion of all Apps and Datasets and retirement of all standalone Agents (including archived, workflow-only, and unlinked Agents, plus their agent workspaces, bindings, and home snapshots) while keeping the workspace and its memberships intact.

#### Scenario: EE - Cleanup schedules removal of all workspace resources and keeps memberships

- **GIVEN** an Enterprise workspace with Apps, Datasets, and standalone Agents (active, archived, workflow-only, and without an associated App)
- **WHEN** workspace resource cleanup is triggered
- **THEN** deletion or retirement is scheduled for all of those resources while the workspace and its memberships remain intact

#### Scenario: EE - Partial failures do not stop remaining resource groups from being attempted

- **GIVEN** an Enterprise workspace where one App and one Dataset fail to delete
- **WHEN** workspace resource cleanup is triggered
- **THEN** cleanup still attempts all remaining Apps, Datasets, and Agents, then reports every failed item so cleanup can be retried idempotently
