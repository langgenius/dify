# Dify runner

The local runner consumes the sibling [contracts](../dify-app-proto/README.md)
through a Go module replacement and a uv path dependency.

```text
Python/Go client → ApplicationService → Go session → Python process → Graphon
                 ← ApplicationEvent  ← replay log ← JSON events    ← Engine
```

## Sampled RPC timings

Set `APP_RUNNER_AUDIT_PERCENT` to the same integer (0–100, default 0) on
API, Runner and RuntimeHost before starting them. Enable INFO logging for
`adapters.app_runner.audit`. Sampling uses the first four bytes of SHA-256
of the canonical lowercase run UUID, interpreted as a big-endian integer
modulo 100. Other identifiers are skipped. The Go process passes its sample
decision to the worker over private IPC. Worker stdout and stderr stay muted.

Join `runner_rpc` JSON messages by `run_id`, `attempt` (task UUID when known),
`method` and `role`. `replica` identifies the emitting host. Client and server
durations use local monotonic clocks. Counts and bytes refer to protobuf
messages before compression. `deadline_ms` is the remaining RPC budget at
entry. No request metadata, inputs, outputs, event bodies or error text are
included. `sql_ms` sums completed SQL cursor executions; `redis_ms` covers
the replay adapter. Neither measures connection pool wait separately.

`queue_wait_ms` measures time waiting for admission slots. `worker_acquire`
ends when the child PID arrives over IPC. `worker_retire` measures cleanup
until the supervisor observes exit, with process start-to-ready in `startup_ms`.
This record is available when the last run was sampled and the worker exited
normally. Startup can precede admission. Avoid adding it to request latency.
`InvokeStream` reads live events. Shared `AttachEventStream` also reports
replay reads, empty pages and cumulative polling time. The API measures
first and terminal events at its gRPC boundary.

### Repeat the scale experiment

Use an isolated environment, a published Start → End workflow mapping text
input `x` to output `out` (use `--input-name name` for a `name` input), and a separate load generator. Set `DIFY_BENCH_KEY`
in its environment and `URL` to the full `/v1/workflows/run` endpoint.
Keep the API at one Pod with two processes. At each stable Runner/RuntimeHost
replica count (2 → 4 → 2), run two rounds of blocking at concurrency 8 and 16
and streaming at 4, 8 and 16. Use distinct files per stage, mode and round:

```sh
python3 scripts/benchmark.py --url "$URL" --mode streaming --concurrency 8 \
  --warmups 8 --runs 64 > stage1-stream8-round1.jsonl
python3 scripts/benchmark.py --report stage1-stream8-round1.jsonl < combined-service.log
```

The probe checks status, echo and unique run IDs, excludes warmups, and
measures streaming through `workflow_finished`. QPS goes to stderr.
The report joins measured IDs to plain service logs and prints nearest-rank
P50/P95 by role and method. Calls per run cover runs observed for that method.
Check the measured IDs against persisted run status and node counts separately.
Compare a sampling-disabled baseline to estimate logging overhead.

For drain testing, use a second echo workflow with a delay longer than the
readiness propagation window and shorter than the configured shutdown grace.
Start streams before scale-in, record which replicas served them, and verify
the terminal event and persisted result for runs on the terminating replicas.
Confirm Pod exit timestamps; routing changes alone do not demonstrate drain.

## Shared Python library

`python/` builds `dify-runner-core`, imported by both `api/` and `worker/`.
The [node factory](python/src/dify_runner_core/node_factory.py) handles entry
selection, version fallback, schema validation and construction. The package
owns Graphon execution, including plugin Agent V1, Agent V2, trigger, datasource, knowledge
index and approval nodes. The API consumes the shared schema catalog for
editor defaults and validation. Runtime Host resolves credentials, authorizes
file access, performs model and tool calls, commits form deliveries and writes
run history. Go admits requests and manages sessions, cancellation and replay.

Legacy `agent` nodes with a strategy name and no `agent_node_kind` use the
plugin adapter, including older graphs saved with version `2`. Runner receives
variable selectors and error handling settings. Runtime Host reads the strategy
and credentials from the authorized workflow and provider configuration.

Workflow Tool execution uses the shared [container handlers](python/src/dify_runner_core/workflow_tool_container_handler.py).
Child frames share the parent's Graphon queues and retain separate variable
pools. The API adapter binds file access, input validation
and form ownership. [Dependency discovery](python/src/dify_runner_core/workflow_tool_sources.py)
visits each provider once and accepts a tenant-scoped batch resolver only
on fresh runs. Resumes use saved definitions, including empty snapshots.

### Workflow Tools

Apply API migration `ec871bc14da2` and republish roots to pin reachable
providers. Direct workflow-as-tool calls and reverse plugin invocations
carry authenticated caller information and the current call depth.
Each root pins up to 128 providers. The depth limit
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
For hosted workflows, use the Runtime Host below. The host validates
the revision and authorizes capabilities before execution. The standalone
inline DSL example exercises only the local subset.

## Execution contract

- `Start`, `Invoke` and `InvokeStream` share admission. A full runner returns
  `RESOURCE_EXHAUSTED`; a retained run ID returns `ALREADY_EXISTS`.
  After admission a DSL error becomes a failed run.
- Python preloads Graphon in a forkserver and keeps `-workers` children
  ready. Each child accepts one connection per workflow on a private Unix
  socket and handles one workflow at a time. The supervisor replaces retired children.
- Go sends one length-prefixed protobuf request (four-byte big-endian length)
  and reads newline-delimited JSON frames (under 3 MiB each). Go assigns
  sequence numbers and publishes terminal state together with the last event.
- Disconnecting an observer leaves execution running. Use `GetRunStatus` and
  `AttachEventStream(after_seq)` to resume. Each run retains up to 512 events
  or 4 MiB of payload. An expired cursor returns `OUT_OF_RANGE`. The last 32
  completed runs remain available in local inline mode. Hosted `Stop` uses the
  executing attempt's epoch from `Start` or the persisted SQL route.
- `SIGTERM` stops admission and drains accepted runs. The execution deadline
  includes waiting for a replacement worker.

## Tuning worker reuse

Set the maximum number of clean runs per Python process with a positive integer.
The default is `1` (single-use). For example, to allow up to ten runs:

| Deployment | Setting |
| --- | --- |
| Docker Compose (`docker/.env`) | `APP_RUNNER_WORKER_MAX_RUNS=10` |
| Helm CLI | `--set appRunner.workerMaxRuns=10` |
| Runner CLI | `-worker-max-runs 10` |

Recreate or roll out the Runner after changing the limit. `-workers` controls
concurrency independently. Reuse saves process startup and host channel setup,
but successive requests can share a process across tenants. Test representative
workloads for isolation, memory growth and tail latency before increasing the cap.
Failed, stopped or timed-out runs, leaked Python threads and excess RSS can
retire a worker early.

## Dify application execution

Workflow, Advanced Chat, Snippet, Evaluation, Trigger and RAG Pipeline executions
require Runner. Studio uses `draft`, `single_step`, `single_iteration` or
`single_loop`. Isolated Agent previews persist one node caller without a
WorkflowRun. The API owns webhook matching, schedules, quotas, document staging
and approval settlement. Celery jobs can submit work to Runner.

The [admission check](../api/adapters/app_runner/selector.py) applies only to new requests
and is kept separate from instance selection. The [CE router](../api/adapters/app_runner/local_router.py)
(`LocalRouter`) resolves configured endpoints and persisted run ownership from
`workflow_run_routes` (falling back to generation-zero task IDs for earlier runs).
The [local scheduler](../api/adapters/app_runner/local_scheduler.py) (`LocalScheduler`) checks
runner readiness, enforces epoch fencing on Stop/replay, and reconciles stale status
after cross-process resume or restarts.

Apply API migrations through `b97ca84e2931` before upgrading the Runtime Host,
then upgrade all Runner replicas and API clients together. Drain existing runs
before changing modes. The SQL route holds the logical endpoint, attempt ID,
execution epoch, deadline and trace correlation. `LoadResumeContext` rotates
the attempt and deadline in the same transaction as the pause claim.

Hosted execution uses shared state by default. Set `APP_RUNNER_ENDPOINT` and
every replica's `-advertise` to the **same service address** (for example
`app_runner:50051`). Use the same SQL database, Redis key prefix and checkpoint
storage on all Runtime Hosts and API workers. No sticky routing is required.
The application client uses the Router's address throughout; `Start` returns
only after admission and initial replay publication. Runner processes reach
Redis through the authenticated Runtime Host and need no Redis credentials.
`-shared-state=false` is for isolated single-process tests with no Redis.

Generate a private `INNER_API_KEY` and configure the same value on the API,
workers, Runner and Runtime Host. For a single local instance, set:

```dotenv
APP_RUNNER_ENDPOINT=127.0.0.1:50051
```

Use the actual runner port. Non-loopback addresses require TLS (unless
`APP_RUNNER_ALLOW_INSECURE_CHANNEL=true` is explicitly set on a private network).
The API applies policy, quota, rate and Start input checks before dispatch.
Unsupported requests and transport errors surface to the caller. No local
executor retries the graph. Drain old workers and settle existing local
pauses before upgrading; Runner cannot claim legacy checkpoints.
Hosted replay keeps the latest 512 events or 4 MiB per attempt in Redis.
The terminal window expires after five minutes. Status falls back to SQL;
missing historical chunks cannot be reconstructed. Stop intent is durable
in SQL and signaled via Redis. The executing process checks every three
seconds. A failed direct Stop RPC alone never marks the attempt stopped.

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

The host validates form ownership against the paused run and the saved
checkpoint. An external A2A wait is resumed using the original invocation
and execution identity. Evaluations and direct workflow tools cannot pause.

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
under the run lock. After commit it dispatches `ResumeRun` to Runner.
Existing periodic
timeout detection and settlement still use the Celery scheduler and workers.

Without an endpoint, issue `ResumeRun` explicitly with `pause_type="hitl_required"`
and the original scope. Leave the resume payload empty. Action and timeout
data come from the host. If dispatch fails, the decision stays committed;
check the durable run and pause before retrying an unclaimed wait. A lost
response can also mean the runner already claimed it. Earlier events remain
on the original runner.

### Hosted capabilities

Model, sandbox, HTTP, knowledge, datasource and indexing calls go through
authenticated Host RPCs. Secret values remain on the host. The worker receives
opaque handles and scoped file grants. Pipeline previews use the preview
processor; published ingestion checks the dataset and documents before indexing.

When `StartRunContext.persist_node_executions` is set, the standalone
worker batches terminal node IDs, start indices and statuses before
`FinishRun`. The API derives titles and types from the run snapshot,
deduplicates identical records, and rejects conflicting batches. Read
metadata with `LoadNodeExecutions` in start order. Studio can also request
bounded input, output, timing and diagnostic details.

## Runtime Host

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

If a process dies after admission, the Runtime Host checks for overdue attempts
every 15 seconds. Recovery waits for the hard execution timeout plus 60 seconds,
then conditionally settles the same task and epoch as failed (or stopped when
requested). This does not migrate a live Python process or repeat external
side effects. Legacy attempts without a reported timeout have no deadline.
The API includes a [local host](../api/app_runtime_server.py).
The HTTP and Celery entrypoints do not start it.

### Docker Compose

Set `INNER_API_KEY` in `docker/.env` using a fresh `openssl rand -hex 32`
value. The default Compose file starts `app_runner:50051` and
`app_runtime:50052`. These services share a private network.
The optional `docker-compose.app-runner.yaml` overlay isolates development
volumes and disables the plugin daemon host port.

### CE host and database smoke test

With the API development environment already installed, run
`make -C dify-runner test-api` from the repository root. This uses a
temporary SQLite database, seeds a published workflow, starts the real runner
and host, executes blocking and streaming runs with a deterministic model stream and checks
their persisted results.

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

## Published revisions

With `-runtime-endpoint` or `-runtime-port`, supply `actor.tenant_id`, `actor.environment_id`,
`app_id`, `revision_id` and `generation`. The cache key also includes the internal source and, for evaluations, the creator. On a miss Go calls `RevisionService.FetchRevisionBundle`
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
against the test-only `EmbeddedApplication` oracle and `GrpcApplication` with controlled dependencies on SQLite.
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
