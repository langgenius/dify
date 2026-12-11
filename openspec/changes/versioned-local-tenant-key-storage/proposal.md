# Proposal

## Why

The `local` tenant key provider currently stores a single private key per tenant at a fixed storage location and produces ciphertext without a key version or algorithm identifier. Because multiple keys cannot coexist for a tenant, rotating a tenant's encryption key overwrites the only private key and makes existing encrypted credentials undecryptable—forcing destructive resets via `reset-encrypt-key-pair` and preventing migration from legacy RSA-2048 (OAEP-SHA1 + AES-128-EAX) to stronger or faster algorithms (such as RSA-OAEP-SHA256 + AES-256-GCM or symmetric AES-256-GCM).

## What Changes

- Introduce versioned local tenant key storage backed by a per-tenant key metadata table (recording key version, algorithm, optional public key, and lifecycle status) while keeping all private and symmetric key material outside the database.
- Introduce a self-describing versioned ciphertext envelope for the `local` provider that embeds the key version and algorithm identifier, while preserving full read compatibility with legacy raw RSA and legacy `HYBRID:` ciphertexts.
- Add algorithm agility to the `local` key provider with a global default algorithm configuration (`legacy-rsa-2048-aes128-eax` by default; `rsa-oaep-sha256-aes256-gcm` and `aes-256-gcm` in v1) so tenants can rotate keys across both asymmetric and symmetric algorithms.
- Add manual CLI commands for:
  - Migrating existing tenants' legacy keys into the versioned metadata store using the legacy global configuration as initial data (required before changing the global default algorithm).
  - Non-destructive key rotation (optionally targeting a different algorithm).
  - Re-encrypting persisted tenant credentials across all workspace domains onto the tenant's active key version.
  - Revoking and optionally deleting non-active (`decrypt_only`) key versions after re-encryption.
- Out of scope: automatic/scheduled background key rotation or re-encryption workers, changes to `azure-keyvault`, and external KMS master-key wrapping of local keys.

## Capabilities

### New Capabilities

- None.

### Modified Capabilities

- `tenant-key-management`: Adds local encryption algorithm configuration with a pre-migration guard, versioned local key provisioning and mixed-version/mixed-algorithm decryption, and manual CLI workflows for legacy key migration, non-destructive rotation, credential re-encryption, and key revocation.

## Impact

- **Existing deployments**: Zero downtime on upgrade while the default local algorithm remains `legacy-rsa-2048-aes128-eax`. Operators MUST run the legacy key migration command before changing the global default local algorithm to a non-legacy algorithm.
- **Database**: Adds a new `tenant_encryption_keys` metadata table via Alembic migration; no private or symmetric key material is stored in the database.
- **Storage**: Preserves existing `privkeys/{tenant_id}/private.pem` untouched for legacy decryption; new versioned keys are written as immutable objects under `privkeys/{tenant_id}/keys/`.
- **Backward compatibility**:
  - Legacy raw RSA and legacy `HYBRID:` ciphertexts remain decryptable until their legacy key is explicitly revoked.
  - Asymmetric local keys continue to support encryption without access to private key storage; symmetric local keys require access to the stored secret key for encryption and never expose secret material through `Tenant.encrypt_public_key` or inner API responses.
  - `reset-encrypt-key-pair` retains its destructive self-hosted reset semantics (revoking prior keys and purging custom provider/model/tool records).
