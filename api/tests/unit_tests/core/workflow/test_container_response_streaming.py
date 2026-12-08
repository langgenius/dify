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
from core.workflow.response_stream_filter import DifyResponseStreamFilter
from core.workflow.workflow_entry import WorkflowEntry
from graphon.entities.pause_reason import SchedulingPause
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.filters import ResponseStreamFilter
from graphon.graph import Graph
from graphon.graph_events import (
    GraphEngineEvent,
    GraphRunPausedEvent,
    GraphRunSucceededEvent,
    NodeRunIterationSucceededEvent,
    NodeRunLoopSucceededEvent,
    NodeRunStreamChunkEvent,
    NodeRunSucceededEvent,
)
from graphon.node_events import NodeRunResult, PauseRequestedEvent
from graphon.node_events.node import StreamChunkEvent, StreamCompletedEvent
from graphon.nodes.template_transform.template_transform_node import TemplateTransformNode
from graphon.runtime import GraphRuntimeState
from tests.workflow_test_utils import build_test_graph_init_params, build_test_variable_pool


@pytest.mark.parametrize(
    ("container_type", "collect_summary"),
    [("loop", False), ("iteration", False), ("iteration", True)],
    ids=["loop", "iteration", "iteration-separate-output"],
)
@pytest.mark.parametrize(
    ("outer_reply", "pause_after_round", "legacy_checkpoint"),
    [(False, None, False), (True, None, False), (True, 2, False), (True, 1, True)],
    ids=["inner", "inner-and-outer", "resume-inner-and-outer", "upgrade-while-paused"],
)
def test_container_replies(
    monkeypatch: pytest.MonkeyPatch,
    container_type: str,
    collect_summary: bool,
    outer_reply: bool,
    pause_after_round: int | None,
    legacy_checkpoint: bool,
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
    if collect_summary:
        nodes["loop"]["output_selector"] = ["summary", "output"]
        graph_config["nodes"].append(
            {
                "id": "summary",
                "parentId": "loop",
                "data": {
                    "type": "template-transform",
                    "title": "Summary",
                    "template": "",
                    "variables": [],
                    "iteration_id": "loop",
                    "isInIteration": True,
                },
            }
        )
        graph_config["edges"].append({"source": "answer", "target": "summary"})
    if pause_after_round is not None:
        graph_config["nodes"].append(
            {
                "id": "gate",
                "parentId": "loop",
                "data": {
                    "type": "template-transform",
                    "title": "Pause gate",
                    "template": "",
                    "variables": [],
                    f"{container_type}_id": "loop",
                    "isInIteration" if container_type == "iteration" else "isInLoop": True,
                },
            }
        )
        graph_config["edges"].append({"source": "summary" if collect_summary else "answer", "target": "gate"})
    if outer_reply:
        graph_config["nodes"].append(
            {"id": "outer", "data": {"type": "answer", "title": "Outer answer", "answer": "OUT:{{#llm.text#}}!"}}
        )
        graph_config["edges"].append({"source": "loop", "target": "outer"})

    if legacy_checkpoint:
        graph_config["nodes"].extend(
            [
                {
                    "id": "root_llm",
                    "data": {"type": "template-transform", "title": "Root model", "template": "", "variables": []},
                },
                {
                    "id": "root_answer",
                    "data": {"type": "answer", "title": "Root answer", "answer": "{{#root_llm.text#}}"},
                },
            ]
        )
        graph_config["edges"][0]["target"] = "root_llm"
        graph_config["edges"].extend(
            [{"source": "root_llm", "target": "root_answer"}, {"source": "root_answer", "target": "loop"}]
        )

    completed_rounds = 0
    pause_pending = pause_after_round is not None

    def stream_round(
        node: TemplateTransformNode,
    ) -> Iterator[StreamChunkEvent | StreamCompletedEvent | PauseRequestedEvent]:
        nonlocal completed_rounds, pause_pending
        if node.id == "gate":
            if completed_rounds == pause_after_round and pause_pending:
                pause_pending = False
                yield PauseRequestedEvent(reason=SchedulingPause(message="Before the container completes"))
            else:
                yield StreamCompletedEvent(node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED))
            return
        if node.id == "summary":
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(
                    status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"output": f"summary-{completed_rounds}"}
                )
            )
            return

        if node.id == "root_llm":
            text = "root"
            yield StreamChunkEvent(selector=[node.id, "text"], chunk=text, is_final=True)
        else:
            completed_rounds += 1
            round_number = str(completed_rounds)
            text = f"round-{round_number}"
            yield StreamChunkEvent(selector=[node.id, "text"], chunk="round-")
            yield StreamChunkEvent(selector=[node.id, "text"], chunk=round_number, is_final=True)
        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"text": text})
        )

    monkeypatch.setattr(TemplateTransformNode, "_run", stream_round)

    params = build_test_graph_init_params(graph_config=graph_config)

    def make_entry(state: GraphRuntimeState, response_filter: ResponseStreamFilter) -> WorkflowEntry:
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
            variable_pool=state.variable_pool,
            graph_runtime_state=state,
            response_stream_filter=response_filter,
        )

    variable_pool = build_test_variable_pool(node_id="start", inputs={"items": [1, 2]})
    runtime_state = GraphRuntimeState(variable_pool=variable_pool, start_at=perf_counter())
    response_filter = ResponseStreamFilter() if legacy_checkpoint else DifyResponseStreamFilter()
    published: list[QueueTextChunkEvent] = []

    def record_text(event: AppQueueEvent, _publish_from: PublishFrom) -> None:
        if isinstance(event, QueueTextChunkEvent):
            published.append(event)

    queue_manager = Mock(spec=AppQueueManager)
    queue_manager.publish.side_effect = record_text
    runner = WorkflowBasedAppRunner(queue_manager=queue_manager, app_id="app")
    replies_at_completion = None

    def run(entry: WorkflowEntry) -> GraphEngineEvent | None:
        nonlocal replies_at_completion
        terminal = None
        for event in entry.run():
            terminal = event
            if isinstance(event, NodeRunStreamChunkEvent) or (
                isinstance(event, NodeRunSucceededEvent) and event.node_type == BuiltinNodeTypes.ANSWER
            ):
                runner._handle_event(entry, event)
            if isinstance(event, NodeRunLoopSucceededEvent | NodeRunIterationSucceededEvent):
                replies_at_completion = [chunk.text for chunk in published]
        return terminal

    terminal = run(make_entry(runtime_state, response_filter))
    before_container = ["root"] if legacy_checkpoint else []
    if pause_after_round is not None:
        assert isinstance(terminal, GraphRunPausedEvent), terminal
        assert [chunk.text for chunk in published] == [*before_container, *["round-1", "round-2"][:pause_after_round]]
        runtime_state = GraphRuntimeState.from_snapshot(runtime_state.dumps())
        restored_filter = DifyResponseStreamFilter()
        restored_filter.loads(response_filter.dumps())
        terminal = run(make_entry(runtime_state, restored_filter))

    assert isinstance(terminal, GraphRunSucceededEvent), terminal
    if collect_summary:
        output = runtime_state.variable_pool.get(["loop", "output"])
        assert output is not None
        assert output.to_object() == ["summary-1", "summary-2"]
    assert replies_at_completion == [*before_container, "round-1", "round-2"]
    assert [chunk.text for chunk in published if chunk.from_variable_selector == ["answer", "answer"]] == [
        "round-1",
        "round-2",
    ]
    expected = "".join(before_container) + "round-1round-2" + ("OUT:round-2!" if outer_reply else "")
    assert "".join(chunk.text for chunk in published) == expected
