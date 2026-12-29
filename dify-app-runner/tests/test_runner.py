import json
import os
import signal
import socket
import subprocess
import sys
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1.application_pb2_grpc import ApplicationServiceStub

RUNNER = Path(__file__).resolve().parents[1] / "dist" / "dify-app-runner"
AUTH = (("x-inner-api-key", "test-key"),)
GRAPH = {
    "nodes": [
        {"id": "input", "data": {"type": "start", "title": "Input", "variables": []}},
        {
            "id": "output",
            "data": {
                "type": "end",
                "title": "Output",
                "outputs": [{"variable": "answer", "value_selector": ["input", "name"]}],
            },
        },
    ],
    "edges": [{"source": "input", "target": "output"}],
}


@pytest.fixture
def runner_service(tmp_path: Path) -> Iterator[tuple[subprocess.Popen[bytes], ApplicationServiceStub]]:
    with launch(tmp_path) as service:
        yield service


@contextmanager
def launch(tmp_path: Path, *options: str) -> Generator[tuple[subprocess.Popen[bytes], ApplicationServiceStub]]:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{sock.getsockname()[1]}"
    runner = subprocess.Popen(
        [RUNNER, "serve", "--listen", address, "--python", sys.executable, "--workers", "1", *options],
        env={**os.environ, "INNER_API_KEY": "test-key", "TMPDIR": str(tmp_path)},
    )
    try:
        with grpc.insecure_channel(address) as channel:
            stub = ApplicationServiceStub(channel)
            health = stub.HealthCheck(app.HealthCheckRequest(), metadata=AUTH, timeout=35, wait_for_ready=True)
            assert health.serving and health.runner_id and health.runner_epoch > 0
            (directory,) = tmp_path.glob("dify-app-runner-*")
            assert directory.stat().st_mode & 0o777 == 0o700
            assert (directory / "worker.sock").is_socket()
            yield runner, stub
    finally:
        if runner.poll() is None:
            runner.terminate()
        assert runner.wait(timeout=15) == 0
        assert not list(tmp_path.glob("dify-app-runner-*"))


def workflow(run_id: str, name: str = "Ada") -> app.InvokeRequest:
    return app.InvokeRequest(
        app_id="demo",
        run_id=run_id,
        inputs_json=json.dumps({"name": name}).encode(),
        inline_dsl=json.dumps({"kind": "graph", "graph": GRAPH}).encode(),
    )


def test_cli(tmp_path: Path, runner_service: tuple[subprocess.Popen[bytes], ApplicationServiceStub]) -> None:
    runner, stub = runner_service
    assert isinstance(runner.args, list)
    address = runner.args[runner.args.index("--listen") + 1]

    def cli(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [RUNNER, *args, "--addr", address],
            env={**os.environ, "INNER_API_KEY": "test-key"},
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )

    health = stub.HealthCheck(app.HealthCheckRequest(), metadata=AUTH, timeout=5)
    assert json.loads(cli("health").stdout) == {
        "serving": True,
        "runner_id": health.runner_id,
        "runner_epoch": str(health.runner_epoch),
    }
    dsl = tmp_path / "graph.json"
    dsl.write_bytes(workflow("fixture").inline_dsl)
    unary = cli("invoke", "--dsl", str(dsl), "--inputs", '{"name":"Ada"}')
    assert json.loads(unary.stdout) == {"answer": "Ada"}
    inputs = tmp_path / "inputs.json"
    inputs.write_text(json.dumps({"name": "你好\nAda"}))
    stream = cli("invoke", "--dsl", str(dsl), "--inputs", f"@{inputs}", "--stream", "--detail")
    assert (
        unary.stderr.startswith("run_id: ") and stream.stderr.startswith("run_id: ") and unary.stderr != stream.stderr
    )
    events = [json.loads(line) for line in stream.stdout.splitlines()]
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    assert "".join(event["text"] for event in events if event["event_type"] == "text_chunk") == "你好\nAda"
    assert any(event.get("node_id") == "input" for event in events)
    assert events[-1]["event_type"] == "workflow_finished" and events[-1]["status"] == "succeeded"
    assert events[-1]["outputs"] == {"answer": "你好\nAda"}


def test_inline_workflow(runner_service: tuple[subprocess.Popen[bytes], ApplicationServiceStub]) -> None:
    runner, stub = runner_service
    response = stub.Invoke(workflow("unary"), metadata=AUTH, timeout=10)
    assert response.run_id == "unary"
    assert response.state == app.RUN_STATE_SUCCEEDED and response.status == "SUCCEEDED"
    assert json.loads(response.outputs_json) == {"answer": "Ada"}

    stream = stub.InvokeStream(workflow("stream", "你好"), metadata=AUTH, timeout=10)
    first = next(stream)
    runner.send_signal(signal.SIGINT)
    events = [first, *stream]
    assert [event.WhichOneof("event") for event in events] == [
        "workflow_started",
        "text_chunk",
        "node_started",
        "node_finished",
        "node_started",
        "node_finished",
        "workflow_finished",
    ]
    assert [event.seq for event in events] == list(range(1, 8))
    assert all(event.run_id == "stream" and event.timestamp_ms > 0 for event in events)
    assert events[1].text_chunk.text == "你好"
    assert events[2].node_started.node_id == "input"
    assert events[2].node_started.id == events[3].node_finished.id
    assert events[4].node_started.node_id == "output"
    assert events[-1].workflow_finished.status == "succeeded"
    assert json.loads(events[-1].workflow_finished.outputs_json) == {"answer": "你好"}
    assert runner.wait(timeout=8) == 0


def test_reconnect(runner_service: tuple[subprocess.Popen[bytes], ApplicationServiceStub]) -> None:
    _, stub = runner_service
    start = stub.Start(workflow("replay"), metadata=AUTH, timeout=5)
    assert start.accepted and start.run_id == "replay" and start.runner_epoch > 0
    request = app.AttachStreamRequest(app_id="demo", run_id=start.run_id)
    stream = stub.AttachEventStream(request, metadata=AUTH, timeout=10)
    first = next(stream)
    assert first.seq == 1 and first.HasField("workflow_started")
    stream.cancel()
    request.after_seq = first.seq
    events = list(stub.AttachEventStream(request, metadata=AUTH, timeout=10))
    assert [e.seq for e in events] == [2, 3, 4, 5, 6, 7]
    state = stub.GetRunStatus(app.GetRunStatusRequest(app_id="demo", run_id=start.run_id), metadata=AUTH, timeout=5)
    assert state.state == app.RUN_STATE_SUCCEEDED and state.last_seq == 7
    assert state.outputs_json == events[-1].workflow_finished.outputs_json
    assert json.loads(state.outputs_json) == {"answer": "Ada"}


@contextmanager
def suspended_worker(runner: subprocess.Popen[bytes]) -> Generator[None]:
    def only_child(pid: int) -> int:
        children = [
            child for path in Path(f"/proc/{pid}/task").glob("*/children") for child in path.read_text().split()
        ]
        (child,) = children
        return int(child)

    worker = os.pidfd_open(only_child(only_child(runner.pid)))
    try:
        signal.pidfd_send_signal(worker, signal.SIGSTOP)
        yield
    finally:
        try:
            signal.pidfd_send_signal(worker, signal.SIGCONT)
        finally:
            os.close(worker)


def test_stop(runner_service: tuple[subprocess.Popen[bytes], ApplicationServiceStub]) -> None:
    runner, stub = runner_service
    with suspended_worker(runner):
        start = stub.Start(workflow("cancel"), metadata=AUTH, timeout=5)
        stop = app.StopRequest(app_id="demo", run_id=start.run_id, expected_runner_epoch=start.runner_epoch + 1)
        with pytest.raises(grpc.RpcError) as exc:
            stub.Stop(stop, metadata=AUTH, timeout=5)
        assert exc.value.code() == grpc.StatusCode.FAILED_PRECONDITION
        stop.expected_runner_epoch = start.runner_epoch
        assert stub.Stop(stop, metadata=AUTH, timeout=5).accepted
    events = list(
        stub.AttachEventStream(app.AttachStreamRequest(app_id="demo", run_id=start.run_id), metadata=AUTH, timeout=10)
    )
    assert events[0].HasField("workflow_started")
    assert events[-1].workflow_finished.status == "stopped"
    state = stub.GetRunStatus(app.GetRunStatusRequest(app_id="demo", run_id=start.run_id), metadata=AUTH, timeout=5)
    assert state.state == app.RUN_STATE_STOPPED and state.status == "STOPPED"
    assert "Stop requested" in state.error and not state.outputs_json
    assert stub.Stop(stop, metadata=AUTH, timeout=5).accepted
    assert stub.Invoke(workflow("next"), metadata=AUTH, timeout=5).state == app.RUN_STATE_SUCCEEDED


def test_drain(runner_service: tuple[subprocess.Popen[bytes], ApplicationServiceStub]) -> None:
    runner, stub = runner_service

    # Hold the worker past the pool's three-second forced shutdown window.
    # With no observer RPC left, only the background session keeps Go alive.
    with suspended_worker(runner):
        assert stub.Start(workflow("drain"), metadata=AUTH, timeout=2).accepted
        runner.terminate()
        with pytest.raises(subprocess.TimeoutExpired):
            runner.wait(timeout=3.5)
    assert runner.wait(timeout=4) == 0
