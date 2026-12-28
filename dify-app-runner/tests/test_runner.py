import json
import os
import signal
import socket
import subprocess
import sys
from pathlib import Path

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1.application_pb2_grpc import ApplicationServiceStub

RUNNER = Path(__file__).resolve().parents[1] / "dist" / "dify-app-runner"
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


@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGINT])
def test_inline_workflow(tmp_path: Path, stop_signal: signal.Signals) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        address = f"127.0.0.1:{sock.getsockname()[1]}"
    auth = (("x-inner-api-key", "test-key"),)
    runner = subprocess.Popen(
        [RUNNER, "-listen", address, "-python", sys.executable, "-workers", "1"],
        env={**os.environ, "INNER_API_KEY": "test-key", "TMPDIR": str(tmp_path)},
    )
    try:
        with grpc.insecure_channel(address) as channel:
            stub = ApplicationServiceStub(channel)
            health = stub.HealthCheck(app.HealthCheckRequest(), metadata=auth, timeout=35, wait_for_ready=True)
            assert health.serving and health.runner_id and health.runner_epoch > 0
            (directory,) = tmp_path.glob("dify-app-runner-*")
            assert directory.stat().st_mode & 0o777 == 0o700
            assert (directory / "worker.sock").is_socket()
            request = app.InvokeRequest(
                app_id="demo",
                run_id="unary",
                inputs_json=b'{"name":"Ada"}',
                inline_dsl=json.dumps({"kind": "graph", "graph": GRAPH}).encode(),
            )
            response = stub.Invoke(request, metadata=auth, timeout=10)
            assert response.run_id == "unary"
            assert response.state == app.RUN_STATE_SUCCEEDED and response.status == "SUCCEEDED"
            assert json.loads(response.outputs_json) == {"answer": "Ada"}

            request.run_id = "stream"
            request.inputs_json = json.dumps({"name": "你好"}).encode()
            stream = stub.InvokeStream(request, metadata=auth, timeout=10)
            first = next(stream)
            runner.send_signal(stop_signal)
            events = [first, *stream]
            assert [event.WhichOneof("event") for event in events] == [
                "workflow_started",
                "node_started",
                "node_finished",
                "node_started",
                "node_finished",
                "workflow_finished",
            ]
            assert [event.seq for event in events] == list(range(1, 7))
            assert all(event.run_id == "stream" and event.timestamp_ms > 0 for event in events)
            assert events[1].node_started.node_id == "input"
            assert events[1].node_started.id == events[2].node_finished.id
            assert events[3].node_started.node_id == "output"
            assert events[-1].workflow_finished.status == "succeeded"
            assert json.loads(events[-1].workflow_finished.outputs_json) == {"answer": "你好"}
        assert runner.wait(timeout=8) == 0
        assert not directory.exists()
    finally:
        if runner.poll() is None:
            runner.terminate()
            runner.wait(timeout=15)
