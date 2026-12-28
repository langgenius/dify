# Trigger Subscriptions

## Purpose

Define how workspace members discover plugin trigger providers, configure custom or system OAuth clients, work with temporary subscription drafts and live validation endpoints, manage persisted trigger subscriptions, and renew expiring OAuth tokens and provider subscriptions. Workspace credential visibility, RBAC permission boundaries, and cross-category credential limits are owned by workspace credential management; plugin trigger event delivery and workflow execution are owned by [Trigger Workflow Execution](../trigger-workflow-execution/spec.md). Note: OAuth authorization initiation currently allows any authenticated workspace member without enforcing the owner/admin/editor or RBAC gate (code-alignment TODO tracked separately).

## Requirements

### Requirement: Discover trigger providers and gate subscription operations

Any authenticated workspace member SHALL be able to list installed trigger providers and read their metadata and icons. Listing subscriptions, managing temporary subscription drafts, viewing validation logs, and building, updating, or verifying subscriptions SHALL require owner, admin, or editor (or the corresponding RBAC permission). Deleting a subscription or configuring a provider's OAuth client SHALL require owner or admin (or the corresponding RBAC permission).

#### Scenario: Normal member can view providers but cannot list subscriptions

- **GIVEN** an RBAC-disabled workspace and an authenticated member with the `normal` role
- **WHEN** the member lists trigger providers in the workspace
- **THEN** the workspace's trigger providers are returned
- **AND** when the same member attempts to list a provider's subscriptions, the request is rejected as forbidden

#### Scenario: Editor cannot delete a subscription or configure an OAuth client

- **GIVEN** an RBAC-disabled workspace and an authenticated member with the `editor` role
- **WHEN** the member attempts to delete a subscription or save a provider's OAuth client configuration
- **THEN** the request is rejected as forbidden

### Requirement: Manage and resolve trigger provider OAuth clients

A workspace SHALL support one custom OAuth client configuration per trigger provider with secrets protected at rest and masked on read. Echoing a masked secret placeholder on save SHALL preserve the existing secret, and concurrent modifications SHALL be rejected as a conflict. An enabled custom client SHALL take precedence over any system client; otherwise a system client SHALL only be used when the provider's plugin package is verified.

#### Scenario: Disabled custom client falls back to verified system client

- **GIVEN** a trigger provider has both a system OAuth client and a disabled workspace custom OAuth client
- **WHEN** the provider plugin package is verified and a member starts OAuth authorization
- **THEN** the system OAuth client configuration is used
- **AND** when the plugin package is unverified and no enabled custom client exists, authorization fails because no permitted OAuth client is available

#### Scenario: Concurrent OAuth client save is rejected

- **GIVEN** an admin reads OAuth client settings while another request modifies that workspace OAuth client concurrently
- **WHEN** the admin saves the stale settings
- **THEN** the save is rejected as a conflict without overwriting the newer settings

#### Scenario: Deleting custom OAuth client removes workspace override

- **WHEN** a workspace owner or admin deletes the custom OAuth client for a trigger provider
- **THEN** the workspace override is removed and subsequent reads report no custom OAuth client configured or enabled

### Requirement: Authorize OAuth trigger subscriptions with bound browser context

Starting OAuth authorization for a trigger provider SHALL create a temporary subscription draft for the caller, bind an authorization context to the caller's browser session, and return the provider's authorization location. Completing the provider callback SHALL NOT require an active workspace login, SHALL verify the bound context, provider, active OAuth client, and unchanged plugin package, and SHALL store the exchanged credentials on the draft.

#### Scenario: Missing, expired, or mismatched OAuth callback context is rejected

- **WHEN** an OAuth callback arrives without a bound authorization context, with an expired context, or for a different trigger provider
- **THEN** the callback is rejected as forbidden and no subscription draft is modified

#### Scenario: Plugin package change during OAuth invalidates the flow

- **GIVEN** a member starts OAuth authorization while one version of a trigger plugin package is active
- **WHEN** the plugin package changes before the OAuth callback arrives
- **THEN** the callback rejects the credential exchange and requires restarting authorization

#### Scenario: Successful OAuth callback populates draft credentials

- **GIVEN** a valid bound authorization context for a trigger provider
- **WHEN** the provider callback completes with non-empty exchanged credentials
- **THEN** the credentials and their expiration time are stored on the caller's temporary subscription draft

### Requirement: Manage temporary subscription drafts and validation logs

Creating a subscription draft SHALL allocate an expiring temporary draft scoped to the creator, workspace, and provider, initialized with provider defaults and a dedicated validation endpoint. Before build, incoming requests to that temporary endpoint SHALL dispatch to the provider without credentials and retain up to the 10 most recent request/response logs temporarily, readable only by the draft owner.

#### Scenario: Foreign workspace member cannot access another member's draft

- **GIVEN** member A creates a temporary subscription draft in a workspace
- **WHEN** member B in the same workspace attempts to read, update, verify, build, or view logs for member A's draft
- **THEN** the request fails because the draft does not belong to member B

#### Scenario: Temporary endpoint records validation challenges before build

- **GIVEN** an unbuilt subscription draft with an active validation endpoint
- **WHEN** an external provider sends a verification challenge to that endpoint
- **THEN** the provider's response is returned to the external caller
- **AND** the request and response are recorded in the draft's validation logs (retaining the latest 10 entries)

#### Scenario: Draft verification validates credentials according to credential type

- **WHEN** a draft owner verifies an API-key, OAuth, or manual subscription draft
- **THEN** API-key drafts validate credentials against the provider, OAuth drafts succeed only when non-empty OAuth credentials are stored, and manual drafts verify without calling the provider

### Requirement: Build persisted trigger subscriptions with limits and uniqueness

Building a subscription draft SHALL require a non-empty name. Manual drafts SHALL persist directly, whereas API-key and OAuth drafts SHALL register the subscription endpoint with the provider first. Persisting a subscription SHALL enforce at most 10 subscriptions per provider in a workspace, enforce unique names per provider, default visibility to workspace-wide, and remove the temporary draft on success.

#### Scenario: Subscription build enforces per-provider limit and unique names

- **GIVEN** a trigger provider already has 10 subscriptions in a workspace, or already has a subscription named `prod`
- **WHEN** a member builds another subscription for that provider (as an 11th subscription, or named `prod`)
- **THEN** the build is rejected and no new subscription is stored

### Requirement: Update, verify, and delete persisted trigger subscriptions

Renaming only or editing a manual subscription SHALL update locally without calling the provider. Updating parameters, credentials, or properties on an API-key or OAuth subscription SHALL unsubscribe and re-subscribe with the provider under concurrency protection. Verifying SHALL check API-key credentials without mutating state. Deleting SHALL attempt best-effort remote unsubscribe and remove bound workflow trigger links.

#### Scenario: Renaming or editing manual subscription avoids remote rebuild

- **GIVEN** an existing API-key or OAuth subscription
- **WHEN** a member updates only its name without changing parameters, credentials, or properties
- **THEN** the name is updated locally without calling the provider to unsubscribe or re-subscribe
- **AND** updating a manual subscription updates name and properties locally without calling the provider

#### Scenario: Changing parameters or credentials rebuilds remote registration

- **GIVEN** an existing API-key or OAuth subscription
- **WHEN** a member updates its parameters, credentials, or properties
- **THEN** the system unsubscribes the prior registration, creates a new registration with the resolved values (preserving masked secrets when unchanged), and updates the stored subscription
- **AND** if the subscription changed concurrently before the update completes, the update is rejected as a conflict

#### Scenario: Verifying an existing subscription leaves stored data unchanged

- **WHEN** a member verifies credentials for an existing persisted subscription
- **THEN** API-key subscriptions restore masked placeholders from storage and validate against the provider without modifying the subscription, while OAuth and manual subscriptions verify immediately

#### Scenario: Deleting a subscription unsubscribes best-effort and removes workflow links

- **GIVEN** a persisted subscription bound to one or more published workflows
- **WHEN** an owner or admin deletes the subscription
- **THEN** for API-key or OAuth subscriptions the system attempts remote unsubscribe (continuing deletion even if remote unsubscribe fails), deletes the subscription and its workflow trigger bindings, and clears cached subscription state

### Requirement: Proactively renew expiring OAuth tokens and subscriptions

The periodic refresh process SHALL scan subscriptions whose OAuth credentials or subscriptions expire within their configured proactive refresh windows, skipping non-expiring entries. Under exclusive subscription coordination, it SHALL refresh due OAuth credentials first, reload the subscription, and refresh the remote provider subscription only once expiry is reached. Refresh writes SHALL NOT overwrite concurrent user edits such as renames.

#### Scenario: Due OAuth token refreshes before subscription renewal

- **GIVEN** an OAuth subscription whose token expires within the proactive refresh window and whose subscription has reached expiry
- **WHEN** the renewal job runs
- **THEN** the OAuth token is refreshed and saved first, the subscription is reloaded so the provider receives the updated token, and the remote subscription is then refreshed with updated properties and expiry

#### Scenario: Subscription renewal waits until actual expiry

- **GIVEN** a subscription whose expiry falls within the proactive scan window but has not yet been reached
- **WHEN** the renewal job processes that subscription
- **THEN** remote subscription renewal is skipped until the subscription's expiration time is reached

#### Scenario: Concurrent rename survives in-flight renewal

- **GIVEN** a member renames a subscription while a background token or subscription renewal is in flight
- **WHEN** the renewal writes its rotated credentials or refreshed properties
- **THEN** the member's updated subscription name is preserved rather than overwritten by the renewal's stale snapshot
