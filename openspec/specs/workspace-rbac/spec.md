# Workspace RBAC

## Purpose

Define the observable behavior of Dify's workspace RBAC model: built-in legacy role compatibility projection when RBAC is disabled, custom RBAC roles, permission catalogs, resource access policies and binding locks, member role assignments and effective permission snapshots, workspace-wide and per-resource (`app`, `dataset`, `agent`) access matrices and whitelists, request-time authorization and resource scoping, automatic creator and member access initialization, and offline RBAC migration and repair commands. Workspace creation is owned by [Workspace Lifecycle](../workspace-lifecycle/spec.md), and membership lifecycle by [Workspace Members](../workspace-members/spec.md). Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Project built-in legacy roles and permissions when RBAC is disabled

When RBAC is disabled, role listing SHALL project built-in `owner`, `admin`, `editor`, `normal`, and conditionally enabled `dataset_operator` roles, honoring owner inclusion, pagination, and reverse ordering. Member role reads SHALL return one projected role or empty; replacement SHALL require exactly one role ID. Effective and batch resource permissions SHALL project legacy capabilities across workspace, app, dataset, and agent scopes, empty for non-members or unknown roles.

#### Scenario: Built-in role listing respects owner inclusion, dataset-operator enablement, pagination, and reverse order

- **GIVEN** RBAC is disabled and `dataset_operator` is either enabled or disabled
- **WHEN** a caller lists workspace roles with and without owner inclusion, with pagination, and with reverse ordering
- **THEN** the built-in roles are returned or excluded according to owner inclusion and dataset-operator enablement
- **AND** pagination slices the deterministic role order and reverse ordering reverses that order without changing role contents

#### Scenario: Member role replacement without RBAC requires exactly one role ID

- **GIVEN** RBAC is disabled and a workspace member has a legacy role
- **WHEN** a caller replaces the member's roles with zero role IDs, multiple role IDs, or exactly one valid role ID
- **THEN** zero or multiple IDs are rejected
- **AND** exactly one valid ID updates the member through legacy workspace-role semantics and returns the single projected built-in role

#### Scenario: Effective permissions and batch resource permissions project legacy role capabilities

- **GIVEN** RBAC is disabled and members with different legacy roles, plus an account that is not a workspace member
- **WHEN** effective permissions or batch app and dataset permission keys are queried
- **THEN** each member receives the built-in workspace, app, dataset, and agent capabilities projected for their legacy role
- **AND** every requested resource receives the role's corresponding default resource keys, while non-members and unrecognized roles produce empty permission sets

### Requirement: Manage custom workspace RBAC roles and permission catalogs

Enterprise deployments SHALL expose localized (`en`, `ja`, `zh`) permission catalogs for workspace and resource scopes. Role list, read, create, update, delete, and copy SHALL require workspace role-management permission. Copying a role SHALL copy member assignments by default. Listing SHALL honor pagination, owner inclusion, billing, and dataset-operator filters. Role update/delete SHALL commit durable KnowledgeFS invalidation after RBAC success. Members MAY list role assignees.

#### Scenario: EE - Workspace role CRUD and cloning require workspace role management and respect localization

- **GIVEN** an Enterprise workspace with RBAC enabled and members with and without workspace role-management permission
- **WHEN** roles are listed, read, created, updated, deleted, or copied in a supported language
- **THEN** unauthorized operations are rejected as forbidden, while authorized operations use localized role and permission display data
- **AND** copying a role without choosing whether to copy members copies assignments by default, and listing honors pagination, owner inclusion, billing, and dataset-operator filters

#### Scenario: EE - Updating or deleting an RBAC role triggers KnowledgeFS authorization invalidation

- **GIVEN** an Enterprise workspace in which KnowledgeFS access depends on an RBAC role
- **WHEN** that role is successfully updated or deleted
- **THEN** durable KnowledgeFS authorization invalidation is committed after the RBAC mutation succeeds
- **AND** if invalidation cannot be committed, the operation reports failure rather than appearing fully successful

#### Scenario: EE - Permission catalogs return localized workspace and resource-type permission groups

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a member reads permission catalogs for workspace scope and for `app`, `dataset`, and `agent` scopes in `en`, `ja`, or `zh`
- **THEN** each catalog returns the permission groups and keys appropriate to that scope in the requested localization

### Requirement: Manage resource access policies and binding locks

Enterprise deployments SHALL list, read, create, update, delete, and copy resource access policies only for members with workspace role-management permission. Policy listing SHALL support pagination and an optional resource-type filter for `app`, `dataset`, or `agent`. Locking or unlocking an access-policy binding SHALL require that permission and return the updated lock state. A locked binding SHALL remain immutable during automatic default-access initialization.

#### Scenario: EE - Access policy CRUD, resource-type filtering, and cloning require workspace role management

- **GIVEN** an Enterprise workspace with access policies for multiple resource types and members with and without workspace role-management permission
- **WHEN** policies are listed with or without a resource-type filter, read, created, updated, deleted, or copied
- **THEN** unauthorized operations are rejected as forbidden
- **AND** authorized listing returns only the requested resource type when filtered, while create, update, delete, and copy apply to the targeted policy

#### Scenario: EE - Locking and unlocking a policy binding updates its lock state and protects locked defaults

- **GIVEN** an Enterprise workspace with an access-policy binding used as a resource's default access
- **WHEN** a member with workspace role-management permission locks and later unlocks the binding
- **THEN** each operation reports the resulting lock state
- **AND** while locked, automatic default-access initialization does not mutate that binding, although members may still receive default access through whitelist membership

### Requirement: Assign member RBAC roles and query effective permissions

Enterprise workspace members SHALL be able to read member RBAC roles. Replacement SHALL require workspace member-management permission and commit durable KnowledgeFS invalidation after RBAC update succeeds. Effective-permission queries SHALL support optional App, Dataset, or Agent scope and return workspace permissions with resource defaults and overrides. Batch lookup SHALL return per-resource keys for Apps and Datasets and an empty mapping for empty input.

#### Scenario: EE - Replacing member RBAC roles requires workspace member management and invalidates KnowledgeFS access

- **GIVEN** an Enterprise workspace with RBAC enabled and a member whose KnowledgeFS access depends on assigned roles
- **WHEN** a caller without workspace member-management permission replaces the member's roles, versus when an authorized caller replaces them successfully
- **THEN** the unauthorized replacement is rejected as forbidden
- **AND** the authorized replacement returns the updated role list and commits durable KnowledgeFS authorization invalidation after the RBAC update succeeds

#### Scenario: EE - Effective permission queries return workspace permissions and optional resource-scoped overrides

- **GIVEN** an Enterprise workspace member with workspace permissions, default resource permissions, and overrides on specific Apps, Datasets, or Agents
- **WHEN** the member queries effective permissions without resource identifiers and with an App, Dataset, or Agent identifier
- **THEN** the unscoped query returns workspace permissions and resource defaults
- **AND** each scoped query includes the matching resource's effective default and override information without changing permissions for unrelated resources

#### Scenario: EE - Batch resource permission lookup handles empty input and returns per-resource keys

- **GIVEN** an Enterprise workspace member and a set of App and Dataset identifiers
- **WHEN** batch resource permissions are requested with an empty identifier list or with multiple identifiers
- **THEN** empty input returns an empty mapping
- **AND** non-empty input returns a mapping keyed by each requested resource containing that resource's effective permission keys

### Requirement: Configure workspace-wide and per-resource access matrices and whitelists

Enterprise deployments SHALL support workspace-level and per-resource access administration for `app`, `dataset`, and `agent`. Matrix and binding reads SHALL hydrate member profiles; workspace-level bindings SHALL be replaceable. Resource administration SHALL cover whitelists, per-user policies, bindings, and member-binding deletion. App and Dataset user-policy listings SHALL order the maintainer first. Enabling automatic member inclusion SHALL initialize default access asynchronously.

#### Scenario: EE - Per-resource user access policies order the resource maintainer first and hydrate member profiles

- **GIVEN** an Enterprise workspace App or Dataset whose maintainer would otherwise appear later in the access-policy list
- **WHEN** a member lists per-user access policies for that resource
- **THEN** the maintainer's entry is ordered first
- **AND** listed member entries are hydrated with current workspace member name, email, and avatar when available

#### Scenario: EE - Enabling automatic workspace member inclusion on a resource initializes default access for existing members

- **GIVEN** an Enterprise workspace resource whose whitelist does not automatically include workspace members
- **WHEN** a member updates the whitelist to enable automatic workspace-member inclusion
- **THEN** the whitelist configuration is updated
- **AND** default-policy access initialization is triggered asynchronously for the workspace members current at that time

#### Scenario: EE - Resource whitelist administration reads configuration and manages member bindings

- **GIVEN** an Enterprise workspace resource with whitelist configuration, per-policy role bindings, and member bindings
- **WHEN** a member reads the whitelist and whitelist configuration, lists role or member bindings, or deletes selected member bindings
- **THEN** the reads expose the current automatic-inclusion and binding state
- **AND** deleting selected member bindings removes only those members from the targeted policy binding

#### Scenario: EE - Workspace-level access matrix and policy binding replacement apply across Apps, Datasets, and Agents

- **GIVEN** an Enterprise workspace with workspace-level access policies for Apps, Datasets, and Agents
- **WHEN** a member reads the workspace access matrix or role and member bindings, or replaces a policy's workspace-level role and account bindings for any of those resource types
- **THEN** the matrix and bindings reflect the selected resource type with hydrated member profile fields
- **AND** replacement establishes the supplied role and account binding set for that workspace-level policy

### Requirement: Enforce request-time RBAC authorization, resource scoping, and visibility filtering

With RBAC disabled, RBAC checks SHALL be a no-op. With RBAC enabled, scope-compatible checks and maintainer/creator bypass SHALL govern access, with unresolved targets treated as not found. Any successful check SHALL admit access. For members subject to per-Agent member access lists, Agent list visibility SHALL include only Agents whose access list includes that member; for members exempt from access-list scoping, it SHALL follow workspace/default preview permission or per-Agent overrides.

#### Scenario: RBAC route checks are a no-op when RBAC is disabled

- **GIVEN** RBAC is disabled and a protected operation declares RBAC checks
- **WHEN** a caller passes the operation's legacy workspace authorization
- **THEN** the RBAC check does not independently deny the request or require an RBAC authorization decision
- **AND** legacy role authorization determines the outcome

#### Scenario: EE - Resource maintainer or creator bypasses remote RBAC check while non-owners are evaluated against RBAC

- **GIVEN** an Enterprise workspace with RBAC enabled and a protected operation on an App, Dataset, or directly addressed Agent
- **WHEN** the resource maintainer or active Agent creator performs the operation, versus another workspace member
- **THEN** the maintainer or creator is admitted without requiring a positive RBAC authorization decision for that resource
- **AND** the non-owner is admitted only when at least one declared RBAC check grants access and is otherwise denied as forbidden

#### Scenario: EE - Unresolved resource locators fail as not found and agent-backed Apps route to Agent scope

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a request uses a document or pipeline reference that does not resolve to a dataset, a plain App identifier, or the identifier of an App backing a non-workflow-only Agent
- **THEN** unresolved document or pipeline references fail as not found, plain Apps are evaluated in App scope, and agent-backed Apps are evaluated in Agent scope
- **AND** access routed through an Agent behind an App does not bypass authorization merely because the caller created or maintains the backing resource

#### Scenario: EE - Agent list visibility enforces per-Agent member access lists and preview permissions

- **GIVEN** an Enterprise workspace member who is either subject to or exempt from per-Agent member access-list scoping, with different combinations of workspace-level or default Agent preview permission and per-Agent preview overrides
- **WHEN** the member lists Agents
- **THEN** a member subject to per-Agent member access lists sees only Agents whose member access list includes that member, regardless of Agent preview permission at any level
- **AND** a member exempt from per-Agent member access-list scoping sees all Agents when granted workspace-level or default Agent preview permission, or otherwise only Agents on which they have a per-Agent preview permission override

### Requirement: Automatically initialize resource access and support offline RBAC migration and repair

When RBAC is enabled, App and Dataset creation SHALL strictly synchronize creator access and whitelist creators. Agent creation SHALL best-effort initialize creator and workspace-member access without failing creation. Joining active non-owner members SHALL receive default access to auto-included resources. Offline commands SHALL provide dry-run, idempotent member-role backfill, resource-access repair, and Agent migration.

#### Scenario: EE - Resource creation grants immediate creator access and Agent creation initializes workspace-member defaults

- **GIVEN** an Enterprise workspace with RBAC enabled and matching creator access policies
- **WHEN** a member creates an App, Dataset, or Agent
- **THEN** App and Dataset creation synchronize creator access-policy member bindings and append the creator to the resource whitelist, failing strict creation paths when no matching creator binding is returned
- **AND** Agent creation best-effort synchronizes creator access-policy bindings, enables automatic workspace-member inclusion, and queues workspace-member default access initialization, logging failures rather than individually appending the creator to the whitelist or failing creation

#### Scenario: EE - Joining an RBAC-enabled workspace grants default access to auto-included resources

- **GIVEN** an Enterprise workspace with Apps, Datasets, and Agents configured to automatically include workspace members
- **WHEN** a new active non-owner member joins the workspace
- **THEN** asynchronous access synchronization discovers all such resources
- **AND** the member is appended under each resource's `default` access policy without altering resources that do not auto-include workspace members

#### Scenario: EE - Offline RBAC migration and repair commands support dry-run and idempotent execution

- **GIVEN** an Enterprise deployment with legacy member roles, resources missing default access initialization, or pre-migration Agent role assignments
- **WHEN** an operator runs the member-role migration or Agent migration in dry-run mode and then applies it repeatedly, or runs resource-access repair with and without a workspace owner
- **THEN** dry runs report proposed changes without writing them, applied migrations write built-in role bindings or Agent access migration changes idempotently, and repeated application skips already-correct state
- **AND** resource-access repair queues initialization for the selected resource types only when a workspace owner exists, while a missing owner causes the repair command to fail without queueing partial work
