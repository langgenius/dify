# Enterprise Role and Permission Set Templates

## Purpose

Define the Legacy Enterprise administration dashboard templates used when RBAC is enabled. Templates supply initial roles and resource permission sets. [Workspace RBAC](../workspace-rbac/spec.md) governs role and access policy changes within a workspace.

## Requirements

### Requirement: Apply role templates to new workspaces

Creating a workspace SHALL initialize its roles from the applicable organization templates. Editing a template SHALL NOT directly rewrite roles already initialized in existing workspaces.

#### Scenario: EE - A role template edit applies to the next workspace

- **GIVEN** an existing workspace inherited a custom role from the organization template
- **WHEN** an administrator edits the template permissions and creates another workspace
- **THEN** the new workspace inherits the revised permissions and the original workspace retains its previous role permissions

### Requirement: Protect preset roles and detach deleted templates

Administrators SHALL NOT delete a preset role template. Deleting a custom template SHALL remove its bindings to permission set templates. Repeating a completed deletion SHALL succeed without additional changes.

#### Scenario: EE - A preset role template remains available

- **GIVEN** the administrator is viewing a system preset role template
- **WHEN** the administrator attempts to remove the template
- **THEN** deletion is forbidden and the template remains in the role catalog

#### Scenario: EE - Delete a bound custom role template and retry

- **GIVEN** a custom role template is associated with resource permission set templates
- **WHEN** the administrator deletes the custom template and repeats the deletion
- **THEN** the role template and its associations are absent after the first deletion and the retry succeeds without affecting other roles

### Requirement: Manage organization permission set templates

Permission set templates SHALL have distinct names within each resource type. Deleting a preset SHALL be forbidden. Deleting an already absent custom template SHALL be idempotent.

#### Scenario: EE - A duplicate permission set name conflicts within its resource type

- **GIVEN** a permission set template already exists for an app
- **WHEN** an administrator tries to create another app permission set template with the same name
- **THEN** the attempt reports a name conflict and the original template remains unchanged

#### Scenario: EE - Preset and absent permission sets have different deletion outcomes

- **GIVEN** the administrator has a preset permission set template and has already deleted a custom one
- **WHEN** the administrator requests deletion of the preset and repeats deletion of the custom template
- **THEN** the preset remains protected and the repeated custom deletion succeeds

### Requirement: Preserve local binding changes during repeated initialization

Initializing default access again SHALL preserve removed bindings for resource types already initialized. A newly supported resource type SHALL be eligible to receive its default permission sets and role bindings.

#### Scenario: EE - Repeated initialization respects a removed default binding

- **GIVEN** a workspace administrator removed a role binding from an inherited permission set
- **WHEN** default access is initialized again for that resource type
- **THEN** the removed binding stays absent and the role does not regain that grant

#### Scenario: EE - Introduce a new resource type in an existing workspace

- **GIVEN** a workspace predates a resource type whose permission set templates now have default role bindings
- **WHEN** defaults are initialized for the newly available resource type
- **THEN** the workspace receives the new type’s permission sets and applicable bindings without restoring removed bindings for existing types
