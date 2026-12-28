import hashlib
import socket
from concurrent.futures import Future
from unittest.mock import Mock, patch

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.entities.pause_reason import SchedulingPause
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.execution import ROOT_FRAME_ID
from graphon.runtime.ready_queue import StartTask

from dify_app_runner import ipc
from dify_app_runner.control import AbortBroadcaster
from dify_app_runner.runtime import authorize, prepare, run_hosted, run_resumed


def test_authorization_binds_scope_and_original_wire_bytes() -> None:
    scope = rt.RuntimeScope(tenant_id="tenant", environment_id="default", app_id="app", revision_id="rev", generation=7)
    # Valid but noncanonical field order: reserialization would change the digest.
    raw = b"\x12\x05graph\x0a\x03rev"
    start = rt.StartRunContext(authorized_scope=scope, bundle_sha256=hashlib.sha256(raw).digest())
    assert authorize(start, scope, raw).dsl == b"graph"
    with pytest.raises(PermissionError):
        authorize(start, scope, raw.replace(b"graph", b"other"))
    start.authorized_scope.generation += 1
    with pytest.raises(PermissionError):
        authorize(start, scope, raw)


def test_workflow_tools_require_a_digest() -> None:
    scope = rt.RuntimeScope(revision_id="rev")
    raw = rt.RevisionBundle(
        revision_id="rev", dsl=b"graph", workflow_tools={"p": rt.WorkflowTemplate()}
    ).SerializeToString()
    with pytest.raises(PermissionError, match="digest"):
        authorize(rt.StartRunContext(authorized_scope=scope), scope, raw)


def test_tampered_resume_rejected_before_admission() -> None:
    request = app.ResumeRunRequest(
        app_id="app",
        run_id="run",
        pause_id="pause",
        attempt_id="old",
        pause_type="scheduled_pause",
        revision_id="rev",
        generation=7,
        actor=app.ActorContext(tenant_id="tenant", environment_id="env", user_id="user"),
    )
    scope = rt.RuntimeScope(tenant_id="tenant", environment_id="env", app_id="app", revision_id="rev", generation=7)
    raw = rt.RevisionBundle(
        revision_id="rev",
        dsl=b'{"kind":"graph","graph":{"nodes":[{"id":"entry","data":{"type":"start","title":"Start"}}]}}',
    ).SerializeToString()
    state = RuntimeState(variable_pool=VariablePool(), start_at=1, workflow_id="rev")
    for key, value in {"workflow_run_id": "run", "workflow_id": "rev", "app_id": "app", "user_id": "user"}.items():
        state.variable_pool.add(("sys", key), value)
    state.graph_execution.start()
    state.graph_execution.pause(SchedulingPause(message="handoff"))
    state.enqueue_ready_task(StartTask(frame_id=ROOT_FRAME_ID, node_id="entry"))
    valid = rt.ResumeContext(
        pause_id="pause",
        revision_id="rev",
        generation=7,
        last_seq=2,
        checkpoint=state.dumps().encode(),
        revision_bundle=raw,
        context=rt.StartRunContext(task_id="task", authorized_scope=scope, bundle_sha256=hashlib.sha256(raw).digest()),
        identity=rt.RunIdentity(scope=scope, end_user_id="user", attempt_id="new"),
    )
    client = Mock()
    client.pause.LoadResumeContext.return_value = valid
    run_resumed(client, request, rt.RunIdentity(scope=scope, end_user_id="user"))
    state.variable_pool.add(("sys", "workflow_run_id"), "other")
    for change in (
        rt.ResumeContext(pause_id="other"),
        rt.ResumeContext(generation=8),
        rt.ResumeContext(revision_id="other"),
        rt.ResumeContext(last_seq=1 << 63),
        rt.ResumeContext(checkpoint=state.dumps().encode()),
        rt.ResumeContext(identity=rt.RunIdentity(scope=rt.RuntimeScope(tenant_id="other"))),
        rt.ResumeContext(identity=rt.RunIdentity(end_user_id="other")),
        rt.ResumeContext(identity=rt.RunIdentity(attempt_id="old")),
        rt.ResumeContext(context=rt.StartRunContext(authorized_scope=rt.RuntimeScope(app_id="other"))),
        rt.ResumeContext(revision_bundle=raw + b"\x18\x01"),
        rt.ResumeContext(form=rt.FormOutcome()),
    ):
        invalid = rt.ResumeContext()
        invalid.CopyFrom(valid)
        invalid.MergeFrom(change)
        client.pause.LoadResumeContext.return_value = invalid
        worker, runner = socket.socketpair()
        with worker, runner, patch("dify_app_runner.runtime.GrpcRuntimeClient", return_value=client):
            decision: Future[tuple[int, int]] = Future()
            decision.set_result((ipc.FRAME_STOP, 0))
            assert (
                run_hosted(ipc.RuntimeConfig("host", "key"), worker, request, b"", AbortBroadcaster(), decision) is None
            )
            _, data = ipc.read_frame(runner, ipc.FRAME_REJECT)
            assert app.StreamError.FromString(data).status == grpc.StatusCode.FAILED_PRECONDITION.value[0]


@pytest.mark.parametrize("kind", [ipc.FRAME_COMMIT, ipc.FRAME_STOP, ipc.FRAME_TIMEOUT])
def test_prepare_respects_early_decision(kind: int) -> None:
    worker, runner = socket.socketpair()
    result = app.InvokeResponse(state=app.RUN_STATE_SUCCEEDED, status="SUCCEEDED", outputs_json=b'{"value":42}')
    decision: Future[tuple[int, int]] = Future()
    cursor = 123 if kind == ipc.FRAME_COMMIT else 0
    decision.set_result((kind, cursor))
    with worker, runner:
        assert prepare(worker, decision, result) == cursor
        assert ipc.read_exact(runner, 6) == b"\x01\x12\0\0\0\0"
    if kind == ipc.FRAME_COMMIT:
        assert result.status == "SUCCEEDED" and result.outputs_json
    else:
        assert result.state == app.RUN_STATE_STOPPED and not result.outputs_json
        assert result.error == ("Execution timed out" if kind == ipc.FRAME_TIMEOUT else "Stop requested")
