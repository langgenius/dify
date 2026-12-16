# Workflow and Chatflow Execution

## Purpose

Define the observable runtime execution behavior for standard Workflow and Chatflow applications in Dify: draft versus published version selection, `Start` input validation and variable initialization, stateless `End` output collection versus multi-turn Chatflow message branching, persistent conversation variables, and branch-gated `Answer` streaming, moderation and annotation short-circuiting, conditional branching, joins, `Variable Aggregator` selection, `Iteration` and `Loop` containers, node retries and error-handling strategies, runtime limits, task stopping, and Human Input pause/resume. Authoring and versioning are owned by [Workflow and Chatflow Authoring](../workflow-authoring/spec.md); targeted debugging, draft variables, and run output inspection are owned by [Workflow Debugging, Draft Variables, and Output Inspection](../workflow-debugging-and-inspection/spec.md); async trigger dispatch is owned by [Trigger Workflow Execution](../trigger-workflow-execution/spec.md); Agent V2 node semantics are owned by [Agent V2 Workflow Execution](../agent-v2-workflow-execution/spec.md); and Web App passport and conversation management are owned by [Web App Runtime and Conversations](../webapp-runtime-and-conversations/spec.md). Tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: Select draft or published workflow versions per surface and block manual trigger runs

Console debugger runs SHALL stream against the mutable draft (failing if uninitialized). Web App, Explore, and Service API runs SHALL execute the active published version (failing if unpublished) and ignore caller version overrides on Web App and Explore; Service API MAY execute a specified published version on entitled workspaces while rejecting draft IDs, unknown IDs, and version pinning on Cloud Sandbox. Trigger-rooted workflows SHALL reject manual execution.

#### Scenario: Published surfaces isolate active versions, gate historical version pinning, and reject manual trigger runs

- **GIVEN** a published Workflow app with versions `#1` and `#2` (active), plus a second published Workflow app rooted at a webhook trigger node
- **WHEN** a Web App caller supplies `#1`, a Service API caller on Cloud Sandbox versus an entitled workspace requests `#1` or the draft version, and a caller manually invokes the trigger-rooted workflow
- **THEN** the Web App runs active version `#2`, Service API rejects the draft version everywhere and rejects `#1` on Cloud Sandbox while running `#1` on entitled workspaces, and manual execution of the trigger workflow is rejected

### Requirement: Validate typed Start inputs and initialize system, environment, and conversation variables

`Start`-rooted runs SHALL drop undeclared input fields, apply declared defaults or `null` for omitted optional inputs, reject missing required inputs, and enforce text, option, number, boolean, JSON-schema object, and workspace file constraints. Each run SHALL initialize read-only system metadata, workspace environment variables (never overridable by caller inputs), and—in Chatflow—conversation variables and uploaded files when file upload is enabled.

#### Scenario: Start input validation drops undeclared fields, applies defaults, and rejects invalid types, schemas, or foreign files

- **GIVEN** a `Start` node declaring a required select input, an optional numeric input with default `3`, a length-bounded text input, a JSON-schema-validated object input, and a workspace file input
- **WHEN** a caller submits valid inputs alongside an undeclared extra field versus omitting the required field, exceeding the text limit, violating the JSON schema, passing an object for the text input, or referencing another workspace's file
- **THEN** the valid call drops the undeclared field, applies default `3`, and initializes system and environment variables, whereas every invalid submission is rejected before downstream nodes execute

### Requirement: Execute stateless standard Workflows and merge or stream End-node outputs

Standard Workflow runs SHALL execute statelessly without conversation history or conversation variables. Reached `End` nodes SHALL merge their resolved outputs into the workflow result (`null` for missing values, later-finishing `End` nodes winning key collisions, skipped `End` nodes omitted, and `{}` if none reached). Streaming runs SHALL emit incremental text deltas for upstream generators referenced by reachable `End` nodes and redact node I/O details on public streams.

#### Scenario: Stateless workflow run merges reached End-node outputs

- **GIVEN** a runnable Workflow app (including parallel branches reaching multiple `End` nodes while skipping an unselected branch's `End` node)
- **WHEN** a caller runs the workflow to completion in blocking or streaming mode
- **THEN** the run succeeds with merged outputs from only the reached `End` nodes, later-finishing `End` nodes winning key collisions, and public Web App/Service API streams redacting internal node I/O details while Debugger and Explore include them

### Requirement: Execute multi-turn Chatflows with branch-aware message history and dialogue counts

Every Chatflow run SHALL require a non-empty string query and either create a new caller-owned conversation or verify that a supplied conversation belongs to the same app and caller (reporting mismatches as not found). Web App, Explore, and Console debugger runs SHALL honor parent-message references to form branched conversation trees (while Service API and OpenAPI maintain linear history), and loaded memory plus the 1-based dialogue counter SHALL reflect only the active branch depth.

#### Scenario: Chatflow preserves multi-turn history and tracks branch dialogue count

- **GIVEN** a published or draft Chatflow app
- **WHEN** a caller sends an initial message, reloads or sends a follow-up message on the same conversation branch, regenerates from a new root branch (omitting the parent message), or references another user's conversation
- **THEN** turn 1 runs with dialogue count `1`, turn 2 loads turn 1 in conversation memory with dialogue count `2`, regenerating from root resets dialogue count to `1` without sibling-branch messages, and foreign conversations fail as not found

### Requirement: Persist and mutate Chatflow conversation variables atomically

New Chatflow conversations SHALL persist all defined conversation variables with their defaults, and later turns SHALL load stored values while seeding newly added definitions. `Variable Assigner` updates to conversation variables SHALL commit immediately upon node completion so updates survive downstream pauses, stops, or failures. Multi-item `Variable Assigner` nodes SHALL apply operations sequentially, skip `null` variable sources, and fail atomically on any item error.

#### Scenario: Conversation variables survive downstream failures and roll back intra-node errors

- **GIVEN** a Chatflow defining numeric conversation variable `counter` (default `1`) and list variable `tags` (default `["init"]`)
- **WHEN** turn 1 runs a `Variable Assigner` that adds `2` then multiplies by `3` on `counter` and appends a `null` source to `tags` before a later node fails, and turn 2 runs a `Variable Assigner` that increments `counter` then divides by `0`
- **THEN** turn 1 persists `counter = 9` and `tags = ["init"]` despite the later failure, and turn 2's `Variable Assigner` fails atomically leaving `counter = 9`

### Requirement: Gate and order streamed Chatflow Answer outputs across branches and containers

Executed `Answer` nodes SHALL concatenate their rendered templates into the assistant reply with deduplicated citations and generated files. Conditional branches (including failure branches), containers, earlier `Answer` nodes, and `Variable Assigner` mutations on referenced variables SHALL gate streaming: upstream chunks SHALL buffer until a path to the `Answer` node is guaranteed taken (or discard if skipped), flush in template order, and preserve parallel `Iteration` item order.

#### Scenario: Conditional and parallel Answer streaming buffers until branch resolution and preserves order

- **GIVEN** a Chatflow where an `LLM` streams before an `If/Else` leading to `Answer A` on `true` and `Answer B` on `false`, followed by a parallel `Iteration` containing an inner `Answer`
- **WHEN** `If/Else` chooses `false` and parallel `Iteration` items `0`, `1`, and `2` complete out of order
- **THEN** `Answer A` emits nothing, `Answer B` flushes its buffered output in template order once `false` is selected, and the parallel `Iteration` replies stream strictly in order `0, 1, 2`

### Requirement: Short-circuit or replace Chatflow replies on moderation and annotation matches

On a fresh Chatflow turn (excluding resumptions and targeted debug runs), input moderation MAY sanitize inputs in place or block execution with a preset reply without running the graph; if input moderation passes and an annotation reply matches, Chatflow SHALL return the annotation answer directly without running the graph. During execution, output moderation SHALL monitor streamed `Answer` content, replace flagged text, and stop execution when direct output is configured.

#### Scenario: Input moderation, annotation match, and output moderation govern Chatflow replies

- **GIVEN** a Chatflow with input moderation, annotation reply matching, and direct-output moderation enabled
- **WHEN** turn 1 hits a blocking input rule, turn 2 matches an annotation reply, and turn 3 passes input checks before streaming flagged `Answer` text
- **THEN** turns 1 and 2 return the preset moderation reply or annotation answer without starting the workflow graph, and turn 3 replaces the streamed answer with the moderation output and stops the run

### Requirement: Route conditional branches, synchronize downstream joins, and select Variable Aggregator values

`If/Else` SHALL select the first matching case or `"false"`, and `Question Classifier` SHALL select the classified category (falling back to the first category on unknown IDs). Selected outgoing edges mark taken while unselected edges mark skipped. Multi-input downstream nodes SHALL wait until all incoming edges resolve, running once if any edge is taken or propagating skip if all are skipped. `Variable Aggregator` SHALL pick the first selector written by an executed branch.

#### Scenario: Downstream join waits for parallel branches and Variable Aggregator picks the first executed branch

- **GIVEN** an `If/Else` whose `true` path splits into parallel nodes `P1` and `P2` joining at node `J`, while both `If/Else` paths feed a `Variable Aggregator` ordered `[BranchTrue, BranchFalse]`
- **WHEN** `If/Else` takes `false` versus taking `true` where `P1` finishes before `P2` and `BranchTrue` outputs `null`
- **THEN** on `false`, `P1`, `P2`, and `J` are skipped and `Variable Aggregator` outputs `BranchFalse`'s value; on `true`, `J` waits for both `P1` and `P2` before running once and `Variable Aggregator` outputs `null` from `BranchTrue` (while missing `If/Else` condition variables or unparseable classifier JSON fail the branching node)

### Requirement: Execute Iteration containers with isolated scopes, ordered parallelism, and error modes

Each `Iteration` item SHALL execute in an isolated child variable scope, syncing back only `Variable Assigner` updates to outer conversation or active loop variables. Null or empty arrays SHALL succeed immediately with an empty list, whereas non-arrays SHALL fail. Parallel runs SHALL preserve `0..N-1` output order, flatten one nested array level by default, and apply `terminated`, `continue-on-error`, or `remove-abnormal-output` error handling.

#### Scenario: Iteration handles empty arrays, parallel output ordering, and error-handling modes

- **GIVEN** a parallel `Iteration` over `[A, B, C]` where `B` fails while `C` finishes before `A`
- **WHEN** configured with `terminated`, `continue-on-error`, or `remove-abnormal-output` (and separately when given `[]` or `null`)
- **THEN** `[]` or `null` returns `[]` with zero child runs; `terminated` stops scheduling further items, awaits in-flight items, and fails the `Iteration` node; `continue-on-error` outputs `[outA, null, outC]`; and `remove-abnormal-output` outputs `[outA, outC]`, with the latter two completing the workflow as `partial-succeeded`

### Requirement: Execute Loop containers with persistent loop variables, per-round cleanup, and break rules

`Loop` containers SHALL initialize typed loop variables in order (allowing later variables to reference earlier ones), evaluate break conditions before round 0, clear inner node outputs before each round while retaining loop and conversation variables, and exit returning final loop variables upon `Loop Break` execution, break conditions evaluating true, or reaching the maximum loop count.

#### Scenario: Loop persists loop variables across rounds, clears inner outputs, and exits on break condition or Loop Break

- **GIVEN** a `Loop` with maximum count `5`, loop variable `step = 0`, and break condition `step >= 2` (or an inner `Loop Break` node)
- **WHEN** each round increments `step` via `Variable Assigner`
- **THEN** inner node outputs from prior rounds are cleared before each new round while `step` persists, and the loop exits after two rounds with `step = 2`

### Requirement: Apply node retries, error-handling strategies, and partial-success tracking

Configured retries SHALL execute before error-handling strategies on retry-capable nodes (`LLM`, `Code`, `HTTP Request`, and `Tool`). After retries are disabled or exhausted, unhandled nodes SHALL fail their enclosing execution, failure-branch nodes SHALL record an exception and route exclusively along their failure branch, and default-value nodes SHALL record an exception with fallback outputs on normal edges. Handled failures in an otherwise completing run SHALL yield `partial-succeeded`.

#### Scenario: Exhausted retries trigger failure-branch routing or default values and yield partial-succeeded runs

- **GIVEN** a `Tool` or `HTTP Request` node configured with one retry and either failure-branch routing or default fallback outputs
- **WHEN** both the initial attempt and the retry fail
- **THEN** the retry attempt is recorded, the node finishes in `exception` state with error details, failure-branch mode executes only the failure path while skipping the normal path (or default-value mode continues normally with fallback values), and the completed workflow run reports `partial-succeeded`

### Requirement: Enforce runtime step, duration, concurrency, nesting, and output-size limits

Workflow runs SHALL enforce configured bounds on total node execution steps across all frames and retries (default 500), wall-clock duration (default 3,600 seconds, suspended while paused), parallel worker concurrency, nested Workflow-as-Tool call depth (default 5), and `Code` or `Template Transform` output limits. Violating node output or tool-depth limits SHALL fail that node, while exceeding global step or duration limits SHALL abort queuing further nodes and terminate the run.

#### Scenario: Runs exceeding step, nesting-depth, or node-output bounds are terminated or failed

- **GIVEN** a workflow loop exceeding 500 node steps, a nested Workflow-as-Tool chain exceeding depth 5, and a `Code` or `Template Transform` node producing output above the size limit
- **WHEN** each workflow runs
- **THEN** the oversized node and depth-6 Workflow Tool call fail, and the 500-step run aborts once the step cap is exceeded

### Requirement: Stop running or paused workflow and Chatflow tasks

Stopping a `running` task SHALL drop queued unstarted nodes, allow in-flight node steps to finish, and finalize the run (and any partial Chatflow reply) as `stopped`. Stopping a `paused` run SHALL immediately transition it to `stopped`, invalidate pending Human Input forms, clean up pause state and active agent workspaces, and close open pause-bridging event streams.

#### Scenario: Stopping a paused run invalidates waiting forms and prevents resumption

- **GIVEN** a run in `paused` status awaiting a Human Input form
- **WHEN** an authorized caller stops the task and a recipient later submits the form
- **THEN** the run immediately transitions to `stopped`, open subscribers receive the terminal stopped state, the pause checkpoint is removed, and the late form submission is rejected without resuming the run

### Requirement: Suspend, replay, and resume runs across Human Input pauses

Reaching one or more Human Input nodes (including parallel branches, while rejecting unsupported nested Workflow-Tool contexts) SHALL checkpoint the frozen graph, variable pool, elapsed time, container state, and stream progress, mark the run `paused`, and close the initial stream. Reconnecting subscribers MAY replay state and bridge pauses. Form submission or timeout SHALL re-verify end-user connections, claim resumption once, avoid duplicating streamed `Answer` text, and re-pause or finish.

#### Scenario: Parallel Human Input branches pause together, replay waiting state on reconnect, and resume incrementally

- **GIVEN** a Workflow or Chatflow that streams an initial prefix and reaches two parallel Human Input nodes `H1` and `H2`
- **WHEN** the run pauses at both nodes, the caller reconnects with state replay and pause-bridging enabled, submits `H1` (and attempts a duplicate `H1` submission), and then submits `H2`
- **THEN** submitting `H1` advances `H1`'s branch and re-pauses awaiting only `H2` (rejecting the duplicate `H1` submission and omitting `H1` from replayed waiting forms), and submitting `H2` completes the run without duplicating pre-pause streamed text
