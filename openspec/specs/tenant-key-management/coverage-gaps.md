# Coverage gaps: Tenant key management

| Scenario                                                               | Status   | Note                                                                                                            |
| ---------------------------------------------------------------------- | -------- | --------------------------------------------------------------------------------------------------------------- |
| Default provider is local                                              | untested | Check the local provider and legacy algorithm selected with both settings omitted.                              |
| Unsupported key provider is rejected                                   | untested | Load an unknown provider and assert startup rejects the configuration.                                          |
| Unsupported local encryption algorithm is rejected                     | untested | Exercise an unsupported local algorithm before any tenant key is created.                                       |
| Azure Key Vault requires a vault URL                                   | partial  | Check an explicitly empty URL as well as an omitted one.                                                        |
| Changing the default does not rotate existing keys                     | untested | Change the deployment default and verify the tenant retains its active version for reads and writes.            |
| Local tenant key provisioning                                          | untested | Verify key size, private material isolation and the initial active version together.                            |
| Local tenant key provisioning with a non-legacy algorithm              | untested | Provision new tenants with each non-legacy algorithm and confirm they can use their keys.                       |
| Azure Key Vault tenant key provisioning                                | partial  | Verify that distinct tenants receive distinct vault keys and that each uses its own key.                        |
| Randomized encryption and arbitrary-length round-trip                  | untested | Check randomized round-trips for empty, long and unusual strings across every supported suite.                  |
| Batch decryption handles mixed key versions and algorithms             | untested | Interleave old and new versions in a batch and verify order and plaintext.                                      |
| Cross-tenant isolation and tamper detection                            | untested | Verify versioned envelopes fail closed after a tenant mismatch or alteration of any protected field.            |
| Encryption fails when tenant or encryption key is unavailable          | untested | Cover missing active versions, missing symmetric material and unusable vault keys.                              |
| Local encryption succeeds without private key                          | untested | Remove private material from an active asymmetric version and verify encryption still succeeds.                 |
| Decryption fails on unavailable key or invalid ciphertext              | untested | Exercise missing keys, invalid encoding and truncated envelopes for each supported format.                      |
| Decryption fails on revoked key or algorithm mismatch                  | untested | Verify rejection of revoked versions and mismatched algorithm metadata.                                         |
| An existing tenant uses its implicit default version without migration | untested | Verify legacy writes continue without migration after an upgrade changes the deployment default.                |
| Legacy local ciphertext remains decryptable                            | untested | Read both legacy formats after rotation while the original key is decrypt-only.                                 |
| Inventory of tenant-encrypted workspace domains                        | untested | Enumerate every listed credential domain, including managed Agent PATs, in a populated workspace.               |
| Self-hosted key reset under local provider                             | untested | Check that local reset revokes all prior versions while retaining the specified credential records.             |
| Self-hosted key reset under Azure Key Vault                            | untested | Verify the reset command preserves reads of retained data and selects the new vault key for writes.             |
| Cloud deployment refuses key reset                                     | partial  | Assert that a refused reset leaves preexisting keys and credential records unchanged.                           |
| Rotate a tenant from legacy RSA to a different algorithm               | untested | Exercise the first rotation directly from implicit default and retain existing credentials.                     |
| Rotate multiple times across different algorithms                      | untested | Read secrets from all three generations individually and in a mixed batch.                                      |
| Failed rotation leaves the previous key active                         | untested | Induce rotation failure and verify the original key remains the sole active version.                            |
| Re-encrypt rotated tenant credentials across workspace domains         | untested | Verify a scoped migration across domains, including already-current credentials and restart after interruption. |
| Re-encrypt an Agent's managed difyctl PAT without replacing it         | untested | Verify the PAT preview and repeat counts, unchanged identity and both Agent execution paths after revocation.   |
| Dry-run re-encryption leaves stored ciphertexts unchanged              | untested | Compare stored secrets and tenant bindings before and after a dry run.                                          |
| Re-encryption isolates per-record failures                             | untested | Verify one unreadable record does not prevent later valid records from migrating.                               |
| Revoke a decrypt-only key version after re-encryption                  | untested | Verify revoked legacy data stays unreadable with the original key material still present.                       |
| Revocation refuses to revoke an active key version                     | untested | Try to revoke the active version and verify continued operation with unchanged state.                           |
| Revoke with key material deletion                                      | untested | Verify optional material deletion removes the selected version and preserves the active key.                    |
