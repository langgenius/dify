# Bound RSA public-key reads to a short database session

Status: proposed

Related issue: #45584.

## Context and invariant

The local RSA key provider reads a tenant's public key through Flask-SQLAlchemy's
scoped session. A credential encryption must read only the requested tenant's
committed public key. It must not flush unrelated caller changes or retain a
database connection during encryption, including when encryption fails.

## Decision

Use the configured backend session factory for a separately owned read session.
Copy the public-key string and close that session before calling the existing
RSA implementation. Keep the provider's construction, encryption format, tenant
lookup errors, and decryption/storage paths unchanged. Do not cache the key.

This is an implementation-only lifecycle refactor. The credential-management
OpenSpec contract remains unchanged; it does not introduce a new caller-facing
behavior or a schema migration.

## Verification

Exercise the real provider, SQLite persistence, and RSA encryption/decryption.
Cover tenant isolation, a committed key update, missing tenant/key errors,
unrelated pending caller changes, and connection return on success and failure.
The backend integration suites remain CI-owned.
