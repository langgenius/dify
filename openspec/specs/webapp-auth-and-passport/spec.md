# Web App Auth and Passport

## Purpose

Define the observable contract for published Web App availability, site configuration, access-mode enforcement, Web App Passport issuance and verification, standalone Web authentication and PKCE login handoffs, Web-only Account settings and personal app portal views, and Guest-to-Account resource migration. Runtime execution and end-user conversation interactions are owned by [Web App Runtime and Conversations](../webapp-runtime-and-conversations/spec.md); personal third-party OAuth connections, preflight checks, and credential disconnect behavior are owned by the dedicated End-User Connections specification; Human Input forms and access requests are out of scope.

## Requirements

### Requirement: Provision and configure Web App sites and access codes

Creating an app SHALL provision a site with a unique 16-character access code, title matching the app name, creator language (defaulting to `en-US`), and `not_allow` token strategy. Updating site settings SHALL require owner, admin, or editor (or release/access-point RBAC permission) and validate languages and workspace image icons. Rotating the 16-character access code SHALL require owner or admin (or the corresponding RBAC permission) and invalidate the prior code.

#### Scenario: Rotating access code invalidates the prior share link and rejects non-admin rotation

- **GIVEN** a workspace containing a published app with an active site access code
- **WHEN** an `editor` attempts to rotate the site access code, versus when an `admin` rotates it
- **THEN** the `editor` request is rejected as forbidden while the `admin` rotation generates a new 16-character code
- **AND** the previous access code no longer resolves the published Web App

#### Scenario: EE - Site updates and access-code rotation enforce RBAC permissions

- **GIVEN** an Enterprise workspace with RBAC enabled containing a published app
- **WHEN** a member without the release/access-point RBAC permission updates site settings or rotates the site access code
- **THEN** both requests are rejected as forbidden without changing site settings or rotating the code

### Requirement: Control Web App service availability

Toggling a published app's Web App service flag SHALL immediately make the published Web App accessible or unavailable to visitors without modifying orchestration configuration or losing published state.

#### Scenario: Disabling and restoring a published Web App toggles visitor availability

- **GIVEN** a published workflow app whose Web App service is enabled
- **WHEN** an authorized operator disables the Web App service and later re-enables it
- **THEN** visitors find the published Web App unavailable while disabled and accessible again once re-enabled without modifying orchestration or published state

#### Scenario: Public visits show a quota-disabled Web App as unavailable

- **GIVEN** a published app with its Web App service enabled that is locked by workspace subscription limits
- **WHEN** a visitor opens the Web App
- **THEN** the visitor sees that the app is unavailable and cannot access the app
- **AND** the page exposes neither the app content nor the visitor's IP address
- **AND** the unavailable message uses the last known language of this Web App in the visitor's browser when available, falling back to the browser language
- **AND** visitors see no workspace or subscription details

#### Scenario: Returning to a disabled Web App

- **GIVEN** a visitor has a published Web App open and the workspace subsequently exceeds its subscription limit
- **WHEN** the visitor returns to the tab or refocuses its window and the app is now disabled
- **THEN** the unavailable page replaces the chat and its input without requiring a message to be sent

### Requirement: Resolve Web App access modes and enforce user permissions

When Web App auth is disabled, omitting an app reference SHALL return `public`, while supplying an app identifier or code SHALL verify an active, published, site-enabled app before returning `public`, and all users SHALL be allowed. When enabled, public lookups SHALL require a live site-enabled app (`public`, `private`, `private_all`, or `sso_verified`), while management contexts MAY read unpublished/disabled apps. Restricted modes (`private`, `private_all`) SHALL check per-app user permission.

#### Scenario: EE - Public access-mode lookup validates app availability even when Web App auth is disabled

- **GIVEN** Web App authentication is disabled globally and a target app has its site disabled or has never been published
- **WHEN** a public caller queries the access mode with that app's identifier or code
- **THEN** the lookup reports the app as not found
- **AND** querying without an app identifier or code returns `public`

#### Scenario: EE - Permission check denies unauthorized users on restricted Web Apps

- **GIVEN** Web App authentication is enabled and an app's access mode is `private`
- **WHEN** a caller queries permission without an internal authenticated Passport or for an unpermitted user
- **THEN** an unauthenticated caller is rejected as requiring Web App authentication and an unpermitted user receives `result: false`

#### Scenario: EE - Invalid access policy responses cannot grant access

- **GIVEN** a Web App requires Enterprise access checks
- **WHEN** the access mode is unknown, a required permission decision is missing or non-boolean, or the SSO update time is invalid or lacks a time zone
- **THEN** access remains blocked and the caller learns that access verification is unavailable without receiving internal diagnostics

### Requirement: Issue standard and Enterprise Web App Passports

Standard Passport issuance SHALL require an active, published, site-enabled app matching the app code and return uncached credentials. When Web App auth is disabled or the app is `public`, it SHALL resolve an existing non-account browser end user for the supplied session identifier or create an anonymous one. When auth is enabled on a non-public app, it SHALL require a valid login token matching `internal` or `external` auth type and permitted access.

#### Scenario: Anonymous guest session restoration remains isolated from Account-linked identities

- **GIVEN** a published Web App with both an anonymous guest end user and an Account-linked browser end user
- **WHEN** a caller requests a standard Passport without Account mode or with a guest session identifier
- **THEN** only the non-account guest end user is resolved or created without exposing Account-linked identities

### Requirement: Issue Account-linked Passports and revalidate Passport requests

Account (`end_user`) Passport issuance (forbidden if disabled) SHALL require an Account login cookie or PKCE login code, reject `sso_verified` apps, enforce `internal` permissions, and bind an Account-scoped end user without claiming guest history. Web App requests SHALL revalidate app availability, app-code match, companion Account login cookie for Account Passports, and current auth mode, permissions, and `granted_at` against SSO updates.

#### Scenario: EE - SSO settings update or access-mode change invalidates stale Web App Passports

- **GIVEN** a caller holds a valid `internal` or `external` Web App Passport issued before SSO settings were updated or before the app changed between `public` and restricted modes
- **WHEN** the caller uses that Passport on a Web App request after the change
- **THEN** the request is rejected as requiring re-authentication or access denied

#### Scenario: Account-linked Passport requires its companion Account login cookie

- **GIVEN** an Account-enabled deployment with a published Web App
- **WHEN** an Account uses a valid Account Passport without the Web-only Account login cookie
- **THEN** the request is rejected as unauthorized

#### Scenario: EE - Account-linked Passport rejects SSO-only apps

- **GIVEN** an Account-enabled deployment with Web App authentication enabled and an `sso_verified` app
- **WHEN** an Account requests an `end_user` Passport on the `sso_verified` app
- **THEN** the request is rejected as requiring external login

#### Scenario: EE - Account Passport requires an explicit decision for restricted apps

- **GIVEN** an Account requests a Passport for a restricted app
- **WHEN** the app requires internal login
- **THEN** issuance requires explicit permission for that Account and app
- **AND** a missing or invalid access policy prevents issuance without exposing diagnostic details

### Requirement: Authenticate Web App users and report login status

Enterprise deployments SHALL support Web password login, email-code login (defaulting locale to `en-US`), and rate-limited password reset, rejecting banned accounts. Login status SHALL reflect Account cookie plus Account Passport in `end_user` mode, or active session (with optional `user_id` match) and `public` status in standard mode. Logout SHALL clear the Web App login cookie, and public bootstrap SHALL expose non-sensitive system features and Console URL.

#### Scenario: Login status distinguishes standard public access from Account mode

- **GIVEN** a published Web App and an unauthenticated visitor without an Account cookie
- **WHEN** the visitor queries login status in standard mode versus `end_user` mode
- **THEN** standard mode reports `logged_in: true` for standard public access while `end_user` mode reports `logged_in: false`

#### Scenario: EE - Web password and email-code login reject banned accounts and enforce reset limits

- **GIVEN** an Enterprise deployment with a banned account and an active account hitting password-reset verification limits
- **WHEN** the banned account attempts Web password or email-code login, or the active account exceeds reset verification failures
- **THEN** the banned account is rejected and audited, and the reset verification check is rejected as rate-limited

### Requirement: Complete PKCE login handoffs and manage Web-only Account settings

PKCE handoffs SHALL issue 60-second single-use codes (capped by login expiry) validated against trusted Web App or Console origins (rejecting unsafe paths, dot segments, credentials, and foreign origins); failed verifiers SHALL not consume codes. Web-only Account session, profile, password, and email-change operations SHALL require the Account login cookie and trusted same-origin mutations without granting Studio or workspace membership.

#### Scenario: Failed PKCE verifier preserves the grant while replay after redemption is rejected

- **GIVEN** a 60-second PKCE login code issued for an active Web App or personal portal
- **WHEN** a client submits an incorrect `code_verifier` and then submits the matching `code_verifier`, followed by a replay
- **THEN** the incorrect verifier is rejected without consuming the code, the matching verifier redeems the code and sets the Web-only Account login cookie, and the replay is rejected

#### Scenario: Web-only Account mutations reject untrusted or missing request origins

- **GIVEN** an authenticated Web Account with a valid Web-only Account login cookie
- **WHEN** a browser or client submits a profile, password, email-change, or session-exchange mutation with a foreign or omitted `Origin`
- **THEN** the mutation is rejected as forbidden without modifying Account state

### Requirement: Provide the personal Web App consumer portal

An Account with a Web-only Account login cookie SHALL be able to list accessible published Web Apps (`chat`, `completion`, `agent-chat`, `advanced-chat`, `workflow`, `agent`) across `recent`, `favorites`, and `shared` views with name filtering and cursor pagination. Pages SHALL advance cursors across denied entries without leaking counts, mark apps missing required End User connections as `not_configured`, toggle independent favorites, and remove entries without deleting execution data.

#### Scenario: Personal app list marks apps missing required connections as not_configured

- **GIVEN** an authenticated Web Account with an accessible published Chatflow lacking saved required End User connections
- **WHEN** the Account requests a page of `recent` apps
- **THEN** the Chatflow entry reports `connection_status: "not_configured"`

#### Scenario: My Apps follows the console appearance from Visited apps

- **GIVEN** the console and a standalone Web App have different appearance preferences
- **WHEN** a member opens Visited apps from the console, including across domains
- **THEN** My Apps uses the console preference from the first visible loading screen through the app list, including after sign-in and refresh
- **AND** when the console follows the system, My Apps responds to system appearance changes
- **AND** the standalone Web App keeps its own preference, which still applies when opening My Apps directly without a console preference

#### Scenario: EE - Filtered personal app list fills pages across denied candidates without leaking counts

- **GIVEN** an authenticated Web Account in an Enterprise deployment where several recent Web Apps deny access to that Account
- **WHEN** the Account requests a page of `recent` apps
- **THEN** denied apps are omitted while the page fills up to the requested limit, and the returned cursor advances past consumed candidates without leaking hidden counts

#### Scenario: Removing an app from personal lists preserves data and subsequent execution restores recency

- **GIVEN** an Account has a Web App in its `recent` and `favorites` lists with existing conversation history
- **WHEN** the Account removes that app from its personal lists and later completes an accepted execution on the same Web App
- **THEN** removal clears it from `recent` and `favorites` without deleting its conversations, and the new execution restores the app to `recent`

### Requirement: Sign out of My Apps independently of the Console

Explicitly signing out of My Apps SHALL end the Web App session and immediately offer the configured End User sign-in methods while leaving the Console session active. The portal SHALL require a new sign-in before reusing an identity in that browser.

#### Scenario: My Apps logout prevents silent Console sign-in

- **GIVEN** an Account signed in to both the Console and My Apps
- **WHEN** the user signs out of My Apps, refreshes, navigates back, or reopens Visited apps from Studio
- **THEN** the user can sign in directly without switching accounts or signing out of the Console
- **AND** the portal does not restore the previous identity until the user signs in, then returns to the requested My Apps view

### Requirement: Discover claimable Guest Passports

Inspecting claimable Guest Passports SHALL accept up to 50 candidates without Account authentication or mutation, returning indices, app codes, app names, and advisory connection and conversation counts. Invalid, expired, duplicate, Account-linked, SSO, unavailable/disabled/unpublished, and unsupported-mode Passports (`workflow`, `advanced-chat`, and ordinary `chat` without legacy agent mode or non-chat history are eligible; zero-connection guests are included) SHALL be omitted.

#### Scenario: Advisory discovery omits ineligible Passports while retaining zero-connection guests

- **GIVEN** a list containing a valid zero-connection `chat` Guest Passport, an Account-linked Passport, a `completion` Passport, and an expired Passport
- **WHEN** a browser checks claimable Passports
- **THEN** only the `chat` Guest Passport is returned with its index and zero counts, without modifying any identity or conversation state

### Requirement: Preflight and quiesce Guest Passports for migration

Claiming up to 50 Guest Passports SHALL require an authenticated Web Account and enabled Account Passport exchange, validating all candidate Passports and Account app admissions before modifying any item and aborting the entire batch on any preflight failure. After preflight, `workflow` and `advanced-chat` items SHALL request cancellation of unfinished Guest runs within a shared 5-second batch readiness window (`migration_not_ready` on timeout), while `chat` transfers immediately.

#### Scenario: Preflight failure aborts Guest migration batch without partial transfers

- **GIVEN** an authenticated Web Account submitting two Guest Passports where the first is valid and the second is expired or targets an unpublished app
- **WHEN** the Account submits the migration claim request
- **THEN** preflight fails for the whole batch reporting the failing item index and no resources are transferred for the first app

#### Scenario: EE - Preflight aborts Guest migration batch when Enterprise app access is denied

- **GIVEN** an authenticated Web Account in an Enterprise deployment submitting a valid Guest Passport alongside a Guest Passport for a restricted app denying that Account
- **WHEN** the Account submits the migration claim request
- **THEN** preflight fails for the whole batch reporting `web_app_access_denied` for that index without transferring any resources

### Requirement: Transfer Guest resources atomically to an Account

Each migration item SHALL run in an independent transaction that atomically reassigns Guest connections, files, and conversations (preserving IDs, pins, feedback, and saved messages) to the Account's app-scoped end user and returns a new Account App Passport and counts. Concurrent identity locks SHALL report `end_user_busy`, accepted run cancellations SHALL not be rolled back on transfer failure, and retrying with the same Guest Passport SHALL transfer only remaining Guest resources.

#### Scenario: Unfinished Workflow runs quiesce before transfer while retries move only remaining resources

- **GIVEN** a Guest Passport for an active Workflow app with an unfinished run and a second Guest Passport whose transfer initially fails with a readiness timeout or contention
- **WHEN** the Account claims the batch and later retries the failed Guest Passport
- **THEN** the Workflow item requests run cancellation and transfers connections and files only once no unfinished Guest runs remain, and retrying the failed item transfers only resources still owned by that Guest
