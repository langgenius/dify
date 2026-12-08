from collections.abc import Callable, Generator, Iterable, Sequence
from threading import Event
from time import perf_counter
from unittest.mock import Mock, patch

import pytest

from core.app.apps.base_app_queue_manager import AppQueueManager
from core.app.apps.workflow_app_runner import WorkflowBasedAppRunner
from core.app.entities.queue_entities import (
    AppQueueEvent,
    QueueNodeExceptionEvent,
    QueueTextChunkEvent,
    QueueWorkflowFailedEvent,
    QueueWorkflowPartialSuccessEvent,
    QueueWorkflowPausedEvent,
    QueueWorkflowSucceededEvent,
)
from core.tools.entities.tool_entities import ToolInvokeMessage
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.node_runtime import DifyToolNodeRuntime
from core.workflow.nodes.agent.plugin_strategy_adapter import (
    PluginAgentStrategyPresentationProvider,
    PluginAgentStrategyResolver,
)
from core.workflow.template_rendering import CodeExecutorJinja2TemplateRenderer
from core.workflow.workflow_entry import WorkflowEntry
from graphon.entities import WorkflowStartReason
from graphon.entities.pause_reason import SchedulingPause
from graphon.enums import ErrorStrategy, WorkflowNodeExecutionStatus
from graphon.filters import GraphEventFilterContext, ResponseStreamFilter, filter_graph_events
from graphon.graph_engine import GraphEngine
from graphon.graph_engine.filters.response_stream import ResponseStreamFilterState
from graphon.graph_events import (
    GraphEngineEvent,
    GraphRunStartedEvent,
    NodeRunExceptionEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
)
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage, PromptMessage
from graphon.model_runtime.entities.model_entities import ModelPropertyKey
from graphon.node_events import NodeRunResult, PauseRequestedEvent
from graphon.nodes.template_transform.template_transform_node import TemplateTransformNode
from graphon.nodes.tool.exc import ToolRuntimeInvocationError
from graphon.nodes.tool.tool_node import ToolNode
from graphon.nodes.tool_runtime_entities import ToolRuntimeMessage
from graphon.runtime import GraphRuntimeState
from libs.datetime_utils import naive_utc_now
from tests.unit_tests.core.workflow.nodes.llm.test_llm_utils import _build_model_instance, _build_model_schema
from tests.workflow_test_utils import build_test_variable_pool, build_test_workflow_entry

type GraphConfig = dict[str, list[dict[str, object]]]


def _node(node_id: str, kind: str, **data: object) -> dict[str, object]:
    return {"id": node_id, "data": {"type": kind, "title": node_id, **data}}


def _edge(source: str, target: str) -> dict[str, object]:
    return {"source": source, "target": target}


def _llm(*, prompt: str = "Reply", **data: object) -> dict[str, object]:
    return _node(
        "producer",
        "llm",
        model={"provider": "provider", "name": "model", "mode": "chat", "completion_params": {}},
        prompt_template=[{"role": "user", "text": prompt}],
        context={"enabled": False, "variable_selector": []},
        **data,
    )


def _tool_node(**data: object) -> dict[str, object]:
    return _node(
        "producer",
        "tool",
        provider_id="provider",
        provider_type="builtin",
        provider_name="provider",
        tool_name="lookup",
        tool_label="lookup",
        tool_configurations={},
        tool_parameters={},
        **data,
    )


def _tool_variable(name: str, value: str, streamed: bool) -> ToolRuntimeMessage:
    return ToolRuntimeMessage(
        type=ToolRuntimeMessage.MessageType.VARIABLE,
        message=ToolRuntimeMessage.VariableMessage(variable_name=name, variable_value=value, stream=streamed),
    )


def _graph(producer: dict[str, object], *, answer: str = "{{#producer.text#}}", **iteration: object) -> GraphConfig:
    return {
        "nodes": [
            _node("start", "start", variables=[]),
            _node("iteration", "iteration", start_node_id="entry", iterator_selector=["start", "items"], **iteration),
            _node("entry", "iteration-start"),
            producer,
            _node("outer", "answer", answer=f"OUT:{answer}!"),
            _node("next", "answer", answer="NEXT"),
        ],
        "edges": [
            _edge("start", "iteration"),
            _edge("entry", "producer"),
            _edge("iteration", "outer"),
            _edge("outer", "next"),
        ],
    }


def _state(items: list[str]) -> GraphRuntimeState:
    pool = build_test_variable_pool(node_id="start", inputs={"items": items})
    return GraphRuntimeState(variable_pool=pool, start_at=perf_counter())


def _run(
    config: GraphConfig,
    state: GraphRuntimeState,
    native: ResponseStreamFilter | None = None,
    *,
    observe: Callable[[WorkflowEntry, GraphEngineEvent], None] | None = None,
) -> list[AppQueueEvent]:
    entry = build_test_workflow_entry(config, state, native)
    queue = Mock(spec=AppQueueManager)
    runner = WorkflowBasedAppRunner(queue_manager=queue, app_id="app")
    for event in entry.run():
        runner._handle_event(entry, event)
        if observe is not None:
            observe(entry, event)
    return [call.args[0] for call in queue.publish.call_args_list]


def _text(events: list[AppQueueEvent]) -> str:
    return "".join(event.text for event in events if isinstance(event, QueueTextChunkEvent))


@pytest.fixture
def model(monkeypatch: pytest.MonkeyPatch) -> Mock:
    schema = _build_model_schema(model_properties={ModelPropertyKey.MODE: "chat"})
    instance = _build_model_instance(model_schema=schema)
    instance.provider = "provider"
    instance.stop = None
    instance.credentials = dict[str, str]()
    instance.model_type_instance = Mock()
    instance.model_type_instance.get_model_schema.return_value = schema
    monkeypatch.setattr(DifyNodeFactory, "_build_model_instance_for_llm_node", Mock(return_value=instance))
    return instance


def _chunk(value: str) -> LLMResultChunk:
    return LLMResultChunk(
        model="model",
        prompt_messages=[],
        delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content=value), usage=LLMUsage.empty_usage()),
    )


def _tokens(value: str, *, fail: bool = False) -> Generator[LLMResultChunk]:
    yield _chunk(value)
    if fail:
        raise RuntimeError("provider disconnected")


@pytest.mark.parametrize(("stream", "expected"), [(True, "first"), (False, "")], ids=["streaming", "blocking"])
def test_outer_answer_reads_single_round_model_field_with_separate_aggregate(
    model: Mock, monkeypatch: pytest.MonkeyPatch, stream: bool, expected: str
) -> None:
    # Graphon 0.7's blocking result carries the text at node completion and emits an empty closing chunk.
    model.invoke_llm.return_value = (
        _tokens("first")
        if stream
        else LLMResult(model="model", message=AssistantPromptMessage(content="first"), usage=LLMUsage.empty_usage())
    )
    monkeypatch.setattr(CodeExecutorJinja2TemplateRenderer, "render_template", Mock(return_value="derived"))
    graph = _graph(_llm(), output_selector=["summary", "output"])
    graph["nodes"].append(_node("summary", "template-transform", template="derive", variables=[]))
    graph["edges"].append(_edge("producer", "summary"))
    state = _state(["first"])

    events = _run(graph, state)

    assert isinstance(events[-1], QueueWorkflowSucceededEvent)
    assert model.invoke_llm.call_count == 1
    aggregate = state.variable_pool.get(["iteration", "output"])
    assert aggregate is not None
    assert aggregate.to_object() == ["derived"]
    assert _text(events) == f"OUT:{expected}!NEXT"


@pytest.mark.parametrize(("stream", "expected"), [(True, "Tokyo"), (False, "")], ids=["streamed", "unstreamed"])
def test_pure_loop_tool_preserves_streamed_and_empty_final_city(
    monkeypatch: pytest.MonkeyPatch, stream: bool, expected: str
) -> None:
    runtime = Mock(spec=DifyToolNodeRuntime)
    runtime.get_runtime_parameters.return_value = ()
    runtime.get_usage.return_value = LLMUsage.empty_usage()

    def messages(**_: object) -> Generator[ToolRuntimeMessage]:
        if stream:
            yield _tool_variable("city", "Tokyo", True)
        yield _tool_variable("city", "stored", False)

    runtime.invoke.side_effect = messages
    monkeypatch.setattr("core.workflow.node_factory.DifyToolNodeRuntime", Mock(return_value=runtime))
    graph: GraphConfig = {
        "nodes": [
            _node("start", "start", variables=[]),
            _node("loop", "loop", start_node_id="entry", loop_count=1, break_conditions=[], logical_operator="and"),
            _node("entry", "loop-start"),
            _tool_node(),
            _node("outer", "answer", answer="OUT:{{#producer.city#}}!"),
            _node("next", "answer", answer="NEXT"),
        ],
        "edges": [
            _edge("start", "loop"),
            _edge("entry", "producer"),
            _edge("loop", "outer"),
            _edge("outer", "next"),
        ],
    }
    state = _state([])

    events = _run(graph, state)

    assert isinstance(events[-1], QueueWorkflowSucceededEvent)
    assert runtime.invoke.call_count == 1
    assert _text(events) == f"OUT:{expected}!NEXT"
    stored = state.variable_pool.get(["producer", "city"])
    assert stored is not None
    assert stored.to_object() == "stored"


@pytest.mark.parametrize(("stream", "expected"), [(True, "Tokyo"), (False, "")], ids=["streamed", "unstreamed"])
def test_iteration_tool_preserves_text_and_named_variable_stream(
    monkeypatch: pytest.MonkeyPatch, stream: bool, expected: str
) -> None:
    runtime = Mock(spec=DifyToolNodeRuntime)
    runtime.get_runtime_parameters.return_value = ()
    runtime.get_usage.return_value = LLMUsage.empty_usage()
    runtime.invoke.return_value = iter(
        [
            ToolRuntimeMessage(
                type=ToolRuntimeMessage.MessageType.TEXT, message=ToolRuntimeMessage.TextMessage(text="tool")
            ),
            _tool_variable("city", "Tokyo", stream),
            _tool_variable("city", "stored value", False),
        ]
    )
    monkeypatch.setattr("core.workflow.node_factory.DifyToolNodeRuntime", Mock(return_value=runtime))
    graph = _graph(_tool_node(), answer="{{#producer.text#}}/{{#producer.city#}}", output_selector=["producer", "city"])
    state = _state(["item"])

    events = _run(graph, state)

    assert isinstance(events[-1], QueueWorkflowSucceededEvent)
    aggregate = state.variable_pool.get(["iteration", "output"])
    assert aggregate is not None
    assert aggregate.to_object() == ["stored value"]
    assert _text(events) == f"OUT:tool/{expected}!NEXT"


@pytest.mark.parametrize("container", ["loop", "iteration"])
@pytest.mark.parametrize("stream", [True, False], ids=["streamed", "unstreamed"])
def test_waiting_answer_uses_named_tool_streams_across_shared_containers(
    monkeypatch: pytest.MonkeyPatch, container: str, stream: bool
) -> None:
    # Let the consumer finish reading the two streams before the worker publishes its stored values.
    consumed = Event()
    engine_run = GraphEngine.run
    final_chunks = ToolNode._emit_final_stream_events

    def notify_consumer(engine: GraphEngine) -> Generator[GraphEngineEvent]:
        for event in engine_run(engine):
            yield event
            if (
                isinstance(event, NodeRunStreamChunkEvent)
                and tuple(event.selector) == ("producer", "zz")
                and event.is_final
            ):
                consumed.set()

    def finish_after_read[T](events: Iterable[T]) -> Generator[T]:
        yield from events
        assert consumed.wait(10), "the tool's closing chunk was not consumed"

    monkeypatch.setattr(GraphEngine, "run", notify_consumer)
    monkeypatch.setattr(
        ToolNode, "_emit_final_stream_events", lambda node, state: finish_after_read(final_chunks(node, state))
    )
    runtime = Mock(spec=DifyToolNodeRuntime)
    runtime.get_runtime_parameters.return_value = ()
    runtime.get_usage.return_value = LLMUsage.empty_usage()
    runtime.invoke.return_value = iter(
        [
            _tool_variable("aa", "A", stream),
            _tool_variable("zz", "Z", stream),
            _tool_variable("aa", "stored A", False),
            _tool_variable("zz", "stored Z", False),
        ]
    )
    monkeypatch.setattr("core.workflow.node_factory.DifyToolNodeRuntime", Mock(return_value=runtime))
    # The Answer waits for zz first, while the two tool fields complete in aa, zz order.
    graph = _graph(_tool_node(), answer="{{#producer.zz#}}|{{#producer.aa#}}", output_selector=["producer", "zz"])
    condition = {"variable_selector": ["start", "route"], "comparison_operator": "is", "value": "iteration"}
    graph["nodes"].extend(
        [
            _node("loop", "loop", start_node_id="entry", loop_count=1, break_conditions=[], logical_operator="and"),
            _node(
                "route", "if-else", cases=[{"case_id": "true", "logical_operator": "and", "conditions": [condition]}]
            ),
        ]
    )
    graph["edges"] = [
        _edge("start", "outer"),
        _edge("outer", "next"),
        _edge("next", "route"),
        {**_edge("route", "iteration"), "sourceHandle": "true"},
        {**_edge("route", "loop"), "sourceHandle": "false"},
        _edge("entry", "producer"),
    ]
    state = _state(["item"])
    state.variable_pool.add(["start", "route"], container)

    events = _run(graph, state)

    assert isinstance(events[-1], QueueWorkflowSucceededEvent)
    assert _text(events) == ("OUT:Z|A!NEXT" if stream else "OUT:|!NEXT")
    stored = state.variable_pool.get(["iteration", "output"] if container == "iteration" else ["producer", "zz"])
    assert stored is not None
    assert stored.to_object() == (["stored Z"] if container == "iteration" else "stored Z")


@pytest.mark.parametrize(("field", "expected"), [("text", "AGENT"), ("city", "Tokyo")])
def test_legacy_agent_streams_text_and_named_variable_to_outer_answer(
    monkeypatch: pytest.MonkeyPatch, field: str, expected: str
) -> None:
    strategy = Mock()
    strategy.get_parameters.return_value = ()

    def messages(**_: object) -> Generator[ToolInvokeMessage]:
        yield ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.TEXT,
            message=ToolInvokeMessage.TextMessage(text="AGENT"),
        )
        yield ToolInvokeMessage(
            type=ToolInvokeMessage.MessageType.VARIABLE,
            message=ToolInvokeMessage.VariableMessage(variable_name="city", variable_value="Tokyo", stream=True),
        )

    strategy.invoke.side_effect = messages
    monkeypatch.setattr(PluginAgentStrategyResolver, "resolve", Mock(return_value=strategy))
    monkeypatch.setattr(PluginAgentStrategyPresentationProvider, "get_icon", Mock(return_value=None))
    producer = _node(
        "producer",
        "agent",
        version="1",
        agent_strategy_provider_name="test",
        agent_strategy_name="test",
    )
    graph = _graph(producer, answer=f"{{{{#producer.{field}#}}}}", output_selector=["producer", field])
    state = _state(["one"])
    seen: list[tuple[str, object, object]] = []

    def observe(entry: WorkflowEntry, event: GraphEngineEvent) -> None:
        if isinstance(event, NodeRunSucceededEvent) and event.node_id == "producer":
            node_type_name = type(entry.graph_engine.graph.nodes["producer"]).__name__
            seen.append(
                (node_type_name, event.node_run_result.outputs.get("text"), event.node_run_result.outputs.get("city"))
            )

    events = _run(graph, state, observe=observe)

    assert isinstance(events[-1], QueueWorkflowSucceededEvent)
    assert strategy.invoke.call_count == 1
    assert seen == [("AgentNode", "AGENT", "Tokyo")]
    assert _text(events) == f"OUT:{expected}!NEXT"
    aggregate = state.variable_pool.get(["iteration", "output"])
    assert aggregate is not None
    assert aggregate.to_object() == [expected]


@pytest.mark.parametrize("container", ["loop", "iteration"])
def test_shared_field_between_root_and_inner_answers_succeeds_in_single_round(model: Mock, container: str) -> None:
    model.invoke_llm.return_value = _tokens("shared")
    if container == "loop":
        container_node = _node(
            "container",
            "loop",
            start_node_id="entry",
            loop_count=1,
            break_conditions=[],
            logical_operator="and",
        )
        scope_data: dict[str, object] = {"loop_id": "container", "isInLoop": True}
        entry_node = _node("entry", "loop-start", **scope_data)
        state = _state([])
    else:
        container_node = _node(
            "container",
            "iteration",
            start_node_id="entry",
            iterator_selector=["start", "items"],
            output_selector=["producer", "text"],
        )
        scope_data = {"iteration_id": "container", "isInIteration": True}
        entry_node = _node("entry", "iteration-start", **scope_data)
        state = _state(["one"])

    graph: GraphConfig = {
        "nodes": [
            _node("start", "start", variables=[]),
            container_node,
            entry_node,
            _llm(),
            _node("inner", "answer", answer="IN:{{#producer.text#}}", **scope_data),
            _node("outer", "answer", answer="OUT:{{#producer.text#}}!"),
            _node("next", "answer", answer="NEXT"),
        ],
        "edges": [
            _edge("start", "container"),
            _edge("entry", "producer"),
            _edge("producer", "inner"),
            _edge("container", "outer"),
            _edge("outer", "next"),
        ],
    }
    native = ResponseStreamFilter()
    with patch.object(native, "dumps", wraps=native.dumps) as snapshot:
        events = _run(graph, state, native)

    snapshot.assert_not_called()
    assert isinstance(events[-1], QueueWorkflowSucceededEvent)
    model.invoke_llm.assert_called_once()
    text_events = [event for event in events if isinstance(event, QueueTextChunkEvent)]
    assert [event.text for event in text_events if event.from_variable_selector == ["inner", "answer"]] == ["IN:shared"]
    assert "".join(event.text for event in text_events if event.from_variable_selector != ["inner", "answer"]) == (
        "OUT:shared!NEXT"
    )
    assert _text(events) == "IN:sharedOUT:shared!NEXT"
    saved = ResponseStreamFilterState.model_validate_json(native.dumps())
    assert ("producer", "text") in saved.closed_streams
    buffer = next(buf for buf in saved.stream_buffers if buf.selector == ("producer", "text"))
    assert [(ev.chunk, ev.is_final) for ev in buffer.events] == [("shared", False), ("", True)]


@pytest.mark.parametrize("route", ["root", "loop"])
@pytest.mark.parametrize("strategy", [ErrorStrategy.DEFAULT_VALUE, ErrorStrategy.FAIL_BRANCH])
def test_error_strategy_outputs_reach_outer_answer_without_pool_shadowing(
    monkeypatch: pytest.MonkeyPatch, route: str, strategy: ErrorStrategy
) -> None:
    runtime = Mock(spec=DifyToolNodeRuntime)
    runtime.get_runtime_parameters.return_value = ()
    runtime.get_usage.return_value = LLMUsage.empty_usage()
    runtime.invoke.side_effect = ToolRuntimeInvocationError("tool offline")
    monkeypatch.setattr("core.workflow.node_factory.DifyToolNodeRuntime", Mock(return_value=runtime))

    tool_data: dict[str, object] = {"error_strategy": strategy}
    selectors = ["error_message", "error_type"]
    if strategy == ErrorStrategy.DEFAULT_VALUE:
        tool_data["default_value"] = [{"key": "city", "type": "string", "value": "FALLBACK"}]
        selectors.insert(0, "city")

    answer = "|".join(f"{{{{#producer.{field}#}}}}" for field in selectors)
    graph = _graph(_tool_node(**tool_data), answer=answer, output_selector=["producer", "text"])
    graph["edges"].remove(_edge("iteration", "outer"))
    if route == "root":
        graph["edges"].extend(
            [
                _edge("iteration", "entry"),
                {
                    **_edge("producer", "outer"),
                    "sourceHandle": "fail-branch" if strategy == ErrorStrategy.FAIL_BRANCH else "source",
                },
            ]
        )
    else:
        graph["nodes"].append(
            _node("loop", "loop", start_node_id="entry", loop_count=1, break_conditions=[], logical_operator="and")
        )
        graph["edges"].extend([_edge("iteration", "loop"), _edge("loop", "outer")])

    state = _state([])
    exceptions: list[tuple[str | None, dict[str, object]]] = []

    def observe(_entry: WorkflowEntry, event: GraphEngineEvent) -> None:
        if isinstance(event, NodeRunExceptionEvent) and event.node_id == "producer":
            exceptions.append((event.in_loop_id, dict(event.node_run_result.outputs)))

    events = _run(graph, state, observe=observe)

    error_message = "Failed to invoke tool: tool offline"
    error_type = "ToolRuntimeInvocationError"
    expected_outputs: dict[str, object] = {"error_message": error_message, "error_type": error_type}
    if strategy == ErrorStrategy.DEFAULT_VALUE:
        expected_outputs["city"] = "FALLBACK"

    assert runtime.invoke.call_count == 1
    assert isinstance(events[-1], QueueWorkflowPartialSuccessEvent)
    assert any(isinstance(event, QueueNodeExceptionEvent) and event.node_id == "producer" for event in events)
    assert exceptions == [("loop" if route == "loop" else None, expected_outputs)]
    pool = {
        field: value.to_object() if (value := state.variable_pool.get(("producer", field))) is not None else None
        for field in selectors
    }
    assert pool == expected_outputs
    expected_text = (
        f"OUT:FALLBACK|{error_message}|{error_type}!NEXT"
        if strategy == ErrorStrategy.DEFAULT_VALUE
        else f"OUT:{error_message}|{error_type}!NEXT"
    )
    assert _text(events) == expected_text


def test_root_end_streams_nested_source_before_reporting_structured_outputs(model: Mock) -> None:
    model.invoke_llm.return_value = _tokens("nested")
    graph = _graph(_llm(), output_selector=["inner", "output"])
    graph["nodes"] = [node for node in graph["nodes"] if node["id"] not in {"outer", "next"}]
    graph["nodes"].extend(
        [
            _node(
                "inner",
                "iteration",
                start_node_id="child",
                iterator_selector=["start", "items"],
                output_selector=["producer", "text"],
            ),
            _node("child", "iteration-start"),
            _node("end", "end", outputs=[{"variable": "value", "value_selector": ["producer", "text"]}]),
        ]
    )
    graph["edges"] = [
        _edge("start", "iteration"),
        _edge("entry", "inner"),
        _edge("child", "producer"),
        _edge("iteration", "end"),
    ]

    events = _run(graph, _state(["item"]))

    terminal = events[-1]
    assert isinstance(terminal, QueueWorkflowSucceededEvent)
    assert terminal.outputs == {"value": None}
    assert _text(events) == "nested"


@pytest.mark.parametrize("skipped", ["entry", "loop"], ids=["root-producer-skipped", "root-loop-skipped"])
def test_only_iteration_executes_shared_source(model: Mock, skipped: str) -> None:
    model.invoke_llm.return_value = _tokens("child")
    graph = _graph(_llm(), output_selector=["producer", "text"])
    condition = {"variable_selector": ["start", "route"], "comparison_operator": "is", "value": "child"}
    graph["nodes"].append(
        _node("route", "if-else", cases=[{"case_id": "true", "logical_operator": "and", "conditions": [condition]}])
    )
    if skipped == "loop":
        graph["nodes"].append(
            _node("loop", "loop", start_node_id="entry", loop_count=1, break_conditions=[], logical_operator="and")
        )
    graph["edges"].remove(_edge("start", "iteration"))
    graph["edges"].extend(
        [
            _edge("start", "route"),
            {**_edge("route", "iteration"), "sourceHandle": "true"},
            {**_edge("route", skipped), "sourceHandle": "false"},
        ]
    )

    state = _state(["item"])
    state.variable_pool.add(["start", "route"], "child")
    events = _run(graph, state)

    model.invoke_llm.assert_called_once()
    assert isinstance(events[-1], QueueWorkflowSucceededEvent)
    # Graphon skips a segment before reading its buffer if the root producer itself was skipped.
    assert _text(events) == ("OUT:!NEXT" if skipped == "entry" else "OUT:child!NEXT")


@pytest.mark.parametrize("retry", [False, True], ids=["fail-branch", "successful-retry"])
def test_root_keeps_text_already_streamed_before_failure(
    model: Mock, monkeypatch: pytest.MonkeyPatch, retry: bool
) -> None:
    model.invoke_llm.side_effect = [_tokens("prefix", fail=True), _tokens("ok")]
    graph = _graph(
        _llm(
            error_strategy=ErrorStrategy.FAIL_BRANCH,
            retry_config={"retry_enabled": retry, "max_retries": 1, "retry_interval": 0},
        ),
        output_selector=["producer", "text"],
    )
    graph["nodes"].append(_node("gate", "template-transform", template="", variables=[]))
    graph["edges"].remove(_edge("iteration", "outer"))
    graph["edges"].extend(
        [
            _edge("iteration", "entry"),
            {**_edge("producer", "outer"), "sourceHandle": "source" if retry else "fail-branch"},
            _edge("next", "gate"),
        ]
    )
    monkeypatch.setattr(
        TemplateTransformNode,
        "_run",
        lambda _: iter([PauseRequestedEvent(reason=SchedulingPause(message="before completion"))]),
    )
    events = _run(graph, _state([]))

    assert isinstance(events[-1], QueueWorkflowPausedEvent)
    assert model.invoke_llm.call_count == (2 if retry else 1)
    assert _text(events) == ("OUT:prefixok!NEXT" if retry else "OUT:prefix")


@pytest.mark.usefixtures("model")
def test_restored_open_root_stream_ignores_concurrent_child_result(monkeypatch: pytest.MonkeyPatch) -> None:
    graph = _graph(_llm(), output_selector=["producer", "text"])
    graph["edges"].append(_edge("start", "producer"))
    selector = ("producer", "text")
    native = ResponseStreamFilter()
    entry = build_test_workflow_entry(graph, _state(["item"]), native)
    root = NodeRunStreamChunkEvent(id="root-run", node_id="producer", node_type="llm", selector=selector, chunk="root-")
    list(
        filter_graph_events(
            [GraphRunStartedEvent(), root],
            context=GraphEventFilterContext.from_engine(entry.graph_engine),
            filters=[native],
        )
    )

    restored = ResponseStreamFilter()
    restored.loads(native.dumps())
    entry = build_test_workflow_entry(graph, _state(["item"]), restored)
    child = NodeRunSucceededEvent(
        id="child-run",
        node_id="producer",
        node_type="llm",
        in_iteration_id="iteration",
        start_at=naive_utc_now(),
        node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"text": "child"}),
    )
    resumed = [
        GraphRunStartedEvent(reason=WorkflowStartReason.RESUMPTION),
        child,
        root.model_copy(update={"chunk": "tail", "is_final": True}),
    ]
    monkeypatch.setattr(entry.graph_engine, "run", lambda: iter(resumed))
    with patch.object(restored, "dumps", wraps=restored.dumps) as snapshot:
        assert child in list(entry.run())
    snapshot.assert_not_called()

    saved = ResponseStreamFilterState.model_validate_json(restored.dumps())
    buffer = next(buffer for buffer in saved.stream_buffers if buffer.selector == selector)
    assert [event.chunk for event in buffer.events] == ["root-", "tail"]
    assert selector in saved.closed_streams


@pytest.mark.parametrize(
    ("early", "fail", "expected_terminal", "expected_text", "expected_trace"),
    [
        pytest.param(
            False,
            False,
            QueueWorkflowFailedEvent,
            "",
            [("A1", False), ("B1", False), ("B2", False), ("", True), ("A2", False)],
            id="interleaved-after-iteration",
        ),
        pytest.param(
            True,
            False,
            QueueWorkflowFailedEvent,
            "OUT:A1B1B2!NEXT",
            [("A1", False), ("B1", False), ("B2", False), ("", True), ("A2", False)],
            id="interleaved-before-iteration",
        ),
        pytest.param(
            False,
            True,
            QueueWorkflowPartialSuccessEvent,
            "OUT:BAD-B1B2!NEXT",
            [("BAD-", False), ("B1", False), ("B2", False), ("", True)],
            id="failed-first-writer-after-iteration",
        ),
        pytest.param(
            True,
            True,
            QueueWorkflowPartialSuccessEvent,
            "OUT:BAD-B1B2!NEXT",
            [("BAD-", False), ("B1", False), ("B2", False), ("", True)],
            id="failed-first-writer-before-iteration",
        ),
    ],
)
def test_parallel_shared_source_interleaving_and_failed_first_writer(
    model: Mock,
    monkeypatch: pytest.MonkeyPatch,
    early: bool,
    fail: bool,
    expected_terminal: type[AppQueueEvent],
    expected_text: str,
    expected_trace: list[tuple[str, bool]],
) -> None:
    first_chunk = "BAD-" if fail else "A1"
    first_seen = Event()
    b_succeeded = Event()
    trace: list[tuple[str, bool]] = []

    def invoke(prompt_messages: Sequence[PromptMessage], **_: object) -> Generator[LLMResultChunk]:
        item = prompt_messages[-1].content
        assert isinstance(item, str)
        if item == "A":
            yield _chunk(first_chunk)
            assert b_succeeded.wait(10), "parallel peer did not finish successfully"
            if fail:
                raise RuntimeError("provider disconnected")
            yield _chunk("A2")
            return
        assert item == "B"
        assert first_seen.wait(10), "first parallel chunk did not reach the response filter"
        yield _chunk("B1")
        yield _chunk("B2")

    model.invoke_llm.side_effect = invoke
    producer = _llm(prompt="{{#iteration.item#}}")
    graph = _graph(
        producer,
        output_selector=["producer", "text"],
        is_parallel=True,
        parallel_nums=2,
        error_handle_mode="continue-on-error",
    )
    if early:
        graph["edges"] = [
            _edge("start", "outer"),
            _edge("outer", "next"),
            _edge("next", "iteration"),
            _edge("entry", "producer"),
        ]

    entry = build_test_workflow_entry(graph, _state(["A", "B"]))
    original_run = entry.graph_engine.run

    def traced_run() -> Generator[GraphEngineEvent]:
        try:
            for event in original_run():
                if isinstance(event, NodeRunStreamChunkEvent) and tuple(event.selector) == ("producer", "text"):
                    trace.append((event.chunk, event.is_final))
                yield event
                if isinstance(event, NodeRunStreamChunkEvent) and event.chunk == first_chunk:
                    first_seen.set()
                if isinstance(event, NodeRunSucceededEvent) and event.node_id == "producer":
                    if (event.node_run_result.outputs or {}).get("text") == "B1B2":
                        b_succeeded.set()
        finally:
            first_seen.set()
            b_succeeded.set()

    monkeypatch.setattr(entry.graph_engine, "run", traced_run)
    queue = Mock(spec=AppQueueManager)
    runner = WorkflowBasedAppRunner(queue_manager=queue, app_id="app")
    for event in entry.run():
        runner._handle_event(entry, event)
    events: list[AppQueueEvent] = [call.args[0] for call in queue.publish.call_args_list]

    terminal = events[-1]
    assert isinstance(terminal, expected_terminal)
    if isinstance(terminal, QueueWorkflowFailedEvent):
        assert "already closed" in terminal.error.lower()
    assert trace == expected_trace
    assert _text(events) == expected_text
