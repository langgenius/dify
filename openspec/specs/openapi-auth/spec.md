# OpenAPI Authentication

## Purpose

Define how the `/openapi/v1` surface turns one bearer credential into a caller identity: the credential kinds it accepts, the identity each kind authenticates, and the resources that identity may reach. This surface authenticates operation requests only; the Console, Service and Web API surfaces are out of scope. Transport admission and dispatch are owned by [OpenAPI Endpoint Design](../openapi-endpoint-design/spec.md), and the published per-operation contract by [OpenAPI Operation Catalog](../openapi-operation-catalog/spec.md). Domain operations, resources and identifiers in examples are synthetic.

## Requirements

### Requirement: Accept one bearer credential form

The system SHALL read the credential from the `Authorization` header using the `Bearer` scheme and SHALL resolve its kind from the token prefix. A missing or non-bearer credential SHALL answer 401 `bearer required`. An unknown, expired or unrecorded credential SHALL answer 401 `invalid bearer` with one identical body. A disabled bearer feature SHALL answer 503 before the header is read, and every credential SHALL be rate-limited per token.

#### Scenario: Credential kinds are fixed by prefix

- **GIVEN** the surface's reserved credential prefixes
- **THEN** `dfoa_` is an account bearer from the browser device flow or from an MCP sign-in, `dpat_` a personal access token, `sk-` a resource access token and `dfoe_` an external SSO bearer, and the identity each authenticates is fixed by its kind
- **AND** what a credential may do is fixed when it is issued: by its kind, or for an MCP sign-in by what the account approved — no request field can widen it

#### Scenario: Credential issued for another MCP server

- **GIVEN** a credential issued for the Agent Knowledge Base MCP server, with the `dfoa_` prefix or the older `dfok_` one
- **WHEN** it is presented to a guarded operation or to this surface's MCP endpoint
- **THEN** the response is 401 `invalid bearer`, as for any invalid credential

#### Scenario: Bearer scheme required

- **GIVEN** a guarded operation
- **WHEN** a request sends no `Authorization` header, a non-bearer scheme such as `Basic`, or an empty bearer value
- **THEN** the response is 401 with code `unauthorized` and message `bearer required`, and the handler never runs

#### Scenario: One rejection for every invalid credential

- **GIVEN** a credential of unknown prefix, an expired credential and a revoked credential
- **WHEN** each is presented to a guarded operation
- **THEN** each answers 401 with the same body — code `unauthorized`, message `invalid bearer`, status 401 — without echoing a reason, timestamp or token fragment

#### Scenario: Bearer feature disabled

- **GIVEN** a deployment with the bearer feature turned off
- **WHEN** any guarded operation is called, with or without a credential
- **THEN** the response is 503 whose message starts with `bearer_auth_disabled` and names the setting to enable, and no credential is read

#### Scenario: Per-credential rate limit

- **GIVEN** a credential that has used its request budget
- **WHEN** it calls a guarded operation
- **THEN** the response is 429 with code `too_many_requests` and a `Retry-After` header, and the handler never runs

### Requirement: Authenticate an account bearer from the device flow

A `dfoa_` credential issued by the device flow SHALL authenticate the Dify account that approved a device authorization and SHALL carry the `full` scope. The identity SHALL reach a workspace through the route: the app's workspace on an app-scoped route, otherwise the path or query `workspace_id`. An expired or revoked credential SHALL answer 401 `invalid bearer`.

#### Scenario: Device flow obtains the credential

- **WHEN** a client posts `client_id` and `device_label` to `POST /openapi/v1/oauth/device/code`
- **THEN** it receives `{device_code, user_code, verification_uri, expires_in, interval}`, polls `POST /openapi/v1/oauth/device/token`, and after approval receives `{token, expires_at, subject_type, account, workspaces, default_workspace_id, token_id}`; `GET /openapi/v1/oauth/device/lookup` validates a user code before sign-in

#### Scenario: Superseded approval is not handed out

- **GIVEN** two device authorizations for the same subject, client and `device_label`, both approved, the second after the first
- **WHEN** the client polls the first one
- **THEN** the response is 400 `{"error": "approval_superseded"}` with no token, because the second approval already replaced the first token; the second poll still receives its token

#### Scenario: Relogin replaces the previous credential of the device

- **GIVEN** a live `dfoa_` credential for an account, client and `device_label`, or one revoked by logout
- **WHEN** the same device completes another device login
- **THEN** the new credential authenticates with a new `token_id` and the previous one answers 401, on PostgreSQL and MySQL alike; credentials of the authorization server's own grants are never replaced this way

#### Scenario: Approval needs a Console account, not an operation bearer

- **WHEN** a caller posts `POST /openapi/v1/oauth/device/approve` or `/deny`
- **THEN** the route requires a Console account session, accepts no operation bearer as a substitute, and appears in no operation catalog

#### Scenario: Approved account bearer reaches its workspace

- **GIVEN** an account that approved a device authorization and is an active member of workspace `ws-1`
- **WHEN** it calls `GET /openapi/v1/workspaces/{workspace_id}` for `ws-1`
- **THEN** the call succeeds because the account is an active member of that workspace

#### Scenario: Non-member is not told the workspace exists

- **GIVEN** an account bearer whose account is not a member of workspace `ws-2`
- **WHEN** it calls an operation that requires membership of `ws-2`
- **THEN** the response is 404 with message `workspace not found`, identical to an unknown workspace

#### Scenario: Service API off is refused with the enabling hint

- **GIVEN** an app whose Service API is turned off
- **WHEN** an account bearer calls a run operation on it
- **THEN** the response is 403 `service_api_disabled` and `hints` names the operation that turns the Service API on

#### Scenario: Member runs an app they may test in the console

- **GIVEN** an Enterprise deployment and an app whose web access does not name the account
- **WHEN** the account may test that app in the console, as its maintainer, through its RBAC permission, or as an editor, admin or owner where RBAC is off
- **THEN** a run operation on the published app starts, whatever the app's access mode

#### Scenario: Member who may not test the app needs its web access

- **GIVEN** an Enterprise deployment and an account that may not test the app in the console
- **WHEN** it calls a run operation on that app
- **THEN** the enterprise server's web access decision for that account and app decides, and a refusal is 403 `private_app_access_denied` with a hint naming the operations that change web access

#### Scenario: Member describes an app

- **WHEN** an account bearer calls `GET /openapi/v1/apps/{app_id}`
- **THEN** it is served when the account may view the app in the console or may run it

#### Scenario: Web access cannot be checked

- **GIVEN** an Enterprise deployment whose enterprise server gives no usable web access answer
- **WHEN** a login that needs that answer calls an app-scoped operation
- **THEN** the response is 503, and the app is not run

#### Scenario: Expired account bearer

- **GIVEN** an account bearer past its `expires_at`
- **WHEN** it calls a guarded operation
- **THEN** the response is 401 `invalid bearer`

### Requirement: Authenticate an MCP sign-in bearer

A `dfoa_` credential issued when an account signs an MCP client in to this surface's MCP server SHALL authenticate that account and SHALL be held to the access the account approved: `openapi:read` or also `openapi:write`, in one workspace or in every workspace the account belongs to. `openapi:write` SHALL include reading. It SHALL be accepted on the operations themselves as well as on the MCP endpoint, SHALL never carry the `full` scope, and SHALL otherwise be admitted as an account bearer. It SHALL answer 401 `invalid bearer` once it expires, its connection is ended, or the deployment turns this surface's MCP server off.

#### Scenario: Read-only sign-in calls a write operation

- **GIVEN** a sign-in approved for `openapi:read` only
- **WHEN** it calls an operation that changes or deletes something, or one that reveals a secret such as an API key
- **THEN** the response is 403 `insufficient_scope`, and its `WWW-Authenticate` header asks the client to sign in again for `openapi:write`
- **AND** an operation that would refuse the account anyway, for its workspace role or its permissions, answers that refusal instead, without the header
- **AND** a refused call counts nothing against the workspace's knowledge request rate limit

#### Scenario: Read-only sign-in calls a write operation over MCP

- **GIVEN** a sign-in approved for `openapi:read` only
- **WHEN** a tool call on the MCP endpoint runs an operation that needs `openapi:write`
- **THEN** the MCP endpoint itself answers that 403 with the same `WWW-Authenticate` header, instead of a tool error
- **AND** a refusal that signing in again cannot lift, such as `workspace_not_granted`, stays a tool error

#### Scenario: Sign-in with write access

- **GIVEN** a sign-in approved for `openapi:write`
- **WHEN** it calls a read operation and a write operation in a workspace it reaches
- **THEN** the approved access admits both, and only the operation's remaining admission requirements decide the outcome

#### Scenario: Sign-in for one workspace

- **GIVEN** a sign-in approved for workspace `ws-1` and an account that also belongs to `ws-2`
- **WHEN** it calls an operation for `ws-2` or for an app in `ws-2`
- **THEN** the response is 403 `workspace_not_granted`, before the operation's own role or permission checks and without asking the client to sign in again
- **AND** workspace and app discovery list only `ws-1` and its apps

#### Scenario: Sign-in for every workspace

- **GIVEN** a sign-in approved for every workspace
- **WHEN** it lists workspaces, or calls an operation for a workspace the account does not belong to
- **THEN** the list holds only the account's own workspaces, and the other call answers 404 `workspace not found`

#### Scenario: Operation that needs the full scope

- **GIVEN** a sign-in approved for `openapi:read`, or for `openapi:write`
- **WHEN** it calls an operation that requires `full`, such as ending one of the account's sessions
- **THEN** the response is 403 `insufficient_scope` without a `WWW-Authenticate` header, because signing in again cannot grant it

#### Scenario: MCP endpoint sends the client to sign in

- **GIVEN** a deployment with this surface's MCP server turned on
- **WHEN** a client initializes, lists tools or runs an operation through the MCP endpoint without a valid credential
- **THEN** the response is 401 and its `WWW-Authenticate` header points to the MCP server's sign-in metadata and names `openapi:read`

#### Scenario: Other credentials on the MCP endpoint

- **GIVEN** a valid device-flow bearer or personal access token
- **WHEN** it is presented to the MCP endpoint
- **THEN** it is accepted, and each operation run through it is admitted as if the credential had called that operation directly

### Requirement: Show what an MCP sign-in is approved for

The consent page SHALL start at read-only access, whatever the client asked for. A one-workspace sign-in SHALL belong to the workspace the page showed when the account allowed it.

#### Scenario: Agent asks for write access

- **GIVEN** a client whose authorization request asks for `openapi:write`
- **WHEN** the consent page is shown with read-only chosen
- **THEN** the page says that the client asked for read and write access and what it cannot do with read-only

#### Scenario: Workspace changed after the consent page opened

- **GIVEN** a consent page that shows one workspace, and an account that has since switched to another
- **WHEN** the account allows the client
- **THEN** it is refused with 409 `workspace_changed` and no code is issued
- **AND** the page asks the account to reload and cannot be allowed again before that

### Requirement: Authenticate a personal access token

A `dpat_` credential SHALL authenticate the account that owns it, only on operations that declare a personal-access policy; every other operation SHALL answer 403 `personal_access_token_not_supported`. The token's workspace and resource scopes SHALL decide what it reaches, and OAuth scopes SHALL NOT apply to it. Workspace discovery SHALL include the workspace owning each visible resource as well as those the workspace scope grants. An expired token SHALL answer 401 `invalid bearer`.

#### Scenario: Operation without a personal-access policy

- **GIVEN** an operation that declares no personal-access policy
- **WHEN** a `dpat_` bearer calls it
- **THEN** the response is 403 `personal_access_token_not_supported`, and the handler never runs

#### Scenario: Account discovery is bounded by the workspace scope

- **GIVEN** a token whose owner belongs to three workspaces and whose workspace scope grants two
- **WHEN** it reads the account
- **THEN** the account is readable and its workspace list contains only the two granted workspaces

#### Scenario: Workspace discovery adds the workspaces of visible resources

- **GIVEN** a token whose workspace scope selects one workspace and whose resource scope selects an app owned by another workspace the owner belongs to
- **WHEN** it lists workspaces
- **THEN** the reply contains the granted workspace and the workspace that owns the granted app, and no other workspace

#### Scenario: Workspace outside the token scope

- **GIVEN** a token scoped to workspace `ws-1` and an owner who belongs to `ws-2`
- **WHEN** it calls a workspace operation for `ws-2`
- **THEN** the response is 403 `Workspace is outside the PAT scope.`

#### Scenario: Workspace membership lost after mint

- **GIVEN** a token whose owner has left the addressed workspace
- **WHEN** it calls an operation that requires membership of that workspace
- **THEN** the response is 404 `workspace not found`, as it is for any non-member, before the token's own policy is read

#### Scenario: App outside the token scope

- **GIVEN** a token scoped to app `app-1` and an owner who belongs to the workspace of `app-2`
- **WHEN** it calls a run operation for `app-2`
- **THEN** the response is 403 `App is outside the PAT scope.`

#### Scenario: App discovery is filtered to the token scope

- **GIVEN** a token scoped to two of the owner's apps
- **WHEN** it lists apps
- **THEN** the reply contains only the two granted apps

#### Scenario: Expired personal access token

- **GIVEN** a token past its expiry
- **WHEN** it calls any operation
- **THEN** the response is 401 `invalid bearer`

### Requirement: Authenticate a resource access token

A user-managed `sk-` credential SHALL authenticate a workspace-bound machine identity with scopes `workspace:read`, `apps:read` and `apps:run`. Its live token bindings SHALL decide the workspace and app of each request. A revoked, system-managed or unknown token SHALL answer 401 `invalid bearer`.

#### Scenario: EE - AppDeploy credentials are private to deployment retrieval

- **GIVEN** a workspace with user and AppDeploy credentials
- **WHEN** a deployment uses its credential
- **THEN** ordinary token management, OpenAPI and Service API do not accept or expose it
- **AND** trusted enterprise retrieval requires an active matching workspace and every requested knowledge base to be live and bound, independently of the public API switch
- **AND** repeated enterprise revocation removes only the matching workspace's AppDeploy credential

#### Scenario: Run an app inside the bindings

- **GIVEN** a token bound to app `app-1`
- **WHEN** it calls a run operation for `app-1`
- **THEN** the run starts, because the app is normal and its Service API is on

#### Scenario: Bound workspace unavailable

- **GIVEN** a token whose bound workspace is archived or gone
- **WHEN** it calls any operation
- **THEN** the response is 403 `workspace unavailable`

#### Scenario: App outside the bindings or not runnable

- **GIVEN** a token bound to app `app-1`
- **WHEN** it calls an operation for `app-2`, for an app that is not normal, or for an app whose Service API is off
- **THEN** the response is 403 `resource_not_authorized`, and the handler never runs

#### Scenario: Account-only operation

- **GIVEN** an operation that serves only account identities, such as a workspace setting change
- **WHEN** an `sk-` bearer calls it
- **THEN** the response is 403 `unsupported_token_type`

#### Scenario: Web-app access modes do not apply

- **GIVEN** an Enterprise deployment with web-app sign-in enabled and an app whose access mode is `PRIVATE`
- **WHEN** a resource token bound to that app calls a run operation
- **THEN** the access mode and per-user grant are not checked, and the live binding decides access

#### Scenario: Revoked binding takes effect immediately

- **GIVEN** a token whose app binding was revoked
- **WHEN** it calls an operation for that app
- **THEN** the response is 403 `resource_not_authorized` on the next request, without waiting for a cache to expire

### Requirement: Authenticate an external SSO bearer

A `dfoe_` credential SHALL authenticate an external identity asserted by the deployment's SSO provider and SHALL carry the `apps:run` and `apps:read` scopes. It SHALL be accepted only on Enterprise deployments, for app discovery or on app-scoped operations that serve external identities. It SHALL reach only apps whose access mode is `PUBLIC` or `SSO_VERIFIED`, in any workspace, and console permissions SHALL never apply to it. On those app-scoped operations the caller acts as an end user of the addressed app.

#### Scenario: SSO branch of the device flow

- **WHEN** a caller requests `GET /openapi/v1/oauth/device/sso-initiate`, completes at the identity provider, and returns to `GET /openapi/v1/oauth/device/sso-complete`
- **THEN** `GET /openapi/v1/oauth/device/approval-context` and `POST /openapi/v1/oauth/device/approve-external` complete approval with the approval-grant cookie and `X-CSRF-Token`, the pending poll returns the token, and none of these routes requires an operation bearer or appears in the operation catalog

#### Scenario: SSO branch without an Enterprise licence

- **GIVEN** a deployment without a valid Enterprise licence
- **WHEN** a caller requests any external-SSO route
- **THEN** the response is 404, so the route is indistinguishable from one that does not exist

#### Scenario: External identity discovers permitted apps without an app id

- **GIVEN** a licensed Enterprise deployment and a valid `dfoe_` bearer
- **WHEN** the caller requests `GET /openapi/v1/apps`
- **THEN** the response is 200 with a paginated list of apps available to external identities, without resolving the caller as an end user of any app

#### Scenario: External identity runs a signed-in app

- **GIVEN** a `dfoe_` bearer for `external@example.com` and an app whose access mode is `SSO_VERIFIED`
- **WHEN** the bearer calls a run operation on that app
- **THEN** the run starts as the end user keyed by that email

#### Scenario: Non-Enterprise deployment

- **GIVEN** a deployment that is not Enterprise
- **WHEN** an authenticated `dfoe_` bearer calls a route that serves external identities
- **THEN** the response is 403 `external_sso_requires_ee`

#### Scenario: Workspace-level operation does not serve external identities

- **GIVEN** a `dfoe_` bearer
- **WHEN** it calls a workspace-level operation that does not address an app
- **THEN** the response is 403 `unsupported_token_type`

#### Scenario: App mode excludes external identities

- **GIVEN** an app whose access mode is `PRIVATE_ALL` or `PRIVATE`
- **WHEN** a `dfoe_` bearer calls a run operation on it or reads its detail
- **THEN** the response is 403 `subject_not_allowed_for_access_mode`

#### Scenario: Asserted email belongs to a Dify account

- **GIVEN** an SSO assertion whose email is already a Dify account
- **WHEN** the SSO completion runs
- **THEN** it refuses with `email_belongs_to_dify_account` rather than linking the identities

### Requirement: Serve an operation only the identities and scopes it declares

Each operation SHALL declare the identities it serves and the scope it requires. An identity it does not serve SHALL answer 403 `unsupported_token_type`. One without the required scope SHALL answer 403 `insufficient_scope`, except that `full` satisfies every scope, a personal access token is authorized by its own policy instead, and an MCP sign-in bearer is held to the access its account approved.

#### Scenario: Identity the operation does not serve

- **GIVEN** an operation that serves only account identities
- **WHEN** an external SSO bearer calls it
- **THEN** the response is 403 `unsupported_token_type`, and the handler never runs

#### Scenario: Missing scope

- **GIVEN** an operation requiring `workspace:write` and an identity whose declared scopes do not include it
- **WHEN** the operation is called
- **THEN** the response is 403 `insufficient_scope`

#### Scenario: Full scope satisfies a route scope

- **GIVEN** a device-flow account bearer carrying `full`
- **WHEN** it calls an operation requiring `workspace:write`
- **THEN** the scope check passes, and only the route's remaining admission requirements decide the outcome

#### Scenario: Personal access token is not scope-checked

- **GIVEN** a `dpat_` bearer on an operation that declares both a personal-access policy and a scope
- **WHEN** the operation is called
- **THEN** the personal-access policy decides access, and a missing OAuth scope alone does not refuse it
