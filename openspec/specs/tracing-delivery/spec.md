# Tracing Delivery

## Purpose

Define the observable behavior of execution trace scoping, non-blocking event publication, sink routing, provider-neutral canonical trace construction, external provider delivery and retry semantics, egress security, sensitive request log protection, and rolling-upgrade cleanup in Dify. Provider configuration management is owned by [Tracing Configuration](../tracing-configuration/spec.md), and application-scoped Agent trace collection is owned by [Agent Trace Collection](../tracing-agent-collection/spec.md). Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Scope trace emission to enabled policies

The system SHALL create a trace scope for an execution only when the application's tracing policy enables a named provider or enterprise telemetry is enabled. Policy lookup failures SHALL fail open so tracing issues never interrupt application execution.

#### Scenario: Disabled app without enterprise telemetry emits no trace events

- **GIVEN** an application with tracing disabled and a deployment with enterprise telemetry disabled
- **WHEN** the application executes a message or workflow run
- **THEN** no trace scope is created and no trace events are published

#### Scenario: Policy lookup failure fails open

- **GIVEN** an execution whose application tracing policy lookup fails unexpectedly
- **WHEN** a trace scope is requested
- **THEN** no scope is created, the failure is logged, and the application execution continues normally

### Requirement: Publish trace events without blocking execution

Emitted trace events SHALL be snapshotted at emission time and published asynchronously through a bounded per-process buffer (capacity 256 pending events). When the buffer is full, new events SHALL be dropped with a warning without blocking callers. Graceful process shutdown SHALL drain accepted events. Workflow run completion events SHALL delay delivery briefly (5 seconds) to allow asynchronous node writes to commit. This delay does not guarantee that all node records are visible.

#### Scenario: Full emission buffer drops new events without blocking execution

- **GIVEN** a process whose asynchronous trace publication buffer already holds 256 pending events
- **WHEN** another execution emits a trace event
- **THEN** the new event is dropped with a warning and the caller's execution completes without waiting on storage or broker I/O

### Requirement: Reassemble source records with bounded redelivery

Delivery SHALL reload records within the event's workspace and application, drop unreadable events and sources reported as not found, and retry unready sources with exponential backoff up to 10 times. A visible workflow run with terminal status and a finish time SHALL use the currently visible node executions, even if none are available. A Chatflow message included in a workflow trace SHALL NOT be exported separately to the app provider.

#### Scenario: Unready source record is redelivered up to the redelivery limit

- **GIVEN** a workflow completion event whose run is not yet visible, has a nonterminal status, or lacks a finish time
- **WHEN** record assembly reports the source is not ready
- **THEN** the event is redelivered with exponential backoff up to 10 redeliveries
- **AND** if the source still is not ready after 10 redeliveries, the event is dropped

#### Scenario: Late node records do not trigger workflow redelivery

- **GIVEN** a workflow run with a terminal status and a finish time while some or all of its node executions are still awaiting commit
- **WHEN** delivery assembles the workflow trace
- **THEN** it uses only the visible node executions and does not redeliver the event solely because other nodes are missing

#### Scenario: Chatflow message event is not exported twice to the app provider

- **GIVEN** a chatflow application with an active tracing provider
- **WHEN** a chatflow message completion event carrying a workflow run identifier is delivered to the provider sink
- **THEN** the standalone message event is skipped because the corresponding workflow trace already emits the `message` root span

### Requirement: Route each record to enterprise telemetry and the Agent collector at most once

Enterprise telemetry (when enabled) SHALL receive every assembled record once, and its failures SHALL NOT prevent delivery to other sinks. When Agent trace collection is enabled, the Agent trace collector SHALL claim Agent-managed executions and annotate provider-exported nested workflows whose parent workflow run is Agent-managed; if the collector is temporarily unavailable, the event SHALL be redelivered (up to 10 redeliveries) with enterprise telemetry skipped so it is not duplicated.

#### Scenario: EE - Enterprise telemetry receives all trace records independently

- **GIVEN** a deployment with enterprise telemetry enabled and an application whose app-level tracing provider is disabled or failing
- **WHEN** an execution emits a trace event
- **THEN** enterprise telemetry receives the assembled record once
- **AND** an enterprise telemetry failure does not prevent the Agent trace collector or the app's configured provider from receiving the record
- **AND** if the Agent trace collector is temporarily unavailable and triggers redelivery, the redelivered attempt skips enterprise telemetry

### Requirement: Build deterministic provider-neutral trace and message spans

The system SHALL build provider-neutral, parent-first span trees using OpenTelemetry-format trace and span identifiers derived deterministically from the caller's external trace ID or the root record identifier (message ID for chats and chatflows, workflow run ID for workflow apps). A message trace SHALL consist of a `message` root span (`chain`) and an `llm` child span (`llm`) carrying model name, provider, token usage, cost, and time-to-first-token when present.

#### Scenario: Deterministic trace and span identity across retries

- **GIVEN** the same message or workflow execution record built more than once
- **WHEN** the canonical trace is constructed
- **THEN** the trace ID and every span ID are identical across builds, allowing providers to update rather than duplicate records on retry

### Requirement: Compose workflow traces with node and container spans

A workflow trace SHALL contain a `workflow` span (`chain`), node spans (`llm`, `retriever`, `tool`, `agent`, or `chain`) with retry summaries when present, and synthetic `iteration[index]` or `loop[index]` wrapper spans; for chatflows, the `workflow` span SHALL hang under a `message` root span.

#### Scenario: Chatflow workflow trace hangs under the message root span

- **GIVEN** a chatflow application whose message execution contains a workflow run
- **WHEN** the canonical trace is built
- **THEN** the `workflow` span is a child of the `message` root span and node spans nest under it in parent-first order

### Requirement: Resolve workflow hierarchy and nested runs without guessing

Workflow span hierarchy SHALL resolve parents from graph predecessors, iteration/loop containers, and workflow-tool callers, dropping ambiguous repeated node IDs within an invocation and removing cyclic parent links rather than guessing. Nested workflow runs SHALL export as separate traces carrying `parent_workflow_run_id` and `parent_node_execution_id` on their root span.

#### Scenario: Workflow hierarchy wraps iteration and loop rounds and drops cyclic or ambiguous parents

- **GIVEN** a workflow run containing iteration or loop child executions, plus executions with an ambiguous repeated node ID or cyclic predecessor metadata
- **WHEN** the canonical workflow trace is built
- **THEN** each iteration or loop round is grouped under a synthetic `iteration[index]` or `loop[index]` wrapper span ordered parent-first under its container
- **AND** ambiguous repeated node IDs and cyclic parent links are dropped rather than causing a cycle or guessed parent

### Requirement: Export auxiliary operations as attached or standalone trace units

Auxiliary operations (`moderation`, `suggested_question`, `dataset_retrieval`, tool calls, and `generate_name`) SHALL export as separate trace units attached to their message's root span when associated with a message, or standalone otherwise.

#### Scenario: Auxiliary operation attaches to its message trace root

- **GIVEN** a tool call, dataset retrieval, moderation check, suggested question, or conversation naming event associated with a message
- **WHEN** its canonical trace unit is built
- **THEN** the trace uses the message's trace ID and references the message root span as its parent

### Requirement: Resolve the live destination on every send and retry

Before sending a trace to an application's provider — on initial export and on every retry — the system SHALL read the application's current active provider destination so rotated credentials, switched providers, or disabled tracing take effect immediately; a scheduled retry SHALL abort if tracing was disabled or switched to a different provider.

#### Scenario: Scheduled retry aborts after destination changes

- **GIVEN** an application tracing to `langfuse` with a retry scheduled for an earlier transient failure
- **WHEN** the application disables tracing or switches to a different provider before the retry executes
- **THEN** the retry is aborted without sending data to `langfuse`

### Requirement: Retry transient provider failures with bounded backoff

Transient failures (unreachable destination, pre-send timeout or HTTP 408 response, rate limiting, or temporary server errors other than unimplemented endpoints) SHALL persist only the built canonical trace and retry with exponential backoff up to the configured maximum export attempts (default 6).

#### Scenario: Retryable provider failure persists only the canonical trace and retries with backoff

- **GIVEN** an application tracing to `langfuse` when the provider temporarily returns a rate-limit or server error
- **WHEN** the export attempt fails as retryable
- **THEN** only the built canonical trace is persisted and scheduled for retry with exponential backoff up to the configured maximum attempts (default 6)

### Requirement: Drop permanent or unknown-outcome deliveries without leaking details

Permanent rejections (invalid endpoints, egress-blocked destinations, client rejection responses, or unimplemented endpoints) and unknown outcomes (transport failures or timeouts after the request was sent) SHALL drop the trace without retrying. Provider error diagnostics SHALL never contain credentials, request bodies, or vendor response bodies.

#### Scenario: Rejected or unknown-outcome export does not retry

- **GIVEN** a provider send that fails because the destination rejected the payload, the endpoint was blocked by egress policy, or transport failed after the request was already sent
- **WHEN** the delivery service handles the failure
- **THEN** the trace unit is dropped without scheduling a retry and no credentials or payloads are logged

### Requirement: Sweep expired payloads and retire pre-upgrade tasks safely

Orphaned trace payloads SHALL be swept after 2 days without deleting legacy pre-upgrade payloads. Retired pre-upgrade trace tasks SHALL be dropped while cleaning up their legacy payloads.

#### Scenario: Expired payload cleanup preserves legacy payloads and retired tasks drop cleanly

- **GIVEN** orphaned new-pipeline trace payloads older than 2 days alongside legacy pre-upgrade trace payloads
- **WHEN** periodic payload sweeping runs
- **THEN** expired new-pipeline payloads are deleted while legacy pre-upgrade payloads are left untouched
- **AND** if a retired pre-upgrade trace task arrives on a new worker, it is dropped and its own legacy payload is deleted without attempting legacy export

### Requirement: Enforce SSRF-safe HTTP provider egress

All outbound provider HTTP traffic SHALL traverse the SSRF-safe egress policy with zero automatic transport retries, no redirects, a bounded response size (8 MiB), identity content encoding, and an isolated empty cookie header so shared cookies are never sent across tenants. Outbound trace export calls SHALL suppress Dify's own internal OpenTelemetry instrumentation.

#### Scenario: HTTP provider egress blocks SSRF destinations and isolates cookies

- **GIVEN** a tracing provider attempting an HTTP request to a destination forbidden by the SSRF policy
- **WHEN** the request is sent through provider egress
- **THEN** the request is blocked before transmission and classified as a permanent rejection
- **AND** allowed HTTP requests follow no redirects, perform no automatic transport retries, bound buffered responses to 8 MiB, and send no ambient cookies from other tenants

### Requirement: Enforce address-vetted gRPC provider egress

All outbound provider gRPC traffic SHALL validate `http` or `https` scheme and host without embedded credentials, reject destinations resolving to loopback, link-local, unspecified, multicast, or reserved addresses (including IPv4-mapped IPv6 addresses) while permitting private VPC networks, and pin the resolved IP address for the channel.

#### Scenario: gRPC provider egress rejects non-routable addresses and pins resolved IP

- **GIVEN** a tracing provider opening a gRPC channel to a hostname that resolves to a loopback or link-local address
- **WHEN** channel creation runs
- **THEN** the destination is blocked before opening a channel
- **AND** valid public or private VPC endpoints pin the vetted IP address so a subsequent DNS response cannot redirect the channel

### Requirement: Redact transport logs for sensitive provider requests

When a provider request is marked as using a sensitive URL (such as credentials embedded in the URL path), dynamic transport log details SHALL be redacted for that request without altering logging for concurrent requests.

#### Scenario: Sensitive URL request redacts transport logs only for that call

- **GIVEN** a provider sending an HTTP request marked as having a sensitive URL while another unrelated request logs concurrently
- **WHEN** transport libraries emit log records during the sensitive call
- **THEN** dynamic log messages, arguments, and exception details for the sensitive call are replaced with a fixed redacted message
- **AND** concurrent non-sensitive requests retain their normal logging behavior
