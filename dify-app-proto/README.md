# Dify application and runtime contracts

The two proto3 files under `proto/dify_app_proto/` are the wire contract.
Both sides consume the checked-in Go module (`go/`) and installable Python
package (`python/`, including `.pyi` files). Neither depends on the API or runner.

| Contract | Caller | Server |
| --- | --- | --- |
| [ApplicationService](proto/dify_app_proto/application/v1/application.proto) | Host after endpoint resolution | Runner Go shell |
| [RevisionService](proto/dify_app_proto/runtime/v1/runtime.proto) | Go shell on cache miss or warmup | Host |
| Other runtime services | Python worker via `GrpcRuntimeClient` | Host |

The host is `dify-api` for CE and Cloud, or the enterprise runtime for managed
environments. Scheduling, routing and deployment readiness stay outside these
services.

## Development

From the repository root with Go 1.24+, Make and uv (Python 3.12):

```sh
make -C dify-app-proto generate
make -C dify-app-proto test
```

Generation installs pinned Go plugins locally and uses the compiler bundled
with `grpcio-tools`. Commit generated sources alongside schema changes. The
test compiles the Go bindings and exercises unary, server-streaming and
client-streaming calls over loopback using the installed Python package
with the API's gRPC/protobuf versions. No runner or database is required.

## Wire conventions

These v1 contracts are drafts. The application messages and RPC signatures
follow the design RFC. Runtime payloads beyond `RuntimeScope` and
`RuntimeDescriptor`, the file reference, stop response, warmup and health
messages are initial proposals for host/runner review.

- Keep field numbers stable. Reserve removed field numbers and names. Use a
  new package version for incompatible changes.
- `*_json` bytes carry UTF-8 JSON; absent bytes mean no payload. DSL, checkpoints
  and file data are binary. Do not include platform credentials in these fields.
- The current internal transport uses `x-inner-api-key` metadata on both
  interfaces. Never put this shared key in protobuf fields. Host adapters
  must validate the supplied actor and resource IDs against persisted state.
- `Describe` advertises implemented capabilities. A generated method alone
  does not imply support. Unsupported RPCs return `UNIMPLEMENTED`.

## Workflow Tool bundles

`RevisionBundle.workflow_tools` maps provider IDs to pinned `WorkflowTemplate`
messages. Each template contains a source app, workflow ID, version and
restricted graph DSL. The original opaque `workflow_templates` field keeps
its wire number; the current standalone worker accepts only the typed form.
Do not include credentials, runtime variables or file grants.

For typed bundles, `StartRunContext.bundle_sha256` must match SHA-256 of
the exact concatenated `BundleChunk.data` bytes, including the root graph.
Use stable serialization for both fetch and admission. The worker checks
this digest alongside the authenticated scope on every run. A zero
`workflow_call_max_depth` disables nested execution.

`InvokeModelRequest.workflow_tool_path` lists the calling Tool node IDs in
root-to-leaf order. The final `node_id` identifies the LLM in that graph.
The host resolves each edge using persisted pins and the active run's
root snapshot. An empty path selects the root; local task IDs cannot be
combined with a child path.

When the host advertises both `persist_node_executions` and
`persist_workflow_tool_nodes`, child `NodeExecution` messages carry
`parent_execution_id`, `workflow_tool_invocation_id` and `source_workflow_id`
together. A parent must have a lower start index and be present in the
same batch or already persisted. All siblings in a frame share the same
invocation ID. `LoadNodeExecutions` paginates by start index across frames.

Standalone named document inputs receive ID and size grants in
`StartRunContext.files`. `AuthorizeFiles` and `ReadFileStream` require
the extractor `node_id` and the ordered `workflow_tool_path` for these
inputs. Each call rechecks the direct variable bindings back to the
admitted Start input. Leave `local_task_id` empty. Legacy signed upload
reads use `local_task_id` and omit the extractor fields.

`InvokeTool` requires an active standalone `run_id` and `identity`.
The API compares `node_id`, `provider_type`, `provider` (provider ID),
`tool_name` and the JSON string map `parameters_json` against the saved
graph and inputs. Only reviewed read-only tools are supported. Consume
`ToolEvent.text` for `event_type="text"`; `payload_json` stays empty.
For nested calls, set `InvokeToolRequest.workflow_tool_path` to the calling
Workflow Tool node IDs in root-to-leaf order. Keep the root run identity.
The API resolves the leaf application and arguments independently of the
worker. Root calls use an empty path.

## Python runtime client

Both Python execution paths use `dify_app_proto.runtime.client.GrpcRuntimeClient`.
Create the client after fork, pass the configured channel credentials and
shared key, and close it when execution ends. The [Graphon adapter](../dify-runner/python/src/dify_runner_core/host_chat.py)
belongs to the runner library. The generated stubs and client can be used without Graphon.

`InvokeModelRequest.local_task_id` selects an existing local UUID4 task for
model access only. The host verifies its running state and ownership using
the saved workflow snapshot. Standalone workers omit the field and use the
host-derived task identity. `FinishRun` only accepts standalone runs.

## Workflow invocation

The [Python Application protocol](../api/core/app_runner/application.py) has
three methods: `invoke(InvokeRequest)`, `invoke_stream(InvokeRequest)` and
`get_run_status(GetRunStatusRequest)`. The local implementation is bound to
one policy-checked Service API workflow and end user. `request()` returns a
copy of the authorized request. The gRPC implementation uses a caller-owned
channel to a trusted runner; pass the shared key separately.

`InvokeResponse` and `RunStatusResponse` carry `RunState` and the original
uppercase `status` for v1 readers. `task_id` is assigned by the host for
published runs and can be empty before admission. A local status query reads
the persisted run and cannot report an in-memory replay cursor. Live active
nodes and sequence numbers are available on Go sessions. Optional timing and
usage fields are absent when unavailable. Pause details are returned on local
blocking invocations; `allow_pause` permits pausing but does not enable
unsupported nodes on the standalone endpoint.

## Workflow lifecycle

The Python adapters expose separate `Starter`, `Stopper`, `Resumer` and
`Replay` protocols so callers can depend on just the operation they need.

| Operation | Local / Celery | Standalone gRPC |
| --- | --- | --- |
| Start | `CeleryStarter` queues the existing task on subscription. A successful enqueue is reused within that subscription. | Returns the session's `runner_epoch` on admission. |
| Stop | `LocalWorkflowStopper` checks epoch zero and delegates owner checks and cancellation to the task service. | Send the epoch from Start. Stale epochs fail with `FAILED_PRECONDITION`. |
| ResumeRun | `ClaimedWorkflow` restores a Service API segment once after Celery claims its persisted pause. Only the saved state is used. | `scheduled_pause` and opt-in `hitl_required` initiator approvals. A host claim returns the pinned bundle, cursor, new attempt identity and any committed form outcome. No fallback invocation. |
| AttachEventStream | The same local instance retains up to 512 events or 4 MiB while its publisher consumes the stream and until disposal. | The Go session retains its own bounded window across observer disconnects. |

For Human Input v2, the form service chooses the execution owner under the
run lock. After commit it queues embedded work or calls the configured
standalone `ResumeRun` directly. Standalone approvals never fall back to Celery.

Supply `app_id`, `run_id` and exclusive `after_seq` for replay. Older direct
gRPC callers may omit `app_id` for v1 compatibility. A cursor outside the
window fails (`IndexError` locally, `OUT_OF_RANGE` remotely). The local
publisher must be running or finished before attaching. Its cursor is
segment-local and does not survive a Celery process change or resume.

### Pause, resume and stop guarantees

These rules apply when the endpoint supports the operation. They do not
enable remote resume or state snapshots on the current standalone runner.

- **Pause identity.** The host supplies `PauseRunResponse.pause_id` in
  `ResumeRunRequest.pause_id`. It identifies a persisted pause that may
  cover multiple forms. Remote runners must forward this ID unchanged in
  `LoadResumeRequest.pause_id`. A missing ID fails with `INVALID_ARGUMENT`.
- **Resume claim.** Before returning the saved context, `LoadResumeContext`
  must atomically claim the matching pause for one worker. The authorized
  run must still be paused with no stop request. A stopped run or a stale,
  cancelled or already claimed pause fails with `FAILED_PRECONDITION`.
  Never select the latest pause on a retry. Celery claims the pause locally
  before creating `ClaimedWorkflow`, so local resume requests omit `pause_id`.
- **Graph restoration.** Restore the original graph from the immutable
  revision identified by `ResumeContext.revision_id` or from
  `ResumeContext.checkpoint`. For inline DSL, the checkpoint must contain
  the graph or a reference to an immutable snapshot. If the original graph is
  unavailable, fail recovery. Never use the live draft.
- **Stop.** `StopResponse.accepted` acknowledges a cancellation request.
  The run may still be `STOPPING`. Check run status for completion.
  Once the host commits `STOPPED`, late `FinishRun` or `PauseRun` callbacks
  must preserve that state and resume must fail.
- **Reattachment.** For `include_state_snapshot`, reconstruct current state
  using form status verified by the host. Reject unsupported modes
  explicitly. Historical cursor replay alone cannot supply a snapshot.
  The runner must include only `WAITING` forms in pending input
  events, pause reasons and the corresponding paused nodes. If all forms
  were submitted and no other reason remains, omit the stale pause and
  continue with live events. This applies even while resume is queued.
  A pause ends the stream unless `continue_on_pause` is set. Both current
  replay adapters reject these flags (`NotImplementedError` locally,
  `UNIMPLEMENTED` remotely) instead of substituting historical events.

## Application events

`ApplicationEvent.event` is the shared `oneof` for Python in-process execution
and Go streaming/replay. Dispatch with `WhichOneof("event")` or a Go type
switch. A terminal workflow always selects `workflow_finished`; its lowercase
`status` distinguishes success, failure, partial success and stop. Similarly,
`node_finished.status` distinguishes failed and successful nodes. Pause is
a separate event. Sequence numbers start at one for a local stream or Go
run; replay preserves the original sequence and timestamps.

The Go endpoint advertises `typed_events`. Send `x-dify-event-format: typed`
on `InvokeStream` and `AttachEventStream` to receive typed events without
duplicate payload JSON. By default it retains the original v1 names (including
`workflow_failed`, `workflow_stopped`, `node_failed`) and JSON, adding the
typed variant when both fit in 4 MiB. A missing variant on an older stream
requires the legacy decoder. The schema covers more events than the standalone
runner currently emits; consult `Describe.supported_events`.

Local Python callers can iterate `convert_application_events` on the relevant
app response converter. Pass `detail=True` only for authorized callers. The
converter applies visibility rules before creating the event. Explicit nulls
and empty repeated fields are tracked separately from omitted fields for SSE
compatibility. Dynamic values such as workflow outputs use UTF-8 JSON bytes
to preserve integer precision. Graphon engine events remain internal.
