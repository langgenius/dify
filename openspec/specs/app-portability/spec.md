# App imports, packages and creator publishing

## Purpose

Define how Studio transfers an app definition, carries called workflows to a destination workspace and hands an app package to the creators platform. [Workflow tools](../workflow-tools/spec.md) defines how the resulting bindings run.

## Requirements

### Requirement: Confirm a version-sensitive DSL import in its original context

Studio SHALL request confirmation for a DSL newer than the supported version or from an earlier major version. Only the account that started the import in the same workspace MAY confirm it. Confirmation SHALL recheck the applicable creation quota or overwrite authorization before applying the definition.

#### Scenario: Confirm a pending definition once

- **GIVEN** a member imports a valid definition from a newer DSL version
- **WHEN** Studio asks for confirmation
- **THEN** the new app does not exist until the same member confirms in the original workspace
- **AND** a second confirmation after success reports that the request is missing or expired

#### Scenario: Protect the ownership of pending imports

- **GIVEN** a definition awaits confirmation
- **WHEN** a different member tries to confirm it, the owner switches workspaces, or the request expires
- **THEN** each attempt reports the same missing or expired request and creates no app

#### Scenario: Recheck app capacity at confirmation

- **GIVEN** a Cloud workspace has room for a new app when the import starts but reaches its limit before confirmation
- **WHEN** the owner confirms the pending import
- **THEN** Studio reports the quota failure and creates no app
- **AND** the owner can retry the still-valid request after freeing capacity

### Requirement: Protect the overwrite target

An overwrite SHALL require an existing Workflow or Chatflow in the active workspace and a compatible workflow definition. Studio SHALL recheck the target on confirmation and SHALL NOT substitute creation for an unavailable target.

#### Scenario: Reject incompatible nodes before changing a draft

- **GIVEN** a member has existing Workflow and Chatflow drafts
- **WHEN** the member imports an Answer node into the Workflow or an End, webhook, schedule or plugin trigger node into the Chatflow
- **THEN** Studio rejects each incompatible overwrite and leaves the target draft intact

#### Scenario: Do not recreate a deleted target

- **GIVEN** an overwrite is awaiting confirmation and the target is deleted
- **WHEN** the original member confirms the overwrite
- **THEN** Studio reports the missing app and creates no replacement

#### Scenario: EE - Recheck overwrite access on confirmation

- **GIVEN** RBAC is enabled and a non-maintainer loses import permission for the target while confirmation is pending
- **WHEN** the member confirms the overwrite
- **THEN** access is denied and the target remains unchanged

### Requirement: Transfer callable workflows with an app package

Studio SHALL package the pinned workflow and its tool definition for each exportable workflow tool. On import, Studio SHALL reuse an existing matching tool or create the missing tool in the destination and update the caller's references. An unrelated tool with the same name SHALL remain unchanged.

#### Scenario: Reuse the pinned tool in the source workspace

- **GIVEN** an app calls a workflow tool pinned to version 2 and the workflow now has a version 3
- **WHEN** an authorized member exports the app package and imports it in the same workspace with the original tool still present
- **THEN** the package carries version 2 and the imported app references the existing tool without duplicating it

#### Scenario: EE - Only include permitted workflow definitions

- **GIVEN** RBAC allows a member to export the caller but denies export of a called workflow the member does not maintain
- **WHEN** the member exports the caller
- **THEN** the restricted workflow definition is absent from the package
- **AND** a member who maintains that workflow or has export access can include it

#### Scenario: Recreate a tool when the destination name is occupied

- **GIVEN** a package calls a tool named summarize and the destination has an unrelated summarize but no summarize_2
- **WHEN** a permitted member imports the package into that workspace
- **THEN** the imported caller uses a new local tool named summarize_2 backed by the packaged workflow version
- **AND** the original summarize still refers to its own workflow

### Requirement: Limit the effects of a failed package import

Studio SHALL check permission to create required workflow tools before creating dependencies. A failure importing a dependency or the caller SHALL trigger removal of workflows created by this import, leaving reused workflows intact.

#### Scenario: Deny dependency creation before import

- **GIVEN** a package requires a new workflow tool and the importer cannot create tools
- **WHEN** the member submits the package
- **THEN** the import is refused before any called workflow is created

#### Scenario: Remove only newly imported dependencies on failure

- **GIVEN** one existing tool was reused and a second workflow created during import
- **WHEN** importing a later dependency or the caller fails
- **THEN** the newly created workflow is removed and the reused workflow remains available

### Requirement: Publish a package to the creators platform

Studio SHALL check workspace ownership and platform availability before producing a submission. Ordinary app submissions SHALL disable secret export. Agent submissions SHALL require a bound Agent. Studio SHALL request authorization only after upload succeeds and provide a redirect only after the handoff succeeds.

#### Scenario: Submit an ordinary app without secret values

- **GIVEN** an editor has a Workflow with a secret environment variable and the creators platform is enabled
- **WHEN** the editor submits it to the platform
- **THEN** the uploaded package omits the secret value and the editor is redirected after authorization

#### Scenario: Stop before creating a submission

- **GIVEN** the app is outside the workspace, the creators platform is disabled, or the selected Agent app lacks its Agent binding
- **WHEN** a member attempts to submit that app
- **THEN** Studio reports the applicable ownership, availability or missing Agent failure without exporting or uploading a package

#### Scenario: Stop the handoff on an external failure

- **GIVEN** an eligible app has been packaged
- **WHEN** upload fails
- **THEN** Studio reports failure without requesting authorization or returning a redirect
- **AND** if upload succeeds but authorization raises an error, no redirect is returned
