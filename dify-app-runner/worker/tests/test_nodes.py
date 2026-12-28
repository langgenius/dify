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
    ("response", "strategy", "expected"),
    [
        (Unsupported("private host details"), None, "Host compute RPC failed: UNIMPLEMENTED"),
        (
            rt.HttpProxyResp(status_code=503, body=b"private host details"),
            "fail-branch",
            "HTTP request failed with status 503",
        ),
        (rt.HttpProxyResp(status_code=503, body=b"unavailable"), None, ""),
    ],
)
def test_http_error_strategy(response: grpc.RpcError | rt.HttpProxyResp, strategy: str | None, expected: str) -> None:
    client = Mock()
    client.compute.HttpProxyRequest.side_effect = [response]
    raw = workflow(
        {
            "type": "http-request",
            "error_strategy": strategy,
            "method": "get",
            "authorization": {"type": "no-auth"},
            "url": "https://example.invalid/",
            "params": "",
            "headers": "",
        },
        ["work", "status_code"],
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
    if expected:
        assert result.status == ("PARTIAL_SUCCEEDED" if strategy else "FAILED")
        assert any(e.node_finished.error == expected for e in events)
    else:
        assert result.status == "SUCCEEDED" and json.loads(result.outputs_json) == {"result": 503}
    assert all(b"private host details" not in e.SerializeToString() for e in events)


def test_webhook_entry_and_invalid_root() -> None:
    graph = {
        "nodes": [
            {"id": "note", "type": "custom-note"},
            {
                "id": "hook",
                "data": {
                    "type": "trigger-webhook",
                    "title": "hook",
                    "headers": [{"name": "X-Token"}],
                    "body": [{"name": "name"}],
                },
            },
            {
                "id": "end",
                "data": {
                    "type": "end",
                    "title": "end",
                    "outputs": [{"variable": name, "value_selector": ["hook", name]} for name in ("X_Token", "name")],
                },
            },
        ],
        "edges": [{"source": "hook", "target": "end"}],
    }
    request = app.InvokeRequest(
        inline_dsl=json.dumps({"kind": "graph", "graph": graph}).encode(),
        inputs_json=b'{"webhook_data":{"headers":{"x-token":"value"},"body":{"name":"Ada"}}}',
    )
    events: list[app.ApplicationEvent] = []
    result = execute(request, events.append, InMemoryChannel())
    assert json.loads(result.outputs_json) == {"X_Token": "value", "name": "Ada"}
    request.root_node_id = "end"
    assert execute(request, events.append, InMemoryChannel()).status == "FAILED"


def tool_graph(provider_type: str) -> bytes:
    return workflow(
        {
            "type": "tool",
            "provider_type": provider_type,
            "provider_id": "p",
            "provider_name": "p",
            "tool_name": "run",
            "tool_label": "run",
            "tool_parameters": {},
            "tool_configurations": {},
        },
        ["work", "text"],
    )


@pytest.mark.parametrize(
    ("stream", "message"),
    [
        (Unsupported("private"), "Tool invocation failed: UNIMPLEMENTED"),
        ([rt.ToolEvent(event_type="text", payload_json=b"private", text="private")], "Unexpected tool event"),
        ([rt.ToolEvent(event_type="error", text="private")], "Unexpected tool event"),
    ],
)
def test_tool_rejects_unsafe_events(stream: grpc.RpcError | list[rt.ToolEvent], message: str) -> None:
    client = Mock()
    client.compute.InvokeTool.side_effect = [stream]
    host = Host(client, "run", rt.RunIdentity(), rt.StartRunContext())
    events: list[app.ApplicationEvent] = []
    result = execute(
        app.InvokeRequest(run_id="run", detail_view=True),
        events.append,
        InMemoryChannel(),
        published_dsl=tool_graph("builtin"),
        host=host,
    )
    assert result.status == "FAILED" and result.error == message
    assert all(b"private" not in event.SerializeToString() for event in events)


@pytest.mark.parametrize(
    ("pin", "depth", "error"),
    [
        ("", 0, "Missing pinned workflow template"),
        ("child", 1, "Workflow tool depth exceeded"),
        ("root", 0, "Recursive workflow tool"),
    ],
)
def test_workflow_tool_boundaries(pin: str, depth: int, error: str) -> None:
    raw = tool_graph("workflow")
    templates = {"p": rt.WorkflowTemplate(app_id="app", workflow_id=pin, version="1", dsl=raw)} if pin else {}
    host = Host(Mock(), "run", rt.RunIdentity(), rt.StartRunContext(workflow_call_max_depth=1), templates)
    events: list[app.ApplicationEvent] = []
    result = execute(
        app.InvokeRequest(run_id="run", revision_id="root", call_depth=depth, detail_view=True),
        events.append,
        InMemoryChannel(),
        published_dsl=raw,
        host=host,
    )
    assert result.status == "FAILED" and result.error == error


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
