# Trigger Subscriptions

## Purpose

Define how workspace members discover plugin trigger providers, configure custom or system OAuth clients, run temporary subscription builders with live validation endpoints, manage persisted trigger subscriptions, and renew expiring OAuth tokens and provider subscriptions. Workspace credential visibility, RBAC permission boundaries, and cross-category credential limits are owned by workspace credential management; plugin trigger event delivery and workflow execution are owned by [Trigger Workflow Execution](../trigger-workflow-execution/spec.md).

## Requirements

### Requirement: Discover trigger providers and gate subscription operations

Authenticated workspace members SHALL be able to list installed trigger providers, read provider info, and fetch provider icons. Subscription listing, builder management, builder logs, building, updating, and verifying subscriptions SHALL require owner, admin, or editor (or RBAC permission). Subscription deletion and OAuth client management SHALL require owner or admin (or RBAC permission).

#### Scenario: Workspace viewer can list providers but cannot list subscriptions

- **GIVEN** an RBAC-disabled workspace and an authenticated member with the `normal` role
- **WHEN** the member requests `GET /console/api/workspaces/current/triggers`
- **THEN** the response succeeds with the workspace's trigger providers
- **AND** when the same member requests `GET /console/api/workspaces/current/trigger-provider/<provider>/subscriptions/list`, the request is rejected as forbidden

#### Scenario: Editor cannot delete a subscription or configure an OAuth client

- **GIVEN** an RBAC-disabled workspace and an authenticated member with the `editor` role
- **WHEN** the member requests `POST /console/api/workspaces/current/trigger-provider/<subscription_id>/subscriptions/delete` or `POST /console/api/workspaces/current/trigger-provider/<provider>/oauth/client`
- **THEN** the request is rejected as forbidden

### Requirement: Manage and resolve trigger provider OAuth clients

A workspace SHALL support configuring one custom OAuth client per trigger provider with encrypted secrets masked on read, preserving stored values when hidden placeholders are echoed, and rejecting concurrent saves with 409 `trigger_oauth_client_changed`. An enabled custom client SHALL take precedence over any system client; otherwise a system client SHALL only be resolved for a verified plugin package.

#### Scenario: Disabled custom client falls back to verified system client

- **GIVEN** trigger provider `acme/hook` has both a system OAuth client and a disabled workspace custom OAuth client (`custom_enabled: false`)
- **WHEN** the provider plugin package is verified
- **THEN** OAuth authorization resolves the system client configuration
- **AND** when the plugin package is unverified and no enabled custom client exists, authorization fails with 404 because no permitted OAuth client is available

#### Scenario: Concurrent OAuth client save returns conflict

- **GIVEN** an admin reads OAuth client settings for `acme/hook` while another request modifies that workspace OAuth client concurrently
- **WHEN** the admin submits the update
- **THEN** the system rejects the save with HTTP 409 and code `trigger_oauth_client_changed`

#### Scenario: Deleting custom OAuth client removes workspace override

- **WHEN** a workspace owner or admin deletes the custom OAuth client for a trigger provider
- **THEN** the workspace override is removed and subsequent reads report `custom_configured: false` and `custom_enabled: false`

### Requirement: Authorize OAuth trigger subscriptions with cookie-bound context

Initiating OAuth (`GET .../subscriptions/oauth/authorize`) SHALL create a builder, set an `HttpOnly`, `SameSite=Lax` `context_id` cookie, and return `authorization_url` and the builder. The unauthenticated callback (`GET .../oauth/plugin/<provider>/trigger/callback`) SHALL validate the `context_id` cookie, provider, client, and plugin package ID, save credentials on the builder, and redirect 302 to `<CONSOLE_WEB_URL>/oauth-callback`.

#### Scenario: Missing or mismatched OAuth callback context is rejected

- **WHEN** a request reaches `GET /console/api/oauth/plugin/<provider>/trigger/callback` without a `context_id` cookie, with an expired `context_id`, or with a `context_id` issued for a different trigger provider
- **THEN** the system rejects the callback with HTTP 403 and code `trigger_oauth_context_invalid` without modifying any builder

#### Scenario: Plugin package change during OAuth invalidates the flow

- **GIVEN** a member starts OAuth authorization while plugin `acme/hook@1.0.0` is active
- **WHEN** the plugin is upgraded to `acme/hook@1.1.0` before the OAuth callback arrives
- **THEN** the callback rejects the exchange with HTTP 403 `trigger_oauth_context_invalid` and instructs the caller to restart authorization

#### Scenario: Successful OAuth callback populates builder credentials and redirects

- **GIVEN** a valid `context_id` cookie from an authorization initiation for `acme/hook`
- **WHEN** the provider redirects to the callback and credential exchange succeeds with non-empty credentials
- **THEN** the credentials and `credential_expires_at` are saved on the owned subscription builder and the response redirects 302 to `<CONSOLE_WEB_URL>/oauth-callback`

### Requirement: Manage temporary subscription builders and validation logs

Creating a builder SHALL store a 30-minute temporary draft scoped to `(tenant_id, user_id, provider_id)` with provider defaults, `endpoint_id` equal to `id`, and `-1` expirations. Updating SHALL require at least one of `name`, `parameters`, `properties`, or `credentials`. Before build, `/triggers/plugin/<endpoint_id>` SHALL dispatch to the provider unauthenticated and append up to 10 recent request/response logs (30-minute TTL).

#### Scenario: Foreign workspace member cannot read or mutate a builder

- **GIVEN** user A creates a trigger subscription builder in workspace W
- **WHEN** user B in the same workspace attempts to get, update, verify, build, or list logs for user A's builder ID
- **THEN** the request fails because the builder is not owned by user B

#### Scenario: Temporary endpoint logs validation requests before subscription build

- **GIVEN** an unbuilt subscription builder with `endpoint_id` `b1`
- **WHEN** an external provider sends a verification challenge to `/triggers/plugin/b1`
- **THEN** the provider's dispatch response is returned to the caller
- **AND** the request and response are appended to the builder's validation logs (retaining the latest 10 entries for 30 minutes)

#### Scenario: Builder verification checks credentials according to credential type

- **WHEN** a builder owner calls `verify-and-update` on an `api_key`, `oauth2`, or `unauthorized` builder
- **THEN** `api_key` validates credentials against the provider, `oauth2` checks that non-empty OAuth credentials are stored, and `unauthorized` returns `{"verified": true}` without provider validation

### Requirement: Build persisted trigger subscriptions with limits and uniqueness

Building a subscription builder SHALL require a non-empty `name`. Manual (`unauthorized`) builders SHALL persist directly, whereas `api_key` and `oauth2` builders SHALL register `/triggers/plugin/<endpoint_id>` with the provider first. Persisting SHALL enforce a maximum of 10 subscriptions per `(tenant_id, provider_id)` and unique names per provider, default visibility to `all_team_members`, and delete the temporary builder on success.

#### Scenario: Subscription build enforces per-provider limit and unique names

- **GIVEN** trigger provider `acme/hook` already has 10 subscriptions in a workspace, or already has a subscription named `prod`
- **WHEN** a member builds a subscription for `acme/hook` (as the 11th subscription, or named `prod`)
- **THEN** the build fails with 400 `trigger_subscription_limit_reached` or 409 `trigger_subscription_name_conflict` respectively, and no new subscription is stored

### Requirement: Update, verify, and delete persisted trigger subscriptions

Renaming only or updating an `unauthorized` subscription SHALL update locally without calling the provider. Updating `credentials`, `parameters`, or `properties` on `api_key` or `oauth2` subscriptions SHALL unsubscribe and re-subscribe under a lease and optimistic check (`409 trigger_subscription_changed`). Verifying SHALL validate `api_key` credentials without mutating state. Deleting SHALL attempt best-effort remote unsubscribe and remove bound workflow trigger links.

#### Scenario: Renaming or editing manual subscription does not rebuild with provider

- **GIVEN** an existing `api_key` subscription `sub-1`
- **WHEN** a member updates only `name` (with no `credentials`, `parameters`, or `properties`)
- **THEN** the name is updated locally under optimistic concurrency control without calling provider unsubscribe or subscribe
- **AND** updating an `unauthorized` subscription updates `name` and masked/encrypted `properties` locally without calling the provider

#### Scenario: Changing parameters or credentials rebuilds remote subscription

- **GIVEN** an existing `api_key` or `oauth2` subscription `sub-1`
- **WHEN** a member updates `parameters`, `credentials`, or `properties`
- **THEN** under a subscription lock and lease, the system unsubscribes the previous remote registration, subscribes a new registration with the resolved credentials and parameters (preserving hidden values when echoed), and atomically updates the persisted subscription
- **AND** if the subscription changed concurrently before write, the write fails with HTTP 409 `trigger_subscription_changed`

#### Scenario: Verifying an existing subscription does not mutate it

- **WHEN** a member posts credentials to `POST /console/api/workspaces/current/trigger-provider/<provider>/subscriptions/verify/<subscription_id>`
- **THEN** for `api_key` subscriptions, masked placeholder values are restored from the stored subscription and validated against the provider without modifying stored data
- **AND** for `oauth2` or `unauthorized` subscriptions, `{"verified": true}` is returned immediately

#### Scenario: Deleting a subscription unsubscribes best-effort and removes workflow bindings

- **GIVEN** a persisted subscription `sub-1` bound to one or more published workflow trigger nodes
- **WHEN** an owner or admin deletes `sub-1`
- **THEN** for `api_key` or `oauth2` subscriptions the system attempts remote unsubscribe (continuing deletion even if remote unsubscribe fails), deletes `sub-1` and its workflow plugin trigger bindings, and invalidates subscription caches

### Requirement: Proactively renew expiring OAuth tokens and subscriptions

The refresh scheduler SHALL scan subscriptions in cursor batches (default 200) whose OAuth credentials or subscriptions expire within their refresh thresholds (default 3600 seconds), skipping `-1` expirations. Under a subscription lease, the worker SHALL refresh due OAuth credentials first, reload the subscription, and refresh the remote provider subscription only once `expires_at <= now`. Compare-and-swap writes SHALL preserve concurrent user renames.

#### Scenario: Due OAuth token refreshes before subscription renewal

- **GIVEN** an `oauth2` subscription whose `credential_expires_at` is within 3600 seconds of `now` and whose `expires_at` is `<= now`
- **WHEN** the renewal job runs
- **THEN** the OAuth token is refreshed and persisted first, the subscription is reloaded so the provider receives the new credentials, and the provider subscription is then refreshed with updated `properties` and `expires_at`

#### Scenario: Subscription renewal waits until actual expiry

- **GIVEN** a subscription with `expires_at = now + 1800` (within the 3600-second scan window, but not yet expired)
- **WHEN** the renewal worker executes
- **THEN** the scan selects the subscription, but the worker skips remote subscription refresh until `expires_at <= now`
