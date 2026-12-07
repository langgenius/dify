# Design

## Context

Dify's `local` key provider (`api/libs/key_providers/rsa_key_provider.py` + `api/libs/rsa.py`) currently stores one RSA-2048 private key per tenant at `privkeys/{tenant_id}/private.pem` in `STORAGE_TYPE` and caches it in Redis for 120s. Ciphertexts are either legacy raw RSA or `b"HYBRID:" + enc_aes_key(256B) + nonce(16B) + tag(16B) + ciphertext` (AES-128-EAX), carrying no key ID or algorithm identifier. Meanwhile, `AzureKeyVaultKeyProvider` already supports key rotation via a self-describing ciphertext envelope with `key_version` and `wrap_alg`.

To enable non-destructive key rotation and algorithm agility (including asymmetric-to-symmetric and asymmetric-to-asymmetric rotation) for `local` deployments, we need versioned key storage, a versioned metadata table, a self-describing ciphertext envelope, an algorithm registry, and manual operational CLI commands.

## Goals / Non-Goals

**Goals:**
- Store multiple immutable key versions per tenant under `privkeys/{tenant_id}/` while leaving legacy `private.pem` intact.
- Track key versions, algorithms, optional public keys, and lifecycle states (`active`, `decrypt_only`, `revoked`) in PostgreSQL/MySQL without ever storing private or symmetric key material in the database.
- Support multiple algorithms (v1: `legacy-rsa-2048-aes128-eax`, `rsa-oaep-sha256-aes256-gcm`, `aes-256-gcm`) behind an extensible registry.
- Preserve `BaseKeyProvider` and `core.helper.encrypter` call signatures, including single-pass batch decryption across mixed versions/algorithms.
- Provide manual, idempotent CLI commands for legacy migration, rotation, credential re-encryption across all 13 workspace domains, and key revocation.
- Enforce a safe rollout: existing deployments must run legacy key migration before switching `LOCAL_KEY_ALGORITHM` away from legacy.

**Non-Goals:**
- Automatic/scheduled rotation or background Celery re-encryption workers.
- External KMS master-key wrapping of local key files (schema reserves `schema_version` for future evolution).
- Modifying `AzureKeyVaultKeyProvider` or its envelope format.

## Decisions

### 1. Database Metadata Table (`tenant_encryption_keys`) + Immutable Object Storage

Store key metadata in a new SQLAlchemy model `TenantEncryptionKey` (inheriting from `models.base.TypeBase`) and secret/private key material exclusively in `STORAGE_TYPE`:

- Columns: `id` (`StringUUID` PK), `tenant_id` (`StringUUID`, not null), `key_id` (`String(64)`, not null), `algorithm` (`EnumText(LocalKeyAlgorithmId, length=64)`, not null), `public_key` (`LongText`, nullable), `status` (`EnumText(TenantKeyStatus, length=32)`, not null), `active_tenant_id` (`StringUUID`, nullable), `created_at`, `rotated_at`, `revoked_at`.
- Constraints (cross-DB portable across PostgreSQL, MySQL, OceanBase, SeekDB — avoiding PostgreSQL-only partial indexes):
  - `UNIQUE (tenant_id, key_id)` (also serves leftmost-prefix lookups by `tenant_id`).
  - `UNIQUE (active_tenant_id)`: set `active_tenant_id = tenant_id` iff `status == active`, else `NULL`. Standard SQL allows multiple `NULL`s while guaranteeing at most one active key per tenant atomically across both PostgreSQL and MySQL.
- Storage layout under `privkeys/` (preserving existing `api/commands/storage.py` migration prefix):
  - `privkeys/{tenant_id}/private.pem` — legacy key (`key_id = "legacy"`), never overwritten by rotation.
  - `privkeys/{tenant_id}/keys/{key_id}.json` — immutable JSON artifact (`schema_version = 1`, `key_id`, `tenant_id`, `algorithm`, `key_type`, `created_at`, `material`).

**Alternatives considered:**
- *Storage-only `current.json` manifest*: Rejected because `BaseStorage` does not provide atomic compare-and-swap across all 12+ backends, making concurrent rotations racy and losing transactional status/revocation enforcement.
- *PostgreSQL partial unique index (`WHERE status = 'active'`)*: Rejected per `docs/BACKEND_DATABASE_SCHEMA.md` cross-DB portability rules (MySQL/OceanBase compatibility).

### 2. Distinct Ciphertext Envelope Prefix (`b"DIFY_V2:"`) with AEAD AAD

New versioned ciphertexts use:
```text
b"DIFY_V2:" (8B)
  + envelope_version (1B, 0x01)
  + header_len (2B, big-endian)
  + header (UTF-8 JSON: {"kid": "<key_id>", "alg": "<algorithm_id>"})
  + payload (algorithm-specific bytes)
```

All v2 AEAD ciphers bind `b"DIFY_V2:" + version + header_len + header + tenant_id.encode()` as Associated Authenticated Data (AAD). Decryption validates `header["alg"] == key_record.algorithm`, `stored_key["tenant_id"] == tenant_id`, and `key_record.status != revoked`.

**Alternatives considered:**
- *Reusing `b"HYBRID:"` prefix*: Rejected because legacy `HYBRID:` is immediately followed by 256 random RSA ciphertext bytes, giving a 1/256 false-positive collision rate with an envelope version byte (`0x01`).

### 3. Algorithm Registry & Strategy Pattern

Define `LocalKeyAlgorithmId(StrEnum)` and a `LocalKeyAlgorithm` protocol under `api/libs/key_providers/local/` (keeping `.importlinter`'s `no-direct-rsa-imports` boundary intact):
- `legacy-rsa-2048-aes128-eax`: wraps existing `libs.rsa` logic; emits legacy `HYBRID:` format when active so pre-rotation tenants remain 100% compatible.
- `rsa-oaep-sha256-aes256-gcm`: RSA-2048+ OAEP(SHA-256) wrapping a 256-bit DEK + AES-256-GCM; `requires_secret_key_for_encrypt = False`.
- `aes-256-gcm`: direct 256-bit symmetric AES-256-GCM (12B nonce + 16B tag + ciphertext); `requires_secret_key_for_encrypt = True`.

`Tenant.encrypt_public_key` compatibility:
- Asymmetric active keys continue syncing their PEM public key into `Tenant.encrypt_public_key`.
- Symmetric active keys write the opaque `key_id` (or `None`) into `Tenant.encrypt_public_key` — never secret key material — preserving safety of `POST /inner/api/enterprise/workspace/ownerless`.

### 4. Lazy Multi-Key `LocalDecryptContext` & Caching

`get_decrypt_decoding(tenant_id)` returns a lightweight `LocalDecryptContext(tenant_id)` holding a per-batch `dict[str, LoadedKey]`. On each `decrypt_with_decoding(ciphertext, ctx)`:
1. Dispatch by prefix (`b"DIFY_V2:"` -> `kid` from header; `b"HYBRID:"` or raw RSA -> `kid = "legacy"`).
2. Resolve key from `ctx` -> Redis (`tenant_key:{tenant_id}:{kid}`, 120s TTL) -> `storage.load_once(...)`, checking metadata status (cached briefly or invalidated on revocation).
3. Decrypt using the registered algorithm handler.

Because versioned key files are immutable and keyed by `kid`, rotating a key cannot cause stale-key cache collisions. Active key metadata for encryption is cached separately under `tenant_active_key:{tenant_id}` (short TTL) and explicitly invalidated on rotation/reset/revocation.

### 5. Migration Precondition & Manual Operational Commands

Add `LOCAL_KEY_ALGORITHM` to `KeyProviderConfig` (default: `legacy-rsa-2048-aes128-eax`).

New CLI command module `api/commands/encryption.py` (registered in `api/commands/__init__.py` and `api/extensions/ext_commands.py`):
1. `migrate-tenant-encryption-keys`: Backfills `tenant_encryption_keys` for tenants lacking a row using legacy global config (`key_id="legacy"`, `algorithm=legacy-rsa-2048-aes128-eax`, `public_key=tenant.encrypt_public_key`, `status=active`, `active_tenant_id=tenant.id`). Supports `--tenant-id`, `--batch-size`, `--dry-run`, `--skip-storage-check`.
2. `rotate-tenant-encryption-key`: Refuses unmigrated tenants. Writes `keys/{new_kid}.json` to storage first (fail-safe orphan if DB fails), then atomically updates DB (`old.status = decrypt_only`, `old.active_tenant_id = None`, `old.rotated_at = now`, inserts new `active` row, updates `Tenant.encrypt_public_key`) and invalidates `tenant_active_key:{tenant_id}`. Supports `--tenant-id` / `--all`, `--algorithm`, `--dry-run`.
3. `reencrypt-tenant-credentials`: Walks the 13 workspace domains documented in `openspec/specs/tenant-key-management/spec.md` via a domain-handler registry. Inspects each ciphertext's `kid` (or legacy format), skips those already on the tenant's active `kid`, decrypts and re-encrypts the rest in batches, isolates per-record failures, and prints a per-domain summary. Supports `--tenant-id` / `--all`, `--domain`, `--batch-size`, `--dry-run`.
4. `revoke-tenant-encryption-key`: Refuses to revoke an `active` key; sets `status = revoked`, `revoked_at = now`, deletes Redis cache `tenant_key:{tenant_id}:{kid}`, and optionally deletes the storage object (`--delete-file`).

**Migration guard**: When `LOCAL_KEY_ALGORITHM != legacy-rsa-2048-aes128-eax`, if an existing tenant has `Tenant.encrypt_public_key` set but no `tenant_encryption_keys` row, fail fast with an error directing the operator to run `flask migrate-tenant-encryption-keys`.

## Risks / Trade-offs

- **Re-encryption domain drift**: New tenant-encrypted columns added later could be missed by `reencrypt-tenant-credentials`. *Mitigation*: centralize the 13 domain handlers in a single re-encryption registry covered by unit tests and cross-referenced with `openspec/specs/tenant-key-management/spec.md`.
- **Redis cache TTL on revocation**: If another instance holds a cached key, explicit `redis_client.delete(...)` on revocation immediately evicts it from shared Redis; per-request `LocalDecryptContext` lives only for a single request/batch.
- **Symmetric key encryption depends on storage availability**: Unlike asymmetric keys (which encrypt using DB `public_key`), symmetric keys require reading the secret key from Redis/storage during encryption. Documented explicitly in the spec delta.
- **Orphan key files on failed rotation DB commit**: Writing the immutable key file before DB commit may leave an unreferenced `keys/{kid}.json` if the DB transaction rolls back. It is harmless (never referenced by metadata or ciphertext) and can be cleaned up safely.
