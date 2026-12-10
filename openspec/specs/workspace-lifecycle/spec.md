# Workspace Lifecycle

## Purpose

Define the observable behavior of workspace creation, provisioning, Cloud activation, listing, switching, renaming, custom Web App branding, Enterprise workspace permission flags, and Enterprise workspace resource cleanup. Tenant encryption-key allocation is owned by [Tenant Key Management and Encryption/Decryption](../tenant-key-management/spec.md), member lifecycle by [Workspace Members](../workspace-members/spec.md), and RBAC authorization by [Workspace RBAC](../workspace-rbac/spec.md). Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Provision workspaces under creation policies and license capacity

Creating a workspace SHALL allocate its tenant encryption key and default plugin auto-upgrade settings and, when an owner is supplied, create owner membership and contact identity. Initial setup MAY bypass creation policy; other owner-workspace creation SHALL enforce policy and serialized licensed capacity. Enterprise SHALL support owner-email and ownerless creation, reject unknown owners, and bind the built-in RBAC owner role when RBAC is enabled.

#### Scenario: Default owner workspace creation during registration or setup

- **GIVEN** a new owner completing initial registration or deployment setup
- **WHEN** the owner workspace is provisioned without an explicit workspace name
- **THEN** the workspace is created with the name `<owner-name>'s Workspace`
- **AND** the owner becomes its owner member, tenant encryption and default plugin auto-upgrade state are initialized, and the account records `first_workspace_created_at`

#### Scenario: Workspace creation policy denial preserves persisted state

- **GIVEN** workspace creation is disabled by deployment policy outside initial setup
- **WHEN** an account attempts to create another owned workspace
- **THEN** the creation is rejected by policy
- **AND** no workspace, membership, encryption key assignment, or first-workspace timestamp is newly persisted

#### Scenario: EE - Enterprise workspace creation enforces serialized license capacity and owner lookup

- **GIVEN** an Enterprise deployment with a limited licensed workspace count
- **WHEN** creation names an unknown owner email, concurrent owner-workspace creations would exceed capacity, or an ownerless workspace is created
- **THEN** the unknown-email creation is rejected, creations beyond licensed capacity are rejected under serialized admission, and ownerless creation succeeds without binding an owner or consuming owner-creation admission
- **AND** successful creation with an owner binds that owner and, when RBAC is enabled, the built-in RBAC owner role

#### Scenario: Post-commit notification failure preserves committed registration identity

- **GIVEN** registration has durably created an account, its owner workspace, and owner membership
- **WHEN** a downstream creation notification or Enterprise default-workspace integration fails after that durable registration state is established
- **THEN** the registration remains associated with the committed account and workspace identity
- **AND** the failure is reported or recorded without making the completed registration appear rolled back or reusable as a fresh registration

### Requirement: Activate a Cloud account's first workspace and provision post-invitation personal workspaces

Cloud activation SHALL require a workspace name of 1 to 255 characters that is non-blank after trimming and SHALL create a workspace only for an account with no membership in an active (`normal`) workspace. It SHALL atomically record `first_workspace_created_at` and activate an `uninitialized` account. Retry SHALL be idempotent. Configured post-invitation provisioning MAY create a first owned personal workspace only for eligible invitees while preserving the joined workspace selection.

#### Scenario: Cloud activation creates first workspace and activates uninitialized account

- **GIVEN** a Cloud account in `uninitialized` state with no active workspace membership
- **WHEN** the account activates a workspace with a valid explicit name or uses automatic activation without one
- **THEN** the workspace and owner membership are created, the account becomes `active`, and `first_workspace_created_at` is recorded atomically
- **AND** automatic activation names the workspace `<owner-name>'s Workspace`, truncated as needed to 255 characters

#### Scenario: Repeated activation is idempotent and preserves first creation timestamp

- **GIVEN** a Cloud account that already completed first-workspace activation
- **WHEN** activation is retried with the same or a different valid workspace name
- **THEN** the existing active workspace membership is reused rather than creating another workspace
- **AND** the original `first_workspace_created_at` remains unchanged

#### Scenario: Activation rejects blank names and closed accounts

- **GIVEN** a Cloud activation request for a closed account, or a workspace name that is empty, longer than 255 characters, or blank after trimming
- **WHEN** activation is attempted
- **THEN** activation is rejected
- **AND** no workspace is provisioned and no account status or first-workspace timestamp changes

#### Scenario: Post-invitation first personal workspace provisioning preserves joined workspace selection

- **GIVEN** an active invitee who accepted a verified invitation, has no `first_workspace_created_at`, and belongs only to the joined active workspace
- **WHEN** configured post-invitation provisioning runs and workspace creation is allowed
- **THEN** a first owned personal workspace may be provisioned while the joined workspace remains active and selected
- **AND** if policy or capacity denies that personal workspace, invitation acceptance still succeeds and no partial personal workspace is exposed

### Requirement: List workspaces and inspect active workspace summary

Console listing SHALL return memberships in active (`normal`) workspaces oldest-first by creation time with `current`, `last_opened_at`, and resolved plan (defaulting to `sandbox` for non-Cloud and Enterprise-only deployments). Active-workspace summary SHALL report ID, name, caller role, plan, and remaining effective credits (`-1` unlimited), rejecting archived workspaces. Administrative and identity listings SHALL apply their documented ordering, pagination, membership, and token-scope rules.

#### Scenario: Console workspace list excludes archived workspaces and marks current workspace

- **GIVEN** an account with multiple active memberships and one archived membership
- **WHEN** the account lists workspaces in the console
- **THEN** only active workspaces are returned in creation-time ascending order
- **AND** exactly the selected membership is marked `current`, with `last_opened_at` and resolved plan included for each entry

#### Scenario: Active workspace summary reports remaining credits and rejects archived workspaces

- **GIVEN** a workspace with an effective credit pool and an account whose active workspace is either active or archived
- **WHEN** the account reads the active workspace summary
- **THEN** an active workspace reports its ID, name, caller role, plan, and remaining credits, using `-1` for unlimited credits
- **AND** an archived workspace is rejected as a conflict rather than reported as usable

#### Scenario: Admin workspace listing paginates all workspaces newest-first

- **GIVEN** a platform administrator and workspaces with different creation times
- **WHEN** the administrator lists workspaces through the administrative surface
- **THEN** results are paginated in newest-first creation order with pagination metadata

#### Scenario: Resource-access bearer listing is restricted to its bound workspace

- **GIVEN** a resource-access bearer bound to one workspace and an account bearer with memberships inside and outside its token scope
- **WHEN** each bearer discovers workspaces
- **THEN** the resource-access bearer receives only its bound workspace without an account role
- **AND** the account bearer receives only memberships admitted by its token permissions, while identity responses may retain archived memberships as non-active records

### Requirement: Switch the active workspace

Switching SHALL require a membership in an active (`normal`) target workspace, make only that membership `current`, record `last_opened_at`, and return workspace details with applicable credit metadata. Custom branding details SHALL be included only when logo replacement is enabled and the workspace has an owner or admin. Unlinked targets or archived workspaces SHALL be rejected without changing selection.

#### Scenario: Switching updates current membership and records last-opened time

- **GIVEN** an account with active memberships in two workspaces and one workspace currently selected
- **WHEN** the account switches to the other workspace
- **THEN** the target membership becomes `current`, the prior membership is no longer `current`, and the target records a fresh `last_opened_at`
- **AND** the response returns the target workspace details, including applicable credit metadata and any custom branding configuration exposed because logo replacement is enabled and the workspace has an owner or admin

#### Scenario: Switching rejects unlinked or archived workspaces

- **GIVEN** an account that does not belong to a target workspace, or whose target workspace is archived
- **WHEN** the account attempts to switch to that workspace
- **THEN** the switch is rejected as unavailable
- **AND** the previously current workspace and membership timestamps remain unchanged

### Requirement: Rename workspaces and configure custom Web App branding

Workspace members SHALL be able to rename the active workspace. Custom configuration reads SHALL expose `remove_webapp_brand` and any resolved custom logo. Branding updates and logo uploads SHALL require the customization entitlement; updates SHALL merge partial changes and validate workspace ownership of newly referenced logo files. Uploads SHALL accept exactly one in-size `.svg` or `.png` file, case-insensitively.

#### Executable Scenario

```gherkin
@workspace @authenticated @core
Feature: Rename active workspace

  Scenario: Rename the active workspace and verify persistence
    Given I am signed in as the default E2E admin
    When I open workspace members settings
    And I rename the active workspace to a new disposable E2E name
    Then the active workspace name should persist after reopening workspace members settings
```

#### Scenario: Partial custom branding update preserves unspecified settings and validates logo ownership

- **GIVEN** a workspace entitled to customization with existing `remove_webapp_brand` and custom logo settings
- **WHEN** the member updates only one branding setting or references a logo file owned by another workspace
- **THEN** the valid partial update preserves unspecified settings
- **AND** a logo reference owned by another workspace is rejected without applying that logo change

#### Scenario: Custom logo upload accepts SVG or PNG and rejects invalid file input

- **GIVEN** a workspace entitled to customization
- **WHEN** a member uploads no file, multiple files, a file without a filename, an oversized file, or a file whose extension is not `.svg` or `.png`
- **THEN** each invalid upload is rejected without creating a logo reference
- **AND** a single in-size `.svg` or `.png` file is accepted regardless of extension letter case and returns a workspace-owned logo reference

### Requirement: Expose Enterprise workspace permission flags

Enterprise deployments SHALL allow workspace members to query the active workspace's `allow_member_invite` and `allow_owner_transfer` flags. Non-Enterprise deployments SHALL reject this permission-flag query as unsupported.

#### Scenario: EE - Enterprise workspace exposes member-invite and owner-transfer flags

- **GIVEN** an Enterprise workspace configured with workspace-level member invitation and ownership-transfer permissions
- **WHEN** a workspace member queries the active workspace permission flags
- **THEN** the response reports the workspace identity and the current `allow_member_invite` and `allow_owner_transfer` values

#### Scenario: Non-Enterprise deployment rejects workspace permission flag query

- **GIVEN** a non-Enterprise deployment
- **WHEN** a workspace member queries Enterprise workspace permission flags
- **THEN** the query is rejected as unsupported
- **AND** no workspace permission state is changed

### Requirement: Schedule Enterprise workspace resource cleanup

Enterprise workspace resource cleanup SHALL schedule deletion of all workspace Apps and Datasets and retirement or collection of all workspace Agents and associated agent workspaces, bindings, and home snapshots, including archived, workflow-only, and backing-App-less Agents. It SHALL retain the workspace and memberships, attempt every resource group despite individual failures, and report all failures for idempotent retry.

#### Scenario: EE - Resource cleanup schedules deletion of Apps, Datasets, and Agents while retaining workspace and memberships

- **GIVEN** an Enterprise workspace containing Apps, Datasets, active and archived Agents, workflow-only Agents, agent workspaces, bindings, home snapshots, and an Agent without a backing App
- **WHEN** workspace resource cleanup is requested
- **THEN** deletion or retirement is scheduled for every App, Dataset, Agent, and associated Agent resource
- **AND** the workspace record and all memberships remain present

#### Scenario: EE - Partial cleanup failure still attempts remaining resource groups and reports all failures

- **GIVEN** an Enterprise workspace in which one App deletion and one Dataset deletion will fail while other resources can be scheduled
- **WHEN** workspace resource cleanup is requested
- **THEN** cleanup still attempts the remaining Apps, all Datasets, and the Agent resource group
- **AND** the result reports both failed items, allowing the same cleanup request to be retried idempotently after the cause is fixed
