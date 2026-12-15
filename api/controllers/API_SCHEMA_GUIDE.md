# API Schema Guide

This guide describes the expected Flask-RESTX + Pydantic pattern for controller request payloads, query
parameters, response schemas, and Swagger documentation.

## Principles

- Use Pydantic `BaseModel` for request bodies and query parameters.
- Use `fields.base.ResponseModel` for response DTOs.
- Keep runtime validation and Swagger documentation wired to the same Pydantic model.
- Prefer explicit validation and serialization in controller methods over Flask-RESTX marshalling.
- Do not add new Flask-RESTX `fields.*` dictionaries, `Namespace.model(...)` exports, or `@marshal_with(...)` for migrated or new endpoints.
- Do not use `@ns.expect(...)` for GET query parameters. Flask-RESTX documents that as a request body.

## Console EndUser auth discovery

The authenticated Console `/console/api/features` endpoint uses `ConsoleFeatureResponse` to extend workspace features
with the required boolean `end_user_auth_enabled`. It reports `CONSOLE_END_USER_AUTH_ENABLED`, which defaults to false
in every deployment edition and controls whether Console exposes EndUser authentication configuration for workflow
tool nodes. The response field has no default: a missing field or failed query is unknown configuration, not a
confirmed disabled capability.

This is a Console frontend entry-point gate, not a runtime authorization switch. It is independent of
`WEBAPP_ACCOUNT_PASSPORT_ENABLED` and `END_USER_AUTH_ALLOW_ANONYMOUS`; it neither enables WebApp login or Guest personal
Connections nor disables execution of existing workflows. Web `/api/parameters` retains its separate
`account_login_enabled` and `allow_anonymous_end_user_auth` policies.

The same authenticated response reports `webapp_account_login_enabled` from `WEBAPP_ACCOUNT_PASSPORT_ENABLED`.
The Console sidebar uses this required boolean to show the **Visited apps** entry when Account login is available.

These fields add no I/O or state changes to the existing workspace feature request. Account admission,
query failure behavior, SSR timing, and cache ownership are unchanged. The shared `FeatureModel`,
public Console and Web `/system-features` responses, and backend authorization rules remain unchanged.

## Public System Features Contract

The Console and Web `/system-features` endpoints share `SystemFeatureModel`. They are unauthenticated and may be
requested during root SSR, so treat this response as a minimal public bootstrap allowlist. It is not a general
configuration endpoint, a feature registry, or a mirror of environment and Enterprise settings. Existing fields are
legacy inventory and do not establish precedent for new fields.

Apart from the explicit Agent tracing exception below, a new field is eligible only when all of the following are true:

1. Both Console and Web have named production consumers for the field.
2. Both consumers need the value before authentication and tenant/workspace bootstrap to render initial state or
   choose an authentication flow.
3. The value varies at runtime or by deployment and cannot be safely derived from an existing public contract.
4. The value is non-sensitive, safe to disclose without authentication, and has stable public API semantics.
5. Sending the value on every root bootstrap is demonstrably clearer and cheaper than a consumer-owned query.

Do not add:

- Backend-only policy or enforcement inputs, including security decisions, upload limits, or integration toggles.
- Console-only or Web-only configuration.
- Tenant, workspace, account, permission, billing-detail, or other post-authentication state.
- Provider payloads, operational diagnostics, large nested objects, or values without active consumers.
- Speculative fields added for possible future use.

Route excluded values to their actual owner:

- Keep backend enforcement behind a narrow service method or domain policy.
- Serve post-authentication state from an authenticated domain endpoint.
- Serve surface-specific bootstrap state from a Console- or Web-specific endpoint and account for its SSR, caching,
  and failure cost explicitly.
- Load large, slow, or page-specific data lazily through a consumer-owned query.

### Web Account login discovery

The Web `/api/system-features` endpoint extends the shared snapshot with a Web-only
`WebSystemFeatureResponse`. Its required `console_web_url` lets anonymous WebApp
clients discover the Web console base endpoint that hosts the Account login flow even
when `/account/profile` returns 401. It comes from `CONSOLE_WEB_URL` regardless of
`WEBAPP_ACCOUNT_PASSPORT_ENABLED`, preserves deployment base paths, removes trailing
slashes, and uses an empty string for the same-origin root. The `/signin` route belongs
to the Console; WebApp clients compose it from the base URL and keep owning their return
targets and PKCE proofs. The Console endpoint and shared `SystemFeatureModel` remain
unchanged.

This extension adds one scalar to the existing Web bootstrap request, no extra I/O,
and no credentials. Existing SSR timing, caching ownership, and query failure behavior
are unchanged. Clients must not interpret a failed bootstrap request or a missing
field as confirmed disabled login.

### Console WebApp discovery

The Console `/console/api/system-features` endpoint extends the shared snapshot
with `ConsoleSystemFeatureResponse.webapp_url`. Console clients can discover the
WebApp frontend before Account or workspace bootstrap, without querying an
authenticated App detail endpoint. This required string comes from `APP_WEB_URL`,
falling back to `CONSOLE_WEB_URL` when unset. Deployment base paths are preserved,
trailing slashes are removed, and an empty string means the same-origin root.
Request hosts and forwarding headers never supply this address. The shared
`SystemFeatureModel` and Web bootstrap response do not expose this Console-only field.

This extension adds one scalar to the existing Console bootstrap request with no
extra I/O, credentials, or state changes. SSR timing, caching ownership, and feature
query failure behavior stay unchanged. A missing field or failed request must not
be interpreted as confirmed same-origin configuration. WebApp availability is
independent of whether Account login is enabled; this URL grants no access.

### Console login return targets

`GET /console/api/login` and `GET /console/api/oauth/login/{provider}` accept
root-relative `redirect_url` values, such as `/my-apps?sort=recent#details`.
`is_end_user` is a frontend navigation hint; clients select the existing
`mode=end_user` API contract to request End User login.

Issuing a PKCE grant for an App or the personal portal records the earliest known End User event in
`accounts.be_end_user_at`; redeeming the grant does not. Issuing a legacy direct portal session records
that same event. This includes handoffs that reuse an existing Account session.
An unauthenticated probe, ordinary Console sign-in, and App execution do not record onboarding.
Previously recorded first App use is retained as a historical baseline; `NULL` means no event is known.

Both relative paths and absolute URLs are untrusted input. Absolute targets must
match the configured origin exactly: same scheme, host, and effective port. The
resolver rejects credentials in the authority, protocol-relative references,
backslashes, control characters, and dot segments (including percent-encoded
ones), and it rebuilds the response URL from the configured origin instead of
echoing the supplied host. Route restrictions then apply to the resolved path.

Console OAuth resolves relative returns against `CONSOLE_WEB_URL`. End User
portal and App returns use `APP_WEB_URL`, falling back to `CONSOLE_WEB_URL` when
unset. OAuth resume URLs for `/signin` still use the Console base so clients can
finish the handoff after sign-in. These bases come from deployment configuration,
not the API request host. Relative targets can omit the deployment prefix or
include it once, and query strings and fragments are preserved.

End User admission and route restrictions still apply. App returns require a
PKCE-bound handoff. Previously allowed absolute portal URLs on Console continue
to work for legacy cookie-sharing deployments.

#### Personal portal login across sites

1. On the WebApp origin, keep a fresh PKCE verifier in the initiating tab and
   send only its S256 `code_challenge` and the personal `redirect_url` to Console
   sign-in. Do not send an `app_code`. OAuth may resume the same Console `/signin`
   URL as a published App, or take a portal return and challenge directly.
2. On Console, call `GET /console/api/login?mode=end_user` with the return URL
   and challenge. With no Account session it returns `logged_in: false`. After
   sign-in (including OAuth or silent refresh), it returns `logged_in: true`,
   the validated WebApp portal `redirect_url`, and an opaque `login_code`.
   Return the code to that destination, never a Console token or the verifier.
3. From the WebApp page, match the return to the tab's pending login and POST
   `{login_code, code_verifier}` to `/api/account/session` on the Web API. The
   endpoint requires the WebApp Origin and returns only `{"result":"success"}`.
   Its HttpOnly cookie authenticates `GET /api/account/profile` without App or
   workspace scope. Discard the transaction and remove the code from the address bar.

Portal and App codes are not interchangeable. Each can be redeemed once and
expires within 60 seconds or at the Console login expiry, whichever comes first.
A wrong verifier does not consume a valid code. Neither a broader cookie domain
nor third-party cookies are required. If the Web API host is outside the configured
Console `COOKIE_DOMAIN`, the Web cookie is host-only. Requests without a challenge
retain the legacy direct-cookie behavior; do not use that flow across unrelated sites.

### Agent tracing deployment discovery exception

`agent_tracing_api_collection_enabled` is an explicit deployment-discovery exception to the pre-authentication
consumer requirements above. Both public Console and Web `/system-features` responses expose the same required
boolean from `OPS_AGENT_TRACE_ENABLED`; the authenticated Console tracing configuration and Workflow inheritance
surfaces consume it independently of workspace, application, or provider configuration. It has no schema default:
a missing field must not be mistaken for a confirmed disabled deployment.

This field reports only the API collection gate. It grants no configuration, credential, or log access and says
nothing about Agent runtime, worker, or provider health, export acknowledgement, or platform queryability. The
exception does not admit other environment settings or integration toggles, or broaden this response into a
configuration registry. Keep workspace policy and entitlements in their authenticated owners.

The existing Console and Web bootstrap requests gain one boolean and no additional configuration or provider I/O.
Their authentication, SSR request timing, and cache ownership are unchanged; consumers must retain an unknown
state when the response is missing or fails rather than infer a disabled or healthy deployment.

Every pull request that adds a System Features field must:

- Name both production consumer paths and explain why they require the value before authentication. For the named
  Agent tracing exception, document the authenticated Console consumers and intentional shared Web exposure instead.
- Document the root SSR request, payload, caching, and failure-mode impact.
- Update the Pydantic owner, regenerate OpenAPI Markdown and TypeScript/Zod contracts, and update shared fixtures.
- Add Console and Web schema regression coverage. Do not hand-edit generated contracts or add compatibility defaults.

Reviewers should reject a field when its owner, pre-authentication need, or consumers are unclear.

## Naming

- Request body models: use a `Payload` suffix.
  - Example: `WorkflowRunPayload`, `DatasourceVariablesPayload`.
- Query parameter models: use a `Query` suffix.
  - Example: `WorkflowRunListQuery`, `MessageListQuery`.
- Response models: use a `Response` suffix and inherit from `ResponseModel`.
  - Example: `WorkflowRunDetailResponse`, `WorkflowRunNodeExecutionListResponse`.
- Use `ListResponse` or `PaginationResponse` for wrapper responses.
  - Example: `WorkflowRunNodeExecutionListResponse`, `WorkflowRunPaginationResponse`.
- Keep shared models in `fields/*_fields.py`. When an API surface has a dedicated schema package, place its
  endpoint-specific models there: Service API dataset schemas use `fields/service_api/`, organized by domain.
  Other endpoint-specific models may remain near their controller.
- Schema modules under `fields/` must not import controllers. Preserve distinct API contracts when similarly named
  models have different validation or serialization behavior.

## Registering Models For Swagger

Use helpers from `controllers.common.schema`.

```python
from controllers.common.schema import (
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from libs.helper import dump_response
```

Register request payload and query models with `register_schema_models(...)`:

```python
register_schema_models(
    console_ns,
    WorkflowRunPayload,
    WorkflowRunListQuery,
)
```

Register response models with `register_response_schema_models(...)`:

```python
register_response_schema_models(
    console_ns,
    WorkflowRunDetailResponse,
    WorkflowRunPaginationResponse,
)
```

Response models are registered in Pydantic serialization mode. This matters when a response model uses
`validation_alias` to read internal object attributes but emits public API field names. For example, a response model
can validate from `inputs_dict` while documenting and serializing `inputs`.

## Request Bodies

For non-GET request bodies:

1. Define a Pydantic `Payload` model.
2. Register it with `register_schema_models(...)`.
3. Use `@ns.expect(ns.models[Payload.__name__])` for Swagger documentation.
4. Validate from `ns.payload or {}` inside the controller.

```python
class DraftWorkflowNodeRunPayload(BaseModel):
    inputs: dict[str, Any]
    query: str = ""


register_schema_models(console_ns, DraftWorkflowNodeRunPayload)


@console_ns.expect(console_ns.models[DraftWorkflowNodeRunPayload.__name__])
def post(self, app_model: App, node_id: str):
    payload = DraftWorkflowNodeRunPayload.model_validate(console_ns.payload or {})
    result = service.run(..., inputs=payload.inputs, query=payload.query)
    return dump_response(WorkflowRunNodeExecutionResponse, result)
```

## Query Parameters

For GET query parameters:

1. Define a Pydantic `Query` model.
2. Register it with `register_schema_models(...)` if it is referenced elsewhere in docs, or only use
   `query_params_from_model(...)` if a body schema is not needed.
3. Use `@ns.doc(params=query_params_from_model(QueryModel))`.
4. Validate from `request.args.to_dict(flat=True)` or an explicit dict when type coercion is needed.

```python
class WorkflowRunListQuery(BaseModel):
    last_id: str | None = Field(default=None, description="Last run ID for pagination")
    limit: int = Field(default=20, ge=1, le=100, description="Number of items per page (1-100)")


@console_ns.doc(params=query_params_from_model(WorkflowRunListQuery))
def get(self, app_model: App):
    query = WorkflowRunListQuery.model_validate(request.args.to_dict(flat=True))
    result = service.list(..., limit=query.limit, last_id=query.last_id)
    return dump_response(WorkflowRunPaginationResponse, result)
```

Do not do this for GET query parameters:

```python
@console_ns.expect(console_ns.models[WorkflowRunListQuery.__name__])
def get(...):
    ...
```

That documents a GET request body and is not the expected contract.

## Responses

`204 No Content` responses must not serialize a response body. Return the status using the established controller pattern;
do not return a dictionary, response model, or other payload.

Response models should inherit from `ResponseModel`:

```python
class WorkflowRunNodeExecutionResponse(ResponseModel):
    id: str
    inputs: Any = Field(default=None, validation_alias="inputs_dict")
    process_data: Any = Field(default=None, validation_alias="process_data_dict")
    outputs: Any = Field(default=None, validation_alias="outputs_dict")
```

Document response models with `@ns.response(...)`:

```python
@console_ns.response(
    200,
    "Node run started successfully",
    console_ns.models[WorkflowRunNodeExecutionResponse.__name__],
)
def post(...):
    ...
```

Serialize explicitly:

```python
return dump_response(WorkflowRunNodeExecutionResponse, workflow_node_execution)
```

`dump_response(...)` is the preferred response serialization helper for a single Pydantic response DTO. It validates
with `from_attributes=True` and returns `model_dump(mode="json")`, so SQLAlchemy models, plain objects, dictionaries,
Pydantic aliases, computed fields, and `datetime` values are serialized consistently.

For wrapper responses, pass a dictionary with the public wrapper fields:

```python
return dump_response(
    WorkflowRunPaginationResponse,
    {
        "data": workflow_runs,
        "page": page,
        "limit": limit,
        "has_more": has_more,
    },
)
```

If the service can return `None`, translate that into the expected HTTP error before validation:

```python
workflow_run = service.get_workflow_run(...)
if workflow_run is None:
    raise NotFound("Workflow run not found")

return dump_response(WorkflowRunDetailResponse, workflow_run)
```

Use manual `model_validate(...).model_dump(...)` only when the endpoint needs behavior that `dump_response(...)` does
not provide, such as returning a non-dict payload, intentionally excluding fields, or composing a `(body, status)` tuple.

## Public access-error contracts

IP-policy denials must be indistinguishable from each surface's native
authentication/not-found errors. The Gateway terminates denied requests before
execution; Core owns the corresponding native error baselines. Keep their JSON
bytes (sorted keys, compact separators, no trailing newline), status and
application-owned headers aligned. Do not add policy names, internal reasons,
`ip_access_denied`, or a policy-specific response header.

| Surface | Error contract |
| --- | --- |
| Service API | 401 `unauthorized`, `Access token is invalid`; missing/malformed Bearer uses `Authorization header must be provided and start with 'Bearer'` |
| OAuth OpenAPI | Its own 401 `unauthorized` / `invalid_token`, not the Service API's token message |
| MCP | 404 JSON-RPC `-32600` / `Server Not Found`, echoing a string/number request ID or null |
| Workflow Webhook | 404 standard Werkzeug `NotFound()` HTML without capability ID/private detail; not JSON |
| Plugin callback | 404 JSON `{"error":"Endpoint not found"}`; not the Workflow Webhook HTML |
| WebApp | Canonical 404 `app_not_found` / `App not found.`, with optional trusted `client_ip` |
| HITL form / upload | Native form 404 / invalid-upload-token 403, not a WebApp error page |

These errors use `Cache-Control: no-store`. JSON uses `Content-Type:
application/json`; Workflow Webhook uses `text/html; charset=utf-8`. Service API
401 also includes `WWW-Authenticate: Bearer realm="api"`; OpenAPI preserves its
native challenge/extra fields. For callers: if an API key is confirmed correct,
contact the App administrator to check whether the source IP is allowed.

MCP resolves unavailable identity before validating an invocation. Its error-only
ID parser accepts at most 64 KiB of strict UTF-8 JSON, nesting depth 64; absent,
invalid or oversized IDs become null. Numeric lexemes retain precision. Allowed
requests retain their existing body and protocol-validation path. Do not create
EndUsers or execute tools just to construct a not-found response.

MCP identity preflight uses a short read session that ends before body reads or
parsing. Normal execution rechecks the same server/App/tenant identity in its
own transaction and uses fresh ORM objects; deletion, disabling or rebinding
during parsing must not execute against the stale identity. Construct opaque
404 responses outside both sessions. The error ID reader reuses existing raw
Werkzeug body-cache bytes without changing that cache, and otherwise reads at
most the limit plus one sentinel byte; it must not use unbounded `get_data()`
for unknown-length bodies. This error-only limit does not cap valid MCP bodies.

Real dependency failures stay fail-closed errors, not a missing-policy allow.
The Gateway can present an unresolved canonical WebApp reference as opaque404
while still terminating the request; it must never forward it because the
read-side miss could be replication lag. Internal audit/metrics retain the true
policy-denied or resolution-failure reason even though the public response does
not disclose it.

### WebApp and Console 404 metadata

The Web and Console blueprints add optional request-local `client_ip` metadata
to their JSON app-not-found responses. This is transport error metadata,
not an App property, a new endpoint, or a field in successful response DTOs.

- Missing WebApps and network-policy denials use only `code: app_not_found`, `message: App not found.`,
  `status: 404` and optional `client_ip`. Strip exception-specific details that
  would reveal whether an App exists. Authenticated Console management errors
  preserve their original code/message/extra fields.
- A typed `app_not_found` 404 is eligible. Generic 404s are eligible only for
  matched GET app-identity routes: Web bootstrap (`site`, `parameters`, `meta`,
  `passport`, `login/status`, `webapp/access-mode`) and Console App/Agent,
  installed-App detail/parameters/meta, and trial-App detail/parameters.
- The field is a single normalized IP resolved using the configured trusted
  proxy boundary. Do not accept a caller's query/body IP or use unverified
  forwarding headers. If trust configuration or resolution is unavailable,
  omit `client_ip` instead of guessing a proxy address or changing the 404 to 503.
- These eligible errors use `Cache-Control: no-store`, because their IP metadata
  must not be shared between callers through URL-based error caching.
- An otherwise shareable WebApp disabled by quota returns `403 webapp_disabled` with the
  message `App unavailable` and no IP or billing details. This is not an IP denial.
- Manually closed or unpublished WebApp identities use the same 404 as missing Apps; arbitrary
  400s, auth errors and dependency503s do not. Public login/status and access-mode
  must validate a supplied App reference even when user authentication is disabled.
- HITL keeps its own canonical form/token error; no App IP is attached. Ordinary
  resource404s, unmatched routes, streams and Inner API contracts are unchanged.
  In particular, an authenticated Console trial403 is not converted to404.

For example, either an unavailable Web passport or a Gateway WebApp denial is:

```json
{
  "code": "app_not_found",
  "message": "App not found.",
  "status": 404,
  "client_ip": "203.0.113.42"
}
```

The existing frontend error transport already accepts optional `client_ip`;
success OpenAPI/TypeScript/Zod/oRPC contracts do not change for this enrichment.
Add coverage at the final serialized-response boundary, including exceptions
with their own `data`, so Flask-RESTX cannot silently discard the metadata.
## Error Responses

Every 4xx/5xx response is documented with the surface's error body: `ErrorResponse` (`code`, `message`, `status`,
optional `params`/`details`) on Console, Web and Service API, and `ErrorBody` on `/openapi/v1`. Every operation also
documents a `default` error response with that open body. Responses that declare their own error schema keep it.

Errors come in two kinds, told apart by how the client handles them, not by their shape:

- **Generic** errors can answer any operation and the client handles them centrally: authentication, bootstrap state
  (`not_setup`, `account_not_initialized`), forced logout, validation (`invalid_param`), rate limits, unexpected
  failures. The `default` error covers them and no operation lists them. Werkzeug exceptions and exceptions with a
  dedicated handler (`ValueError`, `NoPermissionError`, and others registered through
  `ExternalApi.document_error_handler`) are generic by construction; business-shaped errors that the client still
  handles centrally are declared once, where the surface is built, with `api.document_generic_errors(...)`
  (see `controllers/console/__init__.py`). An operation that documents a generic error gets nothing for it.
- **Business** errors name an outcome the caller branches on for that operation: `HTTPException` subclasses that
  declare an `error_code`. They are listed per operation so clients can narrow on `code`.

A handler lists the business errors its own call chain can answer with, using `@error_responses(SomeError, ...)` from
`libs.external_api`. A
view decorator documents its own errors on the wrapper it returns: `return document_errors(decorated, SomeError)`.
Guards in a Resource's `method_decorators` are documented on the class with `document_errors(ResourceClass, ...)`.
Listing a Werkzeug exception, a handled exception, or a `BaseHTTPException` subclass that keeps the placeholder
`error_code` is an error. View decorators must keep `__apidoc__` from
the view they wrap (`functools.wraps` does, unless `updated=()`; then add `"__apidoc__"` to `assigned`).

Declarations are written and reviewed by hand; nothing infers them from the code. Declare what the operation's
own call chain can answer with, not everything a shared translator knows how to map: a `_raise_*_error` helper that
dispatches on `isinstance` may serve several operations, and only the branches the operation's service call can
reach belong on it. An earlier revision of this contract shipped a static linter for this; it could neither see
through `application_services()` nor tell which branch of a shared translator an operation reaches, so its output
had to be corrected by hand anyway and it was dropped.

One gate checks served responses. Every 4xx/5xx JSON response an `ExternalApi` serves in a controller unit test is
checked against that API's generated document (`tests/helpers/unit/controllers/error_contract.py`). The body must be
the standard error body, unless the status declares its own model, and its `code` must be one the operation documents
for that status or one of the surface's generic codes (`ExternalApi.implicit_error_codes`). A new business error
without a declaration fails there on every path a test exercises, so give a new error path a test that serves it.

Each documented code is one shared component, `{Code}Error` (`draft_workflow_not_sync` documents as
`DraftWorkflowNotSyncError`): the error body with `code` and `status` fixed, plus the class's `details_model` (a
Pydantic model) when it declares one. The response of its status references it; several codes on one status are an
`anyOf`, and a status that also declares its own model keeps it beside them. Within a surface a code maps to one
status, and classes that share a code must agree on its status and details; the document fails to build otherwise.
Statuses that no handler or decorator documents keep the open error body.

Signal errors by raising, not by returning `(body, status)`:

- Raise a `BaseHTTPException` subclass so the body carries `code`, `message` and `status` and the code can be
  documented. Do not call `flask_restx.abort` with a message or extra fields; it replaces the standard body.
- Services and core raise domain exceptions; controllers translate them. An HTTP exception raised inside a service
  reaches the wire with whatever code its class declares and no operation documents it; the existing ones are legacy.
- Raise `libs.exception.RelayedHTTPError` for a code and status relayed from a downstream service at runtime. It emits
  the standard body; the operation's open `default` error already documents it, since its codes are not known per
  class, so listing it in `error_responses` adds nothing to the document.
- An endpoint that must keep a legacy error body (for example `{"error": message}`) declares it with
  `@ns.response(status, ..., Model)` so the contract describes what the client receives.
- Renaming an `error_code` changes the wire contract: clients branch on it, and the Service API list is published.
  Treat it as a breaking change.

## Legacy Flask-RESTX Patterns

Avoid adding these patterns to new or migrated endpoints:

- `ns.model(...)` for new request/response DTOs.
- Module-level exported RESTX model objects such as `workflow_run_detail_model`.
- `fields.Nested({...})` with raw inline dict field maps.
- `@marshal_with(...)` for response serialization.
- `@ns.expect(...)` for GET query params.

Existing legacy field dictionaries may remain where an endpoint has not yet been migrated. Keep that compatibility local
to the legacy area and avoid importing RESTX model objects from controllers.

## Verifying Swagger

For schema and documentation changes, run focused tests and generate Swagger JSON from the repository root:

```bash
uv run --project api pytest api/tests/unit_tests/controllers/common/test_schema.py
uv run --project api pytest api/tests/unit_tests/dev/test_generate_swagger_specs.py api/tests/unit_tests/controllers/service_api/test___init__.py
uv run --project api python api/dev/generate_swagger_specs.py --output-dir /tmp/dify-openapi-check
```

Inspect affected endpoints with `jq`. Check that:

- GET parameters are `in: query`.
- Request bodies appear only where the endpoint has a body.
- Responses reference the expected `*Response` schema.
- Response schemas use public serialized names, not internal validation aliases like `inputs_dict`.

## Service API Documentation Handoff

The `dify-docs` repository imports `service-openapi.json` for the `/v1` API. It keeps a pinned export and adds
descriptions, examples, translations, and existing page URLs through documentation annotations. Fields, constraints,
references, response statuses, and security come from this repository's export.

Verify the public schema against request validation and response serialization, including intentional schema overrides
and excluded fields. Fix an inaccurate contract here and regenerate it before updating the documentation snapshot.
Record the full source commit SHA when handing off the export. For coordinated changes that are not committed yet,
also provide the source patch used to produce it; replace that patch with a clean committed export after merging.

The manual import, annotation review, build, and validation commands live in `tools/api-pipeline/README.md` in
`dify-docs`. Regenerate this repository's OpenAPI Markdown and TypeScript/Zod contracts whenever their inputs change.

## Catalog metadata on /openapi/v1

Every `@endpoint` on `/openapi/v1` declares `op` (dotted lowercase id), `kind`
(`object|list|sse|text|file`) and a one-line `summary`; they live on the route's
`EndpointSpec`. `controllers/openapi/_catalog.py` derives the rest (input schema, bind,
tags) from the route and its Pydantic models. Files are declared in the body model with
`UploadPart`; never add a separate files decorator or parse `request.files` in a handler.
Run ops are per app mode (`console_app.<mode>.run`), each a self-contained route with the exact
body that mode takes.
Next steps for the caller go in a `hints` field (see `_hints.py`); `hints` is reserved.
Frozen after release: kind names, bind values, the pagination envelope, and any field the
CLI's fold table reads from an SSE event. Breaking input changes get a new op id; the old
one stays and is marked `deprecated=True`.
