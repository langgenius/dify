import hashlib
import socket
from concurrent.futures import Future

import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.runtime.v1 import runtime_pb2 as rt

from dify_app_runner import ipc
from dify_app_runner.runtime import authorize, prepare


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


@pytest.mark.parametrize("kind", [ipc.FRAME_COMMIT, ipc.FRAME_STOP, ipc.FRAME_TIMEOUT])
def test_prepare_respects_early_decision(kind: int) -> None:
    worker, runner = socket.socketpair()
    result = app.InvokeResponse(state=app.RUN_STATE_SUCCEEDED, status="SUCCEEDED", outputs_json=b'{"value":42}')
    decision: Future[int] = Future()
    decision.set_result(kind)
    with worker, runner:
        prepare(worker, decision, result)
        assert ipc.read_exact(runner, 6) == b"\x01\x12\0\0\0\0"
    if kind == ipc.FRAME_COMMIT:
        assert result.status == "SUCCEEDED" and result.outputs_json
    else:
        assert result.state == app.RUN_STATE_STOPPED and not result.outputs_json
        assert result.error == ("Execution timed out" if kind == ipc.FRAME_TIMEOUT else "Stop requested")
