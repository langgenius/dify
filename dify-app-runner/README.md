# Dify App Runner

Stateless, multi-tenant-safe Graphon workflow runner shared across Dify CE, Cloud, and Enterprise. It implements [`ApplicationService`](../dify-app-proto/proto/dify_app_proto/application/v1/application.proto) and calls back to a Dify host through [`RuntimeInterface`](../dify-app-proto/proto/dify_app_proto/runtime/v1/runtime.proto).

## Architecture and startup flow

```text
Caller (dify-api / Gateway)
   │  gRPC: ApplicationService (x-inner-api-key)
   ▼
Go control process (runner/)
   ├── Admission, auth, RunSession state, bounded replay (512 events / 4 MiB)
   ├── RevisionService on-demand fetch + singleflight + LRU (128 entries / 64 MiB)
   └── Private 0700 Unix socket (6-byte binary header + protobuf, 4 MiB/frame)
          │
          ▼
Python forkserver (worker/)
   └── Preloaded one-shot child processes (Graphon + explicit node allowlist)
          └── GrpcRuntimeClient created after fork -> TLS RuntimeInterface host
```

When `dify-app-runner serve` starts:

1. Go reads `INNER_API_KEY` from the environment, immediately calls `os.Unsetenv("INNER_API_KEY")`, and creates a private `0700` temporary directory for `worker.sock`.
2. Go starts `python -m dify_app_runner <worker.sock> --workers N` in its own process group (`Setpgid`) and sends runtime connection settings once over `stdin` (closed after read).
3. The single-threaded Python forkserver preloads `graphon` without importing `grpc`, forks `N` warm one-shot workers that connect back to `worker.sock` (binding each worker via Linux `SO_PEERCRED` + `pidfd`), and prints `ready` on `stdout`. Go starts serving gRPC requests only after the pool is ready.

Every worker executes at most one attempt and exits via `os._exit`; the forkserver immediately spawns a replacement. Disconnecting a client stream never cancels an admitted run; reattach with `AttachEventStream(after_seq=...)` on the same instance, cancel with `Stop(expected_runner_epoch=...)`, or resume a paused run on any instance with `ResumeRun`.

## Prerequisites

- Linux with `pidfd` support (`pidfd_open` / `pidfd_send_signal`)
- Go 1.27.5+ (plus a C compiler for `-race` tests)
- Python 3.13, `uv`, Make, and `openssl` (used by E2E tests to mint local TLS certs)
- Sibling `../dify-app-proto` checkout in place

## Build and run

Run commands from the repository root:

```sh
make -C dify-app-runner build
dify-app-runner/dist/dify-app-runner version
```

### 1. Local `inline_dsl` mode (no runtime host)

Suitable for self-contained graphs using pure in-memory Graphon nodes:

```sh
export INNER_API_KEY="$(openssl rand -hex 32)"
dify-app-runner/dist/dify-app-runner serve \
  --listen 127.0.0.1:50051 \
  --python dify-app-runner/worker/.venv/bin/python \
  --workers 2
```

### 2. Hosted published mode (with TLS runtime host)

Required for `revision_id` runs, `Warmup`, `Describe`, hosted nodes (LLM, knowledge, tools, files, compute), persistence, and `Pause`/`ResumeRun`:

```sh
export INNER_API_KEY="<shared-runtime-inner-key>"
dify-app-runner/dist/dify-app-runner serve \
  --listen 127.0.0.1:50051 \
  --python dify-app-runner/worker/.venv/bin/python \
  --workers 2 \
  --runtime-endpoint runtime.internal:50052 \
  --runtime-ca /path/to/runtime-ca.pem
```

### CLI flags and security boundaries

| `serve` flag | Default | Description |
| --- | --- | --- |
| `--listen` | `127.0.0.1:50051` | Inbound `ApplicationService` gRPC bind address |
| `--python` | `python3` | Python interpreter with `dify-app-runner` and `dify-app-proto` installed |
| `--workers` | `2` | Number of concurrent one-shot workers (must be positive) |
| `--runtime-endpoint` | unset | Outbound TLS `host:port` for the host `RuntimeInterface` server |
| `--runtime-ca` | system roots | PEM CA certificate for `--runtime-endpoint` |
| `--reflection` | `false` | Enable authenticated gRPC reflection for trusted development environments only |

- **Authentication**: `INNER_API_KEY` is an internal service-to-service credential checked on every inbound RPC (including `HealthCheck`) and attached as `x-inner-api-key` on outbound host RPCs. Provider API keys, database passwords, and storage credentials stay on the host and never enter the runner.
- **Transport**: Inbound `ApplicationService` is plaintext gRPC; bind to loopback or a trusted internal network, or terminate TLS upstream. Outbound `RuntimeInterface` always requires TLS 1.2+.
- **Shutdown**: On `SIGINT`/`SIGTERM`, Go stops admitting new runs, marks `HealthCheck` as `serving=false`, drains in-flight runs (including background `Start` sessions) for up to 10 seconds, then shuts down the forkserver group and removes the socket directory.

## Send a real gRPC request

With `serve` running, use a second shell with the same `INNER_API_KEY`. Neither client command needs reflection. Both send the key as gRPC metadata over plaintext, so `--addr` accepts only a literal loopback IP and port (default `127.0.0.1:50051`). For a remote pod, use a trusted port forward.

```sh
runner=dify-app-runner/dist/dify-app-runner
"$runner" health
cat > graph.json <<'EOF'
{"kind":"graph","graph":{"nodes":[
  {"id":"input","data":{"type":"start","title":"Input","variables":[]}},
  {"id":"output","data":{"type":"end","title":"Output","outputs":[{"variable":"answer","value_selector":["input","name"]}]}}
],"edges":[{"source":"input","target":"output"}]}}
EOF
"$runner" invoke --dsl graph.json --inputs '{"name":"Ada"}'
echo '{"name":"Ada"}' > inputs.json
"$runner" invoke --dsl graph.json --inputs @inputs.json --stream --detail
```

`invoke` runs inline DSL only. It writes a fresh `run_id` to stderr and `{"answer":"Ada"}` to stdout for this example. `--inputs` defaults to `{}`. `--stream` emits one JSON line per event with text chunks and final outputs; `--detail` adds node IDs and statuses on completion. RPC errors, unsuccessful runs and streams missing `workflow_finished` exit nonzero. The client timeout (`--timeout 70s`) stops waiting, not the run.

`health` calls the custom `ApplicationService.HealthCheck` and exits zero only for `serving=true`. It prints `runner_id` and `runner_epoch` without checking the host or model providers. Use an `exec` readiness probe with a timeout longer than the RPC deadline (default `2s`):

```yaml
readinessProbe:
  exec:
    command: [/usr/local/bin/dify-app-runner, health, --timeout, 2s]
  timeoutSeconds: 3
```

### Inspect other RPCs

Start `serve` with `--reflection` only in trusted development environments. Reflection can expose globally linked descriptors. Use `grpcurl -H` to authenticate both discovery and RPCs; `-expand-headers` keeps the key out of process arguments. Protobuf JSON encodes `bytes` as base64:

```sh
grpcurl -plaintext -expand-headers -H 'x-inner-api-key: ${INNER_API_KEY}' 127.0.0.1:50051 list
jq -n --rawfile dsl graph.json --rawfile inputs inputs.json --arg id "$(openssl rand -hex 16)" \
  '{appId:"inline",runId:$id,inlineDsl:($dsl|@base64),inputsJson:($inputs|@base64)}' |
  grpcurl -plaintext -expand-headers -H 'x-inner-api-key: ${INNER_API_KEY}' -d @ \
    127.0.0.1:50051 dify.application.v1.ApplicationService/Invoke |
  jq -r '.outputsJson | @base64d'
```

Without reflection, import the single [application.proto](../dify-app-proto/proto/dify_app_proto/application/v1/application.proto) file in Postman or Apifox and set `x-inner-api-key` in request metadata.

For hosted calls and cross-instance resume, build first, then run the focused tests against the local TLS test host:

```sh
uv run --directory dify-app-runner/worker --locked pytest -s ../tests/test_hosted.py -k test_published
uv run --directory dify-app-runner/worker --locked pytest -s ../tests/test_resume.py -k test_handoff
```

## Testing and verification

```sh
make -C dify-app-runner build lint test
(cd dify-app-runner/runner && golangci-lint run ./...)
```

The test suite is split into three layers with no external database or provider dependencies:

| Target / command | What it starts | What it verifies |
| --- | --- | --- |
| `make -C dify-app-runner unit` | In-process Go gRPC servers + test subprocesses; Python `pytest` with real `Graphon` | Auth, `RunSession` replay & `OUT_OF_RANGE`, `Stop` epoch fencing, `singleflight` & 1,000-bundle LRU churn, `pidfd` stalled-worker kill, binary IPC framing, typed event projection & redaction, node fail-closed rules |
| `make -C dify-app-runner e2e` | Real compiled `dist/dify-app-runner` + Python forkserver pool(s) + local TLS `FakeRuntimeServer` (`tests/fake_runtime.py`) | Full black-box gRPC round trips: `inline_dsl`, `Start`/`AttachEventStream`/`Stop`, `SIGTERM` draining, `Warmup`/`Describe`, hosted nodes, nested `workflow_tools`, and cross-instance `Pause`/`ResumeRun` across two runner processes |
| `make -C dify-app-runner lint` | `go vet`, `ruff check`, `ruff format --check`, `pyrefly check` | Static analysis, formatting, and type checks across `runner/`, `worker/`, and `tests/` |

When changing Python imports, also verify the fork-safety invariant (gRPC C-core must never be loaded before `fork`):

```sh
uv run --directory dify-app-runner/worker --locked \
  python -c 'import sys, dify_app_runner.forkserver; assert "grpc" not in sys.modules'
```

> **Scope note**: `make test` exercises the real Go binary, Python workers, Graphon engine, and `GrpcRuntimeClient` against an in-memory TLS `FakeRuntimeServer`. Integration against live PostgreSQL, Redis, Celery, or real model/plugin providers belongs to host-side integration suites.

## Container

Build from the repository root so both `dify-app-proto` and `dify-app-runner` are in the build context:

```sh
docker build -f dify-app-runner/Dockerfile -t dify-app-runner:local .
```

Run non-root (UID `1001`, managed by `tini -g`; allow >10s stop grace period):

```sh
# Inline mode
docker run --rm --stop-timeout 15 \
  -e INNER_API_KEY \
  -p 127.0.0.1:50051:50051 \
  dify-app-runner:local

# Hosted mode with custom CA
docker run --rm --stop-timeout 15 \
  -e INNER_API_KEY \
  -v /path/to/runtime-ca.pem:/etc/dify/ca.pem:ro \
  -p 127.0.0.1:50051:50051 \
  dify-app-runner:local \
  serve --listen 0.0.0.0:50051 --runtime-endpoint runtime.internal:50052 --runtime-ca /etc/dify/ca.pem
```
