# Tracing Configuration

## Purpose

Define the observable behavior of application and Agent tracing policy management, external tracing provider configuration lifecycle, write-only credential handling, destination-change secret protection, and provider capability discovery in Dify. Trace emission and provider delivery are owned by [Tracing Delivery](../tracing-delivery/spec.md), and application-scoped Agent trace collection is owned by [Agent Trace Collection](../tracing-agent-collection/spec.md). Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Resolve supported tracing provider identifiers

The system SHALL recognize a fixed set of supported tracing provider identifiers (`langfuse`, `langsmith`, `opik`, `weave`, `arize`, `phoenix`, `aliyun`, `mlflow`, `databricks`, `tencent`, and `otel`) and SHALL distinguish unknown identifiers from known providers whose package is not installed in the current deployment.

#### Scenario: Unknown provider identifier is rejected

- **GIVEN** an application in a workspace
- **WHEN** a caller queries, creates, updates, deletes, or enables tracing using an unsupported provider identifier such as `unknown-tracer`
- **THEN** the system rejects the request as an unsupported tracing provider

### Requirement: Gate operations on provider package availability

Deleting an existing configuration, disabling tracing, or reading an unconfigured provider SHALL remain allowed for any supported provider identifier even when that provider package is not installed. Creating, updating, presenting a saved configuration, querying capabilities, or enabling tracing for an uninstalled provider SHALL fail as unavailable.

#### Scenario: Known but uninstalled provider fails as unavailable on write or enable

- **GIVEN** a deployment where the `langfuse` provider package is not installed
- **WHEN** an editor attempts to create, update, or enable tracing for `langfuse`, or queries `langfuse` capabilities
- **THEN** the system rejects the request indicating the tracing provider is unavailable in this deployment
- **AND** deleting an existing `langfuse` configuration or disabling app tracing still succeeds

### Requirement: Store and enforce application tracing policy

An application's tracing policy SHALL store `enabled` (default `false`), `tracing_provider` (default `null`), `capture_content` (default `false`), and `capture_agent` (default `true`). Enabling tracing SHALL require a supported, installed provider with an active, readable configuration stored for that application. Unreadable or corrupted stored tracing policies SHALL fail closed as disabled when read by the trace pipeline or execution collection.

#### Scenario: Enabling tracing requires an active readable provider configuration

- **GIVEN** an application with no saved configuration for `langfuse`
- **WHEN** an editor attempts to enable tracing with `tracing_provider` set to `langfuse`
- **THEN** the system rejects the update because no active configuration exists for that provider
- **AND** attempting to enable tracing with `tracing_provider` omitted or `null` is rejected as invalid

#### Scenario: Disabling tracing succeeds without an active provider configuration

- **GIVEN** an application with tracing enabled
- **WHEN** an editor updates the tracing policy with `enabled` set to `false`
- **THEN** the policy is saved as disabled without requiring an active provider configuration

### Requirement: Scope Agent tracing ownership to roster Agent apps

Roster Agent apps SHALL manage tracing policy and provider configurations through their owning Agent app. Workflow-only Agents SHALL inherit their caller's tracing policy and SHALL NOT create hidden configuration owners; reading or modifying Agent-scoped tracing settings for them SHALL report the Agent as not found.

#### Scenario: Workflow-only Agent does not own independent tracing settings

- **GIVEN** an Agent that exists only inside a workflow and is not a roster Agent app
- **WHEN** a caller attempts to read or modify Agent-scoped tracing settings or provider configurations for that Agent
- **THEN** the system reports the Agent as not found and creates no hidden configuration owner

### Requirement: Enforce one provider configuration per application

Each application SHALL hold at most one configuration per tracing provider. Creating a configuration for a provider that already exists SHALL be rejected as already existing; updating or deleting a non-existent configuration SHALL be rejected as not found.

#### Scenario: Duplicate or missing provider configuration is rejected

- **GIVEN** an application with an existing `langfuse` configuration
- **WHEN** an editor creates a second `langfuse` configuration, or updates or deletes a `weave` configuration that does not exist
- **THEN** the duplicate create is rejected as already existing and the missing update or delete is rejected as not found

### Requirement: Atomically activate and remove provider configurations

Submitting `activate` set to `true` on create or update SHALL atomically save the verified configuration (marking it active on update), select that provider, and enable tracing while preserving existing `capture_content` and `capture_agent` settings. Deleting the currently selected provider's configuration SHALL atomically disable tracing and clear `tracing_provider` while preserving capture settings.

#### Scenario: Atomic activation preserves existing capture settings

- **GIVEN** an application whose tracing policy has `capture_content` set to `true`, `capture_agent` set to `false`, and tracing disabled
- **WHEN** an editor creates or updates a valid `langfuse` configuration with `activate` set to `true`
- **THEN** the configuration is verified and saved, `tracing_provider` becomes `langfuse`, `enabled` becomes `true`, and `capture_content` remains `true` while `capture_agent` remains `false`

#### Scenario: Deleting the active provider disables app tracing

- **GIVEN** an application with tracing enabled for `langfuse` and `capture_content` set to `true`
- **WHEN** an editor deletes the `langfuse` provider configuration
- **THEN** the configuration is removed, the application's tracing policy transitions to `enabled` `false` with `tracing_provider` `null`, and `capture_content` remains `true`

### Requirement: Reject concurrent configuration modifications

A configuration write or enablement whose stored state changed between read or verification and commit SHALL be rejected as a configuration conflict rather than silently overwriting the concurrent change.

#### Scenario: Concurrent configuration update fails with conflict

- **GIVEN** two editors updating or enabling the same application's `langfuse` configuration concurrently
- **WHEN** the stored configuration changes after the first read and before the second write commits
- **THEN** the stale write is rejected with a configuration conflict error instead of silently overwriting the concurrent change

### Requirement: Keep provider secrets write-only and derived fields server-owned

Provider secret fields SHALL be encrypted under the workspace's tenant key at rest and SHALL be write-only: reading a configuration SHALL return non-secret fields, a computed `project_url` (without performing network I/O), and `configured_secrets` naming the secret fields holding a non-empty value, never plaintext or masked secret values. Derived fields SHALL be populated exclusively by read-only provider verification and ignored if supplied by clients.

#### Scenario: Reading a configured provider hides secrets and reports configured secret names

- **GIVEN** an application with a saved `langfuse` configuration containing a public key, secret key, and host
- **WHEN** an authorized user reads the `langfuse` configuration
- **THEN** the response includes the non-secret fields, the computed `project_url`, and `configured_secrets` naming the populated secret fields
- **AND** no plaintext or masked secret values are returned
- **AND** reading an unconfigured provider returns `has_not_configured` set to `true`

### Requirement: Preserve secrets on update and strip them on destination change

On update, omitting a secret field, submitting an empty string, or echoing its legacy masked value SHALL preserve the stored secret, whereas submitting `null` SHALL clear an optional secret. If any normalized destination field changes on update, all inherited unchanged secrets SHALL be stripped before validation and verification so existing credentials are never sent to a different endpoint.

#### Scenario: Updating a non-destination field preserves unchanged secrets

- **GIVEN** an existing verified provider configuration with stored secrets
- **WHEN** an editor updates a non-destination field while omitting the secret fields, sending empty strings, or echoing their legacy masked form
- **THEN** the stored secrets are preserved for verification and re-encrypted on save

#### Scenario: Changing a destination field strips inherited secrets before verification

- **GIVEN** an existing verified provider configuration pointing to host A with stored secrets
- **WHEN** an editor changes the destination host to host B without re-entering the secrets
- **THEN** the inherited secrets are stripped before validation and external verification
- **AND** the update fails validation if the secrets are required, without sending host A's credentials to host B

### Requirement: Contain verification failures and tolerate unreadable configurations

Provider verification failures SHALL store nothing and SHALL NOT expose credentials or vendor response details. Reads never decrypt secrets: stored rows satisfying current schema validation SHALL return non-secret fields, `configured_secrets`, and `project_url` even when ciphertext is undecryptable; rows failing validation SHALL return only non-secret string fields, `configured_secrets` presence, and `project_url` `null`. Unreadable rows SHALL remain replaceable by re-entering secrets.

#### Scenario: Verification failure persists nothing and leaks no secrets

- **GIVEN** an editor submitting a provider configuration whose credentials or endpoint are rejected by the destination
- **WHEN** provider verification fails
- **THEN** no configuration is created or modified and the error response contains no credentials, request bodies, or vendor response bodies

#### Scenario: Historical or unreadable configuration remains readable and replaceable

- **GIVEN** a stored provider configuration whose secret ciphertext can no longer be decrypted but whose row still satisfies current schema validation
- **WHEN** an authorized user reads the configuration
- **THEN** non-secret fields, `configured_secrets`, and the computed `project_url` are still returned
- **AND** when the stored row fails schema validation, the response falls back to non-secret string fields, `configured_secrets` presence, and `project_url` set to `null`
- **AND** an editor can replace the unreadable configuration by submitting a valid configuration with re-entered secrets

### Requirement: Authorize tracing policy and configuration operations

Reading and editing tracing policies and provider configurations SHALL enforce workspace membership, role restrictions (`owner`, `admin`, and `editor` for mutations and Agent provider config reads), and RBAC permissions when RBAC is enabled.

#### Scenario: Non-editor workspace member is denied tracing mutations

- **GIVEN** a workspace member with role `normal` in a workspace without RBAC overrides
- **WHEN** the member attempts to create, update, or delete a provider configuration or change an application's tracing policy
- **THEN** the system rejects the request as forbidden

#### Scenario: EE - RBAC permissions gate application and Agent tracing operations

- **GIVEN** a workspace with Enterprise RBAC enabled
- **WHEN** a user without the required application layout view, application tracing, application monitoring, Agent monitoring, or Agent editing permission accesses the corresponding tracing operation
- **THEN** the system rejects the request as forbidden

### Requirement: Report provider capabilities without probing

Querying provider capabilities for an application or roster Agent SHALL return the installed provider's static adapter support declarations (`provider`, `agent_spans`, `session`, `native_usage`, `native_cost`, `trace_url`, `span_url`, and `export_ack` fixed to `"accepted"`) together with the deployment's `api_collection_enabled` flag, without probing the Agent runtime or confirming external delivery health.

#### Scenario: Capability query returns adapter declarations without probing runtime

- **GIVEN** an application or roster Agent and an installed provider such as `langfuse`
- **WHEN** an authorized user queries tracing provider capabilities
- **THEN** the system returns the provider's static adapter capability flags, `export_ack` set to `"accepted"`, and the deployment's `api_collection_enabled` setting without performing outbound provider or Agent runtime I/O
