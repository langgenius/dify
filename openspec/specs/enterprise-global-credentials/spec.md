# Enterprise Global Credentials and Policy

## Purpose

Define distribution and policy administration for global tool and model credentials in the Legacy Enterprise dashboard. [Credential management](../credential-management/spec.md) covers workspace storage, activation, publishing and runtime use.

## Requirements

### Requirement: Distribute global credentials explicitly

A newly created global credential SHALL have no workspace assignments until the administrator selects recipients. Only assigned workspaces SHALL be offered that global credential. Removing an assignment SHALL affect the chosen workspace. Deleting the global credential SHALL remove it for all recipients.

#### Scenario: EE - Assignment controls which workspaces can use the global credential

- **GIVEN** a tool or model plugin is available in two workspaces and its global credential was just created
- **WHEN** an administrator checks the initially empty assignment list and assigns only one workspace
- **THEN** after distribution the recipient can select the credential and the other workspace cannot

#### Scenario: EE - Revoking one assignment keeps the other assignment

- **GIVEN** two workspaces use the same global credential
- **WHEN** the administrator confirms revocation for the first workspace and the change takes effect
- **THEN** the first workspace loses access to the credential and the second keeps it
- **AND** deleting the global credential then removes it from the remaining workspace

### Requirement: Show the impact before removing credentials

The dashboard SHALL show detected usage and warn about affected calls before confirming revocation or deletion. Tool dependencies SHALL identify affected apps. Model credential usage SHALL be identified at workspace level.

#### Scenario: EE - Tool impact follows the planned removal scope

- **GIVEN** apps in different assigned workspaces reference a global tool credential
- **WHEN** the administrator previews removal of one assignment, cancels and then previews global deletion
- **THEN** the first warning identifies dependent apps in the selected workspace and the second covers dependent apps across assignments
- **AND** previewing alone leaves the assignments intact

#### Scenario: EE - Model impact identifies the workspace

- **GIVEN** a workspace uses an assigned global model credential
- **WHEN** the administrator reviews the impact of revocation or deletion
- **THEN** the warning identifies the affected workspace without attributing the model credential to individual apps

### Requirement: Apply policy exceptions and distinguish creation controls from runtime use

Administrators SHALL be able to set separate custom credential policies for model and tool plugins with explicit exceptions for recognized plugins. A policy restricting custom model credentials SHALL hide the affected provider’s creation control. Storage and runtime use SHALL follow their separate checks.

#### Scenario: EE - An unknown exception prevents a policy change

- **GIVEN** an administrator has an existing custom credential policy
- **WHEN** the administrator attempts to save an exception for an unrecognized plugin
- **THEN** the update fails and the previous policy remains effective
- **AND** a corrected update with an installed, recognized plugin can be saved

#### Scenario: EE - A provider restriction removes the creation control

- **GIVEN** a member may create model credentials and has two otherwise eligible providers, one excepted from the restriction
- **WHEN** the administrator forbids custom model credentials and the member reopens the provider settings
- **THEN** the restricted provider offers no add-credential action while the excepted provider still offers one

#### Scenario: EE - A stored credential can be denied at invocation

- **GIVEN** a provider disallows custom credentials and runtime Enterprise policy checks are enabled
- **WHEN** an authorized caller saves a custom credential that passes provider validation and tries to invoke the model with it without a fallback
- **THEN** the credential is stored but the invocation is rejected by policy
- **AND** disabling runtime policy checks allows the otherwise valid invocation to proceed
