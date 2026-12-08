import json
from itertools import pairwise
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.apps.base_app_queue_manager import PublishFrom
from core.app.apps.workflow.app_queue_manager import WorkflowAppQueueManager
from core.app.apps.workflow_app_runner import WorkflowBasedAppRunner
from core.app.entities.app_invoke_entities import InvokeFrom, WorkflowAppGenerateEntity
from core.app.entities.queue_entities import (
    AppQueueEvent,
    QueueHumanInputFormFilledEvent,
    QueueTextChunkEvent,
    QueueWorkflowPartialSuccessEvent,
    QueueWorkflowPausedEvent,
    QueueWorkflowSucceededEvent,
)
from core.app.layers.pause_state_persist_layer import PauseStatePersistenceLayer, WorkflowResumptionContext
from core.repositories.human_input_repository import (
    FormCreateParams,
    HumanInputFormRepository,
    HumanInputFormSubmissionRepository,
)
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.node_runtime import DifyHumanInputNodeRuntime
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.template_rendering import CodeExecutorJinja2TemplateRenderer
from graphon.enums import ErrorStrategy
from graphon.filters import ResponseStreamFilter
from graphon.graph_engine.filters.response_stream import ResponseStreamFilterState
from graphon.graph_events import (
    GraphRunPartialSucceededEvent,
    GraphRunPausedEvent,
    GraphRunSucceededEvent,
    NodeRunExceptionEvent,
    NodeRunIterationFailedEvent,
    NodeRunIterationSucceededEvent,
)
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage
from graphon.model_runtime.entities.model_entities import ModelPropertyKey
from graphon.runtime import GraphRuntimeState
from models.model import AppMode
from tests.unit_tests.core.workflow.nodes.llm.test_llm_utils import _build_model_schema
from tests.workflow_test_utils import build_test_variable_pool, build_test_workflow_entry

type GraphConfig = dict[str, list[dict[str, object]]]
type TerminalGraphEvent = GraphRunPausedEvent | GraphRunSucceededEvent | GraphRunPartialSucceededEvent


def _node(node_id: str, kind: str, **data: object) -> dict[str, object]:
    return {"id": node_id, "data": {"type": kind, "title": node_id, **data}}


def _edge(source: str, target: str, source_handle: str = "source") -> dict[str, object]:
    return {"source": source, "target": target, "sourceHandle": source_handle}


def _graph_config(
    root_path: tuple[str, ...],
    true_path: tuple[str, ...] = (),
    *,
    iteration_error_strategy: ErrorStrategy | None = None,
) -> GraphConfig:
    iteration: dict[str, object] = {"type": "iteration", "start_node_id": "inner", "output_selector": ["llm", "text"]}
    iteration_data: dict[str, object] = {**iteration, "iterator_selector": ["start", "items"]}
    if iteration_error_strategy is not None:
        iteration_data["error_strategy"] = iteration_error_strategy
    condition = {"variable_selector": ["start", "route"], "comparison_operator": "is", "value": "enter"}
    data: dict[str, dict[str, object]] = {
        "start": {"type": "start"},
        "empty": {**iteration, "iterator_selector": ["start", "empty"]},
        "iteration": iteration_data,
        "inner": {"type": "iteration-start"},
        "llm": {
            "type": "llm",
            "model": {"provider": "test", "name": "test", "mode": "chat"},
            "prompt_template": [{"role": "user", "text": "Reply."}],
            "context": {"enabled": False},
        },
        "outer": {"type": "answer", "answer": "OUT:{{#llm.text#}}!"},
        "next": {"type": "answer", "answer": "NEXT"},
        "gate": {
            "type": "human-input",
            "form_content": "Continue?",
            "user_actions": [{"id": "go", "title": "Go"}],
        },
        "branch": {
            "type": "if-else",
            "cases": [{"case_id": "true", "logical_operator": "and", "conditions": [condition]}],
        },
    }
    paths = (root_path, true_path, ("inner", "llm"))
    handles = {
        ("gate", "iteration"): "go",
        ("branch", "iteration"): "true",
        ("branch", "outer"): "false",
        ("branch", "gate"): "false",
    }
    return {
        "nodes": [
            {"id": node_id, "data": {"title": node_id, **node_data}}
            for node_id, node_data in data.items()
            if any(node_id in path for path in paths)
        ],
        "edges": [
            _edge(source, target, handles.get((source, target), "source"))
            for path in paths
            for source, target in pairwise(path)
        ],
    }


def _generate_entity() -> WorkflowAppGenerateEntity:
    return WorkflowAppGenerateEntity(
        task_id="task",
        app_config=WorkflowUIBasedAppConfig(
            tenant_id="tenant", app_id="app", app_mode=AppMode.WORKFLOW, workflow_id="workflow"
        ),
        inputs={},
        files=[],
        user_id="user",
        stream=True,
        invoke_from=InvokeFrom.DEBUGGER,
        workflow_execution_id="run",
    )


@pytest.fixture
def form(monkeypatch: pytest.MonkeyPatch) -> Mock:
    record = Mock(submitted=False, status=HumanInputFormStatus.WAITING, selected_action_id="go", submitted_data={})
    forms = Mock(spec=HumanInputFormRepository)
    forms.get_form.return_value = None

    def create(params: FormCreateParams) -> Mock:
        record.id = record.form_id = params.form_id
        record.rendered_content = params.rendered_content
        record.definition = SimpleNamespace(
            inputs=[],
            user_actions=params.form_config.user_actions,
            default_values={},
            node_title=params.form_config.title,
        )
        forms.get_form.return_value = record
        return record

    forms.create_form.side_effect = create
    monkeypatch.setattr(DifyHumanInputNodeRuntime, "build_form_repository", lambda _: forms)
    monkeypatch.setattr(
        HumanInputFormSubmissionRepository,
        "get_by_form_id",
        lambda _, form_id: record if form_id == record.id else None,
    )
    monkeypatch.setattr("core.app.apps.workflow_app_runner.dispatch_human_input_email_task.apply_async", Mock())
    return record


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Mock:
    schema = _build_model_schema(features=[], model_properties={ModelPropertyKey.MODE: "chat"})
    instance = Mock(provider="test", model_name="test", parameters={}, stop=[], credentials={})
    instance.get_model_schema.return_value = instance.model_type_instance.get_model_schema.return_value = schema
    instance.invoke_llm.return_value = iter(
        [
            LLMResultChunk(
                model="test",
                prompt_messages=[],
                delta=LLMResultChunkDelta(
                    index=0, message=AssistantPromptMessage(content="GOOD"), usage=LLMUsage.empty_usage()
                ),
            )
        ]
    )
    monkeypatch.setattr(DifyNodeFactory, "_build_model_instance_for_llm_node", lambda *_: instance)
    return instance


@pytest.mark.parametrize(
    ("root_path", "before", "after", "missing_filter"),
    [
        (("start", "outer", "next", "gate", "iteration"), "OUT:", "GOOD!NEXT", False),
        (("start", "empty", "outer", "next", "gate", "iteration"), "OUT:", "GOOD!NEXT", False),
        (("start", "gate", "iteration", "outer", "next"), "", "OUT:GOOD!NEXT", True),
    ],
    ids=("future-iteration", "shared-producer", "missing-filter"),
)
def test_cross_iteration_reply_at_human_input(
    monkeypatch: pytest.MonkeyPatch,
    form: Mock,
    model: Mock,
    root_path: tuple[str, ...],
    before: str,
    after: str,
    missing_filter: bool,
) -> None:
    config = _graph_config(root_path)
    pool = build_test_variable_pool(node_id="start", inputs={"empty": [], "items": ["one"], "route": "skip"})
    pool.add(["sys", "workflow_run_id"], "run")
    pool.add(["sys", "app_id"], "app")
    entity = _generate_entity()
    published_text: list[str] = []
    pause_repo = Mock()
    text_at_persist: list[str] = []
    pause_repo.create_workflow_pause.side_effect = lambda **_: text_at_persist.append("".join(published_text))
    monkeypatch.setattr(PauseStatePersistenceLayer, "_get_repo", lambda _: pause_repo)

    def run(
        state: GraphRuntimeState, response_filter: ResponseStreamFilter
    ) -> tuple[TerminalGraphEvent, list[AppQueueEvent]]:
        entry = build_test_workflow_entry(config, state, response_filter)
        entry.graph_engine.layer(
            PauseStatePersistenceLayer(
                session_factory=Mock(),
                generate_entity=entity,
                state_owner_user_id="user",
                response_stream_filter=response_filter,
            )
        )
        queue = WorkflowAppQueueManager(entity.task_id, entity.user_id, entity.invoke_from, AppMode.WORKFLOW)
        publish = queue.publish

        def record_publication(event: AppQueueEvent, pub_from: PublishFrom) -> None:
            publish(event, pub_from)
            if isinstance(event, QueueTextChunkEvent):
                published_text.append(event.text)

        monkeypatch.setattr(queue, "publish", record_publication)
        runner = WorkflowBasedAppRunner(queue_manager=queue, app_id="app")
        terminal = None
        for event in entry.run():
            runner._handle_event(entry, event)
            terminal = event
        assert isinstance(terminal, GraphRunPausedEvent | GraphRunSucceededEvent | GraphRunPartialSucceededEvent), (
            terminal
        )
        return terminal, [message.event for message in queue.listen()]

    terminal, published = run(GraphRuntimeState(variable_pool=pool, start_at=perf_counter()), ResponseStreamFilter())
    assert isinstance(terminal, GraphRunPausedEvent), terminal
    assert text_at_persist == [before]
    model.invoke_llm.assert_not_called()
    assert isinstance(published[-1], QueueWorkflowPausedEvent)
    assert "".join(event.text for event in published if isinstance(event, QueueTextChunkEvent)) == before
    pause_repo.create_workflow_pause.assert_called_once()
    row = pause_repo.create_workflow_pause.call_args.kwargs
    assert row["pause_reasons"][0].form_id == form.id
    checkpoint = json.loads(row["state"])
    native = ResponseStreamFilterState.model_validate_json(checkpoint["serialized_response_stream_filter_state"])
    key = ("llm", "text")
    chunks = [event for buffer in native.stream_buffers if buffer.selector == key for event in buffer.events]
    positions = {position.selector: position.position for position in native.stream_positions}
    assert key not in native.closed_streams
    assert not chunks
    assert key not in positions

    if missing_filter:
        del checkpoint["serialized_response_stream_filter_state"]
    context = WorkflowResumptionContext.loads(json.dumps(checkpoint))
    form.submitted = True
    form.status = HumanInputFormStatus.SUBMITTED
    restored_filter = context.get_response_stream_filter()
    with patch.object(restored_filter, "dumps", wraps=restored_filter.dumps) as snapshot:
        terminal, published = run(
            GraphRuntimeState.from_snapshot(context.serialized_graph_runtime_state), restored_filter
        )
    snapshot.assert_not_called()
    assert isinstance(terminal, GraphRunSucceededEvent), terminal
    assert isinstance(published[-1], QueueWorkflowSucceededEvent)
    assert any(isinstance(event, QueueHumanInputFormFilledEvent) for event in published)
    resumed_text = [event.text for event in published if isinstance(event, QueueTextChunkEvent)]
    assert "".join(resumed_text) == after
    model.invoke_llm.assert_called_once()


@pytest.mark.parametrize(
    ("style", "expected_signals", "expected_graph_end", "expected_queue_end"),
    [
        pytest.param(
            "handled",
            [("NodeRunIterationFailedEvent", "iteration"), ("NodeRunExceptionEvent", "iteration")],
            GraphRunPartialSucceededEvent,
            QueueWorkflowPartialSuccessEvent,
            id="handled-iteration-error",
        ),
        pytest.param(
            "nested-empty",
            [("NodeRunIterationSucceededEvent", "iteration")],
            GraphRunSucceededEvent,
            QueueWorkflowSucceededEvent,
            id="nested-empty-iteration",
        ),
        pytest.param(
            "join-empty",
            [("NodeRunIterationSucceededEvent", "iteration")],
            GraphRunSucceededEvent,
            QueueWorkflowSucceededEvent,
            id="join-empty-iteration",
        ),
    ],
)
def test_unexecuted_container_source_matches_lts_at_human_input_pause(
    monkeypatch: pytest.MonkeyPatch,
    form: Mock,
    model: Mock,
    style: str,
    expected_signals: list[tuple[str, str]],
    expected_graph_end: type[GraphRunSucceededEvent | GraphRunPartialSucceededEvent],
    expected_queue_end: type[AppQueueEvent],
) -> None:
    graph = _graph_config(
        ("start", "iteration", "outer", "next", "gate"),
        iteration_error_strategy=ErrorStrategy.DEFAULT_VALUE if style == "handled" else None,
    )
    items: list[str] = []
    if style == "handled":
        items = ["one"]
        model.invoke_llm.side_effect = RuntimeError("unavailable")
    elif style == "nested-empty":
        graph["nodes"].extend(
            [
                _node(
                    "loop",
                    "loop",
                    start_node_id="loop-entry",
                    loop_count=1,
                    break_conditions=[],
                    logical_operator="and",
                ),
                _node("loop-entry", "loop-start"),
            ]
        )
        graph["edges"] = [
            edge
            for edge in graph["edges"]
            if (edge["source"], edge["target"]) not in {("start", "iteration"), ("iteration", "outer")}
        ]
        graph["edges"].extend([_edge("start", "loop"), _edge("loop", "outer"), _edge("loop-entry", "iteration")])
    elif style == "join-empty":
        condition = {"variable_selector": ["start", "route"], "comparison_operator": "is", "value": "one"}
        graph["nodes"].extend(
            [
                _node(
                    "branch",
                    "if-else",
                    cases=[{"case_id": "true", "logical_operator": "and", "conditions": [condition]}],
                ),
                _node("left", "template-transform", template="one", variables=[]),
                _node("right", "template-transform", template="two", variables=[]),
            ]
        )
        graph["edges"] = [edge for edge in graph["edges"] if (edge["source"], edge["target"]) != ("start", "iteration")]
        graph["edges"].extend(
            [
                _edge("start", "branch"),
                _edge("branch", "left", "true"),
                _edge("branch", "right", "false"),
                _edge("left", "iteration"),
                _edge("right", "iteration"),
            ]
        )
        monkeypatch.setattr(CodeExecutorJinja2TemplateRenderer, "render_template", Mock(return_value="ok"))

    pool = build_test_variable_pool(node_id="start", inputs={"items": items, "route": "one"})
    pool.add(["sys", "workflow_run_id"], "run")
    pool.add(["sys", "app_id"], "app")
    entity = _generate_entity()
    pause_repo = Mock()
    monkeypatch.setattr(PauseStatePersistenceLayer, "_get_repo", lambda _: pause_repo)
    signals: list[tuple[str, str]] = []

    def run(
        state: GraphRuntimeState, response_filter: ResponseStreamFilter
    ) -> tuple[TerminalGraphEvent, list[AppQueueEvent]]:
        entry = build_test_workflow_entry(graph, state, response_filter)
        entry.graph_engine.layer(
            PauseStatePersistenceLayer(
                session_factory=Mock(),
                generate_entity=entity,
                state_owner_user_id="user",
                response_stream_filter=response_filter,
            )
        )
        queue = WorkflowAppQueueManager(entity.task_id, entity.user_id, entity.invoke_from, AppMode.WORKFLOW)
        runner = WorkflowBasedAppRunner(queue_manager=queue, app_id="app")
        terminal = None
        for event in entry.run():
            if isinstance(event, NodeRunIterationFailedEvent | NodeRunIterationSucceededEvent | NodeRunExceptionEvent):
                signals.append((type(event).__name__, event.node_id))
            runner._handle_event(entry, event)
            terminal = event
        assert isinstance(terminal, GraphRunPausedEvent | GraphRunSucceededEvent | GraphRunPartialSucceededEvent), (
            terminal
        )
        return terminal, [message.event for message in queue.listen()]

    terminal, published = run(GraphRuntimeState(variable_pool=pool, start_at=perf_counter()), ResponseStreamFilter())
    assert isinstance(terminal, GraphRunPausedEvent), terminal
    assert isinstance(published[-1], QueueWorkflowPausedEvent)
    assert "".join(event.text for event in published if isinstance(event, QueueTextChunkEvent)) == "OUT:"
    pause_repo.create_workflow_pause.assert_called_once()
    row = pause_repo.create_workflow_pause.call_args.kwargs
    assert row["pause_reasons"][0].form_id == form.id

    context = WorkflowResumptionContext.loads(row["state"])
    assert context.serialized_response_stream_filter_state is not None
    native = ResponseStreamFilterState.model_validate_json(context.serialized_response_stream_filter_state)
    key = ("llm", "text")
    assert key not in native.closed_streams
    assert all(buffer.selector != key for buffer in native.stream_buffers)

    form.submitted = True
    form.status = HumanInputFormStatus.SUBMITTED
    restored_filter = context.get_response_stream_filter()
    with patch.object(restored_filter, "dumps", wraps=restored_filter.dumps) as snapshot:
        terminal, published = run(
            GraphRuntimeState.from_snapshot(context.serialized_graph_runtime_state), restored_filter
        )
    snapshot.assert_not_called()
    assert isinstance(terminal, expected_graph_end), terminal
    assert isinstance(published[-1], expected_queue_end)
    assert any(isinstance(event, QueueHumanInputFormFilledEvent) for event in published)
    assert [event.text for event in published if isinstance(event, QueueTextChunkEvent)] == []
    assert signals == expected_signals
    if style == "handled":
        model.invoke_llm.assert_called_once()
    else:
        model.invoke_llm.assert_not_called()
