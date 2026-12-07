from collections.abc import Iterator
from pathlib import Path
from time import perf_counter
from unittest.mock import Mock

import pytest
import yaml

from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.workflow_app_runner import WorkflowBasedAppRunner
from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.app.entities.queue_entities import AppQueueEvent, QueueTextChunkEvent
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.workflow_entry import WorkflowEntry
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.graph import Graph
from graphon.graph_events import (
    GraphRunSucceededEvent,
    NodeRunIterationSucceededEvent,
    NodeRunLoopSucceededEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
)
from graphon.node_events import NodeRunResult
from graphon.node_events.node import StreamChunkEvent, StreamCompletedEvent
from graphon.nodes.template_transform.template_transform_node import TemplateTransformNode
from graphon.runtime import GraphRuntimeState
from tests.workflow_test_utils import build_test_graph_init_params, build_test_variable_pool


@pytest.mark.parametrize(
    ("container_type", "outer_reply", "expected"),
    [
        ("loop", False, "OKOK"),
        ("iteration", False, "OKOK"),
        ("loop", True, "OKOUT:OK"),
    ],
)
def test_container_replies(
    monkeypatch: pytest.MonkeyPatch, container_type: str, outer_reply: bool, expected: str
) -> None:
    fixture = Path(__file__).parents[3] / "fixtures/workflow/loop_streaming_inner_answer.yml"
    graph_config = yaml.safe_load(fixture.read_text(encoding="utf-8"))["workflow"]["graph"]
    nodes = {node["id"]: node["data"] for node in graph_config["nodes"]}
    # Keep the same text selector as the model without requiring a provider.
    nodes["llm"].update(type="template-transform", template="", variables=[])
    if container_type == "iteration":
        nodes["loop"].update(type="iteration", iterator_selector=["start", "items"], output_selector=["llm", "text"])
        nodes["loopstart"]["type"] = "iteration-start"
        for node_id in ("llm", "answer"):
            nodes[node_id].update(iteration_id="loop", isInIteration=True)
            nodes[node_id].pop("loop_id")
            nodes[node_id].pop("isInLoop")
    if outer_reply:
        nodes["loop"]["loop_count"] = 1
        graph_config["nodes"].append(
            {"id": "outer", "data": {"type": "answer", "title": "Outer answer", "answer": "OUT:{{#llm.text#}}"}}
        )
        graph_config["edges"].append({"source": "loop", "target": "outer"})

    def reply_ok(node: TemplateTransformNode) -> Iterator[StreamChunkEvent | StreamCompletedEvent]:
        yield StreamChunkEvent(selector=[node.id, "text"], chunk="O")
        yield StreamChunkEvent(selector=[node.id, "text"], chunk="K", is_final=True)
        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"text": "OK"})
        )

    monkeypatch.setattr(TemplateTransformNode, "_run", reply_ok)

    variable_pool = build_test_variable_pool(node_id="start", inputs={"items": [1, 2]})
    runtime_state = GraphRuntimeState(variable_pool=variable_pool, start_at=perf_counter())
    params = build_test_graph_init_params(graph_config=graph_config)
    graph = Graph.init(
        graph_config=graph_config,
        node_factory=DifyNodeFactory(graph_init_params=params, graph_runtime_state=runtime_state),
        root_node_id="start",
    )
    entry = WorkflowEntry(
        tenant_id="tenant",
        app_id="app",
        workflow_id=params.workflow_id,
        graph_config=graph_config,
        graph=graph,
        user_id="user",
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        call_depth=0,
        variable_pool=variable_pool,
        graph_runtime_state=runtime_state,
    )
    published: list[QueueTextChunkEvent] = []

    def record_text(event: AppQueueEvent, _publish_from: PublishFrom) -> None:
        if isinstance(event, QueueTextChunkEvent):
            published.append(event)

    queue_manager = Mock(spec=AppQueueManager)
    queue_manager.publish.side_effect = record_text
    runner = WorkflowBasedAppRunner(queue_manager=queue_manager, app_id="app")
    terminal = None
    for event in entry.run():
        terminal = event
        if isinstance(event, NodeRunStreamChunkEvent) or (
            isinstance(event, NodeRunSucceededEvent) and event.node_type == BuiltinNodeTypes.ANSWER
        ):
            runner._handle_event(entry, event)
        if not outer_reply and isinstance(event, NodeRunLoopSucceededEvent | NodeRunIterationSucceededEvent):
            assert [chunk.text for chunk in published] == ["OK", "OK"]

    assert isinstance(terminal, GraphRunSucceededEvent), terminal
    assert "".join(chunk.text for chunk in published) == expected
