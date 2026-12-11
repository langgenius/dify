## ADDED Requirements

### Requirement: Patch secret properties of manual trigger subscriptions

When a member edits the properties of a manual trigger subscription, Dify SHALL accept a secret patch for secret properties with the same keep, replace, and clear semantics as plugin credential secrets, and SHALL report each secret property's write-only state when subscriptions are listed. Updating an API-key subscription with only a credential secret patch SHALL rebuild its provider registration rather than rename it. Dify SHALL reject a credential secret patch for OAuth and manual subscriptions and drafts before any provider call.

#### Scenario: Secret property is kept while other properties change

- **GIVEN** a manual subscription with a stored secret property
- **WHEN** a member saves new non-secret properties with a property secret patch that omits it
- **THEN** the secret property is kept and the other properties are replaced without calling the provider

#### Scenario: Credential secret patch rebuilds the registration

- **GIVEN** an API-key subscription
- **WHEN** a member submits only a credential secret patch
- **THEN** the system re-registers the subscription with the stored credentials merged with the patch

#### Scenario: Credential secret patch is rejected for an OAuth subscription

- **GIVEN** an OAuth subscription
- **WHEN** a member submits a credential secret patch
- **THEN** the request is rejected with a documented error, the provider is not called, and the stored subscription is unchanged
