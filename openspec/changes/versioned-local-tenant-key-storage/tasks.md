# Tasks

## 1. Data Model & Configuration

- [ ] 1.1 Add `TenantEncryptionKey` SQLAlchemy model (`TypeBase`) with `LocalKeyAlgorithmId` and `TenantKeyStatus` `StrEnum`s, `UNIQUE (tenant_id, key_id)`, and cross-DB portable `UNIQUE (active_tenant_id)` constraint, plus Alembic migration.
  - Verification: `make test TARGET_TESTS=./api/tests/unit_tests/models/` and `uv run --project api flask db upgrade` (or migration check).
- [ ] 1.2 Add `LOCAL_KEY_ALGORITHM` to `KeyProviderConfig` in `api/configs/middleware/__init__.py` (defaulting to `legacy-rsa-2048-aes128-eax`) and reject unsupported algorithm values on config load.
  - Verification: `make test TARGET_TESTS=./api/tests/unit_tests/configs/`.

## 2. Algorithm Registry, Envelope & Versioned Local Key Provider

- [ ] 2.1 Implement the `LocalKeyAlgorithm` protocol and registry under `api/libs/key_providers/local/` with `legacy-rsa-2048-aes128-eax`, `rsa-oaep-sha256-aes256-gcm`, and `aes-256-gcm`, plus the `b"DIFY_V2:"` envelope encoder/decoder with AEAD AAD binding (`header + tenant_id`).
  - Verification: unit tests covering round-trip, randomized encryption, tamper detection on header/ciphertext/tag, cross-tenant AAD rejection, and algorithm-mismatch rejection.
- [ ] 2.2 Implement versioned key storage (`privkeys/{tenant_id}/keys/{key_id}.json`), `LocalDecryptContext` lazy batch cache, Redis key/active-key caching with invalidation, and update `RSAKeyProvider` / local key provider to support versioned provisioning, encryption, mixed-version/mixed-algorithm batch decryption, rotation, revocation, and the unmigrated-tenant guard.
  - Verification: `make test TARGET_TESTS=./api/tests/unit_tests/libs/key_providers/` and `make test TARGET_TESTS=./api/tests/unit_tests/core/helper/test_encrypter.py`.
- [ ] 2.3 Update `reset-encrypt-key-pair` in `api/commands/system.py` so self-hosted resets under `local` revoke existing key versions and provision a new active key using the configured algorithm.
  - Verification: `make test TARGET_TESTS=./api/tests/unit_tests/commands/test_system.py`.

## 3. Manual CLI Commands

- [ ] 3.1 Implement `flask migrate-tenant-encryption-keys` (idempotent, `--tenant-id`, `--batch-size`, `--dry-run`, `--skip-storage-check`) in `api/commands/encryption.py` and register in `api/commands/__init__.py` and `api/extensions/ext_commands.py`.
  - Verification: targeted unit tests for fresh migration, idempotent re-run, dry-run, and missing-key handling.
- [ ] 3.2 Implement `flask rotate-tenant-encryption-key` (`--tenant-id` / `--all`, `--algorithm`, `--dry-run`) and `flask revoke-tenant-encryption-key` (`--tenant-id`, `--key-id`, `--delete-file`) in `api/commands/encryption.py`.
  - Verification: targeted unit tests for asymmetric-to-asymmetric rotation, asymmetric-to-symmetric rotation, unmigrated-tenant refusal, active-key revocation refusal, and revocation blocking decryption.
- [ ] 3.3 Implement `flask reencrypt-tenant-credentials` (`--tenant-id` / `--all`, `--domain`, `--batch-size`, `--dry-run`) covering all 13 persisted workspace domains in `openspec/specs/tenant-key-management/spec.md`, skipping already-current ciphertexts and isolating per-record failures.
  - Verification: targeted unit tests covering each domain handler, idempotency, dry-run, and corrupted-record isolation.

## 4. Validation & Style Checks

- [ ] 4.1 Validate OpenSpec change (`openspec validate versioned-local-tenant-key-storage --strict`) and run backend lint, type-check, and targeted unit tests (`make lint`, `make type-check`, `make test TARGET_TESTS=...`).
