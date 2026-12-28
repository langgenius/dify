import hashlib
from concurrent.futures import Future
from itertools import batched
from socket import socket

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.runtime.client import GrpcRuntimeClient
from dify_app_proto.runtime.v1 import runtime_pb2 as rt

from . import ipc
from .control import AbortBroadcaster
from .execution import execute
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


def prepare(conn: socket, decision: Future[int], result: app.InvokeResponse) -> None:
    ipc.send(conn, ipc.FRAME_PREPARE)
    kind = decision.result()
    if kind != ipc.FRAME_COMMIT:
        result.state = app.RUN_STATE_STOPPED
        result.status = "STOPPED"
        result.error = "Execution timed out" if kind == ipc.FRAME_TIMEOUT else "Stop requested"
        result.ClearField("outputs_json")


def run_published(
    config: ipc.RuntimeConfig,
    conn: socket,
    request: app.InvokeRequest,
    raw: bytes,
    commands: AbortBroadcaster,
    decision: Future[int],
) -> app.InvokeResponse | None:
    scope = rt.RuntimeScope(
        tenant_id=request.actor.tenant_id,
        environment_id=request.actor.environment_id,
        app_id=request.app_id,
        revision_id=request.revision_id,
        generation=request.generation,
    )
    identity = rt.RunIdentity(scope=scope, end_user_id=request.actor.user_id)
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
    credentials = grpc.ssl_channel_credentials(config.ca.encode() or None)
    client = GrpcRuntimeClient(config.endpoint, credentials, config.key)
    try:
        try:
            start = client.state.StartRun(start_request, timeout=HOST_RPC_TIMEOUT_SECONDS)
            bundle = authorize(start, scope, raw)
        except grpc.RpcError as error:
            ipc.send(
                conn, ipc.FRAME_REJECT, app.StreamError(status=error.code().value[0], message=error.details() or "")
            )
            return None
        except PermissionError as error:
            ipc.send(
                conn,
                ipc.FRAME_REJECT,
                app.StreamError(status=grpc.StatusCode.PERMISSION_DENIED.value[0], message=str(error)),
            )
            return None

        # StartRunContext identifies a published workflow by its authorized revision.
        accepted = app.RunStatusResponse(
            run_id=request.run_id,
            workflow_id=scope.revision_id,
            task_id=start.task_id,
            conversation_id=start.conversation_id,
            message_id=start.message_id,
            state=app.RUN_STATE_RUNNING,
            status="RUNNING",
        )
        ipc.send(conn, ipc.FRAME_ACCEPTED, accepted)
        host = Host(client, request.run_id, identity, start, bundle.workflow_tools, commands=commands)

        def emit(event: app.ApplicationEvent) -> None:
            ipc.send(conn, ipc.FRAME_EVENT, event)

        def settle(result: app.InvokeResponse) -> None:
            try:
                completed: dict[str, rt.NodeExecution] = {}
                if start.persist_node_executions:
                    with host.execution_lock:
                        for record in host.executions.values():
                            # A stopped parent may never finish. Never persist an orphaned subtree.
                            parent = record.parent_execution_id
                            if parent and (not start.persist_workflow_tool_nodes or parent not in completed):
                                continue
                            if record.status:
                                completed[record.execution_id] = record
                for batch in batched(completed.values(), 128):
                    client.state.BatchSaveNodeExecutions(
                        rt.BatchSaveNodeExecutionsRequest(run_id=request.run_id, identity=identity, executions=batch),
                        timeout=HOST_RPC_TIMEOUT_SECONDS,
                    )
            except grpc.RpcError:
                result.state = app.RUN_STATE_FAILED
                result.status = "FAILED"
                result.error = "Node persistence failed"
                result.ClearField("outputs_json")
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

        return execute(request, emit, commands.channel(), published_dsl=bundle.dsl, host=host, settle=settle)
    finally:
        client.close()
