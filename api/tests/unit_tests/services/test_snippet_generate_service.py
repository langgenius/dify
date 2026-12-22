import json
from collections.abc import Generator, Iterator, Mapping, Sequence
from copy import deepcopy

import pytest
from sqlalchemy import inspect
from sqlalchemy.orm import Session, sessionmaker

from controllers.console.app.workflow import LoopNodeRunPayload
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.file_access import FileAccessControllerProtocol
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.node_runtime import build_knowledge_index_files
from core.workflow.snippet_start import SNIPPET_VIRTUAL_START_NODE_ID
from graphon.file import FileTransferMethod, FileType, FileUploadConfig
from graphon.file.models import File
from graphon.graph import Graph
from graphon.runtime import RuntimeState, VariablePool
from models.account import Account
from models.snippet import CustomizedSnippet, SnippetType
from models.workflow import Workflow, WorkflowKind, WorkflowNodeExecutionModel
from repositories.sqlalchemy_api_workflow_node_execution_repository import (
    DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
)
from repositories.sqlalchemy_api_workflow_run_repository import DifyAPISQLAlchemyWorkflowRunRepository
from services.snippet_generate_service import SnippetGenerateService, SnippetGraph, SnippetGraphNode, _SnippetAsApp
from services.snippet_service import SnippetService
from services.workflow_service import WorkflowService
from tests.helpers.unit.model_factories import make_account, make_workflow
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever
from tests.workflow_test_utils import build_test_graph_init_params


def _snippet_service(session_factory: sessionmaker[Session]) -> SnippetService:
    return SnippetService(
        session_maker=session_factory,
        node_executions=DifyAPISQLAlchemyWorkflowNodeExecutionRepository(session_factory),
        workflow_runs=DifyAPISQLAlchemyWorkflowRunRepository(session_factory),
    )


def _snippet_generate_service(session_factory: sessionmaker[Session]) -> SnippetGenerateService:
    return SnippetGenerateService(
        snippets=_snippet_service(session_factory),
        workflows=WorkflowService(session_maker=session_factory),
        session_factory=session_factory,
        knowledge_retrieval=make_knowledge_retriever(),
    )


def _workflow(graph: Mapping[str, object]) -> Workflow:
    return make_workflow(workflow_id="workflow-1", app_id="snippet-1", kind=WorkflowKind.SNIPPET, graph=graph)


def _snippet(*, input_fields: list[dict[str, object]] | None = None) -> CustomizedSnippet:
    return CustomizedSnippet(
        id="snippet-1",
        tenant_id="tenant-1",
        name="Snippet",
        description="",
        type=SnippetType.NODE,
        created_by="account-1",
        input_fields=json.dumps(input_fields) if input_fields else None,
    )


def _account(account_id: str = "user-1") -> Account:
    return make_account(account_id=account_id, name="Test User", email=f"{account_id}@example.com")


def _set_draft_workflow(
    monkeypatch: pytest.MonkeyPatch,
    workflow: Workflow | None,
) -> None:
    def get_draft_workflow(_self: SnippetService, *, snippet: CustomizedSnippet) -> Workflow | None:
        _ = snippet
        return workflow

    monkeypatch.setattr(SnippetService, "get_draft_workflow", get_draft_workflow)


def _set_published_workflow(
    monkeypatch: pytest.MonkeyPatch,
    workflow: Workflow | None,
) -> None:
    monkeypatch.setattr(SnippetService, "get_published_workflow", lambda _self, _snippet: workflow)


def test_snippet_as_app_has_no_app_tracing() -> None:
    # WorkflowAppGenerator reads app_model.tracing to build the trace scope.
    app = _SnippetAsApp(_snippet())

    assert app.id == "snippet-1"
    assert app.tracing is None


def test_filter_virtual_start_events_keeps_blocking_response_unchanged() -> None:
    response = {"data": {"outputs": {"text": "ok"}}}

    assert SnippetGenerateService._filter_virtual_start_events(response) is response


def test_filter_virtual_start_events_removes_virtual_start_node_events() -> None:
    events: list[Mapping[str, object] | str] = [
        {"event": "node_started", "data": {"node_id": SNIPPET_VIRTUAL_START_NODE_ID}},
        {"event": "node_finished", "data": {"node_id": "llm-1"}},
        "raw-event",
    ]
    stream: Generator[Mapping[str, object] | str] = (event for event in events)

    filtered = SnippetGenerateService._filter_virtual_start_events(stream)

    assert list(filtered) == [{"event": "node_finished", "data": {"node_id": "llm-1"}}, "raw-event"]


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("raw-event", False),
        ({"event": "message", "data": {"node_id": SNIPPET_VIRTUAL_START_NODE_ID}}, False),
        ({"event": "node_started", "data": "not-a-dict"}, False),
        ({"event": "node_started", "data": {"node_id": SNIPPET_VIRTUAL_START_NODE_ID}}, True),
    ],
)
def test_is_virtual_start_event(message: Mapping[str, object] | str, expected: bool) -> None:
    assert SnippetGenerateService._is_virtual_start_event(message) is expected


def test_ensure_start_node_returns_workflow_when_start_already_exists() -> None:
    workflow = _workflow({"nodes": [{"id": "start", "data": {"type": "start"}}], "edges": list[object]()})
    snippet = _snippet()

    result = SnippetGenerateService._ensure_start_node(workflow, snippet)

    assert result is workflow


def test_ensure_start_node_injects_virtual_start_for_root_candidates(sqlite_session: Session) -> None:
    graph = {
        "nodes": [
            {"id": "llm-1", "data": {"type": "llm"}},
            {"id": "answer-1", "data": {"type": "answer"}},
        ],
        "edges": [{"source": "llm-1", "target": "answer-1"}],
    }
    workflow = _workflow(graph)
    snippet = _snippet(
        input_fields=[
            {
                "variable": "query",
                "label": "Query",
                "type": "text-input",
                "required": True,
                "max_length": 128,
            }
        ]
    )
    sqlite_session.add(workflow)
    sqlite_session.flush()
    assert inspect(workflow).persistent

    result = SnippetGenerateService._ensure_start_node(workflow, snippet)

    assert result is workflow
    updated_graph = workflow.graph_dict
    assert updated_graph["nodes"][0]["id"] == SNIPPET_VIRTUAL_START_NODE_ID
    assert updated_graph["nodes"][0]["data"]["variables"][0]["max_length"] == 128
    assert updated_graph["edges"][-1]["source"] == SNIPPET_VIRTUAL_START_NODE_ID
    assert updated_graph["edges"][-1]["target"] == "llm-1"
    assert inspect(workflow).transient


def _nested_snippet_graph(ownership: str, outer_type: str) -> SnippetGraph:
    inner_type = "iteration" if outer_type == "loop" else "loop"
    nodes: list[SnippetGraphNode] = []
    for node_id, node_type in (("outer", outer_type), ("inner", inner_type)):
        data: dict[str, object] = {"type": node_type, "title": node_id, "start_node_id": f"{node_id}-start"}
        if node_type == "loop":
            data.update(loop_count=1, break_conditions=[], logical_operator="and")
        else:
            data.update(iterator_selector=["input", "items"], output_selector=[node_id, "item"])
        nodes.extend(
            [
                {"id": node_id, "data": data},
                {"id": f"{node_id}-start", "data": {"type": f"{node_type}-start", "title": "Container start"}},
            ]
        )
    nodes.append({"id": "output", "data": {"type": "end", "title": "Output", "outputs": list[object]()}})
    owners = {"outer-start": "outer", "inner": "outer", "inner-start": "inner"}
    for node in nodes:
        node_data = node["data"]
        owner = owners.get(node["id"], "")
        if ownership == "canonical":
            node_data["container_id"] = owner
            node["parentId"] = "stale-parent"
            node_data.update(iteration_id="stale-iteration", loop_id="stale-loop")
        elif ownership == "parent":
            if owner:
                node["parentId"] = owner
        elif owner:
            node_data[f"{outer_type}_id"] = "outer"
            if owner == "inner":
                node_data[f"{inner_type}_id"] = "inner"
    return {
        "nodes": nodes,
        "edges": [{"source": "outer", "target": "output"}, {"source": "outer-start", "target": "inner"}],
    }


@pytest.mark.parametrize("ownership", ["canonical", "parent", "legacy"])
@pytest.mark.parametrize("outer_type", ["iteration", "loop"])
def test_virtual_start_preserves_nested_container_graphs(ownership: str, outer_type: str) -> None:
    graph_config = _nested_snippet_graph(ownership, outer_type)
    original = deepcopy(graph_config)

    injected = SnippetGenerateService._inject_virtual_start_node(graph_config, [])

    assert [edge["target"] for edge in injected["edges"] if edge["source"] == SNIPPET_VIRTUAL_START_NODE_ID] == [
        "outer"
    ]
    factory = DifyNodeFactory(
        init_params=build_test_graph_init_params(graph_config=injected),
        runtime_state=RuntimeState(workflow_id="workflow", variable_pool=VariablePool(), start_at=0.0),
        knowledge_retrieval=make_knowledge_retriever(),
        knowledge_index_files=build_knowledge_index_files(),
    )
    graph = Graph.init(graph_config=injected, node_factory=factory, root_node_id=SNIPPET_VIRTUAL_START_NODE_ID)
    assert set(graph.nodes) == {SNIPPET_VIRTUAL_START_NODE_ID, "outer", "output"}
    for container_id, expected in (("outer", {"outer-start", "inner"}), ("inner", {"inner-start"})):
        nested_graph_config = graph.graph_config
        assert nested_graph_config is not None
        nested_node_factory = graph.node_factory
        assert nested_node_factory is not None
        graph = Graph.init(
            graph_config=nested_graph_config,
            node_factory=nested_node_factory,
            root_node_id=f"{container_id}-start",
            container_id=container_id,
        )
        assert set(graph.nodes) == expected
    assert graph_config == original


def test_virtual_start_connects_all_flat_roots_without_changing_the_input() -> None:
    graph_config: SnippetGraph = {
        "nodes": [{"id": node_id, "data": {"type": "end"}} for node_id in ("first", "second", "downstream")],
        "edges": [{"source": "first", "target": "downstream"}],
    }
    original = deepcopy(graph_config)

    injected = SnippetGenerateService._inject_virtual_start_node(graph_config, [])

    assert [edge["target"] for edge in injected["edges"] if edge["source"] == SNIPPET_VIRTUAL_START_NODE_ID] == [
        "first",
        "second",
    ]
    assert graph_config == original


def test_virtual_start_does_not_promote_disconnected_owned_nodes() -> None:
    graph_config = _nested_snippet_graph("canonical", "loop")
    nodes = graph_config["nodes"]
    nodes.append({"id": "detached", "data": {"type": "end", "container_id": "inner"}})

    injected = SnippetGenerateService._inject_virtual_start_node(graph_config, [])

    assert [edge["target"] for edge in injected["edges"] if edge["source"] == SNIPPET_VIRTUAL_START_NODE_ID] == [
        "outer"
    ]


def test_virtual_start_keeps_missing_container_ownership_invalid() -> None:
    graph_config = _nested_snippet_graph("legacy", "loop")
    graph_nodes = graph_config["nodes"]
    nodes = {node["id"]: node for node in graph_nodes}
    nodes["inner-start"]["data"]["container_id"] = "missing-container"
    original = deepcopy(graph_config)

    injected = SnippetGenerateService._inject_virtual_start_node(graph_config, [])

    assert not any(
        edge["source"] == SNIPPET_VIRTUAL_START_NODE_ID and edge["target"] == "inner-start"
        for edge in injected["edges"]
    )
    factory = DifyNodeFactory(
        init_params=build_test_graph_init_params(graph_config=injected),
        runtime_state=RuntimeState(workflow_id="workflow", variable_pool=VariablePool(), start_at=0.0),
        knowledge_retrieval=make_knowledge_retriever(),
        knowledge_index_files=build_knowledge_index_files(),
    )
    with pytest.raises(ValueError, match="unknown or cyclic containers"):
        Graph.init(graph_config=injected, node_factory=factory, root_node_id=SNIPPET_VIRTUAL_START_NODE_ID)
    assert graph_config == original


def test_virtual_start_rejects_ambiguous_legacy_container_ownership() -> None:
    graph_config = _nested_snippet_graph("legacy", "loop")
    graph_nodes = graph_config["nodes"]
    nodes = {node["id"]: node for node in graph_nodes}
    del nodes["inner"]["data"]["loop_id"]
    original = deepcopy(graph_config)

    with pytest.raises(ValueError, match="ambiguous legacy container owners"):
        SnippetGenerateService._inject_virtual_start_node(graph_config, [])
    assert graph_config == original


def test_parse_files_returns_empty_when_upload_config_disabled() -> None:
    workflow = _workflow({"nodes": [], "edges": []})

    def convert(_config: Mapping[str, object], is_vision: bool) -> None:
        _ = _config, is_vision

    assert (
        SnippetGenerateService.parse_files(
            workflow,
            files=[{"id": "file-1"}],
            file_upload_config_converter=convert,
        )
        == []
    )


def test_parse_files_delegates_to_file_factory(monkeypatch: pytest.MonkeyPatch) -> None:
    workflow = _workflow({"nodes": [], "edges": []})
    upload_config = FileUploadConfig()
    files = [File.model_construct(id="file-1", type=FileType.IMAGE, transfer_method=FileTransferMethod.LOCAL_FILE)]

    def convert(_config: Mapping[str, object], is_vision: bool) -> FileUploadConfig:
        _ = _config, is_vision
        return upload_config

    captured: dict[str, object] = {}

    def build_from_mappings(
        *,
        mappings: Sequence[Mapping[str, object]],
        config: FileUploadConfig | None = None,
        tenant_id: str,
        strict_type_validation: bool = False,
        access_controller: FileAccessControllerProtocol,
    ) -> Sequence[File]:
        captured.update(
            mappings=mappings,
            config=config,
            tenant_id=tenant_id,
            strict_type_validation=strict_type_validation,
            access_controller=access_controller,
        )
        return files

    monkeypatch.setattr("services.snippet_generate_service.file_factory.build_from_mappings", build_from_mappings)

    result = SnippetGenerateService.parse_files(
        workflow,
        files=[{"id": "file-1"}],
        file_upload_config_converter=convert,
    )

    assert result == files
    assert captured["tenant_id"] == workflow.tenant_id
    assert captured["config"] is upload_config


def test_generate_raises_when_draft_workflow_missing(
    monkeypatch: pytest.MonkeyPatch,
    unbound_session_factory: sessionmaker[Session],
) -> None:
    _set_draft_workflow(monkeypatch, None)
    service = _snippet_generate_service(unbound_session_factory)

    with pytest.raises(ValueError, match="Workflow not initialized"):
        service.generate(
            snippet=_snippet(),
            user=_account(),
            args={"inputs": {}},
            invoke_from=InvokeFrom.DEBUGGER,
        )


def test_generate_delegates_to_workflow_generator_and_filters_stream(
    monkeypatch: pytest.MonkeyPatch,
    unbound_session_factory: sessionmaker[Session],
) -> None:
    workflow = _workflow({"nodes": [{"id": "llm-1", "data": {"type": "llm"}}], "edges": []})
    snippet = _snippet()
    user = _account()
    raw_stream = iter(
        [
            {"event": "node_started", "data": {"node_id": SNIPPET_VIRTUAL_START_NODE_ID}},
            {"event": "node_finished", "data": {"node_id": "llm-1"}},
        ]
    )
    generate_kwargs: dict[str, object] = {}
    ensure_calls: list[tuple[Workflow, CustomizedSnippet]] = []
    converted: list[object] = []

    def generate(_self, **kwargs: object) -> Iterator[Mapping[str, object] | str]:
        generate_kwargs.update(kwargs)
        return raw_stream

    def ensure_start_node(
        _cls: type[SnippetGenerateService], current_workflow: Workflow, current_snippet: CustomizedSnippet
    ) -> Workflow:
        ensure_calls.append((current_workflow, current_snippet))
        return current_workflow

    def convert_to_event_stream(response: object) -> object:
        converted.append(response)
        return response

    _set_draft_workflow(monkeypatch, workflow)
    monkeypatch.setattr(WorkflowAppGenerator, "generate", generate)
    monkeypatch.setattr(WorkflowAppGenerator, "convert_to_event_stream", staticmethod(convert_to_event_stream))
    monkeypatch.setattr(SnippetGenerateService, "_ensure_start_node", classmethod(ensure_start_node))
    service = _snippet_generate_service(unbound_session_factory)

    result = service.generate(
        snippet=snippet,
        user=user,
        args={"inputs": {"query": "hello"}},
        invoke_from=InvokeFrom.DEBUGGER,
    )

    assert list(result) == [{"event": "node_finished", "data": {"node_id": "llm-1"}}]
    assert ensure_calls == [(workflow, snippet)]
    kwargs = generate_kwargs
    app_model = kwargs["app_model"]
    assert isinstance(app_model, _SnippetAsApp)
    assert app_model.id == "snippet-1"
    assert kwargs["workflow"] is workflow
    assert kwargs["user"] is user
    assert kwargs["streaming"] is True
    assert kwargs["call_depth"] == 0
    assert kwargs["allow_human_input"] is False
    assert len(converted) == 1


def test_run_published_delegates_to_workflow_generator_non_streaming(
    monkeypatch: pytest.MonkeyPatch,
    unbound_session_factory: sessionmaker[Session],
) -> None:
    workflow = _workflow({"nodes": [{"id": "llm-1", "data": {"type": "llm"}}], "edges": []})
    snippet = _snippet()
    user = _account()
    generate_kwargs: dict[str, object] = {}
    ensure_calls: list[tuple[Workflow, CustomizedSnippet]] = []

    def generate(_self, **kwargs: object) -> dict[str, object]:
        generate_kwargs.update(kwargs)
        return {"data": {"outputs": {"answer": "ok"}}}

    def ensure_start_node(
        _cls: type[SnippetGenerateService], current_workflow: Workflow, current_snippet: CustomizedSnippet
    ) -> Workflow:
        ensure_calls.append((current_workflow, current_snippet))
        return current_workflow

    _set_published_workflow(monkeypatch, workflow)
    monkeypatch.setattr(WorkflowAppGenerator, "generate", generate)
    monkeypatch.setattr(SnippetGenerateService, "_ensure_start_node", classmethod(ensure_start_node))

    result = _snippet_generate_service(unbound_session_factory).run_published(
        snippet=snippet,
        user=user,
        args={"inputs": {"query": "hello"}},
        invoke_from=InvokeFrom.SERVICE_API,
    )

    assert result == {"data": {"outputs": {"answer": "ok"}}}
    assert ensure_calls == [(workflow, snippet)]
    kwargs = generate_kwargs
    app_model = kwargs["app_model"]
    assert isinstance(app_model, _SnippetAsApp)
    assert app_model.id == "snippet-1"
    assert kwargs["streaming"] is False
    assert kwargs["call_depth"] == 0
    assert kwargs["capture_agent_evaluation_trace"] is False
    assert kwargs["allow_human_input"] is False


def test_run_published_loads_requested_workflow_snapshot(
    monkeypatch: pytest.MonkeyPatch, unbound_session_factory: sessionmaker[Session]
) -> None:
    workflow = _workflow({"nodes": [{"id": "llm-1", "data": {"type": "llm"}}], "edges": []})
    snippet = _snippet()
    user = _account()
    snapshot_calls: list[tuple[CustomizedSnippet, str]] = []
    generate_kwargs: dict[str, object] = {}

    def get_published_workflow_by_id(
        _self: SnippetService, current_snippet: CustomizedSnippet, workflow_id: str
    ) -> Workflow:
        snapshot_calls.append((current_snippet, workflow_id))
        return workflow

    def unexpected_published_workflow(_self: SnippetService, _snippet: CustomizedSnippet) -> Workflow:
        raise AssertionError("A pinned run must not load the latest published workflow")

    def generate(_self: WorkflowAppGenerator, **kwargs: object) -> dict[str, object]:
        generate_kwargs.update(kwargs)
        return {"data": {"outputs": {"answer": "ok"}}}

    monkeypatch.setattr(SnippetService, "get_published_workflow_by_id", get_published_workflow_by_id)
    monkeypatch.setattr(SnippetService, "get_published_workflow", unexpected_published_workflow)
    monkeypatch.setattr(
        SnippetGenerateService, "_ensure_start_node", classmethod(lambda _cls, current, _snippet: current)
    )
    monkeypatch.setattr(WorkflowAppGenerator, "generate", generate)

    _snippet_generate_service(unbound_session_factory).run_published(
        snippet=snippet,
        user=user,
        args={"inputs": {"query": "hello"}},
        invoke_from=InvokeFrom.SERVICE_API,
        workflow_id="workflow-version-7",
        task_id="evaluation-task-1",
        capture_agent_evaluation_trace=True,
    )

    assert snapshot_calls == [(snippet, "workflow-version-7")]
    assert generate_kwargs["task_id"] == "evaluation-task-1"
    assert generate_kwargs["capture_agent_evaluation_trace"] is True


def test_ensure_start_node_for_worker_delegates(monkeypatch: pytest.MonkeyPatch) -> None:
    workflow = _workflow({"nodes": [], "edges": []})
    snippet = _snippet()
    ensure_calls: list[tuple[Workflow, CustomizedSnippet]] = []

    def ensure_start_node(
        _cls: type[SnippetGenerateService], current_workflow: Workflow, current_snippet: CustomizedSnippet
    ) -> Workflow:
        ensure_calls.append((current_workflow, current_snippet))
        return current_workflow

    monkeypatch.setattr(SnippetGenerateService, "_ensure_start_node", classmethod(ensure_start_node))

    result = SnippetGenerateService.ensure_start_node_for_worker(workflow, snippet)

    assert result is workflow
    assert ensure_calls == [(workflow, snippet)]


def test_run_draft_node_delegates_to_workflow_service(
    monkeypatch: pytest.MonkeyPatch,
    unbound_session_factory: sessionmaker[Session],
) -> None:
    workflow = _workflow({"nodes": [{"id": "llm-1", "data": {"type": "llm"}}], "edges": []})
    snippet = _snippet()
    account = _account("account-1")
    execution = WorkflowNodeExecutionModel(id="execution-1")
    run_kwargs: dict[str, object] = {}

    def run_draft_workflow_node(_self, **kwargs: object) -> WorkflowNodeExecutionModel:
        run_kwargs.update(kwargs)
        return execution

    _set_draft_workflow(monkeypatch, workflow)
    monkeypatch.setattr(WorkflowService, "run_draft_workflow_node", run_draft_workflow_node)
    service = _snippet_generate_service(unbound_session_factory)

    result = service.run_draft_node(
        snippet=snippet,
        node_id="llm-1",
        user_inputs={"query": "hello"},
        account=account,
        query="question",
        files=[],
    )

    assert result is execution
    kwargs = run_kwargs
    app_model = kwargs["app_model"]
    assert isinstance(app_model, _SnippetAsApp)
    assert app_model.id == "snippet-1"
    assert kwargs["draft_workflow"] is workflow
    assert kwargs["node_id"] == "llm-1"
    assert kwargs["user_inputs"] == {"query": "hello"}
    assert kwargs["account"] is account
    assert kwargs["query"] == "question"
    assert kwargs["files"] == []


def test_run_draft_node_raises_when_draft_workflow_missing(
    monkeypatch: pytest.MonkeyPatch,
    unbound_session_factory: sessionmaker[Session],
) -> None:
    _set_draft_workflow(monkeypatch, None)
    service = _snippet_generate_service(unbound_session_factory)

    with pytest.raises(ValueError, match="Workflow not initialized"):
        service.run_draft_node(
            snippet=_snippet(),
            node_id="llm-1",
            user_inputs={},
            account=_account("account-1"),
        )


def test_generate_single_iteration_delegates_to_workflow_generator(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    workflow = _workflow({"nodes": [{"id": "iteration-1", "data": {"type": "iteration"}}], "edges": []})
    snippet = _snippet()
    user = _account()
    response = iter(["event"])
    generate_kwargs: dict[str, object] = {}
    converted: list[object] = []

    def single_iteration_generate(_self, **kwargs: object) -> Iterator[str]:
        generate_kwargs.update(kwargs)
        return response

    def convert_to_event_stream(item: object) -> object:
        converted.append(item)
        return item

    _set_draft_workflow(monkeypatch, workflow)
    monkeypatch.setattr(WorkflowAppGenerator, "single_iteration_generate", single_iteration_generate)
    monkeypatch.setattr(WorkflowAppGenerator, "convert_to_event_stream", staticmethod(convert_to_event_stream))
    service = _snippet_generate_service(sqlite_session_factory)

    result = service.generate_single_iteration(
        snippet=snippet,
        user=user,
        node_id="iteration-1",
        args={"inputs": {"items": [1]}},
    )

    assert list(result) == ["event"]
    kwargs = generate_kwargs
    app_model = kwargs["app_model"]
    assert isinstance(app_model, _SnippetAsApp)
    assert app_model.id == "snippet-1"
    assert kwargs["workflow"] is workflow
    assert kwargs["node_id"] == "iteration-1"
    assert kwargs["user"] is user
    assert kwargs["streaming"] is True
    assert isinstance(kwargs["session"], Session)
    assert converted == [response]


def test_generate_single_iteration_raises_when_draft_workflow_missing(
    monkeypatch: pytest.MonkeyPatch, unbound_session_factory: sessionmaker[Session]
) -> None:
    _set_draft_workflow(monkeypatch, None)
    service = _snippet_generate_service(unbound_session_factory)

    with pytest.raises(ValueError, match="Workflow not initialized"):
        service.generate_single_iteration(
            snippet=_snippet(),
            user=_account(),
            node_id="iteration-1",
            args={"inputs": {}},
        )


def test_generate_single_loop_delegates_to_workflow_generator(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    workflow = _workflow({"nodes": [{"id": "loop-1", "data": {"type": "loop"}}], "edges": []})
    snippet = _snippet()
    user = _account()
    response = iter(["event"])
    generate_kwargs: dict[str, object] = {}
    converted: list[object] = []

    def single_loop_generate(_self, **kwargs: object) -> Iterator[str]:
        generate_kwargs.update(kwargs)
        return response

    def convert_to_event_stream(item: object) -> object:
        converted.append(item)
        return item

    _set_draft_workflow(monkeypatch, workflow)
    monkeypatch.setattr(WorkflowAppGenerator, "single_loop_generate", single_loop_generate)
    monkeypatch.setattr(WorkflowAppGenerator, "convert_to_event_stream", staticmethod(convert_to_event_stream))
    service = _snippet_generate_service(sqlite_session_factory)

    result = service.generate_single_loop(
        snippet=snippet,
        user=user,
        node_id="loop-1",
        args=LoopNodeRunPayload(inputs={"items": [1]}),
    )

    assert list(result) == ["event"]
    kwargs = generate_kwargs
    app_model = kwargs["app_model"]
    assert isinstance(app_model, _SnippetAsApp)
    assert app_model.id == "snippet-1"
    assert kwargs["workflow"] is workflow
    assert kwargs["node_id"] == "loop-1"
    assert kwargs["user"] is user
    assert kwargs["streaming"] is True
    assert isinstance(kwargs["session"], Session)
    assert converted == [response]


def test_generate_single_loop_raises_when_draft_workflow_missing(
    monkeypatch: pytest.MonkeyPatch, unbound_session_factory: sessionmaker[Session]
) -> None:
    _set_draft_workflow(monkeypatch, None)
    service = _snippet_generate_service(unbound_session_factory)

    with pytest.raises(ValueError, match="Workflow not initialized"):
        service.generate_single_loop(
            snippet=_snippet(),
            user=_account(),
            node_id="loop-1",
            args=LoopNodeRunPayload(inputs={}),
        )
