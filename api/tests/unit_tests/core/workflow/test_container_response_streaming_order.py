from threading import Event
from time import perf_counter
from typing import Any, Literal

import pytest

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.workflow_entry import WorkflowEntry
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.graph import Graph
from graphon.graph_events import (
    GraphRunSucceededEvent,
    NodeRunLoopSucceededEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
)
from graphon.node_events import NodeRunResult
from graphon.node_events.node import StreamChunkEvent, StreamCompletedEvent
from graphon.nodes.template_transform.template_transform_node import TemplateTransformNode
from graphon.runtime import GraphRuntimeState
from tests.workflow_test_utils import build_test_graph_init_params, build_test_variable_pool


def _make_entry(
    parent_template: str,
    *,
    parent_path: Literal[
        "following", "parallel", "bypass", "with_disconnected_branch", "conditional_sibling", "exclusive_branches"
    ] = "following",
    child_template: str = "child",
    gate_before_iteration: bool = False,
    items: tuple[int, ...] = (1,),
) -> WorkflowEntry:
    nodes: list[dict[str, Any]] = [
        {"id": "start", "data": {"type": "start", "variables": []}},
        {
            "id": "iteration",
            "data": {
                "type": "iteration",
                "start_node_id": "body",
                "iterator_selector": ["start", "items"],
                "output_selector": ["child_source", "output"],
            },
        },
        {"id": "body", "parentId": "iteration", "data": {"type": "iteration-start"}},
        {
            "id": "child_source",
            "parentId": "iteration",
            "data": {"type": "template-transform", "iteration_id": "iteration", "template": "", "variables": []},
        },
        {
            "id": "child_answer",
            "parentId": "iteration",
            "data": {"type": "answer", "iteration_id": "iteration", "answer": child_template},
        },
        {"id": "root_answer", "data": {"type": "answer", "answer": parent_template}},
    ]
    edges = [("start", "iteration"), ("body", "child_source"), ("child_source", "child_answer")]
    if parent_path in {"parallel", "bypass"}:
        nodes.append({"id": "root_source", "data": {"type": "template-transform", "template": "", "variables": []}})
        edges.extend([("start", "root_source"), ("root_source", "root_answer")])
    if parent_path != "parallel":
        edges.append(("iteration", "root_answer"))
    if parent_path == "with_disconnected_branch":
        nodes.extend(
            [
                {"id": "prefix", "data": {"type": "answer", "answer": "first,"}},
                {"id": "other_start", "data": {"type": "start", "variables": []}},
                {"id": "other_answer", "data": {"type": "answer", "answer": "{{#child_source.output#}}"}},
            ]
        )
        edges.remove(("start", "iteration"))
        edges.extend([("start", "prefix"), ("prefix", "iteration"), ("other_start", "other_answer")])
    if parent_path in {"conditional_sibling", "exclusive_branches"}:
        nodes.extend(
            [
                {"id": "decision", "data": {"type": "template-transform", "variables": [], "template": ""}},
                {
                    "id": "branch",
                    "data": {
                        "type": "if-else",
                        "cases": [
                            {
                                "case_id": "show",
                                "logical_operator": "and",
                                "conditions": [
                                    {
                                        "variable_selector": ["decision", "output"],
                                        "comparison_operator": "is",
                                        "value": "show",
                                    }
                                ],
                            }
                        ],
                    },
                },
                {"id": "sibling_answer", "data": {"type": "answer", "answer": "sibling"}},
            ]
        )
        edges.extend([("start", "decision"), ("decision", "branch")])
        if parent_path == "exclusive_branches" or gate_before_iteration:
            edges.remove(("start", "iteration"))
        if gate_before_iteration:
            nodes.append({"id": "gate", "data": {"type": "template-transform", "variables": [], "template": ""}})
            edges.extend([("start", "gate"), ("gate", "iteration")])
    graph_config = {"nodes": nodes, "edges": [{"source": source, "target": target} for source, target in edges]}
    if parent_path in {"conditional_sibling", "exclusive_branches"}:
        graph_config["edges"].append({"source": "branch", "sourceHandle": "show", "target": "sibling_answer"})

    if parent_path == "exclusive_branches":
        graph_config["edges"].append({"source": "branch", "sourceHandle": "false", "target": "iteration"})
    return _entry_from_config(graph_config, items)


def _entry_from_config(graph_config: dict[str, Any], items: tuple[int, ...] = ()) -> WorkflowEntry:
    pool = build_test_variable_pool(node_id="start", inputs={"items": list(items)})
    state = GraphRuntimeState(variable_pool=pool, start_at=perf_counter())
    params = build_test_graph_init_params(graph_config=graph_config)
    graph = Graph.init(
        graph_config=graph_config,
        node_factory=DifyNodeFactory(graph_init_params=params, graph_runtime_state=state),
        root_node_id="start",
    )
    return WorkflowEntry(
        tenant_id="tenant",
        app_id="app",
        workflow_id=params.workflow_id,
        graph_config=graph_config,
        graph=graph,
        user_id="user",
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        call_depth=0,
        variable_pool=pool,
        graph_runtime_state=state,
    )


def _complete(text: str) -> StreamCompletedEvent:
    return StreamCompletedEvent(
        node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"output": text}),
    )


def test_parent_retains_legacy_cross_scope_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    def stream_child(node: TemplateTransformNode):
        yield StreamChunkEvent(selector=[node.id, "output"], chunk="value", is_final=True)
        yield _complete("value")

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_child)
    events = list(_make_entry("OUT:{{#child_source.output#}}!").run())
    assert isinstance(events[-1], GraphRunSucceededEvent)
    assert "".join(event.chunk for event in events if isinstance(event, NodeRunStreamChunkEvent)) == "OUT:value!"


def test_root_reply_retains_raw_stream_from_iteration_nested_in_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    graph = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "variables": []}},
            {
                "id": "loop",
                "data": {
                    "type": "loop",
                    "start_node_id": "loop_start",
                    "loop_count": 1,
                    "break_conditions": [],
                    "logical_operator": "and",
                },
            },
            {"id": "loop_start", "parentId": "loop", "data": {"type": "loop-start", "loop_id": "loop"}},
            {
                "id": "iteration",
                "parentId": "loop",
                "data": {
                    "type": "iteration",
                    "loop_id": "loop",
                    "start_node_id": "iteration_start",
                    "iterator_selector": ["start", "items"],
                    "output_selector": ["source", "output"],
                },
            },
            {
                "id": "iteration_start",
                "parentId": "iteration",
                "data": {"type": "iteration-start", "iteration_id": "iteration"},
            },
            {
                "id": "source",
                "parentId": "iteration",
                "data": {"type": "template-transform", "iteration_id": "iteration", "variables": [], "template": ""},
            },
            {"id": "loop_answer", "parentId": "loop", "data": {"type": "answer", "loop_id": "loop", "answer": "A"}},
            {"id": "root_answer", "data": {"type": "answer", "answer": "OUT[{{#source.output#}}]END"}},
        ],
        "edges": [
            {"source": "start", "target": "loop"},
            {"source": "loop", "target": "root_answer"},
            {"source": "loop_start", "target": "iteration"},
            {"source": "iteration", "target": "loop_answer"},
            {"source": "iteration_start", "target": "source"},
        ],
    }

    def stream_source(node: TemplateTransformNode):
        yield StreamChunkEvent(selector=[node.id, "output"], chunk="VALUE", is_final=True)
        yield _complete("VALUE")

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_source)
    events = list(_entry_from_config(graph, items=(1,)).run())
    assert isinstance(events[-1], GraphRunSucceededEvent), events[-1]
    assert "".join(event.chunk for event in events if isinstance(event, NodeRunStreamChunkEvent)) == "OUT[VALUE]END"


@pytest.mark.parametrize("path", ["parallel", "bypass"])
def test_parallel_child_does_not_split_root_reply(
    monkeypatch: pytest.MonkeyPatch, path: Literal["parallel", "bypass"]
) -> None:
    parent_started = Event()
    child_finished = Event()

    def stream_node(node: TemplateTransformNode):
        if node.id == "root_source":
            yield StreamChunkEvent(selector=[node.id, "output"], chunk="A")
            assert child_finished.wait(5)
            yield StreamChunkEvent(selector=[node.id, "output"], chunk="B", is_final=True)
            yield _complete("AB")
        else:
            assert parent_started.wait(5)
            yield _complete("value")

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_node)
    chunks = []
    terminal = None
    for event in _make_entry("<{{#root_source.output#}}>", parent_path=path).run():
        terminal = event
        if isinstance(event, NodeRunStreamChunkEvent):
            chunks.append(event.chunk)
            if event.chunk == "A":
                parent_started.set()
        elif isinstance(event, NodeRunSucceededEvent) and event.node_id == "child_answer":
            child_finished.set()
    assert isinstance(terminal, GraphRunSucceededEvent)
    assert "".join(chunks) == "<AB>"


def test_ordered_child_reply_ignores_disconnected_consumer(monkeypatch: pytest.MonkeyPatch) -> None:
    def stream_child(node: TemplateTransformNode):
        yield StreamChunkEvent(selector=[node.id, "output"], chunk="hidden", is_final=True)
        yield _complete("hidden")

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_child)
    events = list(_make_entry(",last", parent_path="with_disconnected_branch").run())
    assert isinstance(events[-1], GraphRunSucceededEvent)
    assert "".join(event.chunk for event in events if isinstance(event, NodeRunStreamChunkEvent)) == "first,child,last"


def test_sibling_branch_finishing_does_not_change_reply_ownership_mid_iteration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first_round_started = Event()
    sibling_resolved = Event()

    def stream_node(node: TemplateTransformNode):
        if node.id == "decision":
            assert first_round_started.wait(5)
            yield _complete("hide")
        else:
            first_round_started.set()
            assert sibling_resolved.wait(5)
            yield _complete("value")

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_node)
    chunks = []
    terminal = None
    for event in _make_entry("after", parent_path="conditional_sibling", items=(1, 2)).run():
        terminal = event
        if isinstance(event, NodeRunStreamChunkEvent):
            chunks.append(event.chunk)
        elif isinstance(event, NodeRunSucceededEvent) and event.node_id == "branch":
            sibling_resolved.set()
    assert isinstance(terminal, GraphRunSucceededEvent)
    assert "".join(chunks) == "after"


@pytest.mark.parametrize("branch_first", [True, False], ids=["sibling-finishes-first", "body-starts-first"])
def test_sibling_schedule_does_not_change_child_reply(monkeypatch: pytest.MonkeyPatch, branch_first: bool) -> None:
    branch_finished = Event()
    body_started = Event()

    def stream_node(node: TemplateTransformNode):
        if node.id == "gate":
            if branch_first:
                assert branch_finished.wait(5)
            yield _complete("go")
        elif node.id == "decision":
            if not branch_first:
                assert body_started.wait(5)
            yield _complete("hide")
        else:
            body_started.set()
            assert branch_finished.wait(5)
            yield StreamChunkEvent(selector=[node.id, "output"], chunk="X", is_final=True)
            yield _complete("X")

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_node)
    entry = _make_entry(
        "after",
        parent_path="conditional_sibling",
        gate_before_iteration=True,
        child_template="[{{#child_source.output#}}]",
    )
    events = []
    for event in entry.run():
        events.append(event)
        if isinstance(event, NodeRunSucceededEvent) and event.node_id == "branch":
            branch_finished.set()
    assert isinstance(events[-1], GraphRunSucceededEvent), events[-1]
    assert "".join(event.chunk for event in events if isinstance(event, NodeRunStreamChunkEvent)) == "after"


def test_mutually_exclusive_root_reply_does_not_block_child_streaming(monkeypatch: pytest.MonkeyPatch) -> None:
    def stream_node(node: TemplateTransformNode):
        if node.id == "decision":
            yield _complete("hide")
        else:
            yield StreamChunkEvent(selector=[node.id, "output"], chunk="X", is_final=True)
            yield _complete("X")

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_node)
    entry = _make_entry(
        "after", parent_path="exclusive_branches", child_template="[{{#child_source.output#}}]", items=(1, 2)
    )
    events = list(entry.run())
    assert isinstance(events[-1], GraphRunSucceededEvent), events[-1]
    assert "".join(event.chunk for event in events if isinstance(event, NodeRunStreamChunkEvent)) == "[X][X]after"


def test_root_reply_behind_joined_branch_waits_for_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    graph = {
        "nodes": [
            {"id": "start", "data": {"type": "start", "variables": []}},
            {
                "id": "loop",
                "data": {
                    "type": "loop",
                    "start_node_id": "body",
                    "loop_count": 2,
                    "break_conditions": [],
                    "logical_operator": "and",
                },
            },
            {"id": "body", "parentId": "loop", "data": {"type": "loop-start"}},
            {
                "id": "child_source",
                "parentId": "loop",
                "data": {
                    "type": "template-transform",
                    "loop_id": "loop",
                    "template": "",
                    "variables": [],
                },
            },
            {
                "id": "child_answer",
                "parentId": "loop",
                "data": {
                    "type": "answer",
                    "loop_id": "loop",
                    "answer": "[{{#child_source.output#}}]",
                },
            },
            {"id": "aux", "data": {"type": "template-transform", "template": "", "variables": []}},
            {"id": "join", "data": {"type": "if-else", "cases": []}},
            {"id": "root_answer", "data": {"type": "answer", "answer": "after"}},
        ],
        "edges": [
            {"source": "start", "target": "loop"},
            {"source": "start", "target": "aux"},
            {"source": "body", "target": "child_source"},
            {"source": "child_source", "target": "child_answer"},
            {"source": "loop", "target": "join"},
            {"source": "aux", "target": "join"},
            {"source": "join", "sourceHandle": "false", "target": "root_answer"},
        ],
    }

    def stream_node(node: TemplateTransformNode):
        if node.id == "child_source":
            yield StreamChunkEvent(selector=[node.id, "output"], chunk="X", is_final=True)
        yield _complete("X")

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_node)
    events = list(_entry_from_config(graph).run())
    assert isinstance(events[-1], GraphRunSucceededEvent), events[-1]
    assert "".join(event.chunk for event in events if isinstance(event, NodeRunStreamChunkEvent)) == "[X][X]after"

    loop_done = next(i for i, event in enumerate(events) if isinstance(event, NodeRunLoopSucceededEvent))
    assert [
        event.chunk for event in events[:loop_done] if isinstance(event, NodeRunStreamChunkEvent) and event.chunk == "X"
    ] == ["X", "X"]
    assert [
        event.chunk for event in events[loop_done:] if isinstance(event, NodeRunStreamChunkEvent) and event.chunk
    ] == ["after"]
