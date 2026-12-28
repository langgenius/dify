import json
import subprocess
from collections.abc import Iterator
from pathlib import Path

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1.application_pb2_grpc import ApplicationServiceStub
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from fake_runtime import FakeRuntimeServer
from test_runner import AUTH, launch, workflow

type Hosted = tuple[FakeRuntimeServer, subprocess.Popen[bytes], ApplicationServiceStub]


@pytest.fixture
def hosted(tmp_path: Path) -> Iterator[Hosted]:
    # The generated .py implements unused RPCs as UNIMPLEMENTED; only the .pyi marks them abstract.
    # pyrefly: ignore [bad-instantiation]
    host = FakeRuntimeServer(workflow("fixture").inline_dsl)
    with (
        host.serve(tmp_path) as (target, cert),
        launch(tmp_path, "--runtime-endpoint", target, "--runtime-ca", str(cert)) as (runner, stub),
    ):
        yield host, runner, stub


def published(run_id: str) -> app.InvokeRequest:
    return app.InvokeRequest(
        app_id="demo",
        run_id=run_id,
        revision_id="rev",
        generation=7,
        actor=app.ActorContext(tenant_id="tenant", environment_id="default", user_id="user"),
        inputs_json=b'{"name":"Ada"}',
    )


def test_published(hosted: Hosted) -> None:
    host, _, stub = hosted
    scope = rt.RuntimeScope(
        tenant_id="tenant", environment_id="default", app_id="demo", revision_id="rev", generation=7
    )
    warmup = app.WarmupRequest(
        tenant_id="tenant", environment_id="default", app_id="demo", revision_id="rev", generation=7
    )
    assert stub.Warmup(warmup, metadata=AUTH, timeout=5).ready
    desc = stub.Describe(
        app.DescribeRequest(environment_id="default", app_id="demo", revision_id="rev"), metadata=AUTH, timeout=5
    )
    assert (desc.protocol_version, desc.app_id, desc.revision_id, desc.app_mode) == (
        "dify.application.v1",
        "demo",
        "rev",
        "workflow",
    )
    assert json.loads(desc.input_schema_json) == [] and json.loads(desc.output_schema_json)[0]["variable"] == "answer"
    assert "invoke_stream" in desc.capabilities and "workflow_finished" in desc.supported_events
    result = stub.Invoke(published("first"), metadata=AUTH, timeout=10)
    assert result.task_id == "task" and result.workflow_id == "rev" and result.state == app.RUN_STATE_SUCCEEDED
    assert json.loads(result.outputs_json) == {"answer": "Ada"}
    events = list(stub.InvokeStream(published("no-save"), metadata=AUTH, timeout=10))
    assert events[0].workflow_started.workflow_id == "rev" and events[-1].workflow_finished.status == "succeeded"
    assert all((event.task_id, event.conversation_id, event.message_id) == ("task", "chat", "msg") for event in events)
    assert len(host.fetches) == 1 and host.fetches[0].generation == 7
    assert [start.run_id for start in host.starts] == ["first", "no-save"]
    (batch,) = host.batches
    assert batch.run_id == "first"
    assert [(n.index, n.node_id, n.status) for n in batch.executions] == [
        (1, "input", "succeeded"),
        (2, "output", "succeeded"),
    ]
    assert [finish.status for finish in host.finishes] == ["SUCCEEDED", "SUCCEEDED"]
    assert all(
        call.identity == rt.RunIdentity(scope=scope, end_user_id="user")
        for call in [*host.starts, batch, *host.finishes]
    )


def test_rejection(hosted: Hosted) -> None:
    host, _, stub = hosted
    wrong = published("wrong")
    wrong.runtime_endpoint = "other:443"
    with pytest.raises(grpc.RpcError) as exc:
        stub.Invoke(wrong, metadata=AUTH, timeout=5)
    assert exc.value.code() == grpc.StatusCode.PERMISSION_DENIED and not host.fetches
    for run_id, code in [("denied", grpc.StatusCode.ALREADY_EXISTS), ("tampered", grpc.StatusCode.PERMISSION_DENIED)]:
        with pytest.raises(grpc.RpcError) as exc:
            stub.Start(published(run_id), metadata=AUTH, timeout=10)
        assert exc.value.code() == code
        with pytest.raises(grpc.RpcError) as exc:
            stub.GetRunStatus(app.GetRunStatusRequest(app_id="demo", run_id=run_id), metadata=AUTH, timeout=5)
        assert exc.value.code() == grpc.StatusCode.NOT_FOUND
    assert not host.finishes and not host.batches


@pytest.mark.parametrize(("run_id", "expected"), [("stop", "STOPPED"), ("committed", "SUCCEEDED"), ("kill", "FAILED")])
def test_settlement(hosted: Hosted, run_id: str, expected: str) -> None:
    host, runner, stub = hosted
    assert stub.Start(published(run_id), metadata=AUTH, timeout=10).accepted
    assert host.blocked.wait(4)
    process = Path(f"/proc/{runner.pid}")
    for _ in range(2):
        (pid,) = [pid for children in process.glob("task/*/children") for pid in children.read_text().split()]
        process = Path(f"/proc/{pid}")
        assert b"test-key" not in (process / "cmdline").read_bytes()
        assert b"test-key" not in (process / "environ").read_bytes()
    query = app.GetRunStatusRequest(app_id="demo", run_id=run_id)
    state = stub.GetRunStatus(query, metadata=AUTH, timeout=5)
    assert (state.task_id, state.conversation_id, state.message_id, state.workflow_id) == ("task", "chat", "msg", "rev")
    stop = app.StopRequest(app_id="demo", run_id=run_id)
    assert stub.Stop(stop, metadata=AUTH, timeout=5).accepted == (run_id != "committed")
    if run_id != "kill":
        host.release.set()
    events = list(
        stub.AttachEventStream(app.AttachStreamRequest(app_id="demo", run_id=run_id), metadata=AUTH, timeout=10)
    )
    assert events[-1].workflow_finished.status == expected.lower()
    assert stub.GetRunStatus(query, metadata=AUTH, timeout=5).status == expected
    assert [finish.status for finish in host.finishes] == ([] if run_id == "kill" else [expected])
    if run_id == "kill":
        assert stub.Invoke(workflow("replacement"), metadata=AUTH, timeout=5).status == "SUCCEEDED"
