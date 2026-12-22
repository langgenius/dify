# OpenAPI Endpoint Design

## Purpose

Define the transport contract of the `/openapi/v1` HTTP surface: how one operation is declared, how requests are admitted, validated and bound at the API boundary, and how typed responses, recovery hints and stable errors are shaped. This surface is distinct from the Console, Service and Web API surfaces; their contracts do not apply here. This specification covers only the design layer every operation shares, not any business operation inventory. Domain operations, resources and field examples in this document are synthetic. Credential kinds and the resource rules of each caller identity are owned by [OpenAPI Authentication](../openapi-auth/spec.md); the published per-operation machine contract is owned by [OpenAPI Operation Catalog](../openapi-operation-catalog/spec.md).

## Requirements

### Requirement: Declare one operation contract

Each catalog operation on the versioned surface SHALL use a distinct dotted lowercase id and a single route contract for summary, response kind, validation models and catalog metadata. The declared validation model and the enforced validation SHALL be the same model. Operations the deployment edition does not expose SHALL NOT be reachable at all.

#### Scenario: Operation ids are unique

- **GIVEN** a deployment exposing the synthetic operations `get.widget_record` and `create.widget_record`
- **WHEN** a developer adds another operation that reads a widget by an external id
- **THEN** the new operation uses a distinct id such as `find.widget_record`; a repeated id is not a supported way to publish two operations

#### Scenario: Declaration contents

- **GIVEN** any operation on this surface
- **THEN** its single declaration carries the dotted id (such as `get.widget_record`), a one-line summary, a response kind of `object`, `list`, `sse`, `text` or `file`, its query and body validation models, and catalog metadata: `internal` (hidden from default client listings), `deprecated` (kept for compatibility only), an optional effect override and optional complete example inputs

#### Scenario: Edition-disabled operation is absent, not forbidden

- **GIVEN** an operation whose declared editions do not include the running deployment edition
- **WHEN** any caller requests its path, with or without a valid bearer token
- **THEN** the system answers 404 before any bearer token is read, so the caller cannot probe whether the route exists elsewhere

### Requirement: Validate and bind requests at the API boundary

The system SHALL validate query parameters and request bodies against the operation's declared models before the handler runs, rejecting failures with 422. Handlers SHALL receive only validated values, and the same model SHALL serve JSON and multipart requests indistinguishably. File parts SHALL only fill fields the model declares as file uploads.

#### Scenario: Sanitized validation failure

- **GIVEN** an operation `get.widget_record` whose query model declares required string `workspace_id` and integer `limit`
- **WHEN** a caller sends `GET /openapi/v1/widgets?limit=5` with a valid bearer token and no `workspace_id`
- **THEN** the system answers 422 with `message` `Request validation failed`, the handler never runs, and `details` carries one entry per violation with `type`, `loc` (string or integer path segments) and `msg` — without echoing submitted payload values or library version URLs

```json
{
  "code": "invalid_param",
  "message": "Request validation failed",
  "status": 422,
  "details": [{ "type": "missing", "loc": ["workspace_id"], "msg": "Field required" }]
}
```

#### Scenario: Repeated query parameters fill list fields

- **GIVEN** a query field typed as a list
- **WHEN** the URL repeats the parameter, as in `?tags=a&tags=b`
- **THEN** the validated value is the ordered list of the repeated values

#### Scenario: Multipart file part encoding

- **GIVEN** an operation `import.widget_bundle` whose body declares file field `bundle` and object field `attachments` taking named files
- **WHEN** a caller posts multipart parts `bundle` (one file), `attachments[spec]` (one file), `attachments[pages][]` (two files) and part `label` with JSON text `"demo"`
- **THEN** the handler receives `bundle` as one file object, `attachments.spec` as one file object, `attachments.pages` as a list of two file objects and `label` as the string `demo` — every non-file part is JSON text under its own part name, and the accepted file part shapes are exactly `field`, `field[]`, `field[key]` and `field[key][]`

#### Scenario: Stray file part rejected

- **GIVEN** the same operation
- **WHEN** a caller sends a file part named `label`, a malformed part name, a duplicate placement, or JSON text under a file field's name
- **THEN** the system answers 422 with code `invalid_param`, because only declared file fields may carry file parts, and the handler never runs

#### Scenario: Oversized request

- **GIVEN** a route with declared size and part-count limits
- **WHEN** a request exceeds them
- **THEN** the system answers 413 with code `request_entity_too_large`

### Requirement: Admit a request before dispatch

The system SHALL admit every catalog operation before dispatch: credential authentication first, as defined by [OpenAPI Authentication](../openapi-auth/spec.md), then every admission requirement the operation declares. Public bootstrap routes SHALL be reachable without an operation bearer or catalog fingerprint. Browser approval and denial are not public bootstrap requests: they require Console account admission, even though they are not catalog operations.

#### Scenario: Guard order

- **GIVEN** any guarded catalog operation
- **THEN** the evaluation order is: edition gate first (404 before any bearer is read), then the enterprise licence check on enterprise deployments (403 before a missing-bearer 401), then bearer feature availability (503), then credential authentication, which rejects a missing credential and every invalid credential as [OpenAPI Authentication](../openapi-auth/spec.md) defines

#### Scenario: Bootstrap operations need no token

- **WHEN** a caller requests `GET /openapi/v1/_health`, `GET /openapi/v1/_version`, `GET /openapi/v1/_catalog`, the public OAuth device-flow routes under `/openapi/v1/oauth/` — device code, token and lookup, not the browser approval or denial routes — or, on a licensed Enterprise deployment, the external-SSO routes `sso-initiate`, `sso-complete`, `approval-context` and `approve-external` — without any token
- **THEN** the system answers them without authentication, and none of them appear in the operation catalog

#### Scenario: Admission failure prevents dispatch

- **GIVEN** an authenticated caller and an operation failing an admission requirement, such as the catalog fingerprint guard or a token-kind permission check
- **WHEN** the caller sends the request
- **THEN** the system answers with the requirement's status and code, the handler never runs, and no admission-side database change is committed

### Requirement: Expose typed responses and recovery hints

The system SHALL serialize typed JSON operation responses from their declared response models using the model's serialized field names and declared status code. Paginated list operations SHALL answer one pagination envelope shape. The field name `hints` is reserved on this surface and SHALL follow one exact structure wherever it appears.

#### Scenario: Typed serialization

- **GIVEN** an operation declaring response model and status
- **THEN** the response body is the model serialized by its public field names at the declared status, and a handler may override status or add headers per response; a stream operation is served as SSE unless the request asks for a job, and text and file operations return their own media types rather than a JSON envelope

#### Scenario: Stream operation answered as a job

- **GIVEN** an operation of kind `sse` on a workflow or chatflow app
- **WHEN** a caller sends it with header `X-Dify-Stream-Result: job`
- **THEN** the run starts as a background job and the response is the JSON job state instead of a stream; `X-Dify-Job-Wait-Seconds` (0 to 10, default 10) bounds how long the call waits for a result, `Idempotency-Key` makes a repeated start return the first job, and any other value of `X-Dify-Stream-Result`, or none, streams
- **AND** with the job header, an invalid `X-Dify-Job-Wait-Seconds` or `Idempotency-Key` value answers the sanitized 422 with `loc` naming that header, and a chat, agent-chat or completion app answers 422 `job_not_supported` with a hint to call without the job header

#### Scenario: Paginated envelope with next-page hint

- **GIVEN** operation `get.widget_record` listing 25 widgets with default pagination — `page` default 1 and minimum 1, `limit` default 20, minimum 1, maximum 100
- **WHEN** a caller requests the first page
- **THEN** the body has `page` 1, `limit` 20, `total` 25, `has_more` true, `data` with 20 rows, and `hints` contains one entry with `summary` `Next page`, `op` `get.widget_record` and `input` echoing the call's input with `page` 2

#### Scenario: Hint structure

- **GIVEN** any response carrying server-built next steps
- **THEN** each hint has exactly `summary` (string), `op` (the operation id to call next), `input` (a ready-to-send input object, unknown values null) and optional `form` (a list of field objects, or null)

#### Scenario: Last page has no next-page hint

- **GIVEN** the same listing
- **WHEN** a caller requests page 2
- **THEN** `has_more` is false and no hint with summary `Next page` is present

### Requirement: Return stable API errors

Except for explicitly defined legacy or bootstrap response contracts, non-2xx responses on this surface SHALL use the canonical error body with an open-string `code` clients must keep parsing as future codes are added. Generic errors SHALL resolve `code` from the HTTP status; declared semantic errors SHALL carry their code verbatim; unexpected exceptions SHALL be sanitized to a generic 500.

#### Scenario: Canonical error body shape

- **GIVEN** a response using the canonical error contract
- **THEN** the body carries `code` (string), `message` (string), `status` (integer duplicating the HTTP status), optional `hint` (an actionable next step), optional `hints` (the reserved hint structure) and optional `details` (entries of `type`, `loc`, `msg`)

#### Scenario: Status-derived codes

- **GIVEN** a generic transport error
- **THEN** its `code` resolves from the status: 400 `bad_request`, 401 `unauthorized`, 403 `forbidden`, 404 `not_found`, 405 `method_not_allowed`, 406 `not_acceptable`, 409 `conflict`, 413 `request_entity_too_large`, 415 `unsupported_media_type`, 422 `invalid_param`, 429 `too_many_requests`, 500 `internal_server_error`, 502 `bad_gateway` — and `unknown` when nothing else applies

#### Scenario: Unknown failure is sanitized

- **GIVEN** an operation whose handler fails with an unexpected internal exception
- **WHEN** the error reaches the wire
- **THEN** the response is 500 with body `{"code": "internal_server_error", "message": "Internal Server Error", "status": 500}` and no internal type or value leaks

#### Scenario: Declared semantic error carries its code and hint

- **GIVEN** a request rejected because it was built from a stale catalog
- **WHEN** the response is shaped
- **THEN** the body is status 412 with `code` `catalog_stale` and a `hint` telling the caller to fetch `/openapi/v1/_catalog`, rebuild the request from it, and send its sha256 in `X-Dify-Catalog`

#### Scenario: Canonical body exceptions

- **WHEN** an OAuth device-flow error or a failed DSL import is answered
- **THEN** the device flow keeps its RFC 8628 error shape and the failed import answers 400 with the import status body, rather than reinterpreting either as a canonical transport error
