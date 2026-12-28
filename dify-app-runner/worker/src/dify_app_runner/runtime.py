import hashlib
import json
from concurrent.futures import Future
from itertools import batched
from socket import socket

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.runtime.client import GrpcRuntimeClient
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from google.protobuf.message import DecodeError
from graphon.entities.pause_reason import PauseReasonType
from graphon.runtime import RuntimeState
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.runtime.ready_queue import StartTask

from . import ipc
from .control import AbortBroadcaster
from .execution import ENTRY_TYPES, MAX_CHECKPOINT_BYTES, PROGRESS_SELECTOR, CheckpointProgress, execute
from .graph import PublishedWorkflow, graph_nodes
from .nodes.host import HOST_RPC_TIMEOUT_SECONDS, Host


def authorize(start: rt.StartRunContext, scope: rt.RuntimeScope, raw: bytes) -> rt.RevisionBundle:
    if start.authorized_scope != scope:
        raise PermissionError("Authorized scope mismatch")
    if start.bundle_sha256 and start.bundle_sha256 != hashlib.sha256(raw).digest():
        raise PermissionError("Revision bundle digest mismatch")
    bundle = rt.RevisionBundle.FromString(raw)
    if bundle.workflow_tools and not start.bundle_sha256:
        raise PermissionError("Missing workflow tool bundle digest")
    if bundle.revision_id != scope.revision_id or not bundle.dsl:
        raise PermissionError("Invalid revision bundle")
    return bundle


def prepare(conn: socket, decision: Future[tuple[int, int]], result: app.InvokeResponse) -> int:
    ipc.send(conn, ipc.FRAME_PREPARE)
    kind, next_seq = decision.result()
    if kind != ipc.FRAME_COMMIT:
        result.state = app.RUN_STATE_STOPPED
        result.status = "STOPPED"
        result.error = "Execution timed out" if kind == ipc.FRAME_TIMEOUT else "Stop requested"
        result.ClearField("outputs_json")
        result.ClearField("paused_nodes")
    return next_seq


def run_resumed(
    client: GrpcRuntimeClient, request: app.ResumeRunRequest, identity: rt.RunIdentity
) -> tuple[rt.ResumeContext, rt.RevisionBundle, RuntimeState, str]:
    identity.attempt_id = request.attempt_id
    resume = client.pause.LoadResumeContext(
        rt.LoadResumeRequest(
            run_id=request.run_id, identity=identity, pause_id=request.pause_id, pause_type=request.pause_type
        ),
        timeout=HOST_RPC_TIMEOUT_SECONDS,
    )
    if (
        resume.pause_id != request.pause_id
        or resume.revision_id != request.revision_id
        or resume.generation != request.generation
        or not 0 < resume.last_seq < 2**63
        or resume.identity.scope != identity.scope
        or resume.identity.end_user_id != identity.end_user_id
        or not resume.identity.attempt_id
        or resume.identity.attempt_id == request.attempt_id
        or not resume.context.task_id
        or not 0 < len(resume.checkpoint) <= MAX_CHECKPOINT_BYTES
        or not resume.revision_bundle
        or not resume.context.bundle_sha256
        or resume.HasField("form") != (request.pause_type == "hitl_required")
    ):
        raise ValueError("Invalid resume context")
    bundle = authorize(resume.context, identity.scope, resume.revision_bundle)
    state = RuntimeState.from_snapshot(resume.checkpoint.decode())
    execution = state.graph_execution
    system = state.variable_pool.get_by_prefix("sys")
    if (
        not execution.started
        or not execution.paused
        or execution.completed
        or execution.aborted
        or len(execution.pause_reasons) != 1
        or state.container_frames()
        or state.container_runs()
        or execution.workflow_id != request.revision_id
        or system.get("workflow_run_id") != request.run_id
        or system.get("workflow_id") != request.revision_id
        or system.get("app_id") != request.app_id
        or system.get("user_id") != request.actor.user_id
    ):
        raise ValueError("Invalid checkpoint owner")
    nodes = graph_nodes(PublishedWorkflow.model_validate_json(bundle.dsl).graph)
    entries = {node["id"] for node in nodes if node["data"].type in ENTRY_TYPES}
    tasks = state.take_deferred_ready_tasks()
    if (
        len(tasks) != 1
        or not isinstance(tasks[0], StartTask)
        or tasks[0].frame_id != ROOT_FRAME_ID
        or state.ready_queue.qsize()
    ):
        raise ValueError("Invalid checkpoint queue")
    task = tasks[0]
    state.defer_ready_task(task)
    reason = execution.pause_reasons[0]
    if resume.HasField("form"):
        form = resume.form
        pending = execution.node_executions.get((ROOT_FRAME_ID, task.node_id))
        if (
            reason.TYPE != PauseReasonType.HITL_REQUIRED
            or reason.node_id != form.node_id
            or not reason.session_id.startswith("hitlv2:")
            or not reason.session_id.removeprefix("hitlv2:")
            or form.node_id != task.node_id
            or not form.execution_id
            or not pending
            or form.execution_id != pending.execution_id
            or form.HasField("timeout_unix") == bool(form.action_id)
            or form.action_id == "__timeout"
            or not any(node["id"] == form.node_id and node["data"].type == "human-input" for node in nodes)
        ):
            raise ValueError("Invalid approval outcome")
        (root,) = [node for node in entries if (ROOT_FRAME_ID, node) in execution.node_executions]
    else:
        root = task.node_id
        if reason.TYPE != PauseReasonType.SCHEDULED_PAUSE or root not in entries or state.node_run_steps:
            raise ValueError("Invalid scheduling handoff")
    return resume, bundle, state, root


def save_nodes(host: Host) -> None:
    if not host.start.persist_node_executions:
        return
    completed: dict[str, rt.NodeExecution] = {}
    with host.execution_lock:
        for record in host.executions.values():
            # A stopped parent may never finish. Never persist an orphaned subtree.
            parent = record.parent_execution_id
            if parent and (not host.start.persist_workflow_tool_nodes or parent not in completed):
                continue
            if record.status:
                completed[record.execution_id] = record
    for batch in batched(completed.values(), 128):
        host.client.state.BatchSaveNodeExecutions(
            rt.BatchSaveNodeExecutionsRequest(run_id=host.run_id, identity=host.identity, executions=batch),
            timeout=HOST_RPC_TIMEOUT_SECONDS,
        )


def pause_run(host: Host, result: app.InvokeResponse, checkpoint: bytes, next_seq: int) -> None:
    node_id = result.paused_nodes[0] if result.paused_nodes else ""
    pause_type = "hitl_required" if node_id else "scheduled_pause"
    pause = host.client.pause.PauseRun(
        rt.PauseRunRequest(
            run_id=host.run_id,
            identity=host.identity,
            checkpoint=checkpoint,
            last_seq=next_seq,
            pause_type=pause_type,
            node_id=node_id,
        ),
        timeout=HOST_RPC_TIMEOUT_SECONDS,
    )
    if not pause.pause_id or bool(pause.form_id) != bool(node_id):
        raise ValueError("Invalid pause receipt")
    fields = {"type": pause_type, "pause_id": pause.pause_id}
    if node_id:
        fields.update(node_id=node_id, form_id=pause.form_id, form_version="2")
    result.pause_reasons.add(pause_type=pause_type, node_id=node_id, payload_json=json.dumps(fields).encode())
    result.state, result.status, result.error = app.RUN_STATE_PAUSED, "PAUSED", ""


def run_hosted(
    config: ipc.RuntimeConfig,
    conn: socket,
    request: app.InvokeRequest | app.ResumeRunRequest,
    raw: bytes,
    commands: AbortBroadcaster,
    decision: Future[tuple[int, int]],
) -> app.InvokeResponse | None:
    scope = rt.RuntimeScope(
        tenant_id=request.actor.tenant_id,
        environment_id=request.actor.environment_id,
        app_id=request.app_id,
        revision_id=request.revision_id,
        generation=request.generation,
    )
    identity = rt.RunIdentity(scope=scope, end_user_id=request.actor.user_id)
    restored = None
    last_seq = 0
    form = None
    form_id = ""
    previous_steps = 0
    credentials = grpc.ssl_channel_credentials(config.ca.encode() or None)
    client = GrpcRuntimeClient(config.endpoint, credentials, config.key)
    try:
        try:
            if isinstance(request, app.ResumeRunRequest):
                resume, bundle, restored, root = run_resumed(client, request, identity)
                start, identity, last_seq = resume.context, resume.identity, resume.last_seq
                form = resume.form if resume.HasField("form") else None
                if form:
                    reason = restored.graph_execution.pause_reasons[0]
                    form_id = getattr(reason, "session_id", "").removeprefix("hitlv2:")
                saved = restored.variable_pool.get(PROGRESS_SELECTOR)
                progress = CheckpointProgress.model_validate(saved.value) if saved else None
                previous_steps = (
                    progress.previous_steps if progress else restored.node_run_steps - int(form is not None)
                )
                request = app.InvokeRequest(
                    app_id=request.app_id,
                    run_id=request.run_id,
                    actor=request.actor,
                    revision_id=request.revision_id,
                    generation=request.generation,
                    root_node_id=root,
                    call_depth=progress.call_depth if progress else 0,
                    allow_pause=True,
                    execution_mode="resume",
                    conversation_id=start.conversation_id,
                )
            else:
                start_request = rt.StartRunRequest(
                    run_id=request.run_id,
                    identity=identity,
                    revision_id=request.revision_id,
                    inputs_json=request.inputs_json,
                    conversation_id=request.conversation_id,
                    parent_message_id=request.parent_message_id,
                    query=request.query,
                    execution_mode=request.execution_mode,
                    root_node_id=request.root_node_id,
                    trigger_delivery_id=request.trigger_delivery_id,
                )
                start = client.state.StartRun(start_request, timeout=HOST_RPC_TIMEOUT_SECONDS)
                bundle = authorize(start, scope, raw)
        except grpc.RpcError as error:
            ipc.send(
                conn,
                ipc.FRAME_REJECT,
                app.StreamError(status=error.code().value[0], message="Runtime admission failed"),
            )
            return None
        except (PermissionError, ValueError, TypeError, KeyError, DecodeError) as error:
            code = (
                grpc.StatusCode.FAILED_PRECONDITION
                if isinstance(request, app.ResumeRunRequest)
                else grpc.StatusCode.PERMISSION_DENIED
            )
            message = str(error) if isinstance(error, PermissionError) else "Invalid runtime context"
            ipc.send(conn, ipc.FRAME_REJECT, app.StreamError(status=code.value[0], message=message))
            return None

        # StartRunContext identifies a published workflow by its authorized revision.
        accepted = app.RunStatusResponse(
            run_id=request.run_id,
            workflow_id=scope.revision_id,
            task_id=start.task_id,
            conversation_id=start.conversation_id,
            message_id=start.message_id,
            last_seq=last_seq,
            state=app.RUN_STATE_RUNNING,
            status="RUNNING",
        )
        ipc.send(conn, ipc.FRAME_ACCEPTED, accepted)
        host = Host(
            client,
            request.run_id,
            identity,
            start,
            bundle.workflow_tools,
            commands=commands,
            allow_pause=request.allow_pause,
            form=form,
            form_id=form_id,
            previous_steps=previous_steps,
        )

        def emit(event: app.ApplicationEvent) -> None:
            ipc.send(conn, ipc.FRAME_EVENT, event)

        def settle(result: app.InvokeResponse, checkpoint: bytes) -> None:
            # A checkpoint must include the cursor reserved for workflow_paused.
            next_seq = prepare(conn, decision, result) if checkpoint else 0
            try:
                save_nodes(host)
                if checkpoint and next_seq:
                    pause_run(host, result, checkpoint, next_seq)
                    return
            except (grpc.RpcError, ValueError):
                if result.state != app.RUN_STATE_STOPPED:
                    result.state, result.status = app.RUN_STATE_FAILED, "FAILED"
                    result.error = "Pause persistence failed" if checkpoint else "Node persistence failed"
                    result.ClearField("outputs_json")
                    result.ClearField("paused_nodes")
            if not checkpoint:
                prepare(conn, decision, result)
            client.state.FinishRun(
                rt.FinishRunRequest(
                    run_id=request.run_id,
                    identity=identity,
                    status=result.status,
                    outputs_json=result.outputs_json,
                    error=result.error,
                    trigger_delivery_id=request.trigger_delivery_id,
                ),
                timeout=HOST_RPC_TIMEOUT_SECONDS,
            )

        return execute(
            request,
            emit,
            commands.channel(),
            published_dsl=bundle.dsl,
            host=host,
            settle=settle,
            restored=restored,
            last_seq=last_seq,
        )
    finally:
        client.close()
