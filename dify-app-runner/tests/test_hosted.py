import json
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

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


def linear_graph(steps: dict[str, dict[str, Any]]) -> bytes:
    nodes = [{"id": name, "data": {"title": name, **data}} for name, data in steps.items()]
    edges = [
        {"source": source, "target": target, "sourceHandle": "true" if steps[source]["type"] == "if-else" else "source"}
        for source, target in zip(steps, list(steps)[1:])
    ]
    return json.dumps({"kind": "graph", "graph": {"nodes": nodes, "edges": edges}}).encode()


def publish_graph(host: FakeRuntimeServer, steps: dict[str, dict[str, Any]]) -> None:
    host.bundle = rt.RevisionBundle(revision_id="rev", dsl=linear_graph(steps)).SerializeToString()
    host.message_id = ""


def test_hosted_nodes(hosted: Hosted) -> None:
    host, _, stub = hosted
    expected = "GET https://example.invalid/greet/HELLO"
    publish_graph(
        host,
        {
            "input": {"type": "start"},
            "search": {"type": "knowledge-retrieval", "query_variable_selector": ["sys", "query"]},
            "model": {
                "type": "llm",
                "model": {"provider": "vendor/test", "name": "demo", "mode": "chat"},
                "context": {"enabled": True, "variable_selector": ["search", "result"]},
                "prompt_template": [{"role": "user", "text": "{{#input.name#}}: {{#context#}}"}],
            },
            "code": {
                "type": "code",
                "code_language": "python3",
                "code": "upper",
                "variables": [{"variable": "x", "value_selector": ["model", "text"]}],
                "outputs": {"out": {"type": "string"}},
            },
            "render": {
                "type": "template-transform",
                "template": "greet/{{x}}",
                "variables": [{"variable": "x", "value_selector": ["code", "out"]}],
            },
            "proxy": {
                "type": "http-request",
                "method": "get",
                "authorization": {"type": "no-auth"},
                "url": "https://example.invalid/{{#render.output#}}",
                "params": "",
                "headers": "",
            },
            "check": {
                "type": "if-else",
                "cases": [
                    {
                        "case_id": "true",
                        "logical_operator": "and",
                        "conditions": [
                            {"variable_selector": ["proxy", "body"], "comparison_operator": "is", "value": expected}
                        ],
                    }
                ],
            },
            "output": {
                "type": "end",
                "outputs": [
                    {"variable": "answer", "value_selector": ["model", "text"]},
                    {"variable": "body", "value_selector": ["proxy", "body"]},
                ],
            },
        },
    )
    for detail in (False, True):
        request = published(f"stream-{detail}")
        request.query = "question"
        request.detail_view = detail
        events = list(stub.InvokeStream(request, metadata=AUTH, timeout=10))
        finish = events[-1].workflow_finished
        assert finish.status == "succeeded", events
        assert finish.total_steps == 8 and finish.HasField("total_tokens") == detail
        assert all(e.WhichOneof("event") == e.event_type and not e.payload_json for e in events)
        assert [e.node_finished.node_id for e in events if e.HasField("node_finished")] == [
            "input",
            "search",
            "model",
            "code",
            "render",
            "proxy",
            "check",
            "output",
        ]
        # The branch to End is unresolved while the model emits reasoning.
        assert not any(e.HasField("reasoning_chunk") for e in events)
        assert "".join(e.text_chunk.text for e in events) == f"hello\n{expected}"
        assert any(b"private context" in e.SerializeToString() for e in events) == detail
        assert host.queries[-1].query == "question" and host.queries[-1].node_id == "search"
        model = host.models[-1]
        assert model.identity == host.starts[-1].identity == host.queries[-1].identity
        assert model.model.provider == "vendor/test" and not model.parameters_json
        assert json.loads(model.input_json) == [{"role": "user", "content": "Ada: private context"}]
        assert host.finishes[-1].status == "SUCCEEDED" and host.finishes[-1].outputs_json == finish.outputs_json
        assert json.loads(finish.outputs_json) == {"answer": "hello", "body": expected}
    request.run_id = "stats"
    result = stub.Invoke(request, metadata=AUTH, timeout=10)
    assert result.total_tokens == finish.total_tokens == 17 and result.total_steps == 8
    assert result.elapsed_time > 0 and 0 < result.created_at <= result.finished_at


def test_chat_stream(hosted: Hosted) -> None:
    host, _, stub = hosted
    publish_graph(
        host,
        {
            "input": {"type": "start"},
            "model": {
                "type": "llm",
                "model": {"provider": "vendor/test", "name": "demo", "mode": "chat"},
                "prompt_template": [{"role": "user", "text": "{{#sys.query#}}"}],
            },
            "reply": {"type": "answer", "answer": "{{#model.text#}}"},
        },
    )
    host.message_id = "msg"
    request = published("chat")
    request.query = "question"
    request.conversation_id = "chat"
    events = list(stub.InvokeStream(request, metadata=AUTH, timeout=10))
    assert "".join(e.reasoning_chunk.reasoning for e in events) == "plan"
    assert sum(e.reasoning_chunk.is_final for e in events) == 1
    assert "".join(e.message.answer for e in events) == "hello"
    assert all(e.conversation_id == "chat" and e.message_id == "msg" for e in events)
    assert [e.event_type for e in events[-2:]] == ["message_end", "workflow_finished"]


def test_authorized_document(hosted: Hosted) -> None:
    host, _, stub = hosted
    publish_graph(
        host,
        {
            "input": {
                "type": "start",
                "variables": [{"variable": "doc", "type": "file", "label": "Doc", "required": True}],
            },
            "extract": {"type": "document-extractor", "variable_selector": ["input", "doc"]},
            "output": {"type": "end", "outputs": [{"variable": "text", "value_selector": ["extract", "text"]}]},
        },
    )
    host.files.grants.add(file_id="upload", size_bytes=5)
    request = published("document")
    request.actor.user_from = "end-user"
    request.detail_view = True
    request.inputs_json = b'{"doc":{"type":"document","transfer_method":"local_file","upload_file_id":"upload"}}'
    result = stub.Invoke(request, metadata=AUTH, timeout=10)
    assert result.status == "SUCCEEDED", result
    assert json.loads(result.outputs_json) == {"text": "hello"}
    cursor = app.AttachStreamRequest(app_id=request.app_id, run_id=request.run_id)
    events = list(stub.AttachEventStream(cursor, metadata=AUTH, timeout=10))
    assert json.loads(events[0].workflow_started.inputs_json) == {
        **json.loads(request.inputs_json),
        "sys.app_id": "demo",
        "sys.workflow_id": "rev",
        "sys.workflow_run_id": "document",
        "sys.files": [],
    }
    assert json.loads(events[-1].workflow_finished.created_by_json) == {"id": "user"}
    start = next(e.node_finished for e in events if e.node_finished.node_id == "input")
    outputs = json.loads(start.outputs_json)
    assert outputs == json.loads(start.inputs_json)
    assert outputs["doc"]["related_id"] == "upload" and outputs["doc"]["url"] is None
    assert host.authorizations[0].node_id == host.reads[0].node_id == "extract"
    assert host.authorizations[0].identity == host.reads[0].identity == host.starts[0].identity
    request.run_id = "truncated"
    assert stub.Invoke(request, metadata=AUTH, timeout=10).status == "FAILED"
    assert host.finishes[-1].run_id == "truncated" and host.finishes[-1].status == "FAILED"
    request.run_id = "invalid"
    request.files.add(file_id="other")
    assert stub.Invoke(request, metadata=AUTH, timeout=10).status == "FAILED"
    assert host.authorizations[-1].file_ids == ["other"] and len(host.reads) == 2
    # A sys.files grant must not authorize the same ID as a named upload.
    host.files.Clear()
    request.run_id = "missing-grant"
    request.files[0].file_id = "upload"
    assert stub.Invoke(request, metadata=AUTH, timeout=10).status == "FAILED"
    assert not host.authorizations[-1].node_id and len(host.reads) == 2


def test_trigger_selection(hosted: Hosted) -> None:
    host, _, stub = hosted
    nodes: list[dict[str, Any]] = [{"id": "note", "type": "custom-note", "data": {"type": "trigger-webhook"}}]
    edges = []
    for name in ("schedule", "plugin"):
        nodes.extend(
            [
                {
                    "id": name,
                    "data": {
                        "type": f"trigger-{name}",
                        "title": name,
                        "contract": {"name": name},
                        "variables": {"event": "string"},
                    },
                },
                {
                    "id": f"end-{name}",
                    "data": {
                        "type": "end",
                        "title": "end",
                        "outputs": [{"variable": name, "value_selector": [name, "name"]}],
                    },
                },
            ]
        )
        edges.append({"source": name, "target": f"end-{name}"})
    dsl = json.dumps({"kind": "graph", "graph": {"nodes": nodes, "edges": edges}}).encode()
    host.bundle = rt.RevisionBundle(revision_id="rev", dsl=dsl).SerializeToString()
    for root in ("", "plugin"):
        request = published(root or "default")
        request.root_node_id = root
        request.files.add(file_id="upload")
        result = stub.Invoke(request, metadata=AUTH, timeout=10)
        assert result.status == "SUCCEEDED", result
        assert host.authorizations[-1].file_ids == ["upload"]
        assert json.loads(result.outputs_json) == {root or "schedule": "Ada"}
        assert host.starts[-1].root_node_id == root
    desc = stub.Describe(
        app.DescribeRequest(environment_id="default", app_id="demo", revision_id="rev"), metadata=AUTH, timeout=5
    )
    assert [(t.node_id, t.trigger_type, json.loads(t.contract_json)) for t in desc.triggers] == [
        (name, f"trigger-{name}", {"name": name}) for name in ("schedule", "plugin")
    ]


@pytest.fixture
def nested(hosted: Hosted) -> Hosted:
    host, _, _ = hosted
    host.message_id = ""
    host.tool_path = ("outer", "inner")
    start = {
        "type": "start",
        "variables": [{"type": "text-input", "variable": "value", "label": "value", "required": True}],
    }

    def tool(provider: str, selector: list[str]) -> dict[str, Any]:
        return {
            "type": "tool",
            "provider_type": "plugin" if provider == "echo" else "workflow",
            "provider_id": provider,
            "provider_name": provider,
            "tool_name": "run",
            "tool_label": "run",
            "tool_configurations": {},
            "tool_parameters": {"value": {"type": "variable", "value": selector}},
        }

    def end(node: str, output: str) -> dict[str, Any]:
        return {"type": "end", "outputs": [{"variable": "result", "value_selector": [node, output]}]}

    leaf = linear_graph(
        {
            "input": start,
            "model": {
                "type": "llm",
                "model": {"provider": "vendor/test", "name": "demo", "mode": "chat"},
                "prompt_template": [{"role": "user", "text": "{{#input.value#}}"}],
            },
            "echo": tool("echo", ["model", "text"]),
            "end": end("echo", "text"),
        }
    )
    middle = linear_graph({"input": start, "inner": tool("leaf", ["input", "value"]), "end": end("inner", "result")})
    root = linear_graph(
        {"input": {"type": "start"}, "outer": tool("middle", ["input", "name"]), "end": end("outer", "result")}
    )
    host.bundle = rt.RevisionBundle(
        revision_id="rev",
        dsl=root,
        workflow_tools={
            name: rt.WorkflowTemplate(app_id=f"app-{name}", workflow_id=f"wf-{name}", version="1", dsl=graph)
            for name, graph in [("middle", middle), ("leaf", leaf)]
        },
    ).SerializeToString()
    return hosted


def test_stop_nested_workflow(nested: Hosted) -> None:
    host, _, stub = nested
    request = published("stop-nested")
    assert stub.Start(request, metadata=AUTH, timeout=10).accepted
    assert host.blocked.wait(5)
    stop = app.StopRequest(app_id=request.app_id, run_id=request.run_id)
    assert stub.Stop(stop, metadata=AUTH, timeout=5).accepted
    events = list(
        stub.AttachEventStream(
            app.AttachStreamRequest(app_id=request.app_id, run_id=request.run_id), metadata=AUTH, timeout=10
        )
    )
    assert events[-1].workflow_finished.status == "stopped"
    assert host.release.wait(1)
    (finish,) = host.finishes
    assert finish.status == "STOPPED" and not finish.outputs_json


def test_nested_workflow_tools(nested: Hosted) -> None:
    host, _, stub = nested
    request = published("nested")
    request.detail_view = True
    events = list(stub.InvokeStream(request, metadata=AUTH, timeout=10))
    finished = events[-1].workflow_finished
    assert finished.status == "succeeded", events
    assert json.loads(finished.outputs_json) == {"result": "echo: hello"}
    assert (finished.total_steps, finished.total_tokens) == (10, 17)
    (outer,) = [e.node_finished for e in events if e.node_finished.node_id == "outer"]
    metadata = json.loads(outer.execution_metadata_json)
    assert metadata["total_tokens"] == 17 and metadata["tool_info"]["provider_id"] == "middle"
    assert [e.node_started.node_id for e in events if e.HasField("node_started")] == ["input", "outer", "end"]
    assert "".join(e.text_chunk.text for e in events) == "echo: hello"
    assert len(host.fetches) == len(host.starts) == len(host.finishes) == 1
    (model,), (call,) = host.models, host.tools
    assert tuple(model.workflow_tool_path) == tuple(call.workflow_tool_path) == host.tool_path
    assert json.loads(model.input_json) == [{"role": "user", "content": "Ada"}]
    assert call.identity == model.identity == host.starts[0].identity and call.run_id == "nested"
    assert (call.node_id, call.provider_type, call.provider, call.tool_name) == ("echo", "plugin", "echo", "run")
    (batch,) = host.batches
    rows = batch.executions
    assert [row.node_id for row in rows] == [
        "input",
        "outer",
        "input",
        "inner",
        "input",
        "model",
        "echo",
        "end",
        "end",
        "end",
    ]
    assert [row.index for row in rows] == list(range(1, 11))
    assert all(row.status == "succeeded" for row in rows)
    for row in [rows[0], rows[1], rows[-1]]:
        assert not (row.parent_execution_id or row.workflow_tool_invocation_id or row.source_workflow_id)
    for parent, children, source in [
        (rows[1], [rows[2], rows[3], rows[8]], "wf-middle"),
        (rows[3], rows[4:8], "wf-leaf"),
    ]:
        assert all(
            row.parent_execution_id == parent.execution_id and row.source_workflow_id == source for row in children
        )
        (invocation,) = {row.workflow_tool_invocation_id for row in children}
        assert invocation and invocation != parent.workflow_tool_invocation_id
    host.max_depth = 1
    assert stub.Invoke(published("deep"), metadata=AUTH, timeout=10).status == "FAILED"
    assert host.finishes[-1].status == "FAILED" and not host.finishes[-1].outputs_json
    assert len(host.fetches) == len(host.models) == len(host.tools) == 1
