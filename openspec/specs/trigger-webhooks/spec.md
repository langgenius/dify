# Trigger Webhooks

## Purpose

Define the observable contract for native workflow webhook triggers: draft and publication binding management, webhook URL discovery, production and debug request admission, payload size and typed input validation, quota enforcement, and configured response formatting. Shared trigger enablement, workflow eligibility rules, and async execution are owned by [Trigger Workflow Execution](../trigger-workflow-execution/spec.md). Note: webhook size enforcement currently checks only declared content lengths, so chunked requests without a declared content length are not yet bounded (code-alignment TODO tracked separately).

## Requirements

### Requirement: Synchronize webhook bindings across draft and published workflows

A workflow SHALL support at most 5 webhook trigger nodes. Syncing a draft workflow SHALL create missing webhook bindings with unique webhook identifiers while retaining existing bindings across draft edits or undo. Publishing a workflow SHALL remove stale bindings for webhook nodes no longer in the published graph. Querying a node's webhook settings SHALL return its production and debug endpoints for workflow apps, or report not found when absent.

#### Scenario: Draft edits preserve existing webhook identifiers

- **GIVEN** a workflow draft containing a webhook trigger node with an assigned webhook identifier
- **WHEN** the editor removes and later restores that node in the draft without publishing
- **THEN** draft sync preserves the original webhook identifier until a published workflow omits that node

#### Scenario: Exceeding five webhook nodes is rejected

- **GIVEN** a workflow graph containing 6 webhook trigger nodes
- **WHEN** publication binding sync runs
- **THEN** publication is rejected before creating a published workflow because the maximum allowed webhook node count is 5
- **AND** when draft binding sync runs after a draft save, binding synchronization rejects with the same limit error after the draft graph has already been saved

### Requirement: Admit public webhook requests by publication and trigger status

Production webhook execution SHALL accept standard HTTP request methods and require an existing binding, a published workflow containing that node, and an active trigger state. Unknown webhooks, unpublished drafts, missing nodes, or disabled/unauthorized triggers SHALL be rejected as not found without caching or leaking internal details. Rate-limited triggers SHALL be rejected for quota exhaustion before body validation.

#### Scenario: Disabled or unpublished webhook is rejected as not found without leaking details

- **GIVEN** a webhook identifier that does not exist, belongs only to an unpublished draft, or corresponds to a disabled trigger
- **WHEN** an external caller invokes the production webhook
- **THEN** the request is rejected as not found without caching and no workflow execution is queued

#### Scenario: Rate-limited webhook rejects immediately before validation

- **GIVEN** a published webhook whose trigger status is rate-limited
- **WHEN** an external caller invokes the production webhook
- **THEN** the system rejects the request for trigger quota exhaustion without parsing the body or enqueuing a workflow

### Requirement: Validate webhook request size, HTTP metadata, and typed inputs

Production and debug webhook endpoints SHALL reject payloads exceeding the configured maximum body size (default 10 MiB). Incoming requests SHALL match the node's configured HTTP method (case-insensitive) and main media type (ignoring media parameters; an omitted content type defaults to `application/json`), rejecting mismatches. Required headers (case-insensitive with `-`/`_` equivalence), query parameters, and typed body fields SHALL validate against the node schema. Optional JSON body fields SHALL accept an explicit `null` without type validation, while required fields and non-null values SHALL still require the configured type.

#### Scenario: Method or Content-Type mismatch is rejected

- **GIVEN** a webhook node configured for `POST` and `application/json`
- **WHEN** a caller sends a `GET` request, or sends a `POST` request with `text/plain`
- **THEN** the system rejects the request as invalid and does not dispatch the workflow

#### Scenario: JSON body validates strict types and allows empty body

- **GIVEN** a webhook node configured for `application/json` with a required `number` field `count` and an optional `string` field `note`
- **WHEN** a caller sends `{"count": true}` (a boolean instead of a number) or malformed JSON
- **THEN** the request fails validation
- **AND** when all configured body parameters are optional and the caller sends an empty body, extraction treats the body as empty object `{}` and succeeds

#### Scenario: Optional JSON body fields accept explicit null

- **GIVEN** a webhook node configured for `application/json` with a required `string` field `ref` and an optional `string` field `base_ref`
- **WHEN** a caller sends `{"ref": "refs/heads/main", "base_ref": null}`
- **THEN** the request succeeds, `ref` retains its string value, and `base_ref` is exposed as null instead of failing validation
- **AND** sending `{"ref": null}` or omitting `ref` fails validation, and a non-null wrong-typed optional value still fails validation

#### Scenario: Form-urlencoded and multipart requests convert primitives and extract files

- **GIVEN** a webhook node configured for `multipart/form-data` with query parameter `dry_run` (`boolean`), body parameter `retries` (`number`), and file parameter `attachment` (`file`)
- **WHEN** a caller sends `dry_run=yes`, form field `retries=3`, and file part `attachment`
- **THEN** `dry_run` converts to boolean `true` (`true`/`false`/`1`/`0`/`yes`/`no` accepted case-insensitively), `retries` converts to integer `3`, and `attachment` is stored as a workflow file reference
- **AND** configuring non-primitive form-data parameter types (such as `object` or array types) fails validation when such a value is supplied

#### Scenario: Text and binary payloads expose raw content

- **GIVEN** a webhook node configured for `text/plain` or `application/octet-stream` with a required body parameter
- **WHEN** a caller sends a non-empty payload
- **THEN** `text/plain` exposes the text content and `application/octet-stream` stores the binary bytes as a file reference
- **AND** sending an empty payload when a body parameter is marked required fails validation

### Requirement: Charge trigger quota, dispatch asynchronously, and format configured response

After validation on a production webhook call, the system SHALL resolve a trigger actor for the app, reserve one unit of trigger quota, enqueue asynchronous workflow execution with the parsed request inputs, and commit the quota charge. Quota exhaustion SHALL mark all enabled triggers in the workspace as rate-limited and reject the call; dispatch failure SHALL refund quota. Success SHALL return the node's configured status code (default 200) and response body.

#### Scenario: Quota exhaustion marks workspace triggers rate-limited

- **GIVEN** a valid production webhook call in a workspace with zero remaining trigger quota
- **WHEN** the webhook attempts to reserve trigger quota
- **THEN** all enabled triggers in that workspace transition to rate-limited, no workflow execution is queued, and the caller is rejected for quota exhaustion

#### Scenario: Configured response body preserves JSON or wraps plain text

- **GIVEN** a webhook node configured with status code 202
- **WHEN** the configured response body is `'{"accepted": true}'`, `"queued"`, or empty `""`
- **THEN** the response returns status 202 with structured JSON `{"accepted": true}`, wrapped text `{"message": "queued"}`, or default success payload respectively

### Requirement: Dispatch webhook debug endpoint only to active listeners

Webhook debug requests SHALL read the draft workflow node configuration without requiring a published workflow or trigger enablement record, and SHALL NOT enqueue production executions or consume trigger quota. After request validation, they SHALL deliver a debug event to active debug listeners for that workspace, app, and node, rejecting with a conflict and returning the production execution target when no listener is waiting.

#### Scenario: Debug webhook without an active listener is rejected with conflict

- **GIVEN** a draft webhook node with no debug inspector actively listening for it
- **WHEN** a caller sends a valid request to the webhook debug endpoint
- **THEN** the request is rejected as a conflict indicating no active debug listener (along with the production webhook target), and no trigger execution log is created

#### Scenario: Debug webhook with an active listener delivers event and returns configured response

- **GIVEN** an editor's debug inspector is actively polling the draft webhook node
- **WHEN** a caller sends a valid request to the webhook debug endpoint
- **THEN** the debug event is delivered to the waiting listener and the HTTP response uses the draft node's configured status code and response body
