# Spec Delta

## MODIFIED Requirements

### Requirement: Configure the tenant key provider

The system SHALL select its tenant key provider from config (`local` by default, or `azure-keyvault`), rejecting unsupported providers. Under `azure-keyvault`, a vault URL SHALL be required and the default key size SHALL be 2048 bits. Under `local`, it SHALL select the default encryption algorithm (legacy RSA-2048 + AES-128-EAX by default), reject unsupported algorithms, and require legacy key migration before changing away from the legacy default.

#### Scenario: Default provider is local

- **GIVEN** no key-provider setting is specified
- **WHEN** the application loads its configuration
- **THEN** it selects the `local` key provider with the legacy RSA-2048 + AES-128-EAX algorithm as its default

#### Scenario: Unsupported key provider is rejected

- **GIVEN** the key-provider setting is an unsupported value such as `aws-kms`
- **WHEN** the application loads its configuration
- **THEN** it fails with a configuration error

#### Scenario: Unsupported local encryption algorithm is rejected

- **GIVEN** the `local` key provider is selected and the local-key-algorithm setting is an unsupported value
- **WHEN** the application loads its configuration
- **THEN** it fails with a configuration error

#### Scenario: Azure Key Vault requires a vault URL

- **GIVEN** the key-provider setting is `azure-keyvault`
- **WHEN** the vault URL is missing or empty
- **THEN** initializing the key provider fails with an error

#### Scenario: Non-legacy local algorithm requires prior tenant key migration

- **GIVEN** a deployment using the `local` key provider with existing unmigrated tenants
- **WHEN** the local-key-algorithm setting is changed to a non-legacy algorithm without running legacy key migration first
- **THEN** the system rejects the unmigrated state with an actionable error instructing the operator to run legacy key migration first

### Requirement: Provision a key for each tenant

When a workspace (tenant) is provisioned or its key is reset, the system SHALL allocate a dedicated encryption key for that tenant so it can encrypt and decrypt secrets. Under `local`, it SHALL generate an active versioned key using the configured local algorithm, persist private or secret material outside the database, and record version metadata (and public key only for asymmetric algorithms). Under `azure-keyvault`, it SHALL create a tenant-scoped RSA key in the vault.

#### Scenario: Local tenant key provisioning

- **GIVEN** the `local` key provider is active with the default legacy algorithm
- **WHEN** a new tenant is provisioned
- **THEN** a per-tenant 2048-bit RSA key pair is generated, the private key is persisted outside the database, an active key metadata record is created, and the tenant is ready to encrypt and decrypt secrets

#### Scenario: Local tenant key provisioning with a non-legacy algorithm

- **GIVEN** the `local` key provider is active with a non-legacy default algorithm (such as RSA-OAEP-SHA256 + AES-256-GCM or AES-256-GCM)
- **WHEN** a new tenant is provisioned
- **THEN** a versioned key is generated using the configured algorithm, its private or secret material is persisted outside the database, an active key metadata record is created without storing secret material in the database, and the tenant is ready to encrypt and decrypt secrets

#### Scenario: Azure Key Vault tenant key provisioning

- **GIVEN** the `azure-keyvault` key provider is active
- **WHEN** a new tenant is provisioned
- **THEN** a tenant-scoped RSA key is created in Azure Key Vault and the tenant is ready to encrypt and decrypt secrets

### Requirement: Encrypt and decrypt tenant secrets

The system SHALL encrypt arbitrary-length UTF-8 secrets into non-deterministic ciphertext and recover exact plaintext on decryption (preserving batch order, including mixed key versions and algorithms). Under `local`, encryption SHALL use the tenant's active key (public key for asymmetric; stored secret key for symmetric). Decryption SHALL require valid ciphertext and a usable matching key, failing on cross-tenant, tampered, malformed, mismatched, missing, or revoked input.

#### Scenario: Randomized encryption and arbitrary-length round-trip

- **GIVEN** a tenant with a provisioned encryption key (asymmetric or symmetric)
- **WHEN** the same secret (including strings longer than a single RSA block, empty strings, or strings with null bytes, newlines, or Unicode emoji) is encrypted multiple times
- **THEN** each encryption produces a distinct ciphertext, and decrypting each returns the exact original string

#### Scenario: Batch decryption returns secrets in order

- **GIVEN** multiple encrypted secrets belonging to the same tenant
- **WHEN** the system batch-decrypts them
- **THEN** all decrypted plaintexts are returned in the same order as the input

#### Scenario: Batch decryption handles mixed key versions and algorithms

- **GIVEN** multiple encrypted secrets belonging to the same tenant that were encrypted under different key versions and different algorithms (including legacy and rotated versions)
- **WHEN** the system batch-decrypts them
- **THEN** all decrypted plaintexts are returned in the same order as the input

#### Scenario: Cross-tenant isolation and tamper detection

- **GIVEN** a secret encrypted for tenant A
- **WHEN** decryption is attempted under tenant B's key, or after altering any byte of the envelope header, ciphertext, or authentication tag
- **THEN** decryption fails with an error and does not return partial or corrupted plaintext

#### Scenario: Encryption fails when tenant or encryption key is unavailable

- **GIVEN** under `local`, a nonexistent tenant, a tenant without an active encryption key, or a tenant with an active symmetric key whose secret key material is missing from storage; or under `azure-keyvault`, a tenant whose vault key is missing, disabled, or deleted
- **WHEN** encryption is attempted
- **THEN** encryption fails with an error

#### Scenario: Local encryption succeeds without private key

- **GIVEN** the `local` key provider is active and a tenant's active key uses an asymmetric algorithm whose private key is missing from storage
- **WHEN** encryption is attempted
- **THEN** encryption succeeds using the tenant's active public key

#### Scenario: Decryption fails on unavailable key or invalid ciphertext

- **GIVEN** a missing private or secret key (under `local`), a disabled, deleted, or missing vault key version (under `azure-keyvault`), invalid base64, or a truncated/unsupported ciphertext envelope
- **WHEN** decryption is attempted
- **THEN** decryption fails with an error

#### Scenario: Decryption fails on revoked key or algorithm mismatch

- **GIVEN** under `local`, a ciphertext bound to a revoked key version or a ciphertext whose declared algorithm does not match the stored key's algorithm
- **WHEN** decryption is attempted
- **THEN** decryption fails with an error

### Requirement: Reset tenant encryption keys in self-hosted deployments

The `reset-encrypt-key-pair` CLI command SHALL refuse execution in Cloud deployments without modifying data. In self-hosted deployments, after confirmation, it SHALL provision a new active key per tenant (revoking existing keys under `local`, or creating a new version under `azure-keyvault`) and purge custom model provider, per-model, and built-in/API/MCP tool provider records while leaving separately stored credentials and other domains in place.

#### Scenario: Self-hosted key reset under local provider

- **GIVEN** a self-hosted deployment using the `local` key provider with existing tenants and encrypted credentials
- **WHEN** an operator runs `reset-encrypt-key-pair` and confirms the prompt
- **THEN** each tenant's existing key versions are revoked, each tenant receives a new active local key using the configured algorithm, and its custom model provider configuration, per-model configuration, and built-in/API/MCP tool provider records are deleted
- **AND** separately stored named provider credentials, named model credentials, model load-balancing credentials, and encrypted records in all other domains remain in the database
- **AND** retained ciphertext encrypted under revoked keys fails decryption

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

## ADDED Requirements

### Requirement: Migrate legacy local tenant keys to versioned metadata

Under `local`, the system SHALL provide a manual CLI migration command that registers existing unmigrated tenants' legacy keys in versioned key metadata using the legacy global configuration as initial data, without modifying or deleting existing private key files or stored ciphertexts. The migration SHALL be idempotent and SHALL support dry-run and tenant-scoped execution.

#### Scenario: Migrate existing legacy tenants

- **GIVEN** a deployment using the `local` key provider with existing tenants that have legacy keys and no versioned key metadata
- **WHEN** an operator runs the legacy tenant key migration command
- **THEN** each unmigrated tenant receives an active legacy key metadata record associated with its existing legacy key and public key
- **AND** existing legacy private key files and encrypted credentials remain unchanged and decryptable

#### Scenario: Migration command is idempotent

- **GIVEN** a tenant whose legacy key has already been migrated to versioned key metadata
- **WHEN** an operator runs the legacy tenant key migration command again
- **THEN** the tenant is skipped without creating duplicate records or changing its active key

#### Scenario: Dry-run migration makes no changes

- **GIVEN** unmigrated tenants exist
- **WHEN** an operator runs the legacy tenant key migration command with dry-run enabled
- **THEN** the command reports which tenants would be migrated and leaves all key metadata untouched

### Requirement: Rotate local tenant encryption keys across algorithms

Under `local`, the system SHALL provide a manual CLI rotation command that generates a new active key version for migrated tenants using a specified algorithm or the configured global default. Rotation SHALL demote the previous active key to decrypt-only without deleting its key material or purging credentials, so newly encrypted secrets use the new version while existing secrets remain decryptable.

#### Scenario: Rotate a tenant from legacy RSA to a different algorithm

- **GIVEN** a migrated tenant with secrets encrypted under its active legacy RSA key
- **WHEN** an operator rotates the tenant's key to a different algorithm (such as RSA-OAEP-SHA256 + AES-256-GCM or AES-256-GCM)
- **THEN** a new active key version is provisioned for the tenant and the previous key version becomes decrypt-only
- **AND** newly encrypted secrets use the new key version and algorithm
- **AND** existing secrets encrypted under the previous key remain decryptable without purging any credentials

#### Scenario: Rotate multiple times across different algorithms

- **GIVEN** a tenant rotated from legacy RSA to RSA-OAEP-SHA256 + AES-256-GCM and then to AES-256-GCM
- **WHEN** secrets encrypted under all three key versions are decrypted (individually or in a single batch)
- **THEN** every secret decrypts to its exact original plaintext

#### Scenario: Rotation refuses unmigrated tenants

- **GIVEN** a tenant that has not been migrated to versioned key metadata
- **WHEN** an operator attempts to rotate that tenant's key
- **THEN** rotation fails for that tenant with an actionable error instructing the operator to run legacy key migration first, without modifying keys or credentials

### Requirement: Re-encrypt tenant credentials under the active key

The system SHALL provide a manual CLI re-encryption command that re-encrypts persisted tenant secrets across all tenant-encrypted workspace domains onto each target tenant's current active key version. Re-encryption SHALL skip secrets already encrypted under the active key version, SHALL be idempotent and resumable, SHALL support dry-run and tenant/domain scoping, and SHALL report per-domain counts of scanned, re-encrypted, already-current, and failed records.

#### Scenario: Re-encrypt rotated tenant credentials across workspace domains

- **GIVEN** a tenant whose key has been rotated and that still has credentials encrypted under an older key version
- **WHEN** an operator runs the re-encryption command for that tenant
- **THEN** credentials encrypted under older key versions are decrypted and re-encrypted under the tenant's current active key version
- **AND** credentials already encrypted under the active key version are skipped
- **AND** re-encrypted credentials decrypt to their exact original plaintexts using only the active key version

#### Scenario: Dry-run re-encryption leaves stored ciphertexts unchanged

- **GIVEN** a tenant with credentials encrypted under an older key version
- **WHEN** an operator runs the re-encryption command with dry-run enabled
- **THEN** the command reports the records that would be re-encrypted and does not modify any persisted credentials

#### Scenario: Re-encryption isolates per-record failures

- **GIVEN** a tenant with both valid credentials encrypted under an older key version and a corrupted ciphertext
- **WHEN** an operator runs the re-encryption command
- **THEN** valid credentials are re-encrypted, the corrupted record is counted and reported as failed without aborting the remaining valid records, and the command exits with a non-zero status or explicit failure summary

### Requirement: Revoke and retire non-active local tenant keys

Under `local`, the system SHALL provide a manual CLI revocation command to mark a non-active (`decrypt_only`) key version as revoked so that it can no longer decrypt secrets, with an option to delete its stored key material. The command SHALL refuse to revoke a tenant's currently active key version.

#### Scenario: Revoke a decrypt-only key version after re-encryption

- **GIVEN** a tenant with a decrypt-only older key version and a newer active key version
- **WHEN** an operator revokes the older key version
- **THEN** the older key version is marked revoked and decryption of any ciphertext bound to that version fails with an error
- **AND** encryption and decryption using the active key version continue to succeed

#### Scenario: Revocation refuses to revoke an active key version

- **GIVEN** a tenant's currently active key version
- **WHEN** an operator attempts to revoke that active key version directly
- **THEN** the command refuses the operation and leaves the active key unchanged

#### Scenario: Revoke with key material deletion

- **GIVEN** a decrypt-only key version whose stored key file exists
- **WHEN** an operator revokes that key version with file deletion enabled
- **THEN** the key version is marked revoked and its stored key material is removed
