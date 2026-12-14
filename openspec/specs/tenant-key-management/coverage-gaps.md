# Coverage gaps: Tenant key management

New or changed scenarios are proposed behavior and are not yet verified. Existing scenarios are listed where no test references them under the OpenSpec coverage convention.

| Scenario | Status | Note |
| --- | --- | --- |
| Default provider is local | untested | Pending implementation and a referencing test. |
| Unsupported key provider is rejected | untested | No test references this scenario. |
| Unsupported local encryption algorithm is rejected | untested | Pending implementation and a referencing test. |
| Azure Key Vault requires a vault URL | untested | No test references this scenario. |
| Non-legacy local algorithm requires prior tenant key migration | untested | Pending implementation and a referencing test. |
| Changing the default does not rotate existing keys | untested | Pending implementation and a referencing test. |
| Local tenant key provisioning | untested | Pending implementation and a referencing test. |
| Local tenant key provisioning with a non-legacy algorithm | untested | Pending implementation and a referencing test. |
| Azure Key Vault tenant key provisioning | untested | No test references this scenario. |
| Randomized encryption and arbitrary-length round-trip | untested | Pending implementation and a referencing test. |
| Batch decryption returns secrets in order | untested | No test references this scenario. |
| Batch decryption handles mixed key versions and algorithms | untested | Pending implementation and a referencing test. |
| Cross-tenant isolation and tamper detection | untested | Pending implementation and a referencing test. |
| Encryption fails when tenant or encryption key is unavailable | untested | Pending implementation and a referencing test. |
| Local encryption succeeds without private key | untested | Pending implementation and a referencing test. |
| Decryption fails on unavailable key or invalid ciphertext | untested | Pending implementation and a referencing test. |
| Decryption fails on revoked key or algorithm mismatch | untested | Pending implementation and a referencing test. |
| Legacy local ciphertext remains decryptable | untested | Pending implementation and a referencing test. |
| Inventory of tenant-encrypted workspace domains | untested | No test references this scenario. |
| Self-hosted key reset under local provider | untested | Pending implementation and a referencing test. |
| Self-hosted key reset under Azure Key Vault | untested | No test references this scenario. |
| Cloud deployment refuses key reset | untested | No test references this scenario. |
| Migrate existing legacy tenants | untested | Pending implementation and a referencing test. |
| Migration command is idempotent | untested | Pending implementation and a referencing test. |
| Dry-run migration makes no changes | untested | Pending implementation and a referencing test. |
| Rotate a tenant from legacy RSA to a different algorithm | untested | Pending implementation and a referencing test. |
| Rotate multiple times across different algorithms | untested | Pending implementation and a referencing test. |
| Rotation refuses unmigrated tenants | untested | Pending implementation and a referencing test. |
| Failed rotation leaves the previous key active | untested | Pending implementation and a referencing test. |
| Re-encrypt rotated tenant credentials across workspace domains | untested | Pending implementation and a referencing test. |
| Dry-run re-encryption leaves stored ciphertexts unchanged | untested | Pending implementation and a referencing test. |
| Re-encryption isolates per-record failures | untested | Pending implementation and a referencing test. |
| Revoke a decrypt-only key version after re-encryption | untested | Pending implementation and a referencing test. |
| Revocation refuses to revoke an active key version | untested | Pending implementation and a referencing test. |
| Revoke with key material deletion | untested | Pending implementation and a referencing test. |
