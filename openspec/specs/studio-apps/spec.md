# Studio apps

## Purpose

Describe how members find, create, copy and delete apps in Studio. The [workspace permission rules](../workspace-rbac/spec.md) determine which resources each member may see.

## Requirements

### Requirement: Filter the app catalog and recent work

Studio SHALL combine mode, creator, tag and publication filters in the active workspace. A selected creator may match any requested creator, but all selected tags must match. Publication filtering SHALL select only Workflow and Chatflow apps according to whether they have a published snapshot. Recent work SHALL respect list visibility and include the member's permissions for each returned app.

#### Scenario: Narrow the catalog by creator and every selected tag

- **GIVEN** two creators have Workflow apps tagged Review and Finance, and a third creator has an app with both tags
- **WHEN** a member selects Workflow, the first two creators and both tags
- **THEN** only Workflow apps by either selected creator with both tags appear
- **AND** an unknown or foreign tag yields an empty result

#### Scenario: Distinguish an unpublished flow from an edited published flow

- **GIVEN** a Workflow has a published version and newer draft edits, a Chatflow has only a draft, and a basic chatbot also exists
- **WHEN** the member switches the publication filter from published to unpublished
- **THEN** the published results include the Workflow and the unpublished results include the Chatflow
- **AND** neither filtered list includes the basic chatbot

#### Scenario: EE - Recent work follows app visibility

- **GIVEN** RBAC makes one recently edited app invisible to a member and grants different actions on two visible apps
- **WHEN** the member opens recent work
- **THEN** the hidden app is absent and each visible app reports its own allowed actions

### Requirement: Choose an initial model for a new app

For a template with model settings, Studio SHALL prefer the workspace default language model. If its capabilities cannot be read, creation SHALL still use available default provider and model names, retaining template values for unavailable names.

#### Scenario: Start with the workspace model

- **GIVEN** the template names one model and the workspace has a different usable default
- **WHEN** a member creates a basic chatbot
- **THEN** its model, provider and model mode match the workspace default

#### Scenario: Recover from a removed default model

- **GIVEN** the default model description is unavailable but the workspace still reports provider and model names
- **WHEN** a member creates an app from a template with model settings
- **THEN** creation succeeds with the available names
- **AND** if the name lookup also fails, the template names remain in effect

### Requirement: Complete a copy before granting access

Studio SHALL return a usable copy only after successful import and SHALL report permissions for the new app. With Enterprise Web App authentication enabled, the copy SHALL inherit the source access mode when permitted and default to private if the mode is unreadable or public access is disabled.

#### Scenario: Return the new app only when the copy exists

- **GIVEN** a member copies an app
- **WHEN** the underlying import completes successfully
- **THEN** the result identifies a distinct app with the member's permissions on that copy
- **AND** if the import instead fails or requires confirmation, no usable copy is returned

#### Scenario: EE - A copy inherits a permitted access mode

- **GIVEN** Web App authentication is enabled and the source has an allowed restricted access mode
- **WHEN** an editor copies the app
- **THEN** the copy starts with the same access mode
- **AND** an unreadable source mode or a public mode prohibited here produces a private copy
- **AND** if the access setting cannot be saved, the copy's site and API are disabled and the operation reports failure

### Requirement: Protect deployed apps from deletion

Studio SHALL establish workspace ownership before disclosing deployment status. Where application deployment is available, deletion SHALL require confirmation that no environment runs the app or is deploying it.

#### Scenario: Reject deletion outside the workspace

- **GIVEN** an app belongs to a different workspace
- **WHEN** a member requests deletion in the current workspace
- **THEN** Studio reports that the app was not found without disclosing deployment information

#### Scenario: EE - Keep an app while deployment is active or uncertain

- **GIVEN** the workspace supports deployments and the member may delete the app
- **WHEN** the member requests deletion during deployment or while the app is deployed
- **THEN** deletion is refused and the app remains available in Studio
- **AND** failure to establish deployment status also preserves the app and reports a check failure
- **AND** once the check confirms the app is undeployed, a successful deletion removes it from Studio
