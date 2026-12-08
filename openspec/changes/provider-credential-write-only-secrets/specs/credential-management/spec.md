## ADDED Requirements

### Requirement: Update plugin credential secrets without reading them back

For workspace tool credentials, tool OAuth clients, trigger subscription credentials and drafts, and trigger OAuth clients, Dify SHALL report each secret field as write-only state: whether a value is stored, and a hint of at most the last four characters of that value, given only when the hint and the legacy masked value together reveal at most half of the secret. A request that changes or uses stored credentials MAY carry a secret patch; when it does, the submitted non-secret values SHALL replace the stored non-secret values, a secret absent from the patch SHALL keep its stored value, a patched value SHALL replace it, and an empty patch entry SHALL clear it. Dify SHALL reject a patched request that clears a required secret, leaves a required field empty, places a secret among the non-secret values, or names fields the provider does not declare, and SHALL save nothing in that case. A request without a secret patch SHALL keep the legacy behavior in which a hidden placeholder preserves the stored value.

#### Scenario: Unchanged secret is kept

- **GIVEN** a saved tool credential with a stored API key
- **WHEN** a member saves new non-secret values with a secret patch that omits the API key
- **THEN** the stored API key is kept and the non-secret values are replaced

#### Scenario: Optional secret is cleared

- **GIVEN** a saved credential with an optional stored secret
- **WHEN** a member saves with a patch that clears that secret
- **THEN** the secret is removed and later reads report it as not configured

#### Scenario: Clearing a required secret is rejected

- **WHEN** a member saves with a patch that clears a required secret
- **THEN** the request is rejected with a documented error and the stored credential is unchanged

#### Scenario: Read-back never reveals a secret

- **WHEN** a member lists saved credentials
- **THEN** each secret field reports whether it is configured and at most its last four characters, and the stored secret is not returned

#### Scenario: Legacy placeholder still preserves a secret

- **WHEN** a client without a secret patch sends the hidden placeholder for a secret
- **THEN** the stored secret is preserved

#### Scenario: Dynamic options use patched credentials without saving

- **GIVEN** a stored trigger subscription
- **WHEN** a member requests dynamic options with edited non-secret values and a secret patch
- **THEN** the options are fetched with the merged credentials and the stored subscription is unchanged
