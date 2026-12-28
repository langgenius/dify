# App Runner boundaries

- Use the generated Go and Python packages from `../dify-app-proto`. Keep the runner independent of `api/` and `dify-runner/`.
- Go owns admission, cancellation, replay, sequence assignment and the worker pool. Its only outbound host client is `RevisionService`. Cache the original bundle bytes by full publication scope; re-encoding can invalidate the host digest.
- Keep the forkserver single-threaded. Never import `grpc` before `fork`, including through transitive imports. Create `GrpcRuntimeClient` only in a one-shot child for host callbacks, persistence and pause claims.
- Register supported node types and versions explicitly in `worker/src/dify_app_runner/nodes/`. Reject unknown nodes and missing grants instead of falling back to Graphon's default registry.
- Keep Go and Python IPC changes paired. A pause consumes the sequence reserved by `COMMIT(next_seq)`; resume starts after that cursor. Only the host can supply a checkpoint and its pinned revision.
- Project typed events against `../api/core/app/runner/events.py` and `../api/core/app/entities/task_entities.py`. Redact before serialization. Preserve omission, explicit null (`null_fields`) and empty repeated lists (`empty_lists`); do not substitute zero values or free-form `payload_json`.
- From the repository root run `(cd dify-app-runner/runner && golangci-lint run ./...)` and `make -C dify-app-runner build lint test`. For import changes also run `uv run --directory dify-app-runner/worker --locked python -c 'import sys, dify_app_runner.forkserver; assert "grpc" not in sys.modules'`.
