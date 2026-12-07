from collections.abc import Iterator
from pathlib import Path
from threading import Event
from time import perf_counter
from typing import Any

import pytest
import yaml

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.workflow_entry import WorkflowEntry
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.graph import Graph
from graphon.graph_events import (
    GraphRunSucceededEvent,
    NodeRunReasoningChunkEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
)
from graphon.node_events import NodeRunResult
from graphon.node_events.node import StreamChunkEvent, StreamCompletedEvent, StreamReasoningEvent
from graphon.nodes.template_transform.template_transform_node import TemplateTransformNode
from graphon.runtime import GraphRuntimeState
from tests.workflow_test_utils import build_test_graph_init_params, build_test_variable_pool


def _container_entry(
    container_type: str,
    *,
    child_answer: str,
    root_answer: str = "after",
    body_nodes: dict[str, dict[str, Any]],
    body_edges: list[dict[str, str]],
    inputs: dict[str, Any],
    container_options: dict[str, Any] | None = None,
) -> WorkflowEntry:
    container_data: dict[str, object] = {"type": container_type, "start_node_id": "body_start"}
    if container_type == "loop":
        container_data.update(loop_count=2, break_conditions=[], logical_operator="and")
    else:
        container_data.update(iterator_selector=["start", "items"], output_selector=["model", "output"])
    if container_options:
        container_data.update(container_options)

    graph_config = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "variables": []}},
            {"id": "container", "data": container_data},
            {"id": "body_start", "data": {"type": f"{container_type}-start"}, "parentId": "container"},
            *(
                {"id": node_id, "data": {**data, f"{container_type}_id": "container"}, "parentId": "container"}
                for node_id, data in body_nodes.items()
            ),
            {
                "id": "nested_answer",
                "data": {
                    "type": "answer",
                    "answer": child_answer,
                    f"{container_type}_id": "container",
                },
                "parentId": "container",
            },
            {"id": "root_answer", "data": {"type": "answer", "answer": root_answer}},
        ],
        "edges": [
            {"source": "start", "target": "container"},
            {"source": "container", "target": "root_answer"},
            *body_edges,
        ],
    }
    return _workflow_entry(graph_config, inputs=inputs)


def _build_entry(container_type: str) -> WorkflowEntry:
    return _container_entry(
        container_type,
        child_answer="[{{#model.output#}}]",
        body_nodes={"model": {"type": "template-transform", "template": "", "variables": []}},
        body_edges=[{"source": "body_start", "target": "model"}, {"source": "model", "target": "nested_answer"}],
        inputs={"items": [1, 2]},
    )


def _workflow_entry(graph_config: dict[str, Any], *, inputs: dict[str, Any]) -> WorkflowEntry:
    variable_pool = build_test_variable_pool(node_id="start", inputs=inputs)
    runtime_state = GraphRuntimeState(variable_pool=variable_pool, start_at=perf_counter())
    graph_init_params = build_test_graph_init_params(graph_config=graph_config)
    graph = Graph.init(
        graph_config=graph_config,
        node_factory=DifyNodeFactory(graph_init_params=graph_init_params, graph_runtime_state=runtime_state),
        root_node_id="start",
    )
    return WorkflowEntry(
        tenant_id="tenant",
        app_id="app",
        workflow_id=graph_init_params.workflow_id,
        graph_config=graph_config,
        graph=graph,
        user_id="user",
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        call_depth=0,
        variable_pool=variable_pool,
        graph_runtime_state=runtime_state,
    )


@pytest.mark.parametrize("container_type", ["loop", "iteration"])
def test_each_container_reply_streams_before_its_source_finishes(
    container_type: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    completion_allowed = {"round 1": Event(), "round 2": Event()}
    rounds = iter(completion_allowed)

    def stream_output(
        node: TemplateTransformNode,
    ) -> Iterator[StreamChunkEvent | StreamReasoningEvent | StreamCompletedEvent]:
        text = next(rounds)
        yield StreamChunkEvent(selector=[node.id, "unused"], chunk="unreferenced", is_final=True)
        yield StreamReasoningEvent(selector=[node.id, "reasoning_content"], chunk="hidden reasoning", is_final=True)
        yield StreamChunkEvent(selector=[node.id, "output"], chunk=text)
        assert completion_allowed[text].wait(timeout=5), f"{text} did not stream before source completion"
        yield StreamChunkEvent(selector=[node.id, "output"], chunk="", is_final=True)
        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                outputs={"output": text},
            )
        )

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_output)

    answer_chunks = []
    terminal_event = None
    for event in _build_entry(container_type).run():
        terminal_event = event
        assert not isinstance(event, NodeRunReasoningChunkEvent)
        if isinstance(event, NodeRunStreamChunkEvent) and event.chunk:
            answer_chunks.append(event.chunk)
            if gate := completion_allowed.get(event.chunk):
                gate.set()

    assert isinstance(terminal_event, GraphRunSucceededEvent), terminal_event
    assert "".join(answer_chunks) == "[round 1][round 2]after"


def test_two_loop_rounds_can_reply_using_the_same_text_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    fixture = Path(__file__).parents[3] / "fixtures/workflow/loop_streaming_inner_answer.yml"
    graph = yaml.safe_load(fixture.read_text(encoding="utf-8"))["workflow"]["graph"]

    # Use a local streaming source for the fixture's llm.text without provider credentials.
    source = next(node for node in graph["nodes"] if node["id"] == "llm")
    source["data"].update(type="template-transform", template="", variables=[])

    def reply_ok(node: TemplateTransformNode) -> Iterator[StreamChunkEvent | StreamCompletedEvent]:
        yield StreamChunkEvent(selector=[node.id, "text"], chunk="O")
        yield StreamChunkEvent(selector=[node.id, "text"], chunk="K", is_final=True)
        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"text": "OK"})
        )

    monkeypatch.setattr(TemplateTransformNode, "_run", reply_ok)
    events = list(_workflow_entry(graph, inputs={}).run())

    assert isinstance(events[-1], GraphRunSucceededEvent), events[-1]
    assert "".join(event.chunk for event in events if isinstance(event, NodeRunStreamChunkEvent)) == "OKOK"


def _assert_replies(entry: WorkflowEntry, expected_answers: list[str]) -> None:
    events = list(entry.run())
    assert isinstance(events[-1], GraphRunSucceededEvent), events[-1]
    answers = [
        event.node_run_result.outputs["answer"]
        for event in events
        if isinstance(event, NodeRunSucceededEvent) and event.node_type == "answer"
    ]
    assert answers == expected_answers
    text = "".join(event.chunk for event in events if isinstance(event, NodeRunStreamChunkEvent))
    assert text == "".join(expected_answers)


def test_iteration_answer_reads_current_index_and_item() -> None:
    entry = _container_entry(
        "iteration",
        child_answer="{{#container.index#}}={{#container.item#}};",
        root_answer="done",
        body_nodes={},
        body_edges=[{"source": "body_start", "target": "nested_answer"}],
        inputs={"items": ["one", "two"]},
        container_options={"output_selector": ["nested_answer", "answer"]},
    )
    _assert_replies(entry, ["0=one;", "1=two;", "done"])


def test_iteration_streams_only_the_selected_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    emitted = []

    def stream_item(node: TemplateTransformNode) -> Iterator[StreamChunkEvent | StreamCompletedEvent]:
        item = node.graph_runtime_state.variable_pool.get(["container", "item"])
        assert item is not None
        assert isinstance(item.value, str)
        emitted.append(item.value)
        yield StreamChunkEvent(selector=[node.id, "output"], chunk=item.value, is_final=True)
        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"output": item.value})
        )

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_item)
    entry = _container_entry(
        "iteration",
        child_answer="[{{#model.output#}}]",
        body_nodes={
            "model": {"type": "template-transform", "template": "", "variables": []},
            "branch": {
                "type": "if-else",
                "cases": [
                    {
                        "case_id": "show",
                        "logical_operator": "and",
                        "conditions": [
                            {"variable_selector": ["container", "item"], "comparison_operator": "is", "value": "show"}
                        ],
                    }
                ],
            },
        },
        body_edges=[
            {"source": "body_start", "target": "model"},
            {"source": "model", "target": "branch"},
            {"source": "branch", "sourceHandle": "show", "target": "nested_answer"},
        ],
        inputs={"items": ["hide", "show", "hide"]},
    )
    _assert_replies(entry, ["[show]", "after"])
    assert emitted == ["hide", "show", "hide"]


def test_loop_answer_reads_counter_updated_by_assigner() -> None:
    entry = _container_entry(
        "loop",
        child_answer="{{#container.counter#}};",
        body_nodes={
            "increment": {
                "type": "assigner",
                "version": "2",
                "items": [
                    {
                        "variable_selector": ["container", "counter"],
                        "input_type": "constant",
                        "operation": "+=",
                        "value": 1,
                    }
                ],
            }
        },
        body_edges=[
            {"source": "body_start", "target": "increment"},
            {"source": "increment", "target": "nested_answer"},
        ],
        inputs={},
        container_options={
            "loop_variables": [{"label": "counter", "var_type": "number", "value_type": "constant", "value": 0}]
        },
    )
    _assert_replies(entry, ["1;", "2;", "after"])
