# Credential Management

## Purpose

Define how a workspace stores, validates, selects, and enforces policies on model-provider and tool-provider credentials, and how the Enterprise edition extends those rules. All editions validate, encrypt, and select credentials identically; Enterprise deployments add RBAC authorization when enabled and check credentials against the Enterprise plugin manager's credential policy at use and workflow-publish time. Provider names and identifiers in examples are synthetic.

## Requirements

### Requirement: Store named, validated provider credentials

A workspace SHALL store named credentials per model provider, custom model, and built-in tool provider, up to 100 credentials per built-in tool provider. Model and API-key tool credentials SHALL pass provider validation before being saved; all credentials SHALL be stored encrypted and returned to readers with secret fields obfuscated. Credential names SHALL be unique within a provider, and an omitted name SHALL be auto-generated.

#### Scenario: Duplicate credential name is rejected

- **GIVEN** provider `acme` already has a credential named `prod`
- **WHEN** a member creates another `acme` credential named `prod`
- **THEN** the request is rejected with "Credential with name 'prod' already exists." and nothing is stored

#### Scenario: Invalid credential is not stored

- **WHEN** a member saves a model-provider credential that fails provider validation
- **THEN** the request fails and nothing is stored

### Requirement: Keep one active credential per provider and model

The first credential saved for a model provider SHALL become its active credential and switch the provider to custom type. A member SHALL be able to switch the active credential to any stored credential of the same provider or custom model. Deleting a credential SHALL also delete any load-balancing entries that reference it; deleting the active credential SHALL clear the active pointer, and deleting the last credential SHALL remove the provider's custom configuration.

#### Scenario: Deleting the last credential reverts to system provider

- **GIVEN** provider `acme` has a single custom credential
- **WHEN** a member deletes it
- **THEN** the provider record is deleted and the preferred provider type reverts to system

#### Scenario: Deleting a credential used by load balancing

- **GIVEN** a credential referenced by two load-balancing entries
- **WHEN** a member deletes it
- **THEN** both load-balancing entries are deleted with it

### Requirement: Gate credential management by role or RBAC

When `RBAC_ENABLED` is off, reading, creating, updating, deleting, and activating credentials, switching the preferred provider type, and authorizing tool OAuth SHALL require the owner or admin role. When `RBAC_ENABLED` is on, that gate SHALL be bypassed and routes SHALL require Enterprise RBAC permission: `credential_create` to create, `credential_manage` to read, update, delete, or authorize OAuth, and `credential_use` to activate or switch the preferred provider.

#### Scenario: Member blocked without RBAC

- **GIVEN** `RBAC_ENABLED` is off
- **WHEN** a member without the owner or admin role deletes a model-provider credential
- **THEN** the request fails with 403 and the credential remains stored

#### Scenario: EE - RBAC grants a member

- **GIVEN** `RBAC_ENABLED` is on and RBAC grants a non-admin member `credential_create`
- **WHEN** the member creates a tool-provider credential
- **THEN** the workspace role gate does not block the request

### Requirement: Do not check the Enterprise credential policy on save

Creating, updating, deleting, and activating a credential SHALL NOT consult the Enterprise credential policy in any edition. A credential disallowed by policy SHALL remain storable and SHALL be rejected only when used.

#### Scenario: EE - Disallowed credential is saved

- **GIVEN** an Enterprise deployment whose policy disallows workspace credentials for provider `acme`
- **WHEN** a member saves an `acme` credential that passes provider validation
- **THEN** the credential is stored

### Requirement: Check the Enterprise credential policy when a credential is used

On Enterprise deployments, any credential with an identifier SHALL pass the Enterprise plugin manager's credential policy before use. Model credentials SHALL be checked the first time a provider configuration yields them and whenever a load-balancing entry is selected; tool credentials SHALL be checked whenever runtime resolution loads or refreshes them. Non-Enterprise deployments SHALL NOT perform this check.

#### Scenario: EE - Disallowed model credential cannot be used

- **GIVEN** an Enterprise deployment whose plugin manager returns `result: false` for the active `acme` credential
- **WHEN** an app invokes an `acme` model
- **THEN** the invocation fails with "Credentials not available: Please use ENTERPRISE global credentials"

#### Scenario: EE - Plugin manager failure denies use

- **GIVEN** an Enterprise deployment whose plugin manager is unreachable or returns a response without `result`
- **WHEN** a tool node resolves its workspace credential
- **THEN** resolution fails with a credential policy violation and the tool is not invoked

#### Scenario: EE - Load balancing skips a disallowed entry

- **GIVEN** an Enterprise deployment and a model with load balancing whose next entry fails the policy
- **WHEN** the model is invoked
- **THEN** that entry is placed in cooldown and the next permitted entry is used, or the invocation fails if none is permitted

#### Scenario: EE - One check per credential per configuration

- **GIVEN** an Enterprise deployment and a request that builds multiple model instances from the same provider configuration
- **THEN** a passing credential is checked once for that configuration, while a failing credential is rechecked on each attempt

#### Scenario: Community makes no policy request

- **GIVEN** a Community deployment
- **WHEN** an app invokes a model or tool using a stored credential
- **THEN** no Enterprise credential policy request is made

### Requirement: Allow disabling the runtime credential check

On Enterprise deployments, `ENTERPRISE_DISABLE_RUNTIME_CREDENTIAL_CHECK` SHALL bypass all policy checks routed through model or tool runtime resolution, including the active model credential check triggered while workflow publish resolves a node's model. Explicit publish checks for tool credentials, default tool credentials, and load-balancing credentials SHALL still run.

#### Scenario: EE - Runtime check disabled

- **GIVEN** an Enterprise deployment with `ENTERPRISE_DISABLE_RUNTIME_CREDENTIAL_CHECK` on and a credential disallowed by policy
- **WHEN** a published workflow invokes a model using that credential
- **THEN** no credential policy request is made and the invocation proceeds

#### Scenario: EE - Publish still checks tool credentials

- **GIVEN** an Enterprise deployment with `ENTERPRISE_DISABLE_RUNTIME_CREDENTIAL_CHECK` on and a tool node whose selected credential is disallowed by policy
- **WHEN** a member publishes the workflow
- **THEN** publish fails with a credential policy violation

### Requirement: Validate workflow credentials on publish in Enterprise

On Enterprise deployments, publishing a workflow SHALL validate the credentials of every tool, agent, and model-using node: an explicit workspace credential SHALL exist and pass the policy, a tool node without an explicit credential SHALL validate the provider's default credential if one exists, and every load-balancing credential of a node's model SHALL pass the policy. Any failure SHALL reject the publish before creating a workflow version.

#### Scenario: EE - Deleted credential blocks publish

- **GIVEN** an Enterprise deployment and a tool node whose selected credential has been deleted
- **WHEN** a member publishes the workflow
- **THEN** publish fails with "Credential with id <id> for provider <provider> not found." and no workflow version is created

#### Scenario: EE - Tool provider without credentials is accepted

- **GIVEN** an Enterprise deployment and a tool node whose provider has no stored workspace credential
- **WHEN** a member publishes the workflow
- **THEN** the credential check for that node passes

#### Scenario: Community skips the policy on publish

- **GIVEN** a Community deployment
- **WHEN** a member publishes a workflow
- **THEN** no Enterprise credential policy request is made
