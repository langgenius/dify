# End-user connections

## Purpose

Define how Web App users and members running installed apps in Explore check personal tool connections and manage authorizations. [Credential management](../credential-management/spec.md) governs tool configuration and the choice between personal and workspace credentials.

## Requirements

### Requirement: Check explicit selections for the current user

Preflight SHALL evaluate the connections selected for this run, returning each independent requirement and checking a shared connection only once. It SHALL NOT reveal credentials or silently substitute saved defaults. A tool explicitly reusing another node's authorization SHALL share the source requirement.

#### Scenario: Check one connection for two independent nodes

- **GIVEN** two independent tools require the same provider and a user selects the same valid connection for both
- **WHEN** the user checks readiness
- **THEN** both requirements are ready, the provider receives one credential check and the result exposes no secret

#### Scenario: Reuse a source node's authorization

- **GIVEN** a second tool explicitly reuses the first tool's connection
- **WHEN** the user supplies the valid connection on the first tool
- **THEN** only the first tool requires a selection and the check is ready
- **AND** a selection supplied only for the reusing tool is rejected

#### Scenario: Leave a missing selection unresolved

- **GIVEN** a user has a saved default for a required tool
- **WHEN** the user submits no selection during preflight
- **THEN** the tool remains unselected, the app is not ready and the saved default is unchanged

#### Scenario: Hide another user's connection

- **GIVEN** one connection belongs to another user and a second identifier does not exist
- **WHEN** the caller checks each identifier for the same required tool
- **THEN** both attempts return indistinguishable results without attempting provider validation

### Requirement: Recheck authorization after publication or credential changes

Preflight SHALL reject an obsolete confirmation when a publication changes the required authorization. Republishing without changing the requirements SHALL keep the confirmation valid. A failed credential update SHALL leave a previously working connection usable.

#### Scenario: Require fresh confirmation for changed authorization

- **GIVEN** a user has confirmed a connection for the published tool
- **WHEN** the app is republished with a changed authorization purpose
- **THEN** the previous revision is rejected and a check against the current revision can succeed with a valid selection
- **AND** if the requirements were unchanged, the existing confirmation remains valid

#### Scenario: Preserve the working grant on failed reauthorization

- **GIVEN** a user has a working OAuth connection
- **WHEN** the provider returns no usable credentials during reauthorization
- **THEN** the update fails and the original connection remains connected
- **AND** a later successful reauthorization replaces the grant while preserving the connection identity and name

#### Scenario: Reject an unusable replacement key

- **GIVEN** a user has a valid personal API key connection
- **WHEN** validation of a replacement key fails or is temporarily unavailable
- **THEN** the operation reports the corresponding failure and the saved connection retains its previous key
