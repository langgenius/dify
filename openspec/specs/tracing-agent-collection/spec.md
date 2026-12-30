# Agent Trace Collection

## Purpose

Define the observable behavior of application-scoped Agent trace collection in Dify: freezing destination and capture policy at execution start, idempotent runtime batch ingestion, span normalization and content-capture redaction, terminal capture and bounded terminal recovery, fenced export delivery, status inspection, manual retry, and retention. Provider configuration management is owned by [Tracing Configuration](../tracing-configuration/spec.md), and general trace scoping and provider egress are owned by [Tracing Delivery](../tracing-delivery/spec.md). Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Scope Agent trace collection to supported executions

When deployment-level Agent trace collection is enabled (disabled by default), the system SHALL collect traces for Agent apps, workflows and chatflows containing Dify Agent v2 nodes, and single-node Agent previews, while keeping hidden workflow-tool invocations uncollected.

#### Scenario: Hidden workflow-tool invocations are not collected

- **GIVEN** a deployment with Agent trace collection enabled and a workflow tool that invokes an Agent internally
- **WHEN** the hidden workflow-tool invocation executes
- **THEN** no Agent trace run is started for that invocation

### Requirement: Freeze destination and capture policy at execution start

When a collected execution starts, the system SHALL freeze once the application's tracing policy (`capture_content` and `capture_agent`), encrypted provider configuration, and a deterministic `config_revision` digest; the first frozen destination SHALL win so an execution never exports to multiple providers. If tracing is disabled or unconfigured at start time, the run SHALL be frozen as `not_collected`.

#### Scenario: First frozen destination governs the entire run

- **GIVEN** an Agent app with `langfuse` enabled and `capture_content` set to `false` when a message starts
- **WHEN** the app's tracing provider is later changed to `langsmith` or `capture_content` is enabled before the run finishes
- **THEN** the run continues collecting and exporting under the frozen `langfuse` configuration, `config_revision`, and `capture_content` `false`

#### Scenario: Disabled app freezes as not collected

- **GIVEN** an Agent app whose tracing policy is disabled or lacks a stored provider configuration when a message starts
- **WHEN** collection start runs
- **THEN** the run is frozen in state `not_collected` and no runtime spans are collected or exported

### Requirement: Fail closed on missing start snapshot and fail open in runtime hooks

If a managed execution reaches terminal capture without a start snapshot, it SHALL fail closed as `failed` with `tracing_initialization_failed` rather than exporting without its capture policy. Runtime tracing hooks SHALL fail open so tracing failures never block business execution.

#### Scenario: Missing start snapshot fails closed instead of falling back

- **GIVEN** an Agent-managed execution whose terminal event arrives without an existing frozen start snapshot
- **WHEN** the collector handles the terminal event
- **THEN** the run is recorded as `failed` with error code `tracing_initialization_failed` and is not exported to any provider

### Requirement: Register invocations with deterministic identifiers

For each Agent runtime invocation within a collecting run, the system SHALL derive a deterministic invocation identifier from the run and call key; repeating a call key with the same Agent, node execution, and attempt binding SHALL return the existing invocation, whereas repeating it with a different binding or against a closed run SHALL fail as a conflict.

#### Scenario: Repeated call key returns existing invocation or conflicts on rebinding

- **GIVEN** a collecting run with a registered invocation for a call key
- **WHEN** the runtime repeats that call key with the same Agent, node execution, and attempt binding
- **THEN** the existing invocation is returned
- **AND** repeating it with a different binding or after the run closed fails with a conflict error

### Requirement: Enforce ingestion limits and reject mismatched spans

Authenticated runtime batch ingestion SHALL enforce the configured per-request body size limit (default 2 MiB) and per-run limits on total spans (default 4,096) and total payload bytes (default 16 MiB). Closed runs, finalized invocations, and spans whose trace ID does not match the run's trace ID SHALL be rejected as conflicts.

#### Scenario: Oversized batch or per-run limit overflow is rejected

- **GIVEN** a collecting run approaching its configured maximum span count (default 4,096) or maximum payload bytes (default 16 MiB), or a request exceeding the maximum batch body size (default 2 MiB)
- **WHEN** the runtime submits a batch that exceeds any of those limits
- **THEN** ingestion fails with a payload limit error and leaves the run's accepted spans unchanged

#### Scenario: Trace ID mismatch is rejected as a conflict

- **GIVEN** a collecting run with an active invocation
- **WHEN** a submitted batch contains a span whose trace ID differs from the run's trace ID, or targets a closed run or finalized invocation
- **THEN** ingestion fails with a conflict error and stores nothing

### Requirement: Ingest runtime batches idempotently by fingerprint

Each batch SHALL be fingerprinted on its original validated payload before sanitization: replaying an existing batch ID with the same invocation and fingerprint SHALL succeed idempotently even after the run has closed, whereas replaying with a different invocation or payload SHALL fail as a conflict. A batch marked `final` SHALL finalize its invocation and schedule export evaluation.

#### Scenario: Identical batch replay is idempotent even after run closure

- **GIVEN** a runtime batch already accepted for an invocation
- **WHEN** the runtime replays the exact same batch ID, invocation ID, and validated payload after the invocation or run has closed
- **THEN** ingestion succeeds idempotently and returns the batch's span count without duplicating spans

#### Scenario: Conflicting replay is rejected

- **GIVEN** a collecting run with an active invocation
- **WHEN** a batch reuses an existing batch ID with altered payload content or a different invocation ID
- **THEN** ingestion fails with a conflict error and stores nothing

### Requirement: Sanitize trace values and redact secret keys

The system SHALL recursively sanitize ingested and outer trace values: keys matching sensitive credential names (`api_key`, `apikey`, `secret`, `secret_key`, `authorization`, `password`, `access_token`, `refresh_token`, `credentials`, case-insensitive) SHALL be replaced with `"[redacted]"`, strings SHALL be truncated at 16,000 characters, sequences capped at 256 elements, nesting depth capped at 12, and non-finite floats converted to strings.

#### Scenario: Secret keys are redacted even when content capture is enabled

- **GIVEN** a run frozen with `capture_content` set to `true`
- **WHEN** a span contains nested objects with keys such as `Authorization` or `api_key`
- **THEN** those values are replaced with `"[redacted]"` before persistence and export

### Requirement: Enforce content-capture policy and typed LLM metadata

When `capture_content` is `false`, inputs, outputs, and span events SHALL be omitted, attributes SHALL be restricted to a strict allowlist of non-content metadata and usage fields, and error messages SHALL be replaced with generic failure text. LLM spans SHALL carry typed model name, provider, token usage, cost, and time-to-first-token, whereas non-LLM spans SHALL record aggregate token counts only as metadata so they are never double-counted as billed generations.

#### Scenario: Content capture disabled strips prompts, outputs, events, and raw errors

- **GIVEN** a run frozen with `capture_content` set to `false`
- **WHEN** runtime spans containing prompts, completions, tool arguments, span events, arbitrary custom attributes, and detailed error messages are ingested and normalized
- **THEN** inputs, outputs, and events are omitted, only allowlisted metadata and usage attributes are retained, and error text is replaced with a generic failure message

### Requirement: Assemble export traces from terminal and invocation spans

Export SHALL merge the business terminal with runtime spans under `Agent attempt` for required invocations or `Agent Call` for delegated ones. An unfinished or empty delegated call and its descendants SHALL be omitted. Export SHALL drop synthetic message LLM spans, stamp trusted tenant, app, session, and run attributes, order spans parent-first, reject malformed or cyclic trees, and support pre-upgrade outer-trace envelopes.

#### Scenario: Invalid span tree fails export without retrying

- **GIVEN** a run whose included batches produce an empty required invocation, a missing invocation root, an invalid parent reference, a cycle, or conflicting span definitions
- **WHEN** the run is prepared for export
- **THEN** export fails with a permanent payload error without retrying against the provider

### Requirement: Capture the first business terminal as immutable

The first persisted business terminal for a run SHALL be immutable and own the export. Single-node Agent previews SHALL synthesize their own terminal span once the node finishes. Agent app worker handoffs SHALL persist `succeeded`, `failed`, or `cancelled` terminals even if the streaming client disconnected, and ordinary consumer message notifications arriving after a stop request SHALL NOT overwrite the runtime outcome.

#### Scenario: Duplicate terminal event does not overwrite an already captured terminal

- **GIVEN** a run that has already persisted its business terminal
- **WHEN** a second terminal event with different content arrives for the same run
- **THEN** the first persisted terminal remains unchanged

### Requirement: Recover dropped terminals from committed business records

Recovery SHALL rebuild a dropped terminal from committed business records after a 5-second settle window. A workflow needs a terminal status and a finish time. A message needs an explicit error or committed final answer and all required (non-delegated) invocations finalized. An early usage flush is insufficient. Pending delegated Agent Calls SHALL NOT block message terminal recovery.

#### Scenario: Settled finished workflow recovers its dropped terminal

- **GIVEN** a workflow run awaiting its business terminal whose committed workflow status is `succeeded`, `partial-succeeded`, `failed`, or `stopped` and whose finish time is at least 5 seconds in the past
- **WHEN** terminal recovery runs
- **THEN** the workflow trace record is assembled from committed state and captured as the run's immutable terminal

#### Scenario: Usage-only message flush does not trigger premature terminal recovery

- **GIVEN** an Agent app message run whose invocation finalized but whose message row only reflects an early usage flush without a committed final answer or explicit error
- **WHEN** terminal recovery evaluates the run before the collection timeout (default 180 seconds)
- **THEN** recovery does not fabricate a terminal and leaves the run collecting

### Requirement: Fail terminal recovery deterministically on timeout or pending races

Paused messages SHALL wait unless a stop was requested. On timeout (default 180 seconds), an errored or stop-requested message with an unfinished required invocation SHALL fail with `agent_trace_collection_incomplete`. Once required invocations finalize, a missing outcome or unresolved stop at the deadline SHALL fail with `business_terminal_not_persisted`. Transient storage errors SHALL leave the run intact for later reconciliation.

#### Scenario: Timed-out message without a persisted terminal fails closed

- **GIVEN** an Agent app message run whose required invocations finalized but no committed final answer or explicit error exists when the collection timeout elapses
- **WHEN** terminal recovery evaluates the run after the timeout (default 180 seconds)
- **THEN** the run transitions to `failed` with `business_terminal_not_persisted`
- **AND** an errored or stop-requested message with an unfinished required invocation fails at its deadline with `agent_trace_collection_incomplete`, while a stop request still awaiting worker handoff after all required invocations finalized fails with `business_terminal_not_persisted`

### Requirement: Gate export claims on terminal capture and required invocations

Export SHALL require a captured business terminal and an existing owner app. While any invocation remains pending, a worker SHALL wait up to the collection timeout (default 180 seconds) from terminal capture. After that timeout, an unfinished required invocation SHALL fail the run, but an unfinished delegated Agent Call SHALL NOT prevent export. Each export attempt SHALL have a unique fencing token and renew its lease periodically during provider I/O.

#### Scenario: Missing owner or unfinished required invocation prevents export

- **GIVEN** a run with a captured terminal whose owner app was deleted, or a run with a required invocation still unfinished past the collection timeout
- **WHEN** an export worker attempts to claim the run
- **THEN** the orphaned run fails with `tracing_owner_not_found` and the run with an unfinished required invocation fails with `agent_trace_collection_incomplete`

#### Scenario: Timed-out delegated call preserves the root and completed siblings on export and retry

- **GIVEN** a captured terminal, all required invocations finalized, and two delegated calls, one complete and one unfinished with a completed descendant
- **WHEN** a worker attempts to claim the run before the collection timeout
- **THEN** the run remains pending
- **WHEN** the worker claims the run after the timeout
- **THEN** the export includes the root and the completed sibling but omits the unfinished call, its partial spans, and its descendants
- **AND** an eligible manual retry after a failed or uncertain attempt exports the same trace

### Requirement: Reconcile expired export leases with late acceptances

If an export lease expires without a heartbeat (default 120 seconds), the run SHALL transition to `uncertain` (`export_lease_expired`), except that a late provider acceptance carrying the still-matching token SHALL still transition the run to `accepted` unless superseded by a manual retry.

#### Scenario: Expired export lease becomes uncertain and reconciles a late matching acceptance

- **GIVEN** a run in state `exporting` whose configured export lease expires without a heartbeat
- **WHEN** another worker evaluates the run
- **THEN** the run transitions to `uncertain` with error code `export_lease_expired`
- **AND** if the original export attempt later receives provider acceptance with the same fencing token before any manual retry replaces it, the run transitions to `accepted` with the provider's trace ID and links

### Requirement: Classify export outcomes into retry, failure, or uncertainty

Retryable export failures SHALL back off exponentially in state `retrying` up to configured maximum attempts (default 8) before failing with `provider_retry_exhausted`. Rejected exports, unreadable configs, or unavailable providers SHALL transition to `failed`; unknown export outcomes SHALL transition to `uncertain` (`provider_acceptance_unknown`).

#### Scenario: Retryable export failure exhausts attempts and fails

- **GIVEN** a run whose provider keeps returning retryable failures
- **WHEN** export attempts reach the configured maximum (default 8)
- **THEN** the run transitions to `failed` with `provider_retry_exhausted`

### Requirement: Report run status from the frozen destination

Status queries SHALL resolve `message`, `workflow`, and `node` sources (mapping workflow-owned nodes to their workflow run), present `project_url` and `capabilities` strictly from the frozen run rather than current app config, and report `queryable` as `null`.

#### Scenario: Status query uses frozen destination metadata and reports unknown query visibility

- **GIVEN** an accepted or failed run whose application subsequently changed or deleted its current tracing configuration
- **WHEN** an authorized user queries the run's status
- **THEN** `provider`, `config_revision`, `project_url`, and `capabilities` reflect the run's frozen destination (never the application's current configuration)
- **AND** `queryable` is `null` because exporter acknowledgement does not verify third-party query visibility

### Requirement: Release failed or uncertain runs via guarded manual retry

Only `failed` or `uncertain` runs with a captured business terminal (outer trace), all required invocations finalized, and no internal `tracing_*` error SHALL be eligible for manual retry. An unfinished delegated Agent Call alone SHALL NOT block retry. An `uncertain` run SHALL additionally require `acknowledge_possible_duplicates` set to `true`. A successful retry request SHALL return the run to `ready` for the same frozen destination.

#### Scenario: Manual retry checks run eligibility and duplicate acknowledgement

- **GIVEN** an otherwise eligible run in state `uncertain`
- **WHEN** an editor requests a manual retry without `acknowledge_possible_duplicates` set to `true`
- **THEN** the retry is rejected because duplicate acknowledgement is required
- **AND** submitting `acknowledge_possible_duplicates` set to `true` transitions the run to `ready` and schedules export to the same frozen destination
- **AND** requesting a manual retry on an `accepted`, `not_collected`, or in-progress run, or a `failed` run with an unfinished required invocation or internal `tracing_*` error, is rejected

#### Scenario: Missing business terminal prevents manual retry

- **GIVEN** a run whose required invocations finalized but recovery failed with `business_terminal_not_persisted` and no outer trace was captured
- **WHEN** an editor requests a manual retry
- **THEN** the request is rejected and the run remains `failed` without scheduling export

### Requirement: Reconcile pending runs and enforce retention

Periodic reconciliation SHALL reschedule pending runs and purge runs (along with their invocations and batches) older than the configured retention period (default 7 days).

#### Scenario: Reconciliation reschedules pending work and purges expired runs

- **GIVEN** pending runs awaiting export or recovery alongside runs created more than 7 days ago
- **WHEN** periodic reconciliation runs
- **THEN** due pending runs are scheduled for delivery and runs older than the retention period are deleted along with their invocations and batches
