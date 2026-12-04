# Tenant Key Management and Encryption/Decryption

## Purpose

Define how Dify provisions per-tenant encryption keys and encrypts, decrypts, batches, masks, and resets tenant credentials (such as LLM and tool provider secrets). Covers key provider selection and configuration (`local` RSA and `azure-keyvault`), hybrid AES-EAX envelope formats, reusable decoding contexts, error handling, and the self-hosted key-reset CLI. Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Select and configure a tenant key provider

The system SHALL select the active `BaseKeyProvider` from `KEY_PROVIDER_TYPE` (defaulting to `"local"`, accepting `"local"` or `"azure-keyvault"`, and raising `ValueError` otherwise). For `"azure-keyvault"`, `AZURE_KEYVAULT_VAULT_URL` SHALL be required, `AZURE_KEYVAULT_KEY_SIZE` SHALL default to `2048`, and `AZURE_KEYVAULT_ROTATION_INTERVAL_DAYS` SHALL default to `None` (normalizing blank strings to `None`) and be `>= 7` when set.

#### Scenario: Default provider is local

- **GIVEN** `KEY_PROVIDER_TYPE` is not explicitly configured
- **WHEN** the key provider manager initializes
- **THEN** `KEY_PROVIDER_TYPE` defaults to `"local"` and the active provider is `RSAKeyProvider`

#### Scenario: Unsupported key provider type is rejected

- **GIVEN** `KEY_PROVIDER_TYPE` is set to an unknown value such as `"aws-kms"`
- **WHEN** `KeyProviderManager.get_provider_factory` resolves the provider
- **THEN** it raises `ValueError`

#### Scenario: Azure Key Vault requires a vault URL

- **GIVEN** `KEY_PROVIDER_TYPE` is `"azure-keyvault"` and `AZURE_KEYVAULT_VAULT_URL` is `None` or empty
- **WHEN** `AzureKeyVaultKeyProvider` is instantiated
- **THEN** it raises `ValueError` stating that `AZURE_KEYVAULT_VAULT_URL` must be configured

#### Scenario: Azure Key Vault rotation interval validation

- **GIVEN** `AzureKeyVaultConfig` is parsed from environment settings
- **WHEN** `AZURE_KEYVAULT_ROTATION_INTERVAL_DAYS` is `""` or whitespace
- **THEN** it normalizes to `None`
- **AND** a value less than `7` (e.g., `6`) fails settings validation

### Requirement: Provision per-tenant encryption keys

`generate_key_pair(tenant_id)` SHALL provision a key for `tenant_id` via the active provider and return an opaque reference for `Tenant.encrypt_public_key`. Under `"local"`, it SHALL generate a 2048-bit RSA key pair, save the private PEM to `privkeys/{tenant_id}/private.pem` in `STORAGE_TYPE`, and return the public PEM string. Under `"azure-keyvault"`, it SHALL create RSA key `dify-tenant-{tenant_id}` (with optional non-expiring rotation policy) and return its name.

#### Scenario: Provision local RSA key pair for a new tenant

- **GIVEN** `KEY_PROVIDER_TYPE` is `"local"`
- **WHEN** `generate_key_pair("tenant-1")` is called
- **THEN** a 2048-bit RSA private key PEM is saved to `privkeys/tenant-1/private.pem` via `storage.save`
- **AND** the returned value is the PEM-encoded RSA public key string

#### Scenario: Provision Azure Key Vault key with automatic rotation and no expiry

- **GIVEN** `KEY_PROVIDER_TYPE` is `"azure-keyvault"` and `AZURE_KEYVAULT_ROTATION_INTERVAL_DAYS` is `90`
- **WHEN** `generate_key_pair("tenant-1")` is called
- **THEN** an RSA key named `dify-tenant-tenant-1` is created in the vault with size `AZURE_KEYVAULT_KEY_SIZE`
- **AND** its rotation policy configures a `rotate` action with `time_after_create="P90D"` and no `expires_in`
- **AND** the returned reference is `"dify-tenant-tenant-1"`

#### Scenario: Provision Azure Key Vault key without rotation policy

- **GIVEN** `KEY_PROVIDER_TYPE` is `"azure-keyvault"` and `AZURE_KEYVAULT_ROTATION_INTERVAL_DAYS` is `None`
- **WHEN** `generate_key_pair("tenant-1")` is called
- **THEN** the key `dify-tenant-tenant-1` is created and `update_key_rotation_policy` is not called

### Requirement: Encrypt tenant credentials with hybrid envelope encryption

`encrypt_token(tenant_id, token)` SHALL return a base64-encoded UTF-8 string of the provider's ciphertext, while `TenantBoundCredentialCipher.encrypt` SHALL return raw `bytes`. Each encryption SHALL use a fresh random 16-byte AES-128 key in `AES.MODE_EAX` and wrap the key with the tenant's RSA key (RSA-OAEP SHA-1 under `"local"`, `rsa_oaep_256` against the latest key version under `"azure-keyvault"`), prefixed with `b"HYBRID:"`.

#### Scenario: Encrypt long and special-character tokens with randomized output

- **GIVEN** a tenant with a provisioned key
- **WHEN** `encrypt_token` is called multiple times with a 300-character string (exceeding 2048-bit RSA-OAEP direct payload limits) or strings containing null bytes, newlines, or Unicode emoji
- **THEN** each call succeeds, returns a valid base64 string, and produces distinct ciphertexts across calls

#### Scenario: Local hybrid envelope layout and tenant validation

- **GIVEN** `KEY_PROVIDER_TYPE` is `"local"`
- **WHEN** `encrypt_token("tenant-1", "secret")` is called
- **THEN** the raw payload is `b"HYBRID:" + enc_aes_key + nonce (16B) + tag (16B) + ciphertext`
- **AND** if `"tenant-1"` does not exist or has `encrypt_public_key=None`, `ValueError` is raised

#### Scenario: Azure Key Vault envelope layout and missing version check

- **GIVEN** `KEY_PROVIDER_TYPE` is `"azure-keyvault"`
- **WHEN** `encrypt_token("tenant-1", "secret")` is called
- **THEN** the provider resolves the latest key version by `created_on` (raising `ValueError` if none exist)
- **AND** outputs `b"HYBRID:" + version (1B = 1) + metadata_len (2B BE) + metadata (JSON {"key_version", "wrap_alg"}) + wrapped_key_len (2B BE) + wrapped_key + nonce (16B) + tag (16B) + ciphertext`

### Requirement: Decrypt tenant credentials and support reusable decoding contexts

`decrypt_token(tenant_id, token)` SHALL base64-decode `token` (raising `binascii.Error` on invalid base64) and return the UTF-8 plaintext. `get_decrypt_decoding(tenant_id)` SHALL return a reusable decoding context for `decrypt_token_with_decoding` and `batch_decrypt_token`. Tampered ciphertext, malformed envelopes, or cross-tenant decryption SHALL raise `ValueError`.

#### Scenario: Batch decryption reuses a single decoding context

- **GIVEN** a list of encrypted tokens for `"tenant-1"`
- **WHEN** `batch_decrypt_token("tenant-1", tokens)` is called
- **THEN** `get_decrypt_decoding("tenant-1")` is invoked once and all tokens are decrypted in order using that context

#### Scenario: Local private key caching, missing key, and legacy compatibility

- **GIVEN** `KEY_PROVIDER_TYPE` is `"local"`
- **WHEN** `get_decrypt_decoding("tenant-1")` is called
- **THEN** it checks Redis (`tenant_privkey:{sha3_256(filepath)}`, TTL 120s) before `storage.load("privkeys/tenant-1/private.pem")`, raising `PrivkeyNotFoundError` on `FileNotFoundError`
- **AND** decryption accepts both `HYBRID:` envelopes and legacy raw RSA-OAEP ciphertexts

#### Scenario: Cross-tenant decryption and tampered ciphertext are rejected

- **GIVEN** a token encrypted for `"tenant-1"`
- **WHEN** it is decrypted under `"tenant-2"`'s key, or when a byte in the AES-EAX ciphertext or tag is flipped and decrypted under `"tenant-1"`
- **THEN** `ValueError` is raised (such as `"Incorrect decryption"` or `"MAC check failed"`)

#### Scenario: Azure Key Vault decrypts pre-rotation token via pinned key version

- **GIVEN** a token encrypted under Azure Key Vault key version `"v1"` before the key rotated to `"v2"`
- **WHEN** `decrypt_token("tenant-1", token)` is called after rotation
- **THEN** the provider unwraps the AES key using `key_version` (`"v1"`) and `wrap_alg` (defaulting to `rsa_oaep_256`) from the envelope metadata and returns the original plaintext

#### Scenario: Malformed Azure Key Vault envelope or Azure SDK error raises ValueError

- **GIVEN** `KEY_PROVIDER_TYPE` is `"azure-keyvault"`
- **WHEN** decryption receives a truncated envelope, an unsupported `envelope_version` (not `1`), a non-`HYBRID:` prefix, or an `AzureError` (e.g., disabled key version)
- **THEN** `ValueError` is raised

### Requirement: Obfuscate and mask sensitive tokens for display

`obfuscated_token(token)` SHALL return `""` for an empty string, `"*" * 20` when `len(token) <= 8`, and `token[:6] + "*" * 12 + token[-2:]` when `len(token) > 8`. `full_mask_token(token_length=20)` SHALL return `"*" * token_length`. `ProviderConfigEncrypter` SHALL encrypt and decrypt only fields declared with `ProviderConfigType.SECRET_INPUT` and SHALL mask only `SECRET_INPUT` fields on a deep copy without mutating the input mapping.

#### Scenario: Token obfuscation boundary lengths

- **GIVEN** tokens `""`, `"12345678"`, and `"123456789abcdef"`
- **WHEN** `obfuscated_token` is called on each
- **THEN** it returns `""`, `"*" * 20`, and `"123456" + "*" * 12 + "ef"` respectively

#### Scenario: ProviderConfigEncrypter scopes operations to SECRET_INPUT fields

- **GIVEN** a provider config containing a `SECRET_INPUT` field `"api_key"` and a non-secret field `"endpoint"`
- **WHEN** `ProviderConfigEncrypter.encrypt` or `mask_credentials` is called on a credential dictionary
- **THEN** only `"api_key"` is encrypted or masked in the returned copy, `"endpoint"` is preserved unchanged, and the original dictionary is not mutated

### Requirement: Reset tenant encryption keys in self-hosted installations

The `reset-encrypt-key-pair` CLI command SHALL run only when `DEPLOYMENT_EDITION` is not `DeploymentEdition.CLOUD` (printing an error and exiting otherwise). In `SELF_HOSTED` edition, after confirmation, it SHALL regenerate `Tenant.encrypt_public_key` for every tenant and purge that tenant's encrypted custom `Provider`, `ProviderModel`, `BuiltinToolProvider`, `ApiToolProvider`, and `MCPToolProvider` records.

#### Scenario: Self-hosted reset regenerates keys and purges stale credentials

- **GIVEN** a `SELF_HOSTED` deployment with existing tenants and encrypted custom model/tool provider records
- **WHEN** `flask reset-encrypt-key-pair` is executed and confirmed
- **THEN** each tenant's `encrypt_public_key` is replaced with a newly generated key reference
- **AND** all custom `Provider`, `ProviderModel`, `BuiltinToolProvider`, `ApiToolProvider`, and `MCPToolProvider` rows for each tenant are deleted

#### Scenario: Cloud edition refuses key pair reset

- **GIVEN** `DEPLOYMENT_EDITION` is `DeploymentEdition.CLOUD`
- **WHEN** `flask reset-encrypt-key-pair` is executed and confirmed
- **THEN** it reports that the command is only for `SELF_HOSTED` installations and leaves all tenants and provider records untouched
