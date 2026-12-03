# Trigger Workflow Execution

## Purpose

Define the cross-trigger workflow contract in Dify: workflow mode and publication constraints for trigger nodes, published `AppTrigger` management, public plugin trigger endpoint dispatch and async event fan-out, asynchronous `WorkflowTriggerLog` execution and worker lease safety, and draft trigger debugging. Provider/subscription management is owned by [Trigger Subscriptions](../trigger-subscriptions/spec.md); native webhook parsing/validation is owned by [Trigger Webhooks](../trigger-webhooks/spec.md); schedule configuration and polling are owned by [Trigger Schedules](../trigger-schedules/spec.md).

## Requirements

### Requirement: Enforce workflow mode, count, and compatibility constraints on trigger nodes

Trigger nodes (`trigger-webhook`, `trigger-schedule`, `trigger-plugin`) SHALL only be permitted in `WORKFLOW` apps and SHALL be rejected in `ADVANCED_CHAT` and `EVALUATION` workflows. Publishing SHALL reject combining any trigger node with end-user tool authentication, enforce at most 5 `trigger-webhook` and 5 `trigger-plugin` nodes per workflow, and enforce at most 2 total trigger nodes on Cloud `SANDBOX` standard workflows.

#### Scenario: Chatflow and evaluation workflows reject trigger nodes

- **GIVEN** an `ADVANCED_CHAT` app or an `EVALUATION` workflow containing any `trigger-webhook`, `trigger-schedule`, or `trigger-plugin` node
- **WHEN** graph validation or publication runs
- **THEN** the graph or publication is rejected

#### Scenario: Cloud SANDBOX plan caps total trigger nodes at two

- **GIVEN** a Cloud workspace on the `SANDBOX` plan with a standard `WORKFLOW` graph containing 3 trigger nodes
- **WHEN** a member attempts to publish the workflow
- **THEN** publication fails with a trigger node limit error and no published version is created

#### Scenario: End-user tool authentication cannot be combined with triggers

- **GIVEN** a `WORKFLOW` draft containing both a trigger node and a tool node with `credential_source: "end_user"`
- **WHEN** a member attempts to publish the workflow
- **THEN** publication fails before creating a workflow version

### Requirement: Manage published AppTrigger records and enablement state

Publishing a `WORKFLOW` app SHALL sync `AppTrigger` records in the publication transaction: new nodes default to `enabled`, removed nodes are deleted, and existing nodes keep their status while updating `title`. Console `GET .../triggers` and `POST .../trigger-enable` SHALL serve only `WORKFLOW` apps (404 otherwise), with `trigger-enable` requiring owner, admin, or editor (or RBAC `APP_EDIT`).

#### Scenario: Republishing preserves an existing trigger's disabled status

- **GIVEN** a published `WORKFLOW` app with webhook trigger `node-1` manually set to `disabled`
- **WHEN** the editor updates `node-1`'s title and republishes the workflow
- **THEN** `node-1`'s `AppTrigger` title updates to the new title while its status remains `disabled`

#### Scenario: Non-workflow app cannot list or toggle triggers

- **GIVEN** an existing `CHAT` or `ADVANCED_CHAT` app
- **WHEN** a member requests `GET /console/api/apps/<app_id>/triggers` or `POST /console/api/apps/<app_id>/trigger-enable`
- **THEN** the API responds with HTTP 404

### Requirement: Dispatch plugin trigger endpoints and fan out events to enabled subscribers

`/triggers/plugin/<endpoint_id>` SHALL accept `GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `HEAD`, and `OPTIONS` for valid UUIDv4 IDs, returning 404 `{"error": "Endpoint not found"}` with `Cache-Control: no-store` for non-UUID or unknown endpoints. When provider dispatch returns events, every event SHALL be declared by the provider (400 otherwise), raw request and payload SHALL be persisted, `dispatch_triggered_workflows_async` SHALL be queued, and the provider response returned.

#### Scenario: Undeclared plugin event is rejected before queuing

- **GIVEN** a persisted `TriggerSubscription` whose provider declares only event `push`
- **WHEN** a request to `/triggers/plugin/<endpoint_id>` causes the plugin to return event `unknown_event`
- **THEN** the endpoint responds with HTTP 400 (`"Plugin returned an undeclared trigger event."`) and queues no async dispatch

#### Scenario: Async fan-out invokes enabled subscribers and respects cancellation and quotas

- **GIVEN** a queued `dispatch_triggered_workflows_async` task for subscription `sub-1` and event `push`, with two bound workflows where app A's `AppTrigger` is `enabled` and app B's `AppTrigger` is `disabled`
- **WHEN** the worker processes the event
- **THEN** app B is skipped and app A reserves one unit of `trigger` quota before invoking the plugin event with node parameters (`constant` inputs only)
- **AND** if the plugin invocation returns `cancelled: true`, the quota charge is refunded and no workflow execution is queued
- **AND** if the plugin invocation raises `PluginInvokeError`, the quota charge is refunded, a failed `WorkflowTriggerLog` is recorded, and remaining events continue processing
- **AND** if `trigger` quota is exhausted, the workspace's `enabled` triggers are marked `rate_limited` and dispatch stops for remaining subscribers of that event

### Requirement: Execute triggered workflows asynchronously with lease-guarded logs

`trigger_workflow_async` SHALL create a `pending` `WorkflowTriggerLog`, reserve `workflow` quota (`rate_limited` on exhaustion), publish to the plan-tiered queue (`workflow_professional`/`workflow_team`/`workflow_sandbox` or `workflow`), commit quota, and mark `queued` (or `failed` with refund on publish failure). Workers SHALL hold a renewable Redis lease (`120s` TTL, `30s` heartbeat) and only claim `pending` or `queued` logs into `running`.

#### Scenario: Redelivered running trigger log is reconciled rather than re-executed

- **GIVEN** a `WorkflowTriggerLog` already in status `running` whose worker crashed or lost its lease
- **WHEN** a redelivered task acquires the execution lease for that log
- **THEN** if the associated `WorkflowRun` has a persisted terminal or paused result, the trigger log is reconciled to that result (`succeeded`, `failed`, or `paused`) without running the workflow again
- **AND** if no terminal `WorkflowRun` exists, the trigger log is marked `failed` and automatic replay is refused

#### Scenario: Terminal outcome projection requires active execution ownership

- **GIVEN** a running triggered workflow whose worker loses its Redis execution lease before persisting completion
- **WHEN** the stale worker attempts to write a terminal `WorkflowTriggerLog` status or failure
- **THEN** the ownership guard rejects the write and leaves the log unchanged so another worker or reconciliation remains authoritative

### Requirement: Poll and execute draft triggers during debugging

Draft debugging SHALL expose single-node (`POST .../draft/nodes/<node_id>/trigger/run`) and multi-node (`POST .../draft/trigger/run-all`) polling for `WORKFLOW` apps, requiring edit and `APP_TEST_AND_RUN` permissions. Absent events SHALL register `(tenant_id, user_id, app_id, node_id)` in a 300-second waiting pool and return HTTP 200 `{"status": "waiting", "retry_in": 2000}`. Multi-node polling SHALL execute the first ready trigger in request order.

#### Scenario: Single-node schedule debug executes immediately while multi-node debug waits for due time

- **GIVEN** a draft workflow containing a `trigger-schedule` node configured to run in the future
- **WHEN** a user runs single-node debug on that schedule node
- **THEN** the node executes immediately with empty inputs `{}`
- **AND** when the user polls `run-all` on that schedule node, it initializes a 300-second debug runtime and returns `{"status": "waiting", "retry_in": 2000}` until `next_run_at <= now`, then fires once and clears the debug runtime

#### Scenario: Plugin debug dispatch rejects mismatched providers and ignores cancelled events

- **GIVEN** a draft `trigger-plugin` node waiting in the debug pool for subscription `sub-1` and provider `acme/hook`
- **WHEN** a matching plugin debug event arrives and `invoke_debug` returns `cancelled: true`
- **THEN** the poll treats the event as ignored and returns `{"status": "waiting", "retry_in": 2000}`
- **AND** if an event attempts to pair `sub-1` with a different `provider_id`, invocation fails with a mismatch error
- **AND** if plugin invocation raises `PluginInvokeError`, the endpoint returns HTTP 400 `{"status": "error", "error": ...}`
