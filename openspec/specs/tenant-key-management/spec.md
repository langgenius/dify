# Tenant Key Management and Encryption/Decryption

## Purpose

Define the observable behavior of per-tenant key management and credential encryption/decryption in Dify: how deployments configure a key provider, how tenant keys are provisioned, how secrets are encrypted and decrypted, what persisted workspace data is encrypted under a tenant's key (as the inventory for key migration), and how self-hosted key resets behave. Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Configure the tenant key provider

The system SHALL select its tenant key provider from the deployment's key-provider setting (`local` by default, or `azure-keyvault`), rejecting any unsupported provider type when configuration is loaded. When `azure-keyvault` is selected, a vault URL SHALL be required and the default key size SHALL be 2048 bits.

#### Scenario: Default provider is local

- **GIVEN** no key-provider setting is specified
- **WHEN** the application loads its configuration
- **THEN** it selects the `local` key provider

#### Scenario: Unsupported key provider is rejected

- **GIVEN** the key-provider setting is an unsupported value such as `aws-kms`
- **WHEN** the application loads its configuration
- **THEN** it fails with a configuration error

#### Scenario: Azure Key Vault requires a vault URL

- **GIVEN** the key-provider setting is `azure-keyvault`
- **WHEN** the vault URL is missing or empty
- **THEN** initializing the key provider fails with an error

### Requirement: Provision a key for each tenant

When a workspace (tenant) is provisioned or its key is reset, the system SHALL allocate a dedicated encryption key for that tenant so the tenant can encrypt and decrypt secrets. Under `local`, it SHALL generate a 2048-bit RSA key pair with the private key kept outside the database. Under `azure-keyvault`, it SHALL create a tenant-scoped RSA key in the vault.

#### Scenario: Local tenant key provisioning

- **GIVEN** the `local` key provider is active
- **WHEN** a new tenant is provisioned
- **THEN** a per-tenant 2048-bit RSA key pair is generated, the private key is persisted outside the database, and the tenant is ready to encrypt and decrypt secrets

#### Scenario: Azure Key Vault tenant key provisioning

- **GIVEN** the `azure-keyvault` key provider is active
- **WHEN** a new tenant is provisioned
- **THEN** a tenant-scoped RSA key is created in Azure Key Vault and the tenant is ready to encrypt and decrypt secrets

### Requirement: Encrypt and decrypt tenant secrets

The system SHALL encrypt plaintext secrets for a tenant into non-deterministic ciphertext supporting arbitrary-length UTF-8 strings (including empty strings and special characters), and SHALL recover the exact original plaintext when decrypting for that same tenant. Decrypting several secrets for one tenant SHALL return them in order. Cross-tenant decryption, tampered ciphertext, malformed ciphertext, or a missing/unavailable key SHALL fail with an error.

#### Scenario: Randomized encryption and arbitrary-length round-trip

- **GIVEN** a tenant with a provisioned encryption key
- **WHEN** the same secret (including strings longer than a single RSA block, empty strings, or strings with null bytes, newlines, or Unicode emoji) is encrypted multiple times
- **THEN** each encryption produces a distinct ciphertext, and decrypting each returns the exact original string

#### Scenario: Batch decryption returns secrets in order

- **GIVEN** multiple encrypted secrets belonging to the same tenant
- **WHEN** the system batch-decrypts them
- **THEN** all decrypted plaintexts are returned in the same order as the input

#### Scenario: Cross-tenant isolation and tamper detection

- **GIVEN** a secret encrypted for tenant A
- **WHEN** decryption is attempted under tenant B's key, or after altering any byte of the ciphertext or authentication tag
- **THEN** decryption fails with an error and does not return partial or corrupted plaintext

#### Scenario: Missing tenant, missing key, unavailable vault key, or invalid ciphertext

- **GIVEN** a nonexistent tenant, a tenant without a provisioned key, a missing private key, a disabled/deleted vault key, invalid base64, or a truncated/unsupported ciphertext envelope
- **WHEN** encryption or decryption is attempted
- **THEN** the operation fails with an error

### Requirement: Support legacy local ciphertext format

Under `local`, ciphertext written by earlier versions SHALL stay decryptable alongside current ciphertext.

#### Scenario: Legacy local ciphertext remains decryptable

- **GIVEN** the `local` key provider is active and a secret was encrypted by an earlier version
- **WHEN** the system decrypts that secret
- **THEN** it recovers the original plaintext

### Requirement: Scope of tenant-encrypted data

Every secret encrypted under a tenant's key SHALL be bound to a single owning tenant across all persisted workspace domains: model providers, tools and MCP providers, triggers, data sources and crawlers, secret workflow variables, API-based extensions, tracing, file scan, end-user connections, external agents and their trace snapshots, human-input channels/forms, and plugin integration secrets.

#### Scenario: Inventory of tenant-encrypted workspace domains

- **GIVEN** a workspace with configured integrations and secrets
- **WHEN** enumerating all persisted data encrypted under that workspace's tenant key
- **THEN** the following persisted data is covered:
  - Model provider credentials, per-model credentials, and model load-balancing credentials
  - Built-in/plugin tool provider credentials, custom API tool credentials, and MCP tool provider credentials, custom headers, and server URLs
  - Trigger subscription credentials and custom trigger OAuth client secrets
  - Data source OAuth/API-key bindings and website crawler API keys
  - Secret-typed workflow environment variables
  - API-based extension API keys (used by external data tools, API moderation, and extensions)
  - App tracing provider secret fields
  - Workspace file-scan provider credentials
  - Per-end-user connection credentials
  - External agent secrets, external-agent tracing configurations, and persisted trace delivery and trace target snapshots
  - Human-input email channel credentials, IM channel/bot credentials, and form initiator/protected tokens
  - Plugin integration secrets

### Requirement: Reset tenant encryption keys in self-hosted deployments

The `reset-encrypt-key-pair` CLI command SHALL be permitted only in self-hosted deployments and SHALL refuse execution in Cloud deployments without modifying any data. In self-hosted deployments, after user confirmation, it SHALL provision a new key for every tenant (creating a new key version under `azure-keyvault` while keeping the same key name) and purge stale encrypted custom model provider, model, and built-in/API/MCP tool provider records for each tenant.

#### Scenario: Self-hosted key reset regenerates keys and purges provider credentials

- **GIVEN** a self-hosted deployment with existing tenants and encrypted model or tool provider credentials
- **WHEN** an operator runs `reset-encrypt-key-pair` and confirms the prompt
- **THEN** each tenant receives a new key (or a new key version under `azure-keyvault` with the same key name) and its custom model provider, model, and built-in/API/MCP tool provider records are deleted
- **AND** encrypted data in all other domains retains ciphertext encrypted under the discarded key and fails decryption until re-configured

#### Scenario: Cloud deployment refuses key reset

- **GIVEN** a Cloud deployment
- **WHEN** an operator runs `reset-encrypt-key-pair` and confirms the prompt
- **THEN** the command reports that it is only supported for self-hosted installations and leaves all tenants and credentials unchanged
