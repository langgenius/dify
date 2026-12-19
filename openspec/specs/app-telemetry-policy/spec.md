# App Telemetry Policy

## Purpose

Define App-level pre-persistence (`pre_persist`) and pre-trace (`pre_trace`) telemetry policies for Workflow and Chatflow (`advanced-chat`) applications, together with a unified payload redaction and mutation engine. Policies govern conditional acceptance (allowing or rejecting log persistence and trace emission based on workflow inputs, outputs, or node inputs/outputs) and payload mutation (redaction, masking, salted hashing, dropping, or replacement) without affecting live workflow execution or caller responses. Design proposal tracked in [#48380](https://github.com/langgenius/dify/issues/48380).

## Requirements

### Requirement: Unified immutable payload redaction and mutation engine

The system SHALL provide a single, zero-I/O, immutable payload redaction and mutation engine that recursively traverses mappings, sequences, and nested JSON strings up to configured depth and length bounds. The engine SHALL support path matchers (dot-paths with `*`, `[*]`, and `**` wildcards), key matchers (exact names, normalized substrings/suffixes, `{name/key, value}` pairs, and non-secret allowlists such as token usage counters), text pattern matchers (Bearer tokens, URL userinfo/query secrets, `-u user:pass`, sensitive assignments, and ReDoS-guarded custom regexes), and literal secret matchers. The engine SHALL support `placeholder`, `mask`, `hash` (salted HMAC-SHA256), `drop`, and `replace` mutations, and SHALL never mutate caller-owned runtime objects.

#### Scenario: Built-in credential redaction preserves usage counters and input immutability

- **GIVEN** a payload containing `api_key`, `max_tokens`, `total_tokens`, a `{name: "X-Api-Key", value: "..."}` header entry, an inline Bearer token, and a nested JSON string containing `password`
- **WHEN** the built-in credential redactor processes the payload
- **THEN** `api_key`, the header `value`, the Bearer token, and the nested `password` are replaced with `[REDACTED]`
- **AND** `max_tokens` and `total_tokens` are preserved unchanged
- **AND** the original input object is not mutated

#### Scenario: Path-targeted mutation hashes or masks identifiers without altering other fields

- **GIVEN** a mutation rule targeting `workflow.inputs.iid` and `nodes[*].outputs.iid` with action `hash` or `mask`
- **WHEN** the redactor processes a run payload containing `iid` and unrelated fields
- **THEN** matching `iid` values are deterministically hashed or masked according to the rule parameters
- **AND** non-matching fields remain intact

#### Scenario: Unsafe custom regular expressions are rejected

- **WHEN** a policy defines a custom regex containing nested quantifiers prone to catastrophic backtracking or exceeding the maximum pattern length
- **THEN** validation rejects the policy before compilation or persistence

### Requirement: App-level policy configuration, validation, and run-start snapshot freeze

Each Workflow or Chatflow App SHALL support at most one telemetry policy configuration (`enabled`, optimistic-locking `version`, `fail_mode`, `apply_builtin_secret_redaction`, `persist` rules, and `trace` rules). Policy management SHALL enforce workspace authorization, schema and regex safety validation, optimistic concurrency control, and a `dry-run` preview endpoint that evaluates sample workflow/node payloads without side effects. When an execution starts, the active App policy SHALL be compiled and frozen into an immutable run snapshot so concurrent configuration changes do not cause inconsistent behavior within an in-flight run.

#### Scenario: Concurrent policy update is rejected as a conflict

- **GIVEN** an editor reads an App telemetry policy at version `N` while another request updates it to version `N + 1`
- **WHEN** the editor submits an update expecting version `N`
- **THEN** the update is rejected as a conflict without overwriting version `N + 1`

#### Scenario: Disabled or absent App policy uses zero-overhead fast path

- **GIVEN** an App has no telemetry policy configured or its policy has `enabled = false`
- **WHEN** a workflow or chatflow executes
- **THEN** persistence and trace delivery proceed with default behavior and no custom policy evaluation overhead

#### Scenario: Dry-run previews both persistence and trace outcomes without side effects

- **WHEN** an authorized workspace member submits a candidate policy and sample workflow/node payload to the dry-run endpoint
- **THEN** the response reports `persist_accepted`, `trace_accepted`, matched rule IDs, and mutated previews for workflow and node payloads
- **AND** no policy configuration or run logs are persisted

### Requirement: Pre-persist conditional accept drops storage while returning full execution results

When a `pre_persist` policy rejects an execution, the workflow or chatflow SHALL still execute to completion and return its full blocking or streaming response to the caller from in-memory runtime state. For early decisions (rules depending only on workflow inputs and app/invocation metadata), the system SHALL suppress `WorkflowRun`, `WorkflowNodeExecutionModel`, `WorkflowAppLog`, and object-storage offload writes across all configured storage backends (SQLAlchemy, Celery, LogStore). For late decisions (rules referencing `node.inputs` or `node.outputs`), the system SHALL evaluate node-level persistence on node completion (skipping rejected node writes) and evaluate the final run-level decision on completion, skipping `WorkflowAppLog` and cleaning up temporary control rows when rejected.

#### Scenario: Early pre-persist rejection writes no run logs yet returns full workflow output

- **GIVEN** an App policy with `persist.default_accept = reject` and a rule accepting only when `workflow.inputs.iid` exists
- **WHEN** a workflow runs with inputs `{"query": "hello"}` (no `iid`)
- **THEN** zero `WorkflowRun`, `WorkflowNodeExecutionModel`, `WorkflowAppLog`, or offload storage records are written
- **AND** the caller receives the complete blocking or streaming workflow output

#### Scenario: Late pre-persist decision filters nodes and hides WorkflowAppLog on run-level reject

- **GIVEN** an App policy with `persist.default_accept = reject` and a rule accepting when `workflow.inputs.iid` or any node's `inputs.iid` / `outputs.iid` exists
- **WHEN** a workflow runs without `iid` in workflow inputs and no node produces or receives `iid`
- **THEN** rejected nodes are not persisted, `WorkflowAppLog` is not written, and temporary run control rows are scheduled for cleanup
- **AND** if any node receives or produces `iid`, that node is persisted (after mutations) and `WorkflowAppLog` is written normally on completion

#### Scenario: Pause and Human Input preserve resumability under early rejection

- **GIVEN** a workflow run that was early-rejected by `pre_persist` encounters a pause or Human Input node requiring durable resumable state
- **WHEN** the run pauses
- **THEN** minimal control state is persisted so the run can resume cleanly
- **AND** once the resumed run reaches a terminal state and remains rejected, `WorkflowAppLog` is skipped and temporary control rows are cleaned up

### Requirement: Pre-persist mutations execute before truncation, offloading, and Chatflow message writes

All `pre_persist` mutations SHALL be applied to copies of `WorkflowExecution` and `WorkflowNodeExecution` payloads before repository persistence and strictly before `_truncate_and_upload` offloads large fields to object storage. Live `GraphRuntimeState`, `VariablePool`, `NodeRunResult`, and SSE stream events SHALL remain unmutated. For Chatflow (`advanced-chat`) apps, `persist.chatflow_message_mode` SHALL govern `Message` persistence: `mutate_only` (default) retains `Conversation` and `Message` for multi-turn continuity while mutating `Message.inputs`, `Message.query`, and `Message.answer` and leaving `Message.workflow_run_id` unset when run persistence is rejected; `drop_all` suppresses `Message` persistence and serves the response from an in-memory transient message.

#### Scenario: Mutated fields are redacted before object-storage offload without altering live node output

- **GIVEN** an App policy masking `iid` before persistence and a node emitting an oversized output containing `iid`
- **WHEN** the node finishes and its output triggers truncation and object-storage offload
- **THEN** both the truncated database record and the offloaded object-storage payload contain only the masked `iid`
- **AND** downstream workflow nodes and the caller's live response still receive the unmutated runtime value

#### Scenario: Chatflow mutate_only prevents identifier leakage through Message records

- **GIVEN** a Chatflow App with `persist.chatflow_message_mode = mutate_only` and a rule hashing `iid`
- **WHEN** a user sends a chatflow message with `inputs = {"iid": "IID-123"}`
- **THEN** the persisted `Message.inputs` stores the hashed `iid` value rather than `"IID-123"`

### Requirement: Pre-trace conditional accept and mutation with sink-level control

`TraceDeliveryService` SHALL evaluate the App's `pre_trace` policy after assembling a trace record and before exporting to each governed sink (`provider`, `collector`, and optionally `enterprise`; defaulting to `provider` and `collector`). Rejected sinks SHALL skip export and record a `filtered_by_policy` outcome metric without affecting ungoverned sinks. Accepted records SHALL have `pre_trace` mutations applied to immutable copies of workflow inputs/outputs, node inputs/outputs/process_data, and message inputs/query/answer before canonical trace construction. Pre-trace policies SHALL remain backward-compatible with `AppTraceSettings.capture_content` and honor `fail_mode` (`fail_closed` drops delivery on policy evaluation error; `fail_open` logs and proceeds).

#### Scenario: Pre-trace policy filters external provider while keeping enterprise telemetry

- **GIVEN** an App policy with `trace.default_accept = reject`, `trace.sinks = ["provider"]`, and a rule accepting only when `workflow.inputs.iid` or any node's `outputs.iid` exists
- **WHEN** a workflow completes without `iid`
- **THEN** the external tracing provider receives no trace and the `filtered_by_policy` metric is incremented
- **AND** the enterprise telemetry sink still receives the trace record

#### Scenario: Pre-trace policy matches on node output and masks identifiers independently of DB state

- **GIVEN** an App policy accepting traces when `any_node` has `node.outputs.iid` and masking `iid` with `keep_prefix = 2, keep_suffix = 2`
- **WHEN** a workflow completes with `workflow.inputs.iid = "IID123456"` and a node output `{"iid": "IID654321"}`
- **THEN** the exported canonical trace contains `"II****56"` on the root span input and `"II****21"` on the node span output
- **AND** the underlying database record and original assembled trace object are not mutated

#### Scenario: Pre-persist rejection coordinates cleanly with trace delivery

- **GIVEN** an App whose `pre_persist` policy rejects persisting a run
- **WHEN** `pre_trace` also rejects the run
- **THEN** trace event emission is skipped so trace delivery does not attempt a database lookup for a non-existent run
- **AND** when `pre_persist` rejects while `pre_trace` accepts, an in-memory trace snapshot is delivered without failing with `SourceNotFoundError`
