# Trigger Webhooks

## Purpose

Define the observable contract for native workflow webhook triggers (`trigger-webhook`): draft and publication binding management, Console URL discovery, production and debug HTTP admission, request size and payload validation, quota enforcement, and HTTP response shaping. Shared `AppTrigger` enablement, workflow eligibility rules, and async `WorkflowTriggerLog` execution are owned by [Trigger Workflow Execution](../trigger-workflow-execution/spec.md).

## Requirements

### Requirement: Synchronize webhook bindings across draft and published workflows

Each `WORKFLOW` app SHALL support at most 5 `trigger-webhook` nodes. Draft sync SHALL create missing 24-character `webhook_id` bindings while retaining existing bindings across draft edits or undo. Publication sync SHALL remove stale bindings for removed nodes. Console discovery (`GET .../workflows/triggers/webhook?node_id=...`) SHALL return `id`, `webhook_id`, `webhook_url`, `webhook_debug_url`, and `node_id`, or 404 when missing.

#### Scenario: Draft edits preserve existing webhook URLs

- **GIVEN** a `WORKFLOW` draft containing a `trigger-webhook` node `wh-1` assigned `webhook_id` `abc123`
- **WHEN** the editor temporarily removes and re-adds `wh-1` during draft editing
- **THEN** draft sync retains `abc123` for `wh-1` until a workflow publication without `wh-1` removes the stale binding

#### Scenario: Exceeding five webhook nodes is rejected

- **GIVEN** a `WORKFLOW` graph containing 6 `trigger-webhook` nodes
- **WHEN** draft sync or publication binding sync runs
- **THEN** synchronization rejects the workflow because the maximum allowed webhook node count is 5

### Requirement: Admit public webhook requests by publication and trigger status

`/triggers/webhook/<webhook_id>` SHALL accept `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `HEAD`, and `OPTIONS`, requiring a bound `WorkflowWebhookTrigger`, a webhook `AppTrigger`, and a published workflow containing the node. Missing bindings, missing nodes, or `AppTrigger` statuses other than `enabled` and `rate_limited` SHALL return 404 with `Cache-Control: no-store`. Status `rate_limited` SHALL return 429 before body validation.

#### Scenario: Disabled or unpublished webhook returns 404 without leaking details

- **GIVEN** a `webhook_id` that does not exist, belongs to an unpublished draft only, or whose `AppTrigger` status is `disabled`
- **WHEN** a caller sends a request to `/triggers/webhook/<webhook_id>`
- **THEN** the response is HTTP 404 with `Cache-Control: no-store` and no workflow execution is queued

#### Scenario: Rate-limited webhook returns 429 immediately

- **GIVEN** a published webhook whose `AppTrigger` status is `rate_limited`
- **WHEN** a caller sends a request to `/triggers/webhook/<webhook_id>`
- **THEN** the system returns HTTP 429 with `{"error": "Too Many Requests", "message": "Trigger event quota exceeded. Please upgrade your plan."}` without parsing the body or enqueuing a workflow

### Requirement: Validate webhook request size, HTTP metadata, and typed inputs

Production and debug webhook endpoints SHALL reject bodies exceeding `WEBHOOK_REQUEST_BODY_MAX_SIZE` (default `10485760` bytes) with HTTP 413. Requests SHALL match the node's HTTP method and main `Content-Type` (ignoring media parameters; omitted defaults to `application/json`), returning 400 on mismatch. Required headers (case-insensitive and `-`/`_` normalized), query params, and typed body fields SHALL validate against the node schema.

#### Scenario: Method or Content-Type mismatch returns 400

- **GIVEN** a webhook node configured with `method: post` and `content_type: application/json`
- **WHEN** a caller sends a `GET` request, or sends a `POST` request with `Content-Type: text/plain`
- **THEN** the system returns HTTP 400 `{"error": "Bad Request", "message": ...}` and does not dispatch the workflow

#### Scenario: JSON body validates strict types and allows empty body

- **GIVEN** a webhook node configured for `application/json` with required `number` field `count` and optional `string` field `note`
- **WHEN** a caller sends `{"count": true}` (a boolean instead of a number) or malformed JSON
- **THEN** the request fails with HTTP 400
- **AND** when all configured body parameters are optional and the caller sends an empty body, extraction treats the body as `{}` and succeeds

#### Scenario: Form-urlencoded and multipart requests convert primitive types and extract files

- **GIVEN** a webhook node configured for `multipart/form-data` with query parameter `dry_run` (`boolean`), body parameter `retries` (`number`), and file parameter `attachment` (`file`)
- **WHEN** a caller sends `?dry_run=yes` with form field `retries=3` and file part `attachment`
- **THEN** `dry_run` converts to boolean `true` (`true`/`false`/`1`/`0`/`yes`/`no` accepted case-insensitively), `retries` converts to integer `3`, and `attachment` is stored as a workflow file reference
- **AND** configuring non-primitive form-data parameter types (such as `object` or `array_string`) fails validation with HTTP 400

#### Scenario: Text and binary payloads expose raw content

- **GIVEN** a webhook node configured with `content_type: text/plain` or `application/octet-stream` and a required body parameter
- **WHEN** a caller sends a non-empty payload
- **THEN** `text/plain` exposes the body string and `application/octet-stream` stores the binary bytes as a file reference under `raw`
- **AND** an empty payload when a body parameter is marked `required` fails with HTTP 400

### Requirement: Charge trigger quota, dispatch asynchronously, and format configured response

After validation on `/triggers/webhook/<webhook_id>`, the system SHALL resolve an app trigger end-user actor, reserve one unit of `trigger` quota, enqueue workflow execution with `webhook_data`, `webhook_headers`, `webhook_query_params`, and `webhook_body`, and commit the charge. Quota exhaustion SHALL mark workspace `enabled` triggers `rate_limited` and return 429; dispatch failure SHALL refund quota. Success SHALL return the node's `status_code` (default 200) and `response_body`.

#### Scenario: Quota exhaustion marks workspace triggers rate-limited

- **GIVEN** a valid production webhook call in a workspace with zero remaining `trigger` quota
- **WHEN** `/triggers/webhook/<webhook_id>` attempts to reserve quota
- **THEN** all `enabled` `AppTrigger` records in that workspace transition to `rate_limited`, no workflow task is queued, and the caller receives HTTP 429

#### Scenario: Configured response body preserves JSON or wraps plain text

- **GIVEN** a webhook node configured with `status_code: 202`
- **WHEN** `response_body` is `'{"accepted": true}'`, `"queued"`, or empty `""`
- **THEN** the endpoint returns HTTP 202 with JSON body `{"accepted": true}`, `{"message": "queued"}`, or `{"status": "success", "message": "Webhook processed successfully"}` respectively

### Requirement: Dispatch webhook debug endpoint only to active listeners

`/triggers/webhook-debug/<webhook_id>` SHALL read the draft workflow node configuration without requiring a published workflow or `AppTrigger` record and SHALL NOT enqueue tasks or consume quota. After request validation, it SHALL deliver an in-memory debug event to waiting Variable Inspector listeners for `(tenant_id, app_id, node_id)`, returning HTTP 409 Conflict with `execution_url` when no listener is active.

#### Scenario: Debug webhook without an active listener returns 409 Conflict

- **GIVEN** a draft `trigger-webhook` node with no Variable Inspector polling for it
- **WHEN** a caller sends a valid request to `/triggers/webhook-debug/<webhook_id>`
- **THEN** the response is HTTP 409 with `error: "No active debug listener"` and `execution_url` pointing to `/triggers/webhook/<webhook_id>`, and no `WorkflowTriggerLog` is created

#### Scenario: Debug webhook with an active listener delivers event and returns configured response

- **GIVEN** a user's Variable Inspector is actively polling the draft webhook node
- **WHEN** a caller sends a valid request to `/triggers/webhook-debug/<webhook_id>`
- **THEN** the debug event is delivered to the waiting listener and the HTTP response uses the draft node's configured `status_code` and `response_body`
