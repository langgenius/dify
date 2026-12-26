# Workspace RBAC

## Purpose

Define the observable behavior of Dify's workspace RBAC system: legacy built-in role compatibility when RBAC is disabled, custom workspace roles and permission catalogs, member role assignment, and a unified Resource Access Control model shared across **access-controlled resource types** — currently `App` (including legacy Agent V1 apps), `Dataset`, and standalone `Agent` (Agent V2 and External Agents). Workspace lifecycle is specified in [Workspace Lifecycle](../workspace-lifecycle/spec.md), and membership management in [Workspace Members](../workspace-members/spec.md). Tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Project built-in legacy roles when RBAC is disabled

When Enterprise RBAC is disabled, RBAC read and assignment surfaces SHALL project Dify's legacy workspace roles (`owner`, `admin`, `editor`, `normal`, and `dataset_operator` when enabled) across workspace and access-controlled resource scopes.

#### Scenario: Built-in role listing honors owner inclusion, dataset-operator setting, and pagination

- **GIVEN** RBAC is disabled
- **WHEN** a caller lists workspace roles with or without owner inclusion, with `dataset_operator` enabled or disabled, and with pagination or reverse ordering
- **THEN** the matching built-in roles are returned in the requested order and page slice

#### Scenario: Replacing a member's roles without RBAC requires exactly one role

- **GIVEN** RBAC is disabled and a member has a legacy workspace role
- **WHEN** a caller submits zero role IDs, multiple role IDs, or one valid legacy role ID
- **THEN** zero or multiple IDs are rejected, while a single valid ID updates the member's legacy role

#### Scenario: Effective and batch permissions project legacy capabilities

- **GIVEN** RBAC is disabled
- **WHEN** effective permissions or batch resource permissions are queried for a workspace member versus a non-member
- **THEN** the member receives the built-in capabilities for their legacy role across workspace and access-controlled resource scopes, while non-members receive empty permission sets
- **AND** only owners and administrators receive workspace permissions to view and manage the contact directory and manage notification channels

### Requirement: Manage custom workspace RBAC roles and permission catalogs

Enterprise deployments SHALL provide localized (`en`, `ja`, `zh`) permission catalogs for the workspace scope and each access-controlled resource type (`App`, `Dataset`, standalone `Agent`). Listing, reading, creating, updating, deleting, and copying workspace roles SHALL require workspace role-management permission.

#### Scenario: EE - Role CRUD and cloning enforce role-management permission

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a member without workspace role-management permission attempts any role list, read, create, update, delete, or copy operation, versus an authorized member
- **THEN** unauthorized operations are rejected as forbidden, while authorized operations succeed in the requested display language
- **AND** copying a role copies its member assignments by default unless explicitly opted out

#### Scenario: EE - Role review includes access granted through default permission sets

- **GIVEN** an Enterprise workspace role that has its own permissions and is bound to default permission sets of an access-controlled resource type
- **WHEN** an authorized member reviews that role
- **THEN** the role's access to each resource type combines its own permissions with those of its default permission sets, and permissions that come from a default permission set are not offered for removal from the role

#### Scenario: EE - Updating or deleting a role invalidates prior KnowledgeFS authorization

- **GIVEN** an Enterprise workspace where KnowledgeFS access relies on an RBAC role
- **WHEN** that role is updated or deleted
- **THEN** prior KnowledgeFS authorization is invalidated after the role change succeeds, and if invalidation fails the operation reports failure

#### Scenario: EE - Permission catalogs return localized groups by scope

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a member reads the permission catalog for the workspace or any access-controlled resource type in `en`, `ja`, or `zh`
- **THEN** the catalog returns that scope's permission groups and labels in the requested language

### Requirement: Gate RBAC management mutations on Cloud paid plans

On Cloud deployments, workspaces on the free Sandbox plan SHALL NOT mutate workspace roles, resource access policies, binding locks, member role assignments, or resource access bindings, while continuing to support underlying RBAC reads and request-time authorization. Paid Cloud workspaces and non-Cloud deployments SHALL retain full RBAC management access.

#### Scenario: Cloud Sandbox rejects RBAC management mutations while allowing reads

- **GIVEN** a Cloud workspace on the Sandbox plan with RBAC enabled
- **WHEN** a member attempts to create, update, delete, or copy a role or access policy, toggle a policy binding lock, replace member role assignments, or update resource access bindings or whitelists
- **THEN** each mutation is rejected as requiring a paid plan without modifying RBAC state
- **AND** read queries for effective permissions, roles, policies, and catalogs remain available
- **AND** paid Cloud workspaces and Enterprise workspaces continue to complete those mutations normally

#### Scenario: Cloud billing entitlement failure fails closed on RBAC management mutations

- **GIVEN** a Cloud workspace where billing entitlement cannot be verified
- **WHEN** a member attempts an RBAC management mutation
- **THEN** the mutation is rejected as temporarily unavailable without modifying RBAC state

### Requirement: Manage resource access policies and binding locks

Enterprise deployments SHALL allow members with workspace role-management permission to list (optionally filtered by access-controlled resource type), read, create, update, delete, and copy resource access policies, and to lock or unlock individual policy bindings.

#### Scenario: EE - Access policy CRUD and filtering require role-management permission

- **GIVEN** an Enterprise workspace with access policies across access-controlled resource types
- **WHEN** an unauthorized member versus a member with workspace role-management permission lists, reads, creates, updates, deletes, or copies policies
- **THEN** unauthorized requests are rejected as forbidden, and authorized filtered listings return only policies for the requested resource type

#### Scenario: EE - Locking a policy binding protects it from automatic default-access updates

- **GIVEN** an Enterprise workspace with an access-policy binding used for a resource's default access
- **WHEN** a member with workspace role-management permission locks and later unlocks that binding
- **THEN** each call returns the updated lock state, and while locked, automatic default-access initialization leaves the binding unchanged

### Requirement: Assign member RBAC roles and query effective permissions

Enterprise workspace members SHALL be able to view a member's assigned RBAC roles and query their own effective permissions (unscoped or scoped to a specific access-controlled resource). Replacing a member's RBAC roles SHALL require workspace member-management permission. Batch per-resource permission lookups SHALL be supported for `App` and `Dataset`.

#### Scenario: EE - Replacing member roles requires member-management permission and invalidates KnowledgeFS access

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a member without workspace member-management permission versus an authorized member replaces a target member's RBAC roles
- **THEN** the unauthorized request is rejected as forbidden, while the authorized replacement updates the member's roles and invalidates prior KnowledgeFS authorization

#### Scenario: EE - Effective permission queries support optional access-controlled resource scoping

- **GIVEN** an Enterprise workspace member with workspace permissions, default resource permissions, and per-resource overrides
- **WHEN** the member queries effective permissions unscoped or scoped to a specific access-controlled resource
- **THEN** unscoped queries return workspace permissions and resource defaults, and scoped queries additionally include that resource's effective overrides

#### Scenario: EE - Batch resource permission lookup handles empty and non-empty lists

- **GIVEN** an Enterprise workspace member
- **WHEN** batch permissions are queried for `App` or `Dataset` with an empty list versus a list of resource IDs
- **THEN** an empty list returns an empty mapping, and non-empty input returns each resource's effective permission keys

### Requirement: Configure workspace-level and per-resource access control

For every access-controlled resource type (`App`, `Dataset`, standalone `Agent`), Enterprise deployments SHALL support configuring workspace-level access matrices and policy bindings as well as per-resource access matrices, member access lists, per-user policy assignments, and member-binding removals.

#### Scenario: EE - Workspace-level access matrices and binding replacements apply to every access-controlled resource type

- **GIVEN** an Enterprise workspace with workspace-level access policies for an access-controlled resource type
- **WHEN** a member reads the workspace matrix or bindings, or replaces a policy's workspace-level role and member bindings
- **THEN** reads include each member's current workspace name, email, and avatar, and replacement sets the exact supplied roles and members for that policy

#### Scenario: EE - Per-resource access administration manages member access lists and bindings

- **GIVEN** an access-controlled resource with a member access list and per-policy role and member bindings
- **WHEN** a member reads access-list settings or bindings, lists per-user access policies, or removes selected members from a policy binding
- **THEN** reads reflect current settings and include each member's current workspace name, email, and avatar, and removal detaches only the selected members from that policy
- **AND** for `App` and `Dataset`, the resource maintainer is ordered first in per-user access policy listings

#### Scenario: EE - Enabling automatic workspace-member inclusion initializes default access

- **GIVEN** an access-controlled resource whose member access list does not automatically include workspace members
- **WHEN** a member enables automatic workspace-member inclusion on that resource
- **THEN** the setting is updated and default access initialization is scheduled asynchronously for all current workspace members

### Requirement: Enforce request-time RBAC authorization and resource visibility

When RBAC is disabled, legacy workspace roles SHALL govern access. When RBAC is enabled, protected operations SHALL enforce authorization in their owning workspace or access-controlled resource scope, admit the resource owner (App/Dataset maintainer or active standalone Agent creator) without an explicit RBAC grant, and filter resource lists by each resource's member access list and preview permissions.

#### Scenario: Legacy workspace roles govern access when RBAC is disabled

- **GIVEN** RBAC is disabled on a workspace
- **WHEN** a member invokes a protected operation that satisfies legacy role rules
- **THEN** the request is admitted without requiring an RBAC authorization decision

#### Scenario: EE - Resource owners bypass explicit RBAC checks while other members require permission

- **GIVEN** an Enterprise workspace with RBAC enabled and an access-controlled resource
- **WHEN** the resource's owner (`App` or `Dataset` maintainer, or active standalone `Agent` creator) performs an operation on it, versus another member
- **THEN** the owner is admitted immediately, while other members are admitted only if an applicable RBAC permission grants access and are otherwise denied as forbidden

#### Scenario: EE - List visibility enforces per-resource member access lists and preview permissions

- **GIVEN** an Enterprise workspace member listing an access-controlled resource type (`App`, `Dataset`, or standalone `Agent`)
- **WHEN** the member is subject to per-resource member access lists versus exempt from access-list scoping
- **THEN** a member subject to per-resource member access lists sees only resources whose member access list includes them (plus resources they own), regardless of preview permissions at any level
- **AND** a member exempt from access-list scoping sees all resources when granted workspace-level or default preview permission, or otherwise only resources with a per-resource preview override for that member

#### Scenario: EE - Child-resource resolution and Agent-backed App routing enforce the owning scope

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a request references a document or pipeline whose owning `Dataset` does not exist, or addresses a standalone `Agent` through its associated `App` identifier
- **THEN** the unresolved document or pipeline fails as not found
- **AND** requests addressing a standalone `Agent` via its associated `App` are authorized in standalone `Agent` scope and do not inherit `App`-maintainer bypass

### Requirement: Automatically initialize RBAC access on creation and membership join

When RBAC is enabled, creating an access-controlled resource SHALL initialize creator access (strictly for `App` and `Dataset`; best-effort with automatic workspace-member inclusion for standalone `Agent`), and joining a new active non-owner member SHALL grant them default access on all access-controlled resources configured to automatically include workspace members.

#### Scenario: EE - App and Dataset creation strictly initialize creator access

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a member creates an `App` or `Dataset`
- **THEN** creator access-policy bindings are synchronized and the creator is added to the resource's member access list
- **AND** strict creation paths fail if no matching creator policy binding is returned

#### Scenario: EE - Standalone Agent creation performs best-effort access initialization

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a member creates a standalone `Agent`
- **THEN** the system attempts to sync creator access-policy bindings, enable automatic workspace-member inclusion, and schedule default access initialization for current members
- **AND** initialization failures are logged rather than failing Agent creation

#### Scenario: EE - Newly joined active members receive default access on resources that automatically include workspace members

- **GIVEN** an Enterprise workspace with access-controlled resources (`App`, `Dataset`, standalone `Agent`) that automatically include workspace members
- **WHEN** a new active non-owner member joins the workspace
- **THEN** asynchronous synchronization grants that member the default access policy on each of those resources without affecting resources with manual member lists

### Requirement: Support offline RBAC migration and repair commands

Enterprise deployments SHALL provide idempotent offline CLI commands with dry-run support to backfill legacy member roles into built-in RBAC roles, migrate pre-migration Agent role assignments, and repair missing default access initialization across access-controlled resource types.

#### Scenario: EE - Offline migration commands support dry-run and idempotent re-runs

- **GIVEN** an Enterprise deployment with legacy member roles or pre-migration Agent role assignments
- **WHEN** an operator runs member-role or Agent migration with dry-run enabled and then applies it repeatedly
- **THEN** dry-run reports proposed changes without writing, applying writes the expected RBAC bindings, and re-running skips already-migrated records

#### Scenario: EE - Resource-access repair requires a workspace owner

- **GIVEN** an Enterprise workspace with or without a workspace owner
- **WHEN** an operator runs the resource-access repair command for selected access-controlled resource types
- **THEN** when an owner exists, default access initialization is scheduled for matching resources; when no owner exists, the command fails without scheduling partial work
