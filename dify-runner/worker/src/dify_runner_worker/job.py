"""Private worker IPC with reusable-on-clean, retire-on-dirty lifecycle."""

import base64
import contextvars
import hashlib
import ipaddress
import json
import os
import queue
import re
import resource
import select
import socket
import struct
import sys
import threading
import time
from contextlib import ExitStack, suppress
from dataclasses import dataclass
from multiprocessing.connection import Connection
from typing import Any

from dify_app_proto.application.v1.application_pb2 import (
    ApplicationEvent,
    InvokeRequest,
)
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_runner_core.capabilities import HostCapabilities
from dify_runner_core.constants import (
    PauseType,
    RuntimeExecutionMode,
    WorkflowEventName,
)
from dify_runner_core.file_runtime import FileGrantInfo

from .execution import execute

DEFAULT_MAX_RUNS = 1
DEFAULT_MAX_RSS_BYTES = 512 << 20
_THREAD_JOIN_TIMEOUT_S = 2.0


def _resolve_runtime_target(target: int | str) -> str:
    """Normalize legacy integer port or decoupled host:port runtime target."""
    if not target or target == "0":
        return ""
    if isinstance(target, int):
        return f"127.0.0.1:{target}" if target > 0 else ""
    text = str(target).strip()
    if not text or text == "0":
        return ""
    if text.isdigit():
        port_num = int(text)
        return f"127.0.0.1:{port_num}" if port_num > 0 else ""
    return text


def _is_loopback_target(endpoint: str) -> bool:
    if endpoint.startswith("[") and "]:" in endpoint:
        host = endpoint[1 : endpoint.index("]:")]
    else:
        host, sep, _ = endpoint.rpartition(":")
        if not sep:
            return False
    if host == "localhost":
        return True
    with suppress(ValueError):
        return ipaddress.ip_address(host).is_loopback
    return False


def _open_runtime_client(endpoint: str, inner_key: str):
    """Open an authenticated gRPC runtime channel supporting loopback, TLS, or isolated insecure networks."""
    import grpc
    from dify_app_proto.runtime.client import GrpcRuntimeClient

    tls_ca = os.environ.get("DIFY_RUNTIME_TLS_CA", "").strip()
    allow_insecure = os.environ.get("DIFY_RUNTIME_ALLOW_INSECURE", "").strip() == "1"
    if tls_ca:
        with open(tls_ca, "rb") as ca_file:
            creds = grpc.ssl_channel_credentials(root_certificates=ca_file.read())
    elif _is_loopback_target(endpoint):
        creds = grpc.local_channel_credentials()
    elif allow_insecure:
        creds = None
    else:
        creds = grpc.ssl_channel_credentials()
    return grpc, GrpcRuntimeClient(endpoint, creds, inner_key)


def _current_rss_bytes() -> int:
    """Return current resident set size in bytes (fast /proc path on Linux)."""
    try:
        with open("/proc/self/statm", encoding="ascii") as statm:
            resident_pages = int(statm.read().split()[1])
        return resident_pages * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError):
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return rss if sys.platform == "darwin" else rss * 1024


def _thread_exited_cleanly(thread: threading.Thread | None) -> bool:
    if thread is None:
        return False
    thread.join(timeout=_THREAD_JOIN_TIMEOUT_S)
    return not thread.is_alive()


def _live_python_threads() -> int:
    """Count live Python threads, ignoring C-level foreign threads (e.g. gRPC completion queues)."""
    dummy_type = getattr(threading, "_DummyThread", ())
    return sum(1 for t in threading.enumerate() if not isinstance(t, dummy_type))


def encode(kind: str, payload: dict) -> bytes:
    return (
        json.dumps(
            {"type": kind, "payload": payload}, ensure_ascii=False, allow_nan=False
        )
        + "\n"
    ).encode()


_SECRET_HANDLE = re.compile(rb"__DIFY_SECRET_HANDLE__:[0-9a-f]{32}__")


def _mask_event(event: ApplicationEvent) -> None:
    """Keep opaque handles inside the execution and draft-save channels."""
    for field, value in event.ListFields():
        if field.label == field.LABEL_REPEATED:
            if (
                field.message_type is not None
                and not field.message_type.GetOptions().map_entry
            ):
                for item in value:
                    _mask_event(item)
        elif field.message_type is not None:
            _mask_event(value)
        elif isinstance(value, bytes) and b"__DIFY_SECRET_HANDLE__:" in value:
            setattr(event, field.name, _SECRET_HANDLE.sub(b"*" * 20, value))
        elif isinstance(value, str) and "__DIFY_SECRET_HANDLE__:" in value:
            setattr(
                event,
                field.name,
                _SECRET_HANDLE.sub(b"*" * 20, value.encode()).decode(),
            )


@dataclass(frozen=True, slots=True, kw_only=True)
class GraphRunResult:
    """Terminal event and worker state needed to finalize or pause a run."""

    kind: str
    payload: dict[str, Any]
    worker_thread: threading.Thread
    partial_answer: str


def run_graph(
    conn: socket.socket,
    request: InvokeRequest,
    context: rt.StartRunContext,
    capabilities: HostCapabilities | None = None,
    save_nodes=None,
    bundle=None,
    checkpoint: bytes = b"",
    previous_answer: str = "",
    response_stream_filter_state: str = "",
    base_seq: int = 0,
    persisted_max_index: int = 0,
) -> GraphRunResult:
    # The control thread remains responsive even if Graphon is blocked in a node.
    events = queue.Queue(maxsize=32)

    def emit(kind: str, **payload: object) -> None:
        events.put((kind, payload))

    def run() -> None:
        try:
            # Run each execution inside a fresh ContextVar snapshot so no
            # Graphon or dependency ContextVar state can leak across runs.
            contextvars.copy_context().run(
                execute,
                request,
                context,
                emit,
                capabilities=capabilities,
                bundle=bundle,
                checkpoint=checkpoint,
                previous_answer=previous_answer,
                response_stream_filter_state=response_stream_filter_state,
            )
        except Exception:  # noqa: BLE001 - Graphon errors can contain user inputs and env values.
            events.put(("workflow_failed", {"error": "invalid workflow or inputs"}))

    worker_thread = threading.Thread(target=run, daemon=True)
    worker_thread.start()
    indices: dict[str, int] = {}
    offset = 0
    public_events = 0
    pending: list[rt.NodeExecution] = []
    children: dict[str, list[rt.NodeExecution]] = {}
    answer_chunks: list[str] = [previous_answer]

    def _track_answer(event_pb: ApplicationEvent) -> None:
        variant = event_pb.WhichOneof("event")
        if variant == "message" and event_pb.message.answer:
            answer_chunks.append(event_pb.message.answer)
        elif variant == "message_replace":
            answer_chunks[:] = [event_pb.message_replace.answer]

    def stage(entry: rt.NodeExecution) -> None:
        """Write parent first, including across RPC boundaries; retain original start indices."""
        pending.append(entry)
        if len(pending) == 64:
            save_nodes(pending)
            pending.clear()
        for child in children.pop(entry.execution_id, ()):
            stage(child)

    while not select.select([conn], [], [], 0)[0]:
        try:
            kind, payload = events.get(timeout=0.05)
        except queue.Empty:
            continue
        if kind in ("workflow_finished", "workflow_failed", "workflow_paused"):
            if kind == "workflow_paused":
                payload["last_seq"] = base_seq + public_events + 1
            if kind == "workflow_finished" and children:
                raise ValueError("Incomplete tool execution")
            if pending:
                save_nodes(pending)
            if "outputs" in payload:
                encoded = json.dumps(payload["outputs"]).encode()
                if b"__DIFY_SECRET_HANDLE__:" in encoded:
                    payload["outputs"] = json.loads(
                        _SECRET_HANDLE.sub(b"*" * 20, encoded)
                    )
            return GraphRunResult(
                kind=kind,
                payload=payload,
                worker_thread=worker_thread,
                partial_answer="".join(answer_chunks),
            )
        if kind == "workflow_started":
            offset = max(
                int(payload.pop("previous_steps", 0) or 0), persisted_max_index
            )
        if kind == "app_event":
            event_pb: ApplicationEvent = payload["event_pb"]
            _mask_event(event_pb)
            _track_answer(event_pb)
            variant = event_pb.WhichOneof("event")
            if save_nodes and variant == "node_started":
                node_exec_id = event_pb.node_started.id
                indices.setdefault(node_exec_id, offset + len(indices) + 1)
            elif save_nodes and variant == "node_finished":
                node = event_pb.node_finished
                if node.id in indices:
                    detail: dict[str, object] = {}
                    if node.inputs_json:
                        detail["inputs"] = json.loads(node.inputs_json)
                    if node.outputs_json:
                        detail["outputs"] = json.loads(node.outputs_json)
                    if node.process_data_json:
                        detail["process_data"] = json.loads(node.process_data_json)
                    if node.execution_metadata_json:
                        detail["execution_metadata"] = json.loads(
                            node.execution_metadata_json
                        )
                    if node.HasField("elapsed_time"):
                        detail["elapsed_time"] = node.elapsed_time
                    if node.HasField("error") and node.error:
                        detail["error"] = node.error
                    detail_bytes = (
                        json.dumps(detail, ensure_ascii=False, allow_nan=False).encode()
                        if detail
                        else b""
                    )
                    if len(detail_bytes) > 262144:
                        detail_bytes = b""
                    stage(
                        rt.NodeExecution(
                            execution_id=node.id,
                            node_id=node.node_id,
                            index=indices[node.id],
                            status=node.status or "succeeded",
                            detail_json=detail_bytes,
                        )
                    )
            public_events += 1
            conn.sendall(
                encode(
                    "app_event",
                    {
                        "pb": base64.b64encode(event_pb.SerializeToString()).decode(
                            "ascii"
                        )
                    },
                )
            )
            continue
        if save_nodes and kind == "node_started":
            # A child listener runs on the tool thread and can beat the parent's
            # queued public start event. Reserve its parent index before the child.
            if parent_id := payload.get("parent_execution_id"):
                indices.setdefault(parent_id, offset + len(indices) + 1)
            indices.setdefault(payload["id"], offset + len(indices) + 1)
        if save_nodes and kind in ("node_finished", "node_failed"):
            entry = rt.NodeExecution(
                execution_id=payload["id"],
                node_id=payload["node_id"],
                index=indices[payload["id"]],
                status="succeeded" if kind == "node_finished" else "failed",
                parent_execution_id=payload.get("parent_execution_id", ""),
                workflow_tool_invocation_id=payload.get(
                    "workflow_tool_invocation_id", ""
                ),
                source_workflow_id=payload.get("source_workflow_id", ""),
            )
            if entry.parent_execution_id:
                children.setdefault(entry.parent_execution_id, []).append(entry)
            else:
                stage(entry)
        if "parent_execution_id" not in payload:
            public_events += 1
            conn.sendall(encode(kind, payload))
    # Drain any already-buffered chat chunks before reporting stop so partial
    # answers can be persisted to the conversation history.
    while True:
        try:
            buffered_kind, buffered_payload = events.get_nowait()
        except queue.Empty:
            break
        if buffered_kind == "app_event":
            _track_answer(buffered_payload["event_pb"])
    if pending:
        save_nodes(pending)
    return GraphRunResult(
        kind="workflow_stopped",
        payload={},
        worker_thread=worker_thread,
        partial_answer="".join(answer_chunks),
    )


def authorized(request: InvokeRequest, context: rt.StartRunContext) -> bool:
    """Require host-confirmed selectors before Graphon sees a cached DSL."""
    scope = context.authorized_scope
    if not request.revision_id:
        return not scope.revision_id
    return (
        scope.tenant_id == request.actor.tenant_id
        and scope.environment_id == request.actor.environment_id
        and scope.app_id == request.app_id
        and scope.revision_id == request.revision_id
        and scope.generation == request.generation
    )


def handle(
    conn: socket.socket,
    request: InvokeRequest,
    port: int | str,
    raw_bundle: bytes,
    *,
    prewarmed_client=None,
    grpc_module=None,
    keep_client_open: bool = False,
) -> bool:
    # Import gRPC only in a child, after fork. No channels or gRPC threads
    # are inherited from the forkserver.
    # Returns True only when the run settled cleanly and the worker is safe to reuse.
    runtime_endpoint = _resolve_runtime_target(port)
    hosted = bool(runtime_endpoint or prewarmed_client is not None)
    with ExitStack() as resources:
        client = prewarmed_client
        grpc_mod = grpc_module
        identity = rt.RunIdentity(
            scope=rt.RuntimeScope(
                tenant_id=request.actor.tenant_id,
                environment_id=request.actor.environment_id,
                app_id=request.app_id,
                revision_id=request.revision_id,
                generation=request.generation,
            ),
            end_user_id=request.actor.user_id,
        )
        claimed = False
        finish_attempted = False
        run_thread: threading.Thread | None = None
        partial_answer = ""
        context = rt.StartRunContext()
        if client is not None:
            if not keep_client_open:
                resources.callback(client.close)
        elif runtime_endpoint:
            grpc_mod, client = _open_runtime_client(
                runtime_endpoint, os.environ.pop("INNER_API_KEY")
            )
            resources.callback(client.close)
        if client is not None and request.run_token:
            resources.enter_context(client.run_scope(request.run_token))

        def state_call(method, call, message, *, timeout):
            """Send numeric timings on the control thread only, before the terminal frame."""
            if request.metadata.get("audit") != "1":
                return call(message, timeout=timeout)
            start = time.monotonic()
            response = None
            code = 2
            try:
                response = call(message, timeout=timeout)
                code = 0
                return response
            except grpc_mod.RpcError as exc:
                code = exc.code().value[0]
                raise
            finally:
                with suppress(OSError):
                    conn.sendall(
                        encode(
                            "rpc_timing",
                            {
                                "method": method,
                                "code": code,
                                "duration": (time.monotonic() - start) * 1000,
                                "deadline": timeout * 1000,
                                "request": message.ByteSize(),
                                "response": response.ByteSize()
                                if response is not None
                                else 0,
                                "attempt": getattr(response, "task_id", "")
                                or context.task_id
                                or message.identity.attempt_id,
                                "batch": len(getattr(message, "executions", ())),
                            },
                        )
                    )

        try:
            resume = None
            early_error = ""
            if request.execution_mode == RuntimeExecutionMode.RESUME:
                resume = rt.ResumeContext.FromString(raw_bundle)
                raw_bundle = resume.revision_bundle
                if resume.identity.attempt_id:
                    identity = resume.identity
                    claimed = True
            if len(raw_bundle) > 4 << 20:
                if not claimed:
                    return False
                early_error = "oversized revision bundle"
                bundle = rt.RevisionBundle()
            else:
                bundle = rt.RevisionBundle.FromString(raw_bundle)
                if request.revision_id:
                    if (
                        not hosted
                        or request.inline_dsl
                        or bundle.revision_id != request.revision_id
                        or not bundle.dsl
                    ):
                        if not claimed:
                            return False
                        early_error = "invalid revision bundle"
                    else:
                        request.inline_dsl = bundle.dsl
                elif raw_bundle:
                    if not claimed:
                        return False
                    early_error = "unexpected revision bundle"

            if client and not early_error:
                expected_identity = rt.RunIdentity(
                    scope=rt.RuntimeScope(
                        tenant_id=request.actor.tenant_id,
                        environment_id=request.actor.environment_id,
                        app_id=request.app_id,
                        revision_id=request.revision_id,
                        generation=request.generation,
                    ),
                    end_user_id=request.actor.user_id,
                    evaluation_task_id=request.evaluation_task_id,
                    capture_agent_evaluation_trace=request.capture_agent_evaluation_trace,
                )
                if request.actor.invoke_from in (
                    "plugin",
                    "workflow-tool",
                    "pipeline",
                    "preview",
                    "free-node",
                ):
                    expected_identity.internal_source = request.actor.invoke_from
                    expected_identity.internal_actor_role = request.actor.user_from
                if resume is not None:
                    if (
                        resume.identity.scope != expected_identity.scope
                        or resume.identity.end_user_id != expected_identity.end_user_id
                        or not resume.identity.attempt_id
                        or not resume.checkpoint
                        or not resume.context.bundle_sha256
                    ):
                        if not claimed:
                            return False
                        early_error = "invalid resume context"
                    else:
                        identity = resume.identity
                        context = resume.context
                else:
                    runner = None
                    if (
                        request.metadata.get("runner_id")
                        or request.metadata.get("runner_endpoint")
                        or request.metadata.get("runner_epoch")
                    ):
                        runner = rt.RunnerOwner(
                            runner_id=request.metadata.get("runner_id", ""),
                            endpoint=request.metadata.get("runner_endpoint", ""),
                            runner_epoch=int(request.metadata.get("runner_epoch", "0")),
                            timeout_seconds=int(
                                request.metadata.get("runner_timeout_seconds", "0")
                            ),
                        )
                    try:
                        context = state_call(
                            "StartRun",
                            client.state.StartRun,
                            rt.StartRunRequest(
                                run_id=request.run_id,
                                identity=expected_identity,
                                inputs_json=request.inputs_json,
                                execution_mode=request.execution_mode,
                                root_node_id=request.root_node_id,
                                target_node_id=request.target_node_id,
                                call_depth=request.call_depth,
                                trigger_delivery_id=request.trigger_delivery_id,
                                conversation_id=request.conversation_id,
                                parent_message_id=request.parent_message_id,
                                query=request.query,
                                runner=runner,
                                invoke_from=request.actor.invoke_from,
                                files_json=request.files_json,
                                connection_context_json=request.connection_context_json,
                                extras_json=request.extras_json,
                            ),
                            timeout=5,
                        )
                        identity = expected_identity
                        claimed = True
                    except grpc_mod.RpcError:
                        conn.sendall(
                            encode("workflow_failed", {"error": "StartRun failed"})
                        )
                        return False

            try:
                if client and claimed:
                    conn.sendall(
                        encode(
                            "run_context",
                            {
                                "conversation_id": context.conversation_id,
                                "message_id": context.message_id,
                                "task_id": context.task_id,
                                "claimed": True,
                            },
                        )
                    )
                if early_error:
                    kind, payload = "workflow_failed", {"error": early_error}
                else:
                    allowed = authorized(request, context)
                    if context.bundle_sha256 or bundle.workflow_tools:
                        allowed = (
                            allowed
                            and context.bundle_sha256
                            == hashlib.sha256(raw_bundle).digest()
                        )
                    if allowed:

                        def invoke(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            return client.model.InvokeModelStream(call, timeout=90)

                        def tool_stream(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            return client.compute.InvokeTool(call, timeout=60)

                        def retrieve(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.knowledge.RetrieveKnowledge(
                                    call, timeout=30
                                )
                            except grpc_mod.RpcError:
                                raise ValueError("Hosted retrieval failed") from None

                        def pipeline(call, index):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            if index:
                                yield client.knowledge.IndexKnowledgeNode(
                                    call, timeout=120
                                )
                            else:
                                yield from client.knowledge.InvokeDatasource(
                                    call, timeout=120
                                )

                        def retrieve_v2(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.knowledge.RetrieveKnowledgeV2(
                                    call, timeout=90
                                )
                            except grpc_mod.RpcError as exc:
                                raise ValueError(
                                    exc.details() or "Hosted retrieval v2 failed"
                                ) from None

                        def stream_agent_node(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            return client.compute.InvokeAgentNode(call, timeout=900)

                        def execute_code(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.compute.ExecuteSandboxCode(
                                    call, timeout=60
                                )
                            except grpc_mod.RpcError:
                                raise ValueError(
                                    "Hosted code execution failed"
                                ) from None

                        def render_template(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.compute.RenderSandboxTemplate(
                                    call, timeout=30
                                )
                            except grpc_mod.RpcError:
                                raise ValueError(
                                    "Hosted template rendering failed"
                                ) from None

                        def http_proxy(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.compute.HttpProxyRequest(
                                    call, timeout=150
                                )
                            except grpc_mod.RpcError:
                                raise ValueError("Hosted HTTP proxy failed") from None

                        def read_bytes(path, node_id, file_id):
                            """Stream host-authorized bytes bounded to the grant size and return file metadata."""
                            (grant,) = (
                                g for g in context.files.grants if g.file_id == file_id
                            )
                            if grant.size_bytes > 32 << 20:
                                raise ValueError("Oversized document")
                            stream = client.compute.ReadFileStream(
                                rt.ReadFileRequest(
                                    run_id=request.run_id,
                                    identity=identity,
                                    workflow_tool_path=path,
                                    node_id=node_id,
                                    file_id=file_id,
                                ),
                                timeout=30,
                            )
                            content = bytearray()
                            try:
                                for chunk in stream:
                                    if (
                                        len(content) + len(chunk.data)
                                        > grant.size_bytes
                                    ):
                                        raise ValueError("Invalid document size")
                                    content.extend(chunk.data)
                                if len(content) != grant.size_bytes:
                                    raise ValueError("Incomplete document")
                                return (
                                    bytes(content),
                                    grant.filename,
                                    grant.mime_type,
                                    grant.extension,
                                )
                            finally:
                                stream.cancel()

                        def read_text(path, node_id, file_id):
                            """Use the admitted byte count and reauthorize every read against its caller path."""
                            from dify_runner_core.tool_files import MAX_TEXT_BYTES

                            (grant,) = (
                                g for g in context.files.grants if g.file_id == file_id
                            )
                            if grant.size_bytes > MAX_TEXT_BYTES:
                                raise ValueError("Oversized document")
                            raw, _, _, _ = read_bytes(path, node_id, file_id)
                            return raw.decode("utf-8")

                        def read_runtime_file(transfer_method, file_id, remote_url):
                            """Stream bytes for authorized local_file, tool_file, or remote_url via RuntimeHost."""
                            max_bytes = 32 << 20
                            expected_size = -1
                            if transfer_method == "local_file" and file_id:
                                matched = [
                                    g
                                    for g in context.files.grants
                                    if g.file_id == file_id
                                ]
                                if matched and matched[0].size_bytes > 0:
                                    expected_size = int(matched[0].size_bytes)
                                    if expected_size > max_bytes:
                                        raise ValueError("Oversized file")
                            stream = client.compute.ReadFileStream(
                                rt.ReadFileRequest(
                                    run_id=request.run_id,
                                    identity=identity,
                                    file_id=file_id,
                                    transfer_method=transfer_method,
                                    remote_url=remote_url,
                                ),
                                timeout=60,
                            )
                            content = bytearray()
                            try:
                                for chunk in stream:
                                    if len(content) + len(chunk.data) > max_bytes:
                                        raise ValueError("Oversized file stream")
                                    if (
                                        expected_size >= 0
                                        and len(content) + len(chunk.data)
                                        > expected_size
                                    ):
                                        raise ValueError("Invalid file size")
                                    content.extend(chunk.data)
                                if expected_size >= 0 and len(content) != expected_size:
                                    raise ValueError("Incomplete file")
                                return bytes(content)
                            finally:
                                stream.cancel()

                        def write_tool_file(name, mime_type, data):
                            """Stream worker-generated binary file bytes to RuntimeHost.WriteToolFileStream."""
                            if len(data) > 15 << 20:
                                raise ValueError("Oversized tool file")

                            def _chunks():
                                yield rt.WriteToolFileChunk(
                                    header=rt.ToolFileHeader(
                                        name=name,
                                        mime_type=mime_type,
                                        run_id=request.run_id,
                                        identity=identity,
                                    )
                                )
                                for offset in range(0, len(data), 65536):
                                    yield rt.WriteToolFileChunk(
                                        data=data[offset : offset + 65536]
                                    )

                            try:
                                return client.compute.WriteToolFileStream(
                                    _chunks(), timeout=60
                                )
                            except grpc_mod.RpcError:
                                raise ValueError(
                                    "Hosted tool file write failed"
                                ) from None

                        def load_attachments(segment_ids):
                            """Fetch retriever segment image attachments via KnowledgeService."""
                            try:
                                resp = client.knowledge.LoadRetrieverAttachments(
                                    rt.LoadAttachmentsRequest(
                                        run_id=request.run_id,
                                        identity=identity,
                                        segment_ids=list(segment_ids),
                                    ),
                                    timeout=30,
                                )
                                return list(resp.files)
                            except grpc_mod.RpcError:
                                return []

                        def save_nodes(entries):
                            state_call(
                                "BatchSaveNodeExecutions",
                                client.state.BatchSaveNodeExecutions,
                                rt.BatchSaveNodeExecutionsRequest(
                                    run_id=request.run_id,
                                    identity=identity,
                                    executions=entries,
                                ),
                                timeout=5,
                            )

                        def update_conv_var(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            return client.state.UpdateConversationVariable(
                                call, timeout=5
                            )

                        def save_chat_message(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            return client.state.SaveChatMessage(call, timeout=5)

                        def load_history(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            return client.state.LoadConversationHistory(call, timeout=5)

                        def load_agent_context(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.state.LoadAgentContext(call, timeout=10)
                            except grpc_mod.RpcError as exc:
                                if exc.code() == grpc_mod.StatusCode.UNIMPLEMENTED:
                                    return rt.AgentContextSnapshot(found=False)
                                raise

                        def save_agent_context(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.state.SaveAgentContext(call, timeout=10)
                            except grpc_mod.RpcError as exc:
                                if exc.code() == grpc_mod.StatusCode.UNIMPLEMENTED:
                                    return rt.Empty()
                                raise

                        def count_tokens(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.model.CountTokens(call, timeout=15)
                            except grpc_mod.RpcError as exc:
                                if exc.code() == grpc_mod.StatusCode.UNIMPLEMENTED:
                                    return rt.CountTokensResponse(
                                        tokens=max(1, len(call.input_json) // 4)
                                    )
                                raise

                        def moderate_input(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.model.ModerateInput(call, timeout=15)
                            except grpc_mod.RpcError as exc:
                                if exc.code() == grpc_mod.StatusCode.UNIMPLEMENTED:
                                    return rt.ModerateResponse(blocked=False)
                                raise

                        def moderate_output(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            try:
                                return client.model.ModerateOutput(call, timeout=15)
                            except grpc_mod.RpcError as exc:
                                if exc.code() == grpc_mod.StatusCode.UNIMPLEMENTED:
                                    return rt.ModerateResponse(blocked=False)
                                raise

                        def load_draft_vars(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            return client.state.LoadDraftVariables(call, timeout=5)

                        draft_writes = []

                        def save_draft_vars(call):
                            call.identity.CopyFrom(identity)
                            call.run_id = request.run_id
                            draft_writes.append(call)
                            return rt.Empty()

                        resume_approvals: tuple[rt.FormOutcome, ...] = ()
                        if resume is not None:
                            if resume.forms:
                                resume_approvals = tuple(resume.forms)
                            elif resume.HasField("form"):
                                resume_approvals = (resume.form,)

                        capabilities = HostCapabilities(
                            invoke=invoke if client else None,
                            tool_stream=tool_stream if client else None,
                            retrieve=retrieve if client else None,
                            retrieve_v2=retrieve_v2 if client else None,
                            pipeline=pipeline
                            if client and identity.internal_source == "pipeline"
                            else None,
                            stream_agent_node=stream_agent_node if client else None,
                            execute_code=execute_code if client else None,
                            render_template=render_template if client else None,
                            http_proxy=http_proxy if client else None,
                            read_text=read_text if client else None,
                            read_bytes=read_bytes if client else None,
                            read_runtime_file=read_runtime_file if client else None,
                            write_tool_file=write_tool_file if client else None,
                            load_attachments=load_attachments if client else None,
                            file_grants={
                                g.file_id: FileGrantInfo(
                                    file_id=g.file_id,
                                    size_bytes=int(g.size_bytes),
                                    filename=g.filename,
                                    mime_type=g.mime_type,
                                    extension=g.extension,
                                    signed_url=g.signed_url,
                                    transfer_method=g.transfer_method or "local_file",
                                    file_type=g.file_type,
                                    remote_url=g.remote_url,
                                )
                                for g in context.files.grants
                            },
                            approval=resume_approvals[0] if resume_approvals else None,
                            approvals=resume_approvals,
                            update_conv_var=update_conv_var if client else None,
                            save_chat_message=save_chat_message if client else None,
                            load_history=load_history if client else None,
                            load_agent_context=load_agent_context if client else None,
                            save_agent_context=save_agent_context if client else None,
                            load_draft_vars=load_draft_vars
                            if client and identity.internal_source != "free-node"
                            else None,
                            save_draft_vars=save_draft_vars
                            if client
                            and identity.internal_source not in ("preview", "free-node")
                            else None,
                            count_tokens=count_tokens if client else None,
                            moderate_input=moderate_input if client else None,
                            moderate_output=moderate_output if client else None,
                            initial_history=tuple(context.history.messages),
                            conversation_id=context.conversation_id,
                            message_id=context.message_id,
                        )

                        persisted_max_index = 0
                        if (
                            resume is not None
                            and client
                            and context.persist_node_executions
                        ):
                            page_tok = ""
                            while True:
                                page = client.state.LoadNodeExecutions(
                                    rt.LoadNodeExecutionsRequest(
                                        run_id=request.run_id,
                                        identity=identity,
                                        page_size=128,
                                        page_token=page_tok,
                                    ),
                                    timeout=5,
                                )
                                if page.executions:
                                    persisted_max_index = max(
                                        persisted_max_index,
                                        max(e.index for e in page.executions),
                                    )
                                if not page.next_page_token:
                                    break
                                page_tok = page.next_page_token

                        try:
                            result = run_graph(
                                conn,
                                request,
                                context,
                                capabilities=capabilities,
                                save_nodes=save_nodes
                                if client and context.persist_node_executions
                                else None,
                                bundle=bundle,
                                checkpoint=resume.checkpoint if resume else b"",
                                previous_answer=resume.previous_answer
                                if resume
                                else "",
                                response_stream_filter_state=resume.response_stream_filter_state
                                if resume
                                else "",
                                base_seq=resume.last_seq if resume else 0,
                                persisted_max_index=persisted_max_index,
                            )
                            kind = result.kind
                            payload = result.payload
                            run_thread = result.worker_thread
                            partial_answer = result.partial_answer
                            # Terminal node batches must commit before Draft rows can reference their SQL IDs.
                            if kind != "workflow_stopped":
                                for write in draft_writes:
                                    client.state.SaveDraftVariables(write, timeout=5)
                        except (KeyError, ValueError, RuntimeError):
                            kind, payload = (
                                "workflow_failed",
                                {"error": "Invalid node execution"},
                            )
                        except Exception as exc:  # noqa: BLE001 - guarantee post-start settlement
                            if (
                                client
                                and grpc_mod
                                and isinstance(exc, grpc_mod.RpcError)
                            ):
                                kind, payload = (
                                    "workflow_failed",
                                    {"error": "Node persistence failed"},
                                )
                            else:
                                kind, payload = (
                                    "workflow_failed",
                                    {"error": "Unexpected worker error"},
                                )
                    else:
                        kind, payload = (
                            "workflow_failed",
                            {"error": "revision scope mismatch"},
                        )
                conn.sendall(encode("prepare", {}))
                decision = conn.recv(1)
            except OSError:
                decision = b""
            if decision == b"S":
                kind, payload = "workflow_stopped", {}
            elif decision == b"T":
                kind, payload = (
                    "workflow_failed",
                    {"error": "execution deadline exceeded"},
                )
            elif decision != b"C":
                kind, payload = "workflow_failed", {"error": "runner connection lost"}
            if client and kind == WorkflowEventName.WORKFLOW_PAUSED:
                # Never serialize checkpoint bytes into an observer frame.
                paused_nids = list(payload.get("paused_node_ids") or ())
                primary_nid = payload.get("node_id") or (
                    paused_nids[0] if paused_nids else ""
                )
                try:
                    pause = client.pause.PauseRun(
                        rt.PauseRunRequest(
                            identity=identity,
                            run_id=request.run_id,
                            pause_type=PauseType.HITL_REQUIRED
                            if primary_nid
                            else PauseType.SCHEDULED_PAUSE,
                            node_id=primary_nid,
                            paused_node_ids=paused_nids,
                            checkpoint=payload["checkpoint"],
                            last_seq=payload["last_seq"],
                            partial_answer=partial_answer if context.message_id else "",
                            response_stream_filter_state=payload.get(
                                "response_stream_filter_state", ""
                            ),
                            trigger_delivery_id=request.trigger_delivery_id,
                        ),
                        timeout=5,
                    )
                except grpc_mod.RpcError:
                    kind, payload = "workflow_failed", {"error": "PauseRun failed"}
                else:
                    finish_attempted = True
                    conn.sendall(encode("worker_settled", {}))
                    pause_event_payload: dict[str, object] = {
                        "pause_id": pause.pause_id,
                        "form_id": pause.form_id,
                        "node_id": primary_nid,
                    }
                    if pause.form_ids:
                        pause_event_payload["form_ids"] = list(pause.form_ids)
                    if paused_nids:
                        pause_event_payload["paused_nodes"] = paused_nids
                    conn.sendall(
                        encode(
                            "workflow_paused",
                            pause_event_payload,
                        )
                    )
                    return decision == b"C" and _thread_exited_cleanly(run_thread)
            finish_ok = True
            frame_payload: dict[str, object] = {}
            if kind == "workflow_finished":
                frame_payload["outputs"] = payload.get("outputs", {})
            elif kind == "workflow_failed":
                frame_payload["error"] = payload.get("error", "")
            try:
                frame = encode(kind, frame_payload)
                if len(frame) >= 3 << 20:
                    raise ValueError("oversized result")
            except (ValueError, TypeError):
                finish_ok = False
                kind = "workflow_failed"
                payload = {"error": "invalid or oversized result"}
                frame = encode(kind, payload)
            if client and claimed:
                # Mirror embedded chatflow stop/failure behavior: persist any already-streamed
                # partial answer before FinishRun transitions the run out of RUNNING.
                if (
                    kind in ("workflow_stopped", "workflow_failed")
                    and context.conversation_id
                    and context.message_id
                    and partial_answer
                ):
                    with suppress(Exception):
                        client.state.SaveChatMessage(
                            rt.SaveChatMessageRequest(
                                identity=identity,
                                run_id=request.run_id,
                                conversation_id=context.conversation_id,
                                message=rt.ChatMessage(
                                    message_id=context.message_id,
                                    query=request.query,
                                    answer=partial_answer,
                                    metadata_json=b"{}",
                                ),
                            ),
                            timeout=5,
                        )
                statuses = {
                    "workflow_finished": "PARTIAL_SUCCEEDED"
                    if payload.get("status") == "PARTIAL_SUCCEEDED"
                    else "SUCCEEDED",
                    "workflow_failed": "FAILED",
                    "workflow_stopped": "STOPPED",
                }
                exceptions_count = max(0, int(payload.get("exceptions_count", 0)))
                usage_bytes = (
                    json.dumps(payload["usage"], ensure_ascii=False).encode()
                    if payload.get("usage")
                    else b""
                )
                finish_req = rt.FinishRunRequest(
                    identity=identity,
                    run_id=request.run_id,
                    trigger_delivery_id=request.trigger_delivery_id,
                    status=statuses[kind],
                    error=str(payload.get("error", "")),
                    outputs_json=json.dumps(
                        payload["outputs"], ensure_ascii=False
                    ).encode()
                    if "outputs" in payload
                    else b"",
                    usage_json=usage_bytes,
                    exceptions_count=exceptions_count,
                )
                finish_attempted = True
                if request.metadata.get("async_finish") == "1" and decision:
                    conn.sendall(
                        encode(
                            "finish_request",
                            {
                                "pb": base64.b64encode(
                                    finish_req.SerializeToString()
                                ).decode("ascii")
                            },
                        )
                    )
                else:
                    try:
                        settlement = state_call(
                            "FinishRun",
                            client.state.FinishRun,
                            finish_req,
                            timeout=5,
                        )
                        if settlement.stopped:
                            kind = "workflow_stopped"
                            frame = encode(kind, {})
                        if decision:
                            conn.sendall(
                                encode(
                                    "worker_settled", {"stopped": settlement.stopped}
                                )
                            )
                    except grpc_mod.RpcError:
                        finish_ok = False
                        frame = encode("workflow_failed", {"error": "FinishRun failed"})
            if decision:
                usage_frame: dict[str, object] = {}
                if isinstance(payload.get("usage"), dict):
                    total_tokens = int(payload["usage"].get("total_tokens", 0))
                    if total_tokens > 0:
                        usage_frame["total_tokens"] = total_tokens
                if payload.get("total_steps") is not None:
                    usage_frame["total_steps"] = int(payload["total_steps"])
                if (
                    isinstance(payload.get("chat_metadata"), dict)
                    and payload["chat_metadata"]
                ):
                    usage_frame["metadata"] = payload["chat_metadata"]
                if usage_frame:
                    conn.sendall(encode("run_usage", usage_frame))
                if (
                    kind == "workflow_finished"
                    and payload.get("status") == "PARTIAL_SUCCEEDED"
                ):
                    conn.sendall(
                        encode(
                            "partial_succeeded",
                            {
                                "exceptions_count": int(
                                    payload.get("exceptions_count", 0)
                                )
                            },
                        )
                    )
                conn.sendall(frame)
            return (
                decision == b"C"
                and not early_error
                and finish_ok
                and kind == "workflow_finished"
                and _thread_exited_cleanly(run_thread)
            )
        finally:
            if client and claimed and not finish_attempted:
                with suppress(Exception):
                    state_call(
                        "FinishRun",
                        client.state.FinishRun,
                        rt.FinishRunRequest(
                            identity=identity,
                            run_id=request.run_id,
                            trigger_delivery_id=request.trigger_delivery_id,
                            status="FAILED",
                            error="unexpected worker error",
                        ),
                        timeout=5,
                    )


def serve(
    listener: socket.socket,
    port: int | str,
    ready: Connection,
    max_runs: int = DEFAULT_MAX_RUNS,
    max_rss_bytes: int = DEFAULT_MAX_RSS_BYTES,
) -> None:
    # Pre-import gRPC and open this worker's private host channel AFTER fork
    # and BEFORE accepting requests, scrubbing INNER_API_KEY from os.environ once.
    prewarmed_client = None
    grpc_mod = None
    runtime_endpoint = _resolve_runtime_target(port)
    if runtime_endpoint:
        grpc_mod, prewarmed_client = _open_runtime_client(
            runtime_endpoint, os.environ.pop("INNER_API_KEY")
        )
    ready.send_bytes(b"ready")
    timings = os.environ.pop("DIFY_WORKER_TIMINGS", "") == "1"
    if not timings:
        ready.close()
    sampled_id = b""
    # Never allow child exceptions or third-party diagnostics to log run data.
    with open(os.devnull, "wb") as sink:
        os.dup2(sink.fileno(), 1)
        os.dup2(sink.fileno(), 2)
    baseline_threads = _live_python_threads()
    effective_max_runs = max(1, max_runs)
    try:
        for _ in range(effective_max_runs):
            conn, _ = listener.accept()
            sampled_id = b""
            reusable = False
            with conn:
                conn.sendall(encode("pid", {"pid": os.getpid()}))
                header = conn.recv(8, socket.MSG_WAITALL)
                size = int.from_bytes(header[:4], "big")
                bundle_size = int.from_bytes(header[4:], "big")
                if len(header) == 8 and size and size + bundle_size <= 8 << 20:
                    raw = conn.recv(size, socket.MSG_WAITALL)
                    bundle = conn.recv(bundle_size, socket.MSG_WAITALL)
                    if len(raw) == size and len(bundle) == bundle_size:
                        request = InvokeRequest.FromString(raw)
                        if timings and request.metadata.get("audit") == "1":
                            sampled_id = request.run_id.encode()
                        reusable = handle(
                            conn,
                            request,
                            runtime_endpoint,
                            bundle,
                            prewarmed_client=prewarmed_client,
                            grpc_module=grpc_mod,
                            keep_client_open=effective_max_runs > 1,
                        )
            # Retire immediately on any dirty/failed/stopped/timed-out run,
            # leaked execution thread, or RSS ceiling breach.
            if not reusable or effective_max_runs <= 1:
                break
            if _live_python_threads() > baseline_threads:
                break
            if max_rss_bytes > 0 and _current_rss_bytes() > max_rss_bytes:
                break
    finally:
        if sampled_id:
            with suppress(OSError):
                ready.send_bytes(struct.pack("!36sd", sampled_id, time.monotonic()))
        with suppress(Exception):
            listener.close()
        if prewarmed_client is not None:
            with suppress(Exception):
                prewarmed_client.close()
        os._exit(0)
