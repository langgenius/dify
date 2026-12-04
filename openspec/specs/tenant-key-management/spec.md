# Tenant Key Management and Encryption/Decryption

## Purpose

Define the observable behavior of per-tenant key management and credential encryption/decryption in Dify: how deployments configure a key provider, how tenant keys are provisioned and rotated, how secrets are encrypted, decrypted, and masked, what persisted workspace data is encrypted under a tenant's key (as the inventory for key migration), and how self-hosted key resets behave. Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Configure the tenant key provider

The system SHALL select its tenant key provider from the deployment's key-provider setting (`local` by default, or `azure-keyvault`), rejecting any unsupported provider type. When `azure-keyvault` is selected, a vault URL SHALL be required, the default key size SHALL be 2048 bits, and an optional automatic rotation interval SHALL be at least 7 days (with an empty value treated as unset).

#### Scenario: Default provider is local

- **GIVEN** no key-provider setting is specified
- **WHEN** the application initializes
- **THEN** it uses the `local` key provider

#### Scenario: Unsupported key provider is rejected

- **GIVEN** the key-provider setting is an unsupported value such as `aws-kms`
- **WHEN** the application resolves the key provider
- **THEN** it fails with a configuration error

#### Scenario: Azure Key Vault requires a vault URL and valid rotation interval

- **GIVEN** the key-provider setting is `azure-keyvault`
- **WHEN** the vault URL is missing or empty
- **THEN** initializing the key provider fails with an error
- **AND** if a rotation interval is configured, a blank string is treated as unset while a value below 7 days is rejected

### Requirement: Provision a key for each tenant

When a workspace (tenant) is provisioned or its key is reset, the system SHALL allocate a dedicated encryption key for that tenant and store the resulting public key or key reference on the tenant record. Under `local`, it SHALL generate a 2048-bit RSA key pair and store the private key in the configured storage backend. Under `azure-keyvault`, it SHALL create a tenant-scoped RSA key in the vault with an optional non-expiring rotation policy.

#### Scenario: Local tenant key provisioning

- **GIVEN** the `local` key provider is active
- **WHEN** a new tenant is provisioned
- **THEN** a per-tenant 2048-bit RSA key pair is generated, its private key is saved in the configured storage backend, and its public key is stored on the tenant record

#### Scenario: Azure Key Vault tenant key provisioning with rotation

- **GIVEN** the `azure-keyvault` key provider is active with a 90-day rotation interval
- **WHEN** a new tenant is provisioned
- **THEN** a tenant-scoped RSA key is created in Azure Key Vault with a 90-day rotation policy and no version expiration, and the key reference is stored on the tenant record

#### Scenario: Azure Key Vault tenant key provisioning without rotation

- **GIVEN** the `azure-keyvault` key provider is active with no rotation interval configured
- **WHEN** a new tenant is provisioned
- **THEN** a tenant-scoped RSA key is created in Azure Key Vault without configuring an automatic rotation policy

### Requirement: Encrypt and decrypt tenant secrets

The system SHALL encrypt plaintext secrets for a tenant into non-deterministic ciphertext supporting arbitrary-length UTF-8 strings (including empty strings and special characters), and SHALL recover the exact original plaintext when decrypting for that same tenant. Batch decryption for a tenant SHALL reuse the tenant's key context across items in the batch. Cross-tenant decryption, tampered ciphertext, malformed ciphertext, or a missing tenant/key SHALL fail with an error.

#### Scenario: Randomized encryption and arbitrary-length round-trip

- **GIVEN** a tenant with a provisioned encryption key
- **WHEN** the same secret (including strings longer than a single RSA block, empty strings, or strings with null bytes, newlines, or Unicode emoji) is encrypted multiple times
- **THEN** each encryption produces a distinct ciphertext, and decrypting each returns the exact original string

#### Scenario: Batch decryption reuses tenant key context

- **GIVEN** multiple encrypted secrets belonging to the same tenant
- **WHEN** the system batch-decrypts them
- **THEN** it resolves the tenant's decryption key context once and returns all decrypted plaintexts in order

#### Scenario: Cross-tenant isolation and tamper detection

- **GIVEN** a secret encrypted for tenant A
- **WHEN** decryption is attempted under tenant B's key, or after altering any byte of the ciphertext or authentication tag
- **THEN** decryption fails with an error and does not return partial or corrupted plaintext

#### Scenario: Missing tenant, missing key, or invalid encoding

- **GIVEN** a nonexistent tenant, a tenant without a provisioned key reference, a missing private key in storage, or invalid base64 ciphertext
- **WHEN** encryption or decryption is attempted
- **THEN** the operation fails with an error

### Requirement: Preserve decryption across key rotation and legacy formats

Under `azure-keyvault`, new encryptions SHALL use the latest key version while existing ciphertexts SHALL remain decryptable after automatic or manual key rotation by resolving the key version that originally encrypted each ciphertext. If a referenced key version is unavailable or disabled in the vault, decryption of that secret SHALL fail cleanly with an error. Under `local`, decryption SHALL continue to accept legacy non-hybrid ciphertexts alongside current hybrid ciphertexts.

#### Scenario: Pre-rotation secrets remain readable after Azure Key Vault rotation

- **GIVEN** a secret encrypted under key version `v1` in Azure Key Vault
- **WHEN** the tenant's key rotates to a new current version `v2`
- **THEN** new secrets are encrypted under `v2`, while the `v1` secret still decrypts to its original plaintext

#### Scenario: Unavailable key version or malformed envelope fails cleanly

- **GIVEN** the `azure-keyvault` key provider is active
- **WHEN** decryption encounters a truncated or unsupported ciphertext envelope, or a key version that has been disabled or deleted in the vault
- **THEN** decryption fails with an error

#### Scenario: Legacy local ciphertext remains decryptable

- **GIVEN** the `local` key provider is active and a secret was encrypted in the legacy direct-RSA format
- **WHEN** the system decrypts that secret
- **THEN** it recovers the original plaintext

### Requirement: Scope of tenant-encrypted data

Every secret encrypted under a tenant's key SHALL be bound to a single owning tenant across all persisted workspace domains: model providers and load balancing, tools and MCP providers, trigger subscriptions and OAuth clients, data sources and website crawlers, workflow secret environment variables, API-based extensions, app tracing configurations, file-scan providers, end-user connections, external agents, human-input channels/forms, and plugin integration secrets.

#### Scenario: Inventory of tenant-encrypted workspace domains

- **GIVEN** a workspace with configured integrations and secrets
- **THEN** the following persisted data is encrypted under that workspace's tenant key:
  - Model provider credentials, per-model credentials, and model load-balancing credentials
  - Built-in/plugin tool provider credentials, custom API tool credentials, and MCP tool provider credentials and server URLs
  - Trigger subscription credentials and custom trigger OAuth client secrets
  - Data source OAuth/API-key bindings and website crawler API keys
  - Secret-typed workflow environment variables
  - API-based extension API keys (used by external data tools, API moderation, and extensions)
  - App tracing provider secret fields
  - Workspace file-scan provider credentials
  - Per-end-user connection credentials
  - External agent secrets
  - Human-input email channel credentials, IM channel/bot credentials, and form initiator/protected tokens
  - Plugin integration secrets

### Requirement: Mask sensitive secrets for display

When returning configured secrets for display, the system SHALL obfuscate secret values rather than exposing plaintext: empty strings SHALL remain empty, secrets of 8 characters or fewer SHALL be replaced with a fixed 20-character mask, and longer secrets SHALL preserve only the first 6 and last 2 characters separated by 12 mask characters. Secret-scoped credential masking SHALL mask only fields declared as secret inputs without mutating the input data.

#### Scenario: Secret obfuscation length rules

- **GIVEN** secrets `""`, `"12345678"`, and `"123456789abcdef"`
- **WHEN** each secret is obfuscated for display
- **THEN** they render as `""`, `"********************"`, and `"123456************ef"` respectively

#### Scenario: Secret-scoped credential masking preserves non-secret fields

- **GIVEN** a credential object with a secret-input field and a non-secret field
- **WHEN** the system masks credentials for display
- **THEN** only the secret-input field is masked in the returned copy, the non-secret field is unchanged, and the original object is not mutated

### Requirement: Reset tenant encryption keys in self-hosted deployments

The `reset-encrypt-key-pair` CLI command SHALL be permitted only in self-hosted deployments and SHALL refuse execution in Cloud deployments without modifying any data. In self-hosted deployments, after user confirmation, it SHALL regenerate the encryption key for every tenant and purge stale encrypted custom model provider, model, and built-in/API/MCP tool provider records for each tenant.

#### Scenario: Self-hosted key reset regenerates keys and purges provider credentials

- **GIVEN** a self-hosted deployment with existing tenants and encrypted model or tool provider credentials
- **WHEN** an operator runs `reset-encrypt-key-pair` and confirms the prompt
- **THEN** each tenant receives a newly provisioned key reference and its custom model provider, model, and built-in/API/MCP tool provider records are deleted

#### Scenario: Cloud deployment refuses key reset

- **GIVEN** a Cloud deployment
- **WHEN** an operator runs `reset-encrypt-key-pair` and confirms the prompt
- **THEN** the command reports that it is only supported for self-hosted installations and leaves all tenants and credentials unchanged
