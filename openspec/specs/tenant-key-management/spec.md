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

The system SHALL encrypt arbitrary-length UTF-8 secrets into non-deterministic ciphertext and recover exact plaintext on decryption (preserving batch order). Encryption SHALL require the tenant's public key (`local`, even if the private key is missing) or an available vault key (`azure-keyvault`). Decryption SHALL require valid ciphertext and the tenant's private key (`local`) or recorded key version (`azure-keyvault`), failing on cross-tenant, tampered, or malformed input.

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

#### Scenario: Encryption fails when tenant or encryption key is unavailable

- **GIVEN** under `local`, a nonexistent tenant or a tenant without a provisioned public key; or under `azure-keyvault`, a tenant whose vault key is missing, disabled, or deleted
- **WHEN** encryption is attempted
- **THEN** encryption fails with an error

#### Scenario: Local encryption succeeds without private key

- **GIVEN** the `local` key provider is active and a tenant has a provisioned public key whose private key is missing from storage
- **WHEN** encryption is attempted
- **THEN** encryption succeeds using the tenant's public key

#### Scenario: Decryption fails on unavailable key or invalid ciphertext

- **GIVEN** a missing private key (under `local`), a disabled, deleted, or missing vault key version (under `azure-keyvault`), invalid base64, or a truncated/unsupported ciphertext envelope
- **WHEN** decryption is attempted
- **THEN** decryption fails with an error

### Requirement: Support legacy local ciphertext format

Under `local`, ciphertext written by earlier versions SHALL stay decryptable alongside current ciphertext.

#### Scenario: Legacy local ciphertext remains decryptable

- **GIVEN** the `local` key provider is active and a secret was encrypted by an earlier version
- **WHEN** the system decrypts that secret
- **THEN** it recovers the original plaintext

### Requirement: Scope of tenant-encrypted data

Every secret encrypted under a tenant's key SHALL be bound to a single owning tenant across all persisted workspace domains: model providers, tools and MCP providers, Agent app tool parameters, triggers, data sources and crawlers, secret workflow variables, API-based extensions, tracing, file scan, end-user connections, external agents and their trace snapshots, human-input channels/forms, and plugin integration secrets.

#### Scenario: Inventory of tenant-encrypted workspace domains

- **GIVEN** a workspace with configured integrations and secrets
- **WHEN** enumerating all persisted data encrypted under that workspace's tenant key
- **THEN** the following persisted data is covered:
  - Model provider credentials, per-model credentials, and model load-balancing credentials
  - Built-in/plugin tool provider credentials, custom tool OAuth client secrets, custom API tool credentials, and MCP tool provider credentials, custom headers, and server URLs
  - Secret-input tool parameters saved in Agent app configurations
  - Trigger subscription credentials, secret fields in trigger subscription properties, and custom trigger OAuth client secrets
  - Data source OAuth/API-key bindings, custom data source OAuth client secrets, and website crawler API keys
  - Secret-typed workflow environment variables
  - API-based extension API keys (used by external data tools, API moderation, and extensions)
  - App tracing provider secret fields
  - Workspace file-scan provider credentials
  - Per-end-user connection credentials
  - External agent secrets, external-agent tracing configurations, and persisted trace delivery and trace target snapshots
  - Human-input email channel credentials, IM channel/bot credentials, and form initiator/protected tokens
  - Plugin integration secrets

### Requirement: Reset tenant encryption keys in self-hosted deployments

The `reset-encrypt-key-pair` CLI command SHALL refuse execution in Cloud deployments without modifying data. In self-hosted deployments, after confirmation, it SHALL provision a new key per tenant (a new key version under `azure-keyvault`) and purge custom model provider, per-model, and built-in/API/MCP tool provider records while leaving separately stored credentials and other domains in place. Retained ciphertext SHALL follow each provider's post-reset decryptability behavior.

#### Scenario: Self-hosted key reset under local provider

- **GIVEN** a self-hosted deployment using the `local` key provider with existing tenants and encrypted credentials
- **WHEN** an operator runs `reset-encrypt-key-pair` and confirms the prompt
- **THEN** each tenant receives a new local RSA key pair and its custom model provider configuration, per-model configuration, and built-in/API/MCP tool provider records are deleted
- **AND** separately stored named provider credentials, named model credentials, model load-balancing credentials, and encrypted records in all other domains remain in the database
- **AND** retained ciphertext encrypted under the discarded key can still decrypt if the previous private key is cached until that cache entry expires (up to 120 seconds), after which decryption fails until re-configured

#### Scenario: Self-hosted key reset under Azure Key Vault

- **GIVEN** a self-hosted deployment using the `azure-keyvault` key provider with existing tenants and encrypted credentials
- **WHEN** an operator runs `reset-encrypt-key-pair` and confirms the prompt
- **THEN** each tenant receives a new key version in Azure Key Vault under the same key name and its custom model provider configuration, per-model configuration, and built-in/API/MCP tool provider records are deleted
- **AND** separately stored named provider credentials, named model credentials, model load-balancing credentials, and encrypted records in all other domains remain in the database
- **AND** retained ciphertext remains decryptable using the key version recorded in its envelope as long as that original version stays usable in the vault, while newly encrypted secrets use the new key version

#### Scenario: Cloud deployment refuses key reset

- **GIVEN** a Cloud deployment
- **WHEN** an operator runs `reset-encrypt-key-pair` and confirms the prompt
- **THEN** the command reports that it is only supported for self-hosted installations and leaves all tenants and credentials unchanged
