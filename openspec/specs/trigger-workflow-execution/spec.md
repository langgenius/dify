# Trigger Workflow Execution

## Purpose

Define the cross-trigger workflow contract in Dify: workflow mode and publication constraints for trigger nodes, published trigger enablement management, public plugin trigger callback dispatch and async event fan-out, asynchronous triggered execution and lease-guarded log lifecycle, and draft trigger debugging. Provider/subscription management is owned by [Trigger Subscriptions](../trigger-subscriptions/spec.md); native webhook parsing/validation is owned by [Trigger Webhooks](../trigger-webhooks/spec.md); schedule configuration and polling are owned by [Trigger Schedules](../trigger-schedules/spec.md). Note: Chatflow trigger-node refusal is currently enforced on DSL import, DSL overwrite, and OpenAPI release checks, while Console draft save and publish omit the app-mode check (code-alignment TODO tracked separately).

## Requirements

### Requirement: Enforce workflow mode, count, and compatibility constraints on trigger nodes

Trigger nodes (webhook, schedule, and plugin) SHALL only be permitted in standard workflow apps, SHALL NOT coexist with a Start node, and SHALL be rejected in Chatflow and evaluation workflows. Publishing SHALL reject combining any trigger node with end-user tool authentication, enforce at most 5 webhook and 5 subscribed plugin trigger nodes per workflow, and enforce at most 2 total trigger nodes on Cloud Sandbox standard workflows.

#### Scenario: Chatflow, evaluation, and Start-node workflows reject trigger nodes

- **GIVEN** a Chatflow app, an evaluation workflow, or a workflow containing a Start node alongside any webhook, schedule, or plugin trigger node
- **WHEN** graph validation or publication runs
- **THEN** the graph or publication is rejected

#### Scenario: Cloud Sandbox plan caps total trigger nodes at two

- **GIVEN** a Cloud workspace on the Sandbox plan with a standard workflow graph containing 3 trigger nodes
- **WHEN** a member attempts to publish the workflow
- **THEN** publication fails with a trigger node limit error and no published version is created

#### Scenario: End-user tool authentication cannot be combined with triggers

- **GIVEN** a workflow draft containing both a trigger node and a tool node configured for end-user authentication
- **WHEN** a member attempts to publish the workflow
- **THEN** publication fails before creating a workflow version

### Requirement: Manage published app trigger records and enablement state

Publishing a workflow app SHALL synchronize its trigger records in the publication transaction: newly published trigger nodes SHALL default to `enabled`, removed trigger nodes SHALL be deleted, and existing nodes SHALL preserve their current status while updating changed titles. Listing and toggling app triggers SHALL apply only to workflow apps (rejected as not found otherwise), with toggling requiring owner, admin, or editor (or edit permission).

#### Scenario: Republishing preserves an existing trigger's disabled status

- **GIVEN** a published workflow app with a webhook trigger node manually set to `disabled`
- **WHEN** the editor updates that node's title and republishes the workflow
- **THEN** the trigger's title updates while its status remains `disabled`

#### Scenario: Non-workflow app cannot list or toggle triggers

- **GIVEN** an existing chatbot or Chatflow app
- **WHEN** a member attempts to list triggers or toggle trigger enablement for that app
- **THEN** the system rejects the request as not found

### Requirement: Dispatch plugin trigger endpoints and fan out events to enabled subscribers

Public plugin trigger callbacks SHALL accept incoming HTTP requests for valid endpoint identifiers and reject malformed endpoints or unknown endpoints with no active subscription or temporary draft as not found without caching. When provider dispatch emits events, every emitted event name SHALL be declared by that provider (rejected as invalid without queueing otherwise), the request and payload SHALL be preserved for workers, async fan-out SHALL run, and the provider response SHALL be returned.

#### Scenario: Undeclared plugin event is rejected before queuing

- **GIVEN** a persisted subscription whose provider declares only event `push`
- **WHEN** an incoming callback causes the plugin to emit undeclared event `unknown_event`
- **THEN** the callback fails as invalid and no async dispatch is queued

#### Scenario: Async fan-out invokes enabled subscribers and respects cancellation and quotas

- **GIVEN** an async event dispatch for a subscription and event with two bound workflows where app A's trigger is `enabled` and app B's trigger is `disabled`
- **WHEN** the fan-out worker processes the event
- **THEN** app B is skipped and app A reserves one unit of trigger quota before invoking the plugin event with constant node parameters
- **AND** if the plugin invocation returns cancelled, the quota charge is refunded and no workflow execution is queued
- **AND** if the plugin invocation fails, the quota charge is refunded, a failed trigger log is recorded, and remaining events continue processing
- **AND** if trigger quota is exhausted, the workspace's enabled triggers are marked rate-limited and dispatch stops for remaining subscribers of that event

### Requirement: Execute triggered workflows asynchronously with lease-guarded logs

Enqueueing a triggered workflow SHALL record a `pending` trigger log, reserve workflow quota (`rate_limited` on exhaustion), enqueue execution onto the workspace's workflow queue, commit quota, and mark the log `queued` (or `failed` with refund on queueing failure). Workers SHALL claim only `pending` or `queued` logs into `running` under an exclusive execution lease.

#### Scenario: Redelivered running trigger log is reconciled rather than re-executed

- **GIVEN** a trigger execution log already in status `running` whose worker lost ownership or crashed
- **WHEN** a redelivered execution acquires exclusive ownership for that log
- **THEN** if the associated workflow run has a persisted terminal or paused outcome, the trigger log is reconciled to that outcome without running the workflow again
- **AND** if no terminal workflow run exists, the trigger log is marked `failed` and automatic replay is refused

#### Scenario: Terminal outcome projection requires active execution ownership

- **GIVEN** a running triggered workflow whose worker loses exclusive execution ownership before persisting completion
- **WHEN** the stale worker attempts to write a terminal trigger log status or failure
- **THEN** the ownership guard rejects the write and leaves the log unchanged

### Requirement: Poll and execute draft triggers during debugging

Draft trigger debugging SHALL support single-node polling and ordered multi-node polling for workflow apps, requiring workspace edit permission when RBAC is disabled or the app's test-and-run permission (skipping the legacy workspace edit check) when RBAC is enabled. When no debug event is ready, polling SHALL temporarily register the caller's node listener and return a waiting status with a retry interval. Multi-node polling SHALL execute the first ready trigger in request order.

#### Scenario: Single-node schedule debug executes immediately while multi-node debug waits for due time

- **GIVEN** a workflow draft containing a schedule trigger node configured to run in the future
- **WHEN** an editor runs single-node debug on that schedule node
- **THEN** the node executes immediately with empty inputs
- **AND** when the editor polls multi-node debug on that schedule node, it initializes a temporary debug runtime and returns waiting until the schedule's next run time is reached, then fires once and clears the debug runtime

#### Scenario: Plugin debug dispatch rejects mismatched providers and ignores cancelled events

- **GIVEN** a draft plugin trigger node waiting in the debug pool for a subscription and provider
- **WHEN** a matching plugin debug event arrives and plugin invocation returns cancelled
- **THEN** the poll ignores the event and returns waiting
- **AND** if a debug event pairs the subscription with a different provider, invocation fails with a mismatch error
- **AND** if plugin invocation fails, the debug poll fails with an error
