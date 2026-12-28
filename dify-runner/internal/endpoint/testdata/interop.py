"""Exercise installed Python wheels against the Go loopback fixture."""

import json
import sys
from contextlib import closing

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.application.v1.application_pb2_grpc import ApplicationServiceStub
from dify_app_proto.runtime.client import GrpcRuntimeClient
from dify_app_proto.runtime.v1 import runtime_pb2 as rt

target = sys.argv[1]
with grpc.insecure_channel(target) as channel:
    endpoint = ApplicationServiceStub(channel)
    health = endpoint.HealthCheck(app.HealthCheckRequest(), timeout=5)
    assert (health.runner_id, health.runner_epoch, health.serving) == ("test", 42, True)
    graph = {
        "nodes": [
            {"id": "s", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": "e",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [
                        {"variable": "result", "value_selector": ["s", "name"]},
                    ],
                },
            },
        ],
        "edges": [{"source": "s", "target": "e"}],
    }
    request = app.InvokeRequest(
        app_id="demo",
        run_id="test",
        inputs_json=json.dumps({"name": "你好"}).encode(),
        inline_dsl=json.dumps({"kind": "graph", "graph": graph}).encode(),
    )
    events = list(endpoint.InvokeStream(request, timeout=20))
    assert [e.event_type for e in events] == [
        "workflow_started",
        "node_started",
        "node_finished",
        "node_started",
        "node_finished",
        "workflow_finished",
    ], events
    assert [e.seq for e in events] == list(range(1, 7))
    assert [e.WhichOneof("event") for e in events] == [e.event_type for e in events]
    assert events[1].node_started.node_id == "s"
    assert events[1].node_started.id == events[2].node_finished.id
    assert events[2].node_finished.status == "succeeded"
    assert json.loads(events[-1].workflow_finished.outputs_json) == {"result": "你好"}
    typed = list(
        endpoint.AttachEventStream(
            app.AttachStreamRequest(run_id="test", after_seq=2),
            metadata=(("x-dify-event-format", "typed"),),
            timeout=5,
        )
    )
    assert all(not e.payload_json and e.WhichOneof("event") for e in typed)
    assert typed[-1].workflow_finished == events[-1].workflow_finished
    assert (
        list(
            endpoint.AttachEventStream(
                app.AttachStreamRequest(run_id="test", after_seq=2)
            )
        )
        == events[2:]
    )
    state = endpoint.GetRunStatus(app.GetRunStatusRequest(app_id="demo", run_id="test"))
    assert state.status == "SUCCEEDED" and json.loads(state.outputs_json) == {
        "result": "你好"
    }
    request.run_id = "app-export"
    request.inline_dsl = json.dumps(
        {"kind": "app", "app": {"mode": "workflow"}, "workflow": {"graph": graph}}
    ).encode()
    result = endpoint.Invoke(request, timeout=20)
    assert result.status == "SUCCEEDED" and json.loads(result.outputs_json) == {
        "result": "你好"
    }
    request.run_id = "unsupported"
    graph["nodes"][1]["data"]["type"] = "http-request"
    request.inline_dsl = json.dumps({"kind": "graph", "graph": graph}).encode()
    assert endpoint.Start(request, timeout=5).accepted
    failed = list(
        endpoint.AttachEventStream(
            app.AttachStreamRequest(run_id="unsupported"), timeout=20
        )
    )
    assert [event.event_type for event in failed] == ["workflow_failed"], failed
    assert failed[0].workflow_finished.status == "failed"
    assert failed[0].workflow_finished.error

credentials = grpc.local_channel_credentials()
with (
    closing(GrpcRuntimeClient(target, credentials, "first")) as first,
    closing(GrpcRuntimeClient(target, credentials, "second")) as second,
):
    for client, token in [(first, b"first"), (second, b"second"), (first, b"first")]:
        chunks = client.compute.ReadFileStream(
            rt.ReadFileRequest(file_id="file"), timeout=5
        )
        assert [chunk.data for chunk in chunks] == [token, b"file"]

    upload = iter(
        [
            rt.WriteToolFileChunk(header=rt.ToolFileHeader(name="test.bin")),
            rt.WriteToolFileChunk(data=b"\x00\xff"),
            rt.WriteToolFileChunk(data=b"abc"),
        ]
    )
    stored = first.compute.WriteToolFileStream(upload, timeout=5)
    assert (stored.name, stored.size_bytes) == ("test.bin", 5)
