# App Telemetry Policy

## Purpose

Define how a Workflow or Chatflow (`advanced-chat`) app can filter and transform run logs and traces while preserving live execution and caller responses. This proposal covers `pre_persist` and `pre_trace` as described in [#48380](https://github.com/langgenius/dify/issues/48380).

## Requirements

### Requirement: Match sensitive content without changing the source

Both policies SHALL use the same matching rules without external I/O or changes to caller-owned data. Matching SHALL traverse mappings, sequences and nested JSON strings within configured length and depth bounds. Built-in rules SHALL support exact keys, normalized key substrings and suffixes, name/value and key/value pairs, non-secret allowlists, literal secrets, Bearer tokens, URL credentials and query secrets, `-u user:pass` and sensitive assignments.

#### Scenario: Built-in credential redaction preserves usage counters and input immutability

- **GIVEN** a payload containing `api_key`, `max_tokens`, `total_tokens`, a `{name: "X-Api-Key", value: "..."}` header entry, an inline Bearer token, and a nested JSON string containing `password`
- **WHEN** the built-in credential redactor processes the payload
- **THEN** `api_key`, the header `value`, the Bearer token, and the nested `password` are replaced with `[REDACTED]`
- **AND** `max_tokens` and `total_tokens` are preserved unchanged
- **AND** the original input object is not mutated

### Requirement: Apply bounded, configurable mutations

Policies SHALL support dot paths with `*`, `[*]` and `**`, validated custom regular expressions, and the actions `placeholder`, `mask`, `hash` (salted HMAC-SHA256), `drop` and `replace`. Validation SHALL reject unsafe or overlong regular expressions before compiling or saving a policy.

#### Scenario: Path-targeted mutation hashes or masks identifiers without altering other fields

- **GIVEN** a mutation rule targeting `workflow.inputs.iid` and `nodes[*].outputs.iid` with action `hash` or `mask`
- **WHEN** the redactor processes a run payload containing `iid` and unrelated fields
- **THEN** matching `iid` values are deterministically hashed or masked according to the rule parameters
- **AND** non-matching fields remain intact

#### Scenario: Unsafe custom regular expressions are rejected

- **WHEN** a policy defines a custom regex containing nested quantifiers prone to catastrophic backtracking or exceeding the maximum pattern length
- **THEN** validation rejects the policy before compilation or persistence

### Requirement: Authorize and version policy changes

Each app SHALL have at most one policy with `enabled`, `version`, `fail_mode`, `apply_builtin_secret_redaction`, `persist` and `trace` settings. Reading, changing and previewing a policy SHALL require authorization in the app's workspace. Invalid settings or a stale version SHALL leave the saved policy unchanged.

#### Scenario: Policy management respects workspace boundaries

- **GIVEN** an editor with access to one workspace only
- **WHEN** the editor tries to read, preview or update another workspace's app policy
- **THEN** each request fails without disclosing or changing the other workspace's policy

#### Scenario: Concurrent policy update is rejected as a conflict

- **GIVEN** an editor reads an App telemetry policy at version `N` while another request updates it to version `N + 1`
- **WHEN** the editor submits an update expecting version `N`
- **THEN** the update is rejected as a conflict without overwriting version `N + 1`

### Requirement: Preview decisions and freeze the active policy at run start

A dry run SHALL evaluate a candidate policy on supplied samples without saving the samples, policy or execution logs. Each execution SHALL use the policy in effect when the run started, including after a pause and during asynchronous delivery. An absent or disabled policy SHALL bypass custom evaluation.

#### Scenario: Disabled or absent App policy bypasses custom evaluation

- **GIVEN** an App has no telemetry policy configured or its policy has `enabled = false`
- **WHEN** a workflow or chatflow executes
- **THEN** persistence and trace delivery proceed with default behavior and no custom policy evaluation overhead

#### Scenario: Dry-run previews both persistence and trace outcomes without side effects

- **WHEN** an authorized workspace member submits a candidate policy and sample workflow/node payload to the dry-run endpoint
- **THEN** the response reports `persist_accepted`, `trace_accepted`, matched rule IDs, and mutated previews for workflow and node payloads
- **AND** no policy configuration or run logs are persisted

#### Scenario: Policy edits do not change a paused run

- **GIVEN** a run paused under policy version `N`
- **WHEN** an editor saves version `N + 1`, the run resumes and another run starts
- **THEN** the resumed run uses `N` for persistence and traces, and the new run uses `N + 1`

### Requirement: Filter persistence without changing live execution

A `pre_persist` rejection SHALL leave downstream inputs and the caller's blocking or streaming response unchanged. When workflow inputs and app or invocation metadata suffice to reject a run, no run, node, app log or offloaded payload SHALL be written on any storage backend. A pause MAY retain only the temporary state needed to resume.

#### Scenario: Early pre-persist rejection writes no run logs yet returns full workflow output

- **GIVEN** an App policy with `persist.default_accept = reject` and a rule accepting only when `workflow.inputs.iid` exists
- **WHEN** a workflow runs with inputs `{"query": "hello"}` (no `iid`)
- **THEN** no run, node, app log or offload records are written, including with asynchronous storage
- **AND** the caller receives the complete blocking or streaming workflow output

#### Scenario: Human Input and Agent pauses preserve resumability under early rejection

- **GIVEN** a workflow that needs durable state for a Human Input or Agent pause and whose `pre_persist` policy has already rejected run persistence
- **WHEN** the run pauses
- **THEN** minimal control state is persisted so the run can resume cleanly
- **AND** once the resumed run reaches a terminal state and remains rejected, no app log is written and temporary control rows are cleaned up

### Requirement: Evaluate late persistence decisions when the required values exist

When acceptance depends on node inputs or outputs, `pre_persist` SHALL evaluate each node at completion and skip rejected node writes. The final run decision SHALL consider the available workflow outputs and node results at run completion. A rejected run SHALL have no app log and its temporary control records SHALL be scheduled for cleanup.

#### Scenario: Late pre-persist decision filters nodes and hides rejected runs from app logs

- **GIVEN** an App policy with `persist.default_accept = reject` and a rule accepting when `workflow.inputs.iid` or any node's `inputs.iid` / `outputs.iid` exists
- **WHEN** two workflows start without `iid`, and only the second produces it in a node output
- **THEN** the first run saves no nodes or app log and schedules cleanup of temporary run control records
- **AND** the second saves the matching node after mutation, skips rejected nodes and writes the app log on completion

### Requirement: Apply persistence mutations before truncation and offload

All accepted run and node payloads SHALL be transformed on copies before truncation, storage or offload. The transformation SHALL leave workflow variables, live node results and response events unchanged.

#### Scenario: Mutated fields are redacted before object-storage offload without altering live node output

- **GIVEN** an App policy masking `iid` before persistence and a node emitting an oversized output containing `iid`
- **WHEN** the node finishes and its output triggers truncation and object-storage offload
- **THEN** both the truncated database record and the offloaded object-storage payload contain only the masked `iid`
- **AND** downstream workflow nodes and the caller's live response still receive the unmutated runtime value

### Requirement: Protect every retained Chatflow copy

Chatflow SHALL apply persistence mutations to every retained copy of message inputs, query and answer, including conversation inputs and titles derived from the query. This applies at creation and on later updates. When run persistence is rejected, `persist.chatflow_message_mode` SHALL default to `mutate_only`, keeping the protected conversation and message for future turns without a link to the rejected run.

#### Scenario: First-turn inputs remain protected on both conversation and message readback

- **GIVEN** a new Chatflow conversation, a policy rejecting run persistence and a rule hashing `iid` with no message mode specified
- **WHEN** the caller sends `{"iid": "IID-123"}` and reloads conversation details and message history
- **THEN** `Conversation.inputs.iid` and `Message.inputs.iid` contain the same hash and neither contains `IID-123`
- **AND** `Message.workflow_run_id` is unset and a subsequent turn can use the saved history
- **AND** a node echoing the input and the caller receiving that live result see `IID-123`

#### Scenario: A protected query cannot reappear in a conversation title

- **GIVEN** `mutate_only` and rules replacing a sensitive phrase at the start of the query and in the answer
- **WHEN** Chatflow creates the conversation, generates a title and the caller reloads the conversation list and messages
- **THEN** neither the initial title based on the query prefix nor the generated title contains the phrase
- **AND** the stored query and answer contain the replacement while the live response is unchanged

### Requirement: Exclude dropped Chatflow turns from future history

With `drop_all` on a rejected run, Chatflow SHALL return a transient message without saving it or copying its inputs, query or answer into conversation fields or titles. Existing saved history SHALL remain intact. Future memory and `sys.dialogue_count` SHALL use only saved turns on the selected branch. Entry points that support parent selection SHALL reject a transient message ID as unavailable.

#### Scenario: Reload and continue after dropping the first turn

- **GIVEN** an empty Chatflow conversation with `drop_all` on a rejected first run
- **WHEN** the caller receives the full answer and reloads the conversation
- **THEN** no saved message, conversation inputs or title reveal the dropped content
- **AND** a subsequent turn without a parent has empty history and `sys.dialogue_count` of `1`

#### Scenario: A dropped reply cannot become a branch parent

- **GIVEN** one saved turn followed by a dropped reply
- **WHEN** a Web App caller supplies the transient reply ID as the parent
- **THEN** the request fails because that message is unavailable
- **AND** continuing from the saved parent succeeds with only the saved turn in memory and `sys.dialogue_count` of `2`

### Requirement: Decide trace delivery independently for each eligible sink

Normal routing and content restrictions SHALL apply first. `pre_trace` SHALL govern `provider` and `collector` by default and MAY explicitly govern `enterprise`. Each governed sink SHALL evaluate the policy on an independent copy before export. Rejected sinks SHALL receive nothing and record `filtered_by_policy`. Ungoverned sinks SHALL retain normal delivery. A policy SHALL NOT enable a disabled sink or restore content excluded by `capture_content`.

#### Scenario: EE - Enterprise receives a snapshot when persistence and provider export are rejected

- **GIVEN** enabled enterprise telemetry, `trace.sinks = ["provider"]`, no eligible collector and a policy rejecting run persistence and provider export
- **WHEN** the run finishes
- **THEN** the provider receives nothing and its `filtered_by_policy` count increases
- **AND** enterprise telemetry receives the otherwise eligible trace once from an in-memory snapshot without loading a missing run

#### Scenario: Accepted trace rules respect disabled content capture

- **GIVEN** an eligible provider with `capture_content` disabled
- **WHEN** `pre_trace` accepts a trace containing workflow and node inputs and outputs
- **THEN** the provider receives the permitted metadata without the excluded content

### Requirement: Deliver traces independently of run storage

When `pre_persist` rejects a run, delivery SHALL use an in-memory snapshot for each remaining eligible destination without reading the missing run from storage. Only when no destination remains SHALL the system suppress trace emission for the entire run. Neither outcome SHALL change the live response.

#### Scenario: No sink remains after filtering

- **GIVEN** a rejected persistence decision and a trace policy rejecting all eligible sinks
- **WHEN** the run finishes
- **THEN** the system emits no trace event for delivery and performs no lookup for a missing run

#### Scenario: An accepted provider still receives an unpersisted run

- **GIVEN** a run rejected for persistence and accepted for provider tracing
- **WHEN** the run finishes
- **THEN** the provider receives the permitted snapshot without a storage lookup for the run

### Requirement: Transform each accepted trace independently

Before constructing the exported trace, `pre_trace` SHALL apply its mutations to a copy of workflow inputs and outputs, node inputs, outputs and process data, and message inputs, query and answer. This SHALL leave stored records, the original assembled payload and other destinations' copies unchanged.

#### Scenario: A node output admits a trace and identifiers are masked for export

- **GIVEN** a rule accepting traces with any `node.outputs.iid` and masking identifiers with `keep_prefix = 2` and `keep_suffix = 2`
- **WHEN** a run has `workflow.inputs.iid = "ID123456"` and a node output `{"iid": "ID654321"}`
- **THEN** the exported root input contains `ID****56` and the node output contains `ID****21`
- **AND** the stored record and assembled source payload are unchanged

### Requirement: Preserve sink decisions across recovery and retries

An explicit rejection SHALL remain final for that sink, even if collection began before the decision. Reconciliation SHALL distinguish this outcome from a lost terminal event. Recovery, redelivery and manual retry SHALL NOT export rejected traces. For an accepted sink, every attempt SHALL enforce the run-start policy, applying each mutation exactly once to the original value.

#### Scenario: Terminal recovery cannot reverse a collector rejection

- **GIVEN** an Agent V2 node started collection, the run and its terminal result were saved and `pre_trace` rejected the collector
- **WHEN** reconciliation runs after the settle window, the event is redelivered and an operator requests a manual retry after the policy is relaxed
- **THEN** recovery schedules no export for that collector, the retry is ineligible and the collector receives zero traces
- **AND** an accepted destination remains eligible under the original policy

#### Scenario: Recovery and retry preserve the original mutation

- **GIVEN** an accepted run with a missing terminal event, a committed result and a run-start rule hashing `iid`
- **WHEN** the rule is removed, recovery reconstructs the trace and a failed delivery is retried
- **THEN** every attempt contains the same single hash of the original identifier
- **AND** no attempt contains the original value or a hash of the previous hash

### Requirement: Handle trace evaluation errors per destination

By default, `fail_closed` SHALL suppress delivery to a governed sink on policy evaluation failure. With `fail_open`, delivery SHALL log the failure and proceed under the sink's ordinary routing and content restrictions. Neither mode SHALL affect execution, the caller's response or independent destinations.

#### Scenario: A policy evaluation error respects the configured failure mode

- **GIVEN** an eligible provider whose policy evaluation fails
- **WHEN** a run uses the default failure mode and another uses `fail_open`
- **THEN** the first run sends nothing to that provider and the second logs the failure and sends only the ordinarily permitted trace
- **AND** both callers receive their normal results
