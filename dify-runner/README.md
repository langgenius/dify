# Dify runner

The local runner consumes the sibling [contracts](../dify-app-proto/README.md)
through a Go module replacement and a uv path dependency.

```text
Python/Go client → ApplicationService → Go session → Python process → Graphon
                 ← ApplicationEvent  ← replay log ← JSON events    ← Engine
```

## Shared Python library

`python/` builds `dify-runner-core`, imported by both `api/` and `worker/`.
The [node factory](python/src/dify_runner_core/node_factory.py) handles entry
selection, version fallback, schema validation and construction. The package
owns the LLM, Workflow Tool container and Webhook node implementations.
It imports neither Flask nor the API. The embedded factory still binds
file references, tools and model access and registers API-specific nodes.
The standalone worker admits only the node types listed below; importing a
node does not grant it access to host services.

The embedded path also uses shared Agent stream assembly and log events,
Human Input v2 pause and completion handling, and Knowledge Retrieval v1
selector validation, filter evaluation and result projection. The API
resolves plugin credentials and files, commits and delivers forms, and
authorizes knowledge searches. Agent still requires the embedded host.
Standalone Human Input supports the initiator approval described below.
A waiting form's authorized API presentation can carry an initiator token;
only its session reference, node ID and title enter the pause reason.

Workflow Tool execution uses the shared [container handlers](python/src/dify_runner_core/workflow_tool_container_handler.py).
Child frames share the parent's Graphon queues and retain separate variable
pools. The API adapter binds file access, input validation, child factories
and form ownership. [Dependency discovery](python/src/dify_runner_core/workflow_tool_sources.py)
visits each provider once and accepts a tenant-scoped batch resolver only
on fresh runs. Resumes use saved definitions, including empty snapshots.

### Standalone Workflow Tools (opt-in)

Apply API migration `ec871bc14da2` before enabling
`APP_RUNTIME_WORKFLOW_TOOLS_ENABLED=true` on the publisher and runtime host.
Republish the root to pin its reachable providers. Existing publications
are never backfilled from mutable provider records. Celery retains its
original lookup and resume behavior.

The standalone path accepts `start`, workflow `tool`, static text `llm`,
restricted `document-extractor`, reviewed text tool leaves and `end` nodes in these bundles. Environment
variables are unsupported. Model credentials and completion
parameters stay on the host. Each root pins up to 128 providers. The depth limit
is `WORKFLOW_CALL_MAX_DEPTH` capped at 32. The host rechecks provider
existence, tenant, active source app and pinned graph on every start.
Provider version updates leave the pinned source unchanged. Removing the
provider or source prevents new starts, including cache hits.

Each nested model request carries its calling Tool node IDs from root to
leaf. The API follows the path from the active run snapshot, checks pinned
source graphs including model settings, and selects the model in the
resulting child. Republish roots pinned by the earlier projected-DSL
digest implementation before using the full graph digest.

The private socket carries the serialized bundle separately from the
public request. The worker verifies its SHA-256 against `StartRun` before
executing nested frames on the same Graphon engine. Public event replay
shows only outer nodes. When `persist_workflow_tool_nodes` is enabled,
the worker holds child results until their caller reaches a terminal
state and writes the caller before its children. The host validates
each parent link against the pinned graph, records the source app,
workflow, invocation and parent execution, and counts child steps.
`LoadNodeExecutions` returns both levels in start order. A stop before
the parent finishes discards its buffered children to avoid orphan rows.

## Run locally

From `dify-runner/` on macOS or Linux with Go 1.24+ and uv:

```sh
export INNER_API_KEY="$(openssl rand -hex 32)"
uv sync --project worker --locked --python 3.12
go run ./cmd/dify-runner -port 50051 -workers 2 -timeout 2m
```

Use only on a trusted developer machine. The endpoint binds to 127.0.0.1.
Pass the same `INNER_API_KEY` to the API and clients. Every RPC requires
one `x-inner-api-key` metadata value, including health checks and replay.
Key holders can read retained runs by ID. Process
isolation and a minimal environment do not provide a sandbox.
Use trusted DSL and non-sensitive inputs. No state survives a restart.

Send `app_id`, a unique `run_id`, optional `inputs_json` (JSON object), and
exactly one source: `inline_dsl` (UTF-8 Graphon `kind: graph` or Dify
`kind: app` workflow) or a hosted `revision_id` as described below.
See [the authenticated Python client](../api/tests/unit_tests/controllers/test_app_runtime.py).
Supported node types are `start`, `end`, `if-else`, `variable-aggregator`
and `list-operator`. Hosted published graphs also support text-only `llm`
chat with static parameters. The host selects the model from the run snapshot
and streams text via `InvokeModelStream`. The worker has no provider keys.
Vision, memory, structured output, polling and usage settlement are pending.

## Execution contract

- `Start`, `Invoke` and `InvokeStream` share admission. A full runner returns
  `RESOURCE_EXHAUSTED`; a retained run ID returns `ALREADY_EXISTS`.
  After admission a DSL error becomes a failed run.
- Python preloads Graphon in a forkserver and keeps `-workers` children
  ready. Each child accepts a single connection on a private Unix socket,
  runs one workflow and exits. The supervisor replenishes the pool.
- Go sends one length-prefixed protobuf request (four-byte big-endian length)
  and reads newline-delimited JSON frames (under 3 MiB each). Go assigns
  sequence numbers and publishes terminal state together with the last event.
- Disconnecting an observer leaves execution running. Use `GetRunStatus` and
  `AttachEventStream(after_seq)` to resume. Each run retains up to 512 events
  or 4 MiB of payload. An expired cursor returns `OUT_OF_RANGE`. The last 32
  completed runs remain available. `Stop` requires the epoch from `HealthCheck`.
- `SIGTERM` stops admission and drains accepted runs. The execution deadline
  includes waiting for a replacement worker.

## Phase one: Celery and standalone execution

Existing workflow callers use the [in-process runtime adapter](../api/adapters/app_runner/local_runtime.py).
Blocking API and streaming Celery dispatch use the same [Application interface](../api/services/app_runtime/ports.py)
for published Service API workflows without top-level file uploads or connection
contexts. They select [EmbeddedApplication](../api/adapters/app_runner/embedded_application.py) by default. Other invocations
keep the existing generator. `GrpcApplication` is available for explicit remote
calls. Both variants use the generated request, response, status and event types.
Celery still executes the graph locally. Its existing `WorkflowRunAgg` owns
persistence, pause/resume and event delivery. The API installs the Python
contracts as a local dependency. To enable the API callback, configure
`INNER_API_KEY` and set
`APP_RUNTIME_API_ENDPOINT=127.0.0.1:50052` on the worker. Use a TLS proxy for
non-loopback API addresses. The endpoint comes from worker configuration.

For initial Service API workflow tasks, Celery calls `FetchRevisionBundle`
in verification mode after local policy checks. The API checks the publication
and Service API actor, then returns the revision ID and stored graph digest.
The worker rejects mismatches and RPC failures before generation. This works
for legacy node types without exporting their configurations. Celery does
not issue a second `StartRun` or `FinishRun`.

For a paused published Service API workflow, the same endpoint enables
read-only `LoadResumeContext` verification before Celery claims the pause.
Upgrade the host first. It needs read access to the same checkpoint store:
the host hashes the stored bytes and the original workflow revision, even
after a newer revision is published. Only digests and IDs cross the RPC.
This adds a second storage read per resume attempt. A mismatch or RPC
failure leaves the pause unclaimed. Celery retains the final atomic claim
and cancellation reset.

### CE Service API canary

The [backend selector](../api/adapters/app_runner/selector.py) applies only to new requests
and is kept separate from instance selection. The [CE router](../api/adapters/app_runner/local_router.py)
(`LocalRouter`) resolves configured endpoints and persisted run ownership from
`workflow_run_routes` (falling back to generation-zero task IDs for earlier runs).
The [local scheduler](../api/adapters/app_runner/local_scheduler.py) (`LocalScheduler`) checks
runner readiness, enforces epoch fencing on Stop/replay, and reconciles stale status
after cross-process resume or restarts. Both embedded and standalone executions dispatch
through the shared [Application interface](../api/services/app_runtime/ports.py).
Cloud retains its existing Celery path.

Apply API migration `f4a9c2e18b7d` before routing runs so `workflow_run_routes` records
the owning runner endpoint, runner ID, epoch and attempt identity on `StartRun` and
rotates them atomically on `LoadResumeContext`. Pass `-runner-id` and optional `-advertise`
to `dify-runner` when running multiple local replicas.

The API defaults to `WORKFLOW_RUNTIME_BACKEND=legacy`. For a single
stable runner, configure the same `INNER_API_KEY` on the API, runner and
runtime host, then set these API process variables:

```dotenv
WORKFLOW_RUNTIME_BACKEND=apprunner
APP_RUNNER_ENDPOINT=127.0.0.1:50051
```

Use the actual runner port. Non-loopback addresses require TLS (unless
`APP_RUNNER_ALLOW_INSECURE_CHANNEL=true` is explicitly set on a private network).
All admitted Workflow and Chatflow runs automatically dispatch to the standalone
runner, while unsupported apps, entrypoints, nodes, or configurations safely fall
back to Embedded execution.

The API applies its normal policy, quota, rate and Start input checks
before calling `Invoke` or `InvokeStream`. Remote failures never trigger
a second execution. Set the backend back to `legacy` to move new work
back. Keep the endpoint and key available until existing runs drain:
active generation-zero runs use the persisted task ID for stop and
Service API replay, independent of current route membership. Replay is
bounded by the runner's in-memory window. Completed runs use database
history. This does not provide routing across a pool of interchangeable
runner processes.

### Standalone scheduling handoff

For a published, self-contained graph, `allow_pause=true` together with
`pause_before_start=true` queues Start in a Graphon checkpoint. The worker
persists it through `PauseRun` before emitting `workflow_paused` (sequence
2) and releasing its slot. The typed event carries `pause_id`; blocking
clients can read it from `pause_reasons[0].payload_json`. Neither includes
the checkpoint. Both the serialized checkpoint and the projected DSL are
limited to 1 MiB each. Environment variables, host-backed nodes, nested
frames and Human Input waits are excluded.

Call `ResumeRun` on a configured runner with the original `actor`, `app_id`,
`revision_id`, `generation`, `run_id`, the returned `pause_id` and
`pause_type="scheduled_pause"`. Leave payload, metadata and attempt ID empty.
The host atomically claims the original revision and issues a new task ID.
The stream continues at sequence 3. Earlier events remain on the original
session only; the previous runner's status can still show `PAUSED`.
`CancelPause` stops an unclaimed pause by owner and ID. Celery cannot
claim a standalone checkpoint. Both hosts need the same database and
checkpoint storage.

### Standalone Human Input v2

Published standard Workflows and Chatflows can pause at one root-level
Human Input v2 node with Current Initiator as the sole recipient. Editable
inputs are supported. Graphs with parallel fan-out, nested approvals,
Workflow Tools, environment variables or external deliveries use Embedded.
New Chatflow conversations requesting automatic naming also use Embedded.

At a Chatflow pause, the host commits the partial answer, the message's
form reference and the waiting node together with the pause. Reloading
the conversation reads the original message and approval from storage.
Resume restores Graphon's response progress and reuses the same message;
the runner streams only the continuation after the saved event sequence.

`workflow_paused` carries `pause_id`, `form_id` and the paused node.
Use the authorized API pause snapshot for the existing form presentation
and submission grant. Tokens stay out of runner events and checkpoints.
The API accepts a resume only for the exact submitted or timed-out form.
Global expiry stops the run.

Set `APP_RUNNER_RESUME_ENDPOINT=127.0.0.1:50051` and `INNER_API_KEY` on
the API and the process settling form timeouts. Use the actual runner port.
Non-loopback targets use TLS unless `APP_RUNNER_ALLOW_INSECURE_CHANNEL` is
enabled for the isolated network. The form service captures pause ownership
under the run lock. After commit it queues `resume_app_execution` for an
embedded run or calls `ResumeRun` directly for a standalone run. The latter
reads the checkpoint header and waits up to five seconds for the first
gRPC event before detaching. It never queues a fallback. Existing periodic
timeout detection and settlement still use the Celery scheduler and workers.

Without an endpoint, issue `ResumeRun` explicitly with `pause_type="hitl_required"`
and the original scope. Leave the resume payload empty. Action and timeout
data come from the host. If dispatch fails, the decision stays committed;
check the durable run and pause before retrying an unclaimed wait. A lost
response can also mean the runner already claimed it. Earlier events remain
on the original runner.

### Embedded model delegation

To delegate text LLM calls, also set `APP_RUNTIME_MODEL_ENABLED=true` on
the executing process (Celery for streams, API for blocking calls). The
default is false. This applies to published Service API end-user workflows
without a connection context, including restored segments. The worker
creates a scoped channel for the execution and closes it on exit. The API
checks the existing running task, owner, revision and model node before
resolving provider credentials. A failed call never falls back to the local
provider. Enable only for static text chat workflows: multimodal prompts,
memory, polling, structured output and usage settlement are unsupported.
Other node types still use their existing adapters. Leave both settings
unset for the original local execution path.

### Standalone Code, Template Transform, and HTTP Request (opt-in)

Set `APP_RUNTIME_SANDBOX_ENABLED=true` on the Runtime host to admit `code` (`python3` or
`javascript`) and `template-transform` (Jinja2) nodes via `ExecuteSandboxCode` and
`RenderSandboxTemplate`. The host verifies the active `RUNNING` run, compares `language`,
`code` / `template`, and declared variable names against the saved graph snapshot, and
executes through the API's configured sandbox.

Set `APP_RUNTIME_HTTP_ENABLED=true` on the Runtime host to admit `no-auth` `http-request`
nodes (excluding binary and file form-data bodies) via `HttpProxyRequest`. The host checks
the active run, matches the node's HTTP method, validates URL scheme/bounds/headers, and
executes outbound requests through Dify's SSRF-protected proxy with redirect validation.

### Standalone knowledge retrieval

Set `APP_RUNTIME_KNOWLEDGE_ENABLED=true` on the Runtime host to admit a
published Start → Knowledge Retrieval v1 → End graph. The default is off.
Bind one text input directly to the query (nonblank, up to 16 KiB) and
return the node's `result`. Use `multiple` mode, 1–16 internal datasets,
`top_k` between 1 and 20, and `reranking_enable: false`. Attachments,
metadata filters, environment variables and nested retrieval are unsupported.

The API keeps dataset selection and settings out of the worker DSL. On
each `RetrieveKnowledge` call it checks the active run, saved query,
tenant, end user and current app bindings. Responses contain text and
citation fields (including dataset IDs), capped at 1 MiB. The worker does
not receive separate attachments or custom document metadata.

### Embedded file access

`APP_RUNTIME_UPLOADS_ENABLED=true` optionally routes signed upload GETs
through `ReadFileStream` after local file access checks. The host accepts
only the running local task's own Service API user uploads in `sys.files`,
up to 32 MiB per file. `AuthorizeFiles` returns IDs and sizes only. Tool
and datasource files are outside this adapter.

With both upload and Workflow Tool flags enabled, a published bundle can
also bind a named Start input to a local UTF-8 `.txt` document (`text/plain`,
up to 1 MiB). Pass `{"name":{"type":"document","transfer_method":"local_file","upload_file_id":"<uuid>"}}`
in `inputs_json` for an input named `name`. Start must allow local documents.
Each Tool forwards the input via a direct variable selector. The API checks
the owner at admission and traces the extractor selector through every
pinned Tool before reading bytes. Remote URLs, file lists and top-level
`InvokeRequest.files` are unsupported.

When `StartRunContext.persist_node_executions` is set, the standalone
worker batches terminal node IDs, start indices and statuses before
`FinishRun`. The API derives titles and types from the run snapshot,
deduplicates identical records, and rejects conflicting batches. Read
metadata with `LoadNodeExecutions` in start order. Inputs, outputs,
timing and partial in-flight nodes are not exported. Celery continues
to use its existing persistence layer.

Standalone execution uses a separate ApplicationService endpoint. There is
no automatic traffic switch or retry across runners.

## Optional local host

Set `-runtime-endpoint host:port` to connect both Go and Python workers to the
Runtime host. `-runtime-port <port>` remains a loopback shortcut. Omitting both
flags runs without host callbacks. Leave `run_token` empty; a request's optional
`runtime_endpoint` must match the configured address.

Loopback uses local gRPC credentials. Other addresses use TLS by default;
use `-runtime-tls-ca /path/to/ca.pem` for a private CA. Start the host with
`--listen 0.0.0.0 --port 50052 --tls-cert server.pem --tls-key server.key`.
For an isolated development network only, explicitly pair `--allow-insecure`
on the host with `-runtime-allow-insecure` on the runner.

The child creates one `GrpcRuntimeClient` after fork. `StartRun` supplies
conversation and message IDs plus `environment_variables_json` and
`conversation_variables_json` as JSON objects keyed by variable name.
Only those IDs are forwarded to Go for `GetRunStatus`. A failed `StartRun`
prevents graph execution. After a successful start, Go chooses completion
(`C`), stop (`S`) or timeout (`T`) once. Later stops are rejected. The worker
calls `FinishRun` before reporting a terminal result. Start and finish have
five-second timeouts, model streams 90 seconds. Go allows twelve seconds for settlement.

Failed callbacks are surfaced without retry. A lost response or process crash
can leave durable state uncertain, including a running attempt after a
successful claim. Automatic reconciliation remains pending.
The API includes an opt-in [local host](../api/app_runtime_server.py).
The HTTP and Celery entrypoints do not start it.

### Debug Docker Compose orchestration

The API and Celery workers reach `app_runner:50051`. The runner calls
`app_runtime:50052` through the internal `app_runner_network`, its only
network. The host also joins the database and SSRF proxy networks.
To build and run this configuration:

```sh
cd docker
docker compose -f docker-compose.yaml -f docker-compose.app-runner.yaml up -d --build
```

The overlay uses isolated named volumes and disables host port `5003` on
`plugin_daemon` so it does not collide with `dify-middlewares-dev`. Because
`WORKFLOW_RUNTIME_BACKEND=apprunner` is set by default in this overlay, all
admitted Workflow and Chatflow runs created in the browser UI (`http://localhost`)
automatically execute on `app_runner`.

### CE host and database smoke test

With the API development environment already installed, run
`make -C dify-runner test-api` from the repository root. This uses a
temporary SQLite database, seeds a published workflow, starts the real runner
and host, executes blocking and streaming runs with a deterministic model stream and checks
their persisted results. It also tests Celery admission with a stub generator.

To use a development API database, start the runner with `-runtime-endpoint 127.0.0.1:50052`
and run the following with the same key from the repo root:

```sh
uv run --project api python api/app_runtime_server.py --port 50052
```

Use `actor.user_id` for the existing Service API end-user UUID and
`actor.environment_id=default`. The shared key authenticates trusted
services only. Per-run grants and KMS integration are deferred.

The host rechecks the current API-enabled publication at start. Secret and
model environment variables, drafts, top-level files, triggers, chat and custom roots
are unsupported. A run ID can start once; identical finish retries succeed.
In-flight runs may settle after unpublishing. The local adapter writes
`workflow_runs` and terminal node metadata directly. Billing and event
publication remain outside this adapter.

## Read-only text tools

The Runtime host defaults to an empty `APP_RUNTIME_READ_ONLY_TOOLS`.
To enable a reviewed tool, use a JSON array of exact triples, for example
`APP_RUNTIME_READ_ONLY_TOOLS='[["builtin","time","localtime_to_timestamp"]]'`.
The list applies to all tenants served by this host. Only include tools
that are safe to repeat: the host checks the tool and arguments on every
call but cannot enforce provider behavior or guarantee exactly-once effects.

This path accepts a published Start → builtin/plugin Tool → End graph.
Bind every tool argument directly to a text Start input. The host requires
string parameters with form `llm`, default workspace authentication and
text output. Tool configurations, explicit credentials,
retries and error strategies are unsupported. The worker receives no
provider credentials. Arguments are limited to 64 KiB of JSON and output
to 1 MiB of UTF-8 text per invocation.

The same linear graph can be a leaf in a pinned Workflow Tool bundle.
Enable Workflow Tools and configure the reviewed tools on both the publisher
and Runtime host, then republish the root. Every caller must forward supplied
text inputs through direct Start variable selectors. Input names may change
between frames. The host rechecks the pinned providers, reconstructs arguments
from the saved root inputs and passes the leaf app ID to the tool. Tool
installation versions are resolved at invocation time; only workflow graphs
are pinned. Removing a Workflow Tool provider rejects subsequent calls.

## Published revisions

With `-runtime-endpoint` or `-runtime-port`, supply `actor.tenant_id`, `actor.environment_id`,
`app_id`, `revision_id` and `generation`. These five selectors
form the cache key. On a miss Go calls `RevisionService.FetchRevisionBundle`
with the configured service key.
The stream carries a serialized `RevisionBundle` split into ordered chunks.
Only a complete, matching bundle with nonempty UTF-8 DSL is cached. Fetch
failure ends the run locally before `StartRun`. Inline DSL bypasses this cache.

Every published run requires `StartRunContext.authorized_scope` derived from
the host's validated publication. The worker checks all five selectors before
executing the DSL, even on cache hits. Missing or mismatched scope fails
the run. Cached bundles must contain no secrets or run-specific variables.
Typed `workflow_tools` require a matching bundle digest. Legacy opaque
templates are rejected. File policy remains reserved for future adapters.

Go coalesces concurrent misses and evicts least recently used entries beyond
128 bundles or 64 MiB of serialized data. Each fetch is limited to 4 MiB and
10 seconds. The private resolved worker request is limited to 8 MiB.

`Warmup` uses the same five selectors and shared key. `ready=true` confirms
bundle availability. Warmup does not create a run or execute Graphon.

Run `go test -race ./...` here and `make test` for
cross-language tests with real Graphon execution.

## Differential parity tests

Run `make -C dify-runner test-diff` (also included in `make -C dify-runner test-api`)
to execute the [differential parity suite](../api/tests/unit_tests/core/app/runner/test_differential_parity.py)
against both `EmbeddedApplication` and `GrpcApplication` with controlled dependencies on SQLite.
The suite covers every currently migrated node (`start`, `end`, `if-else`, `variable-aggregator`,
`list-operator`, static text `llm`, `code`, `template-transform`, `http-request`, builtin read-only
`tool`, `knowledge-retrieval` v1, pinned workflow `tool` with `document-extractor`, and
`human-input` v2) plus blocking/streaming calls, failures, cancellation, reconnect/replay,
pause/resume, and rollback.

Documented intentional differences normalized by the harness:

- **Task IDs**: `EmbeddedApplication` allocates random UUID4 task IDs; standalone derives deterministic
  UUID5 task IDs from `(run_id, generation, attempt_id)` to isolate callbacks from Celery.
- **Node event & persistence detail**: `EmbeddedApplication` emits full `NodeEvent` payloads and saves
  node inputs/outputs; standalone emits lightweight public `NodeEvent` (`id`, `node_id`, `node_type`,
  `status`) and persists terminal node metadata (start index, type, title, status, parent links) only.
- **Usage accounting**: Standalone usage settlement is pending (`total_tokens` remains `0` and omitted
  on wire responses); non-LLM and HostChat-delegated embedded runs also report `0`.
- **Failure messages**: Standalone sanitizes worker exception messages to avoid leaking user inputs or
  environment variables; both backends match on `FAILED` state/status and non-empty error presence. On
  failed blocking calls, `EmbeddedApplication` returns `outputs={}` while standalone omits `outputs_json`.
- **Text chunks**: `EmbeddedApplication` emits `text_chunk` for `End`-projected string outputs across all
  node types (with empty `node_id`); standalone emits `text_chunk` only for root `llm` streams (with
  `node_id` set). On LLM fixtures both backends match on exact streamed text per `from_variable_selector`.
- **Knowledge retrieval metadata**: Standalone projects bounded public text and citation fields,
  omitting custom `doc_metadata` and attachments.
- **Human Input v2 pause/resume**: `EmbeddedApplication` emits `human_input_required` before
  `workflow_paused`, resumes via Celery in a new segment (`seq=1`), and counts the paused+resumed
  Human Input node twice in `WorkflowRun.total_steps` (4 vs 3 persisted node rows); standalone keeps
  delivery tokens out of runner events/checkpoints (tokens stay in the authorized API pause snapshot),
  continues monotonic `seq` on `ResumeRun`, and counts each terminal node execution once.
