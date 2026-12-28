# Dify App Runner

The Go server exposes [`ApplicationService`](../dify-app-proto/proto/dify_app_proto/application/v1/application.proto). It authenticates calls, owns run state and event replay, and dispatches each attempt over a private Unix socket. A Python forkserver keeps one-shot Graphon workers ready and replaces each child after its attempt.

Use `inline_dsl` for a self-contained graph. Published runs use `revision_id` instead: Go caches revision bytes, and the worker calls the TLS runtime host for authorization, node services and persistence. Disconnecting a stream does not stop the run. Reattach on the same instance with `AttachEventStream(after_seq=...)`, or use `Stop` to cancel. A paused published run can resume on another instance using the host's pinned checkpoint and revision.

## Build and run

Run from the repository root on Linux with pidfd support, Go 1.24, Python 3.13, uv and Make. Keep the sibling `dify-app-proto` checkout in place. The race tests also require a C compiler.

```sh
make -C dify-app-runner build
dify-app-runner/dist/dify-app-runner version
export INNER_API_KEY="$(openssl rand -hex 32)"
dify-app-runner/dist/dify-app-runner serve --python dify-app-runner/worker/.venv/bin/python
```

`version` prints the binary version. `serve` requires a nonempty `INNER_API_KEY`. Send the same value once as `x-inner-api-key` gRPC metadata, including on `HealthCheck`. For published runs, supply the shared runtime key instead of generating a local one. The inbound listener is plaintext: keep it on a trusted network or terminate TLS upstream.

| `serve` flag | Default | Purpose |
| --- | --- | --- |
| `--listen` | `127.0.0.1:50051` | gRPC bind address |
| `--python` | `python3` | Interpreter with the worker and protocol installed |
| `--workers` | `2` | Positive number of concurrent one-shot workers |
| `--runtime-endpoint` | unset | TLS `host:port` for published runs and resume |
| `--runtime-ca` | system roots | PEM CA file for the configured runtime endpoint |

## Verify

```sh
(cd dify-app-runner/runner && golangci-lint run ./...)
make -C dify-app-runner build lint test
```

Use `make -C dify-app-runner unit` for Go race tests and Python unit tests, or `make -C dify-app-runner e2e` for real runner processes against a local TLS test host.

## Container

Build from the repository root so both protocol packages are available. With `INNER_API_KEY` exported, run the non-root image on loopback:

```sh
docker build -f dify-app-runner/Dockerfile -t dify-app-runner:local .
docker run --rm -e INNER_API_KEY -p 127.0.0.1:50051:50051 dify-app-runner:local
```

The image defaults to `serve --listen 0.0.0.0:50051`. Repeat both arguments when overriding the command to add runtime flags. Allow more than 10 seconds for graceful shutdown before forcing termination.
