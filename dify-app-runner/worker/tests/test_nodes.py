import json
from typing import Any
from unittest.mock import Mock

import grpc
import pytest
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.engine.command import InMemoryChannel

from dify_app_runner.execution import execute
from dify_app_runner.nodes.host import Host


def workflow(data: dict[str, Any], selector: list[str]) -> bytes:
    graph = {
        "nodes": [
            {"id": "input", "data": {"type": "start", "title": "Start"}},
            {"id": "work", "data": {"title": "Work", **data}},
            {
                "id": "end",
                "data": {
                    "type": "end",
                    "title": "End",
                    "outputs": [{"variable": "result", "value_selector": selector}],
                },
            },
        ],
        "edges": [{"source": "input", "target": "work"}, {"source": "work", "target": "end"}],
    }
    return json.dumps({"kind": "graph", "graph": graph}).encode()


@pytest.mark.parametrize("kind", ["tool", "agent", "human-input", "http-request", "code", "template-transform"])
def test_inline_rejects_external_nodes(kind: str) -> None:
    raw = workflow({"type": kind, "template": "{{ 7 * 7 }}", "variables": []}, ["work", "output"])
    events: list[app.ApplicationEvent] = []
    result = execute(app.InvokeRequest(inline_dsl=raw), events.append, InMemoryChannel())
    assert result.status == "FAILED" and result.total_steps == 0
    assert [e.event_type for e in events] == ["workflow_finished"]


def test_split_reasoning_and_usage() -> None:
    client = Mock()
    client.model.InvokeModelStream.return_value = [
        rt.ModelChunk(delta_json=b'{"text":"<think>private</thi"}', usage_json=b'{"total_tokens":2}'),
        rt.ModelChunk(delta_json=b'{"text":"nk>visible"}', usage_json=b'{"total_tokens":5}'),
    ]
    raw = workflow(
        {
            "type": "llm",
            "model": {"provider": "vendor/test", "name": "demo", "mode": "chat"},
            "prompt_template": [{"role": "user", "text": "question"}],
        },
        ["work", "text"],
    )
    events: list[app.ApplicationEvent] = []
    host = Host(client, "run", rt.RunIdentity(), rt.StartRunContext())
    result = execute(app.InvokeRequest(run_id="run"), events.append, InMemoryChannel(), published_dsl=raw, host=host)
    assert json.loads(result.outputs_json) == {"result": "visible"} and result.total_tokens == 5
    assert "".join(e.text_chunk.text for e in events) == "visible"
    assert "".join(e.reasoning_chunk.reasoning for e in events) == "private"


class Unsupported(grpc.RpcError):
    def code(self) -> grpc.StatusCode:
        return grpc.StatusCode.UNIMPLEMENTED


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (Unsupported("private host details"), "Host compute RPC failed: UNIMPLEMENTED"),
        (rt.HttpProxyResp(status_code=503, body=b"private host details"), "HTTP request failed with status 503"),
    ],
)
def test_http_failure_does_not_expose_host_details(response: grpc.RpcError | rt.HttpProxyResp, expected: str) -> None:
    client = Mock()
    client.compute.HttpProxyRequest.side_effect = [response]
    raw = workflow(
        {
            "type": "http-request",
            "method": "get",
            "authorization": {"type": "no-auth"},
            "url": "https://example.invalid/",
            "params": "",
            "headers": "",
        },
        ["work", "body"],
    )
    host = Host(client, "run", rt.RunIdentity(), rt.StartRunContext())
    events: list[app.ApplicationEvent] = []
    result = execute(
        app.InvokeRequest(run_id="run", detail_view=True),
        events.append,
        InMemoryChannel(),
        published_dsl=raw,
        host=host,
    )
    assert result.status == "FAILED" and not result.outputs_json
    assert any(e.node_finished.error == expected for e in events)
    assert all(b"private host details" not in e.SerializeToString() for e in events)


def test_conversation_update_requires_host_acknowledgement() -> None:
    client = Mock()
    client.state.UpdateConversationVariable.side_effect = Unsupported()
    start = rt.StartRunContext(conversation_id="chat", conversation_variables_json=b'{"name":"old"}')
    host = Host(client, "run", rt.RunIdentity(), start)
    selector = ["conversation", "name"]
    item = {"variable_selector": selector, "input_type": "constant", "operation": "set", "value": "new"}
    raw = workflow({"type": "assigner", "version": "2", "items": [item]}, selector)
    events: list[app.ApplicationEvent] = []
    result = execute(app.InvokeRequest(run_id="run"), events.append, InMemoryChannel(), published_dsl=raw, host=host)
    assert result.status == "FAILED" and not result.outputs_json
    assert client.state.UpdateConversationVariable.call_args.args[0] == rt.UpdateConvVarRequest(
        conversation_id="chat", variable_id="name", value_json=b'"new"'
    )
