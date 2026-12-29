# Custom API Tools

## Purpose

Define the observable contract for custom API / OpenAPI tool providers in Dify: parsing and remote fetching of OpenAPI, Swagger, and OpenAI Plugin schemas, workspace API tool provider CRUD and role/RBAC enforcement, preview execution, and outbound request/response handling during tool invocation. Unified provider listing and label catalog metadata are owned by [Tool Execution](../tool-execution/spec.md). Note: updating an API tool provider currently omits the 100-operation cap enforced on creation, both creation and update overwrite caller-supplied schema types with the auto-detected type, deleting or renaming leaves stale label bindings or credential cache entries behind, preview testing omits the admin or tool-management permission gate, and standalone boolean body coercion outside `anyOf` uses Python truthiness (code-alignment TODOs tracked separately).

## Requirements

### Requirement: Parse OpenAPI, Swagger, and OpenAI Plugin schemas

The schema parser SHALL accept JSON or YAML and auto-detect OpenAPI, Swagger (converting definitions and requiring non-empty servers, paths, and operation identifiers), or OpenAI Plugin (`api.type == "openapi"`) schemas. Parsing SHALL resolve local `$ref` and `allOf`, select servers by environment header or first entry with variable defaults, synthesize missing operation identifiers, emit duplicate-parameter and missing-summary warnings, and sanitize object/list defaults to `null`.

#### Scenario: Auto-detection converts Swagger and synthesizes OpenAPI operation identifiers

- **GIVEN** an OpenAPI 3 schema with an operation missing `operationId` at path `/v1/weather` and method `GET`, or a valid Swagger 2 schema with `definitions`, `servers`, `paths`, and `operationId`
- **WHEN** a workspace member parses the schema
- **THEN** the OpenAPI operation receives synthesized `operationId` `v1weather_get` and the detected schema type (`openapi` or `swagger`) is returned along with extracted operation parameters and auth credential schema

#### Scenario: Environment header selects matching server and applies server variable defaults

- **GIVEN** an OpenAPI schema defining a default production server and a staging server (`env: "staging"`) with variable `{region}` defaulting to `"us-east"`
- **WHEN** schema parsing runs with request environment `"staging"`
- **THEN** generated operations target the staging server URL with `{region}` resolved to `"us-east"`

### Requirement: Fetch remote API schemas through the outbound network policy

Any authenticated workspace member SHALL be able to fetch a remote API schema from a URL. Fetching SHALL issue a bounded outbound request (10-second timeout) subject to outbound network access policy, require a successful response, validate the fetched body with the schema parser, and fail with an invalid-schema error if fetching or parsing fails.

#### Scenario: Remote schema fetch fails on network block, failure response, or invalid schema

- **WHEN** a workspace member fetches a remote schema from a URL blocked by outbound network policy, returning an error response, or returning invalid YAML/JSON
- **THEN** remote schema retrieval fails with an invalid-schema error without storing a provider

### Requirement: Gate and manage workspace custom API tool providers

Mutating custom API providers SHALL require workspace owner or admin when RBAC is disabled or the tool-management RBAC permission when RBAC is enabled; reading providers, listing operations, and parsing or fetching schemas SHALL be allowed for any authenticated workspace member. Creation SHALL trim names, enforce workspace uniqueness, reject schemas exceeding 100 operations, require `auth_type`, encrypt `api_key_value`, and bind labels; updates SHALL preserve unchanged masked secrets.

#### Scenario: Reject duplicate provider name or more than 100 operations on creation

- **GIVEN** a workspace that already has a custom API provider named `weather`, or an OpenAPI schema containing 101 operations
- **WHEN** a permitted member creates a custom API provider named `" weather "` or submits the 101-operation schema
- **THEN** creation is rejected and no provider is persisted

#### Scenario: Updating preserves unchanged masked secret credentials

- **GIVEN** an existing custom API provider configured with header API-key authentication and a stored secret value
- **WHEN** a permitted member updates the provider description or labels while submitting the masked placeholder returned on read
- **THEN** the stored secret value is preserved and re-encrypted without corrupting it with mask characters

#### Scenario: Non-admin workspace member cannot mutate custom API providers when RBAC is disabled

- **GIVEN** RBAC is disabled and an authenticated member holds the `editor` or `normal` role
- **WHEN** the member attempts to create, update, or delete a custom API provider
- **THEN** the request is rejected as forbidden

### Requirement: Preview-test custom API operations without persisting state

Preview testing SHALL reject an invalid schema type, an unparseable schema, an unknown operation or missing `auth_type` before attempting the operation. Preview SHALL restore masked secrets for a matching workspace provider. During the trial, credential format or execution failures SHALL return an `error` payload. Success SHALL return a `result` containing the output or `"empty response"`.

#### Scenario: Invalid preview parameters prevent trial execution

- **WHEN** a member submits an unsupported schema type, an invalid schema, an unknown operation name or credentials without `auth_type`
- **THEN** the preview request is rejected as invalid and no operation runs or provider changes

#### Scenario: Preview test returns error result payload on upstream failure

- **GIVEN** a valid OpenAPI schema and operation name whose upstream endpoint returns an error response
- **WHEN** a workspace member runs preview testing
- **THEN** the preview response contains an `error` describing the failure and the stored provider is unchanged

### Requirement: Assemble authenticated outbound requests

Custom API tools SHALL inject configured header or query authentication, validate required parameters, percent-encode path segments, omit empty query strings, serialize JSON, form-urlencoded, or multipart bodies, and dispatch supported HTTP methods (`get`, `head`, `post`, `put`, `delete`, `patch`) under outbound network policy.

#### Scenario: Path, query, header auth, and multipart or JSON body assembly

- **GIVEN** an API tool operation with `api_key_header` (`bearer`), a path parameter `item_id` containing `"a/b"`, an empty optional query parameter `filter=""`, and an `application/json` body parameter
- **WHEN** the tool executes with valid parameters
- **THEN** the outbound request sets `Authorization: Bearer <secret>`, encodes `item_id` as `a%2Fb`, omits `filter`, serializes JSON body properties, and dispatches under outbound network policy

### Requirement: Normalize custom API responses

Statuses of 400 or higher SHALL fail invocation. A successful response SHALL emit both structured JSON and serialized text only when its content type contains `application/json` and the body parses as a JSON object. Other successful responses SHALL emit text only, using a default message for an empty body.

#### Scenario: Upstream error status fails invocation

- **WHEN** the upstream API returns status `404` or `502`
- **THEN** the tool reports an invocation error with the status code

#### Scenario: JSON objects produce structured output only for JSON responses

- **WHEN** the upstream API returns `200` with `{"a": 1}` and content type `application/json`
- **THEN** the tool emits the object as structured JSON and serialized text
- **AND** the same body with content type `text/plain` produces only the original text

#### Scenario: Non-object JSON produces text only

- **WHEN** the upstream API returns `200` with content type `application/json` and an array, string, number, boolean or `null`
- **THEN** the tool emits the serialized JSON as a single text message

#### Scenario: An empty response produces a default message

- **WHEN** the upstream API returns `200` with an empty body
- **THEN** the tool emits a single text message indicating an empty response
