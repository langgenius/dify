"""Regression tests for reconverging branch workflows in Dify's ResponseStreamFilter boundary.

Covers:
1. High-stage reconverging IfElse diamond graphs (2**N paths) execute and stream through
   ``iter_dify_graph_engine_events`` without exponential initialization or snapshot blowup.
2. Pausing and resuming midway through a reconverging diamond workflow persists compact
   version 2.0 ``taken_edges`` checkpoints and streams downstream Answer nodes on resume.
3. Resuming from a legacy version 1.0 ``ResponseStreamFilter`` snapshot with residual
   ``paths_map`` conditions remains backward-compatible across ``iter_dify_graph_engine_events``.
"""

from __future__ import annotations

import json
from datetime import timedelta
from unittest.mock import MagicMock

import pytest

from core.app.entities.app_invoke_entities import InvokeFrom, UserFrom
from core.repositories.human_input_repository import (
    HumanInputFormEntity,
    HumanInputFormRecipientEntity,
    HumanInputFormRepository,
)
from core.workflow.nodes.human_input.callback import DifyHITLCallback
from core.workflow.nodes.human_input.entities import HumanInputNodeData, UserActionConfig
from core.workflow.nodes.human_input.enums import HumanInputFormStatus
from core.workflow.system_variables import build_system_variables
from core.workflow.workflow_entry import iter_dify_graph_engine_events
from graphon.entities import GraphInitParams
from graphon.filters import ResponseStreamFilter
from graphon.graph import Graph
from graphon.graph_engine import GraphEngine, GraphEngineConfig
from graphon.graph_engine.command_channels import InMemoryChannel
from graphon.graph_events import GraphRunPausedEvent, GraphRunSucceededEvent, NodeRunStreamChunkEvent
from graphon.nodes.answer.answer_node import AnswerNode
from graphon.nodes.answer.entities import AnswerNodeData
from graphon.nodes.human_input.entities import HumanInputNodeData as GraphonHumanInputNodeData
from graphon.nodes.human_input.human_input_node import HumanInputNode
from graphon.nodes.if_else.entities import IfElseNodeData
from graphon.nodes.if_else.if_else_node import IfElseNode
from graphon.nodes.start.entities import StartNodeData
from graphon.nodes.start.start_node import StartNode
from graphon.runtime import GraphRuntimeState, VariablePool
from graphon.utils.condition.entities import Condition
from libs.datetime_utils import naive_utc_now
from tests.workflow_test_utils import build_test_graph_init_params


def _build_runtime_state(execution_id: str = "wf-exec-diamond") -> GraphRuntimeState:
    variable_pool = VariablePool.from_bootstrap(
        system_variables=build_system_variables(
            workflow_execution_id=execution_id,
            app_id="app",
            workflow_id="wf",
            user_id="user",
        ),
        user_inputs={},
        conversation_variables=[],
    )
    variable_pool.add(("start", "flag"), "yes")
    return GraphRuntimeState(variable_pool=variable_pool, start_at=0.0)


def _mock_repo_paused() -> HumanInputFormRepository:
    repo = MagicMock(spec=HumanInputFormRepository)
    form = MagicMock(spec=HumanInputFormEntity)
    form.id = "form-diamond"
    form.submission_token = "token-diamond"
    form.recipients = list[HumanInputFormRecipientEntity]()
    form.rendered_content = "rendered"
    form.submitted = False
    repo.create_form.return_value = form
    repo.get_form.return_value = None
    return repo


def _mock_repo_resumed(action_id: str = "continue") -> HumanInputFormRepository:
    repo = MagicMock(spec=HumanInputFormRepository)
    form = MagicMock(spec=HumanInputFormEntity)
    form.id = "form-diamond"
    form.submission_token = "token-diamond"
    form.recipients = list[HumanInputFormRecipientEntity]()
    form.rendered_content = "rendered"
    form.submitted = True
    form.selected_action_id = action_id
    form.submitted_data = dict[str, object]()
    form.status = HumanInputFormStatus.WAITING
    form.expiration_time = naive_utc_now() + timedelta(hours=1)
    repo.get_form.return_value = form
    return repo


def _make_if_else_node(
    *,
    node_id: str,
    runtime_state: GraphRuntimeState,
    params: GraphInitParams,
) -> IfElseNode:
    return IfElseNode(
        node_id=node_id,
        data=IfElseNodeData(
            title=node_id,
            cases=[
                IfElseNodeData.Case(
                    case_id="true",
                    logical_operator="and",
                    conditions=[
                        Condition(
                            variable_selector=["start", "flag"],
                            comparison_operator="is",
                            value="yes",
                        )
                    ],
                )
            ],
        ),
        graph_init_params=params,
        graph_runtime_state=runtime_state,
    )


def _build_diamond_graph(
    *,
    stages: int,
    runtime_state: GraphRuntimeState,
    pause_after_stage: int | None = None,
    form_repository: HumanInputFormRepository | None = None,
) -> Graph:
    params = build_test_graph_init_params(
        workflow_id="wf",
        graph_config={"nodes": [], "edges": []},
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
    )
    builder = Graph.new().add_root(
        StartNode(
            node_id="start",
            data=StartNodeData(title="start", variables=[]),
            graph_init_params=params,
            graph_runtime_state=runtime_state,
        )
    )

    prev_id = "start"
    prev_is_branch = False
    for index in range(stages):
        gate_id = f"gate_{index}"
        gate = _make_if_else_node(node_id=gate_id, runtime_state=runtime_state, params=params)
        if prev_is_branch:
            builder.add_node(gate, from_node_id=prev_id, source_handle="true")
            builder.connect(tail=prev_id, head=gate_id, source_handle="false")
        elif prev_id == "human_input":
            builder.add_node(gate, from_node_id=prev_id, source_handle="continue")
        else:
            builder.add_node(gate, from_node_id=prev_id)

        prev_id = gate_id
        prev_is_branch = True

        if pause_after_stage is not None and index + 1 == pause_after_stage:
            assert form_repository is not None
            human_data = HumanInputNodeData(
                title="human",
                form_content="Awaiting approval",
                inputs=[],
                user_actions=[UserActionConfig(id="continue", title="Continue")],
            )
            human_node = HumanInputNode(
                node_id="human_input",
                data=GraphonHumanInputNodeData.model_validate(human_data.model_dump()),
                graph_init_params=params,
                graph_runtime_state=runtime_state,
                hitl_callback=DifyHITLCallback(form_repository=form_repository, node_data=human_data),
            )
            builder.add_node(human_node, from_node_id=prev_id, source_handle="true")
            builder.connect(tail=prev_id, head="human_input", source_handle="false")
            prev_id = "human_input"
            prev_is_branch = False

    answer = AnswerNode(
        node_id="answer",
        data=AnswerNodeData(title="answer", answer="diamond-ok"),
        graph_init_params=params,
        graph_runtime_state=runtime_state,
    )
    if prev_is_branch:
        builder.add_node(answer, from_node_id=prev_id, source_handle="true")
        builder.connect(tail=prev_id, head="answer", source_handle="false")
    else:
        builder.add_node(answer, from_node_id=prev_id, source_handle="continue")

    return builder.build()


@pytest.mark.parametrize("stages", [12, 24])
def test_reconverging_if_else_diamond_streams_without_exponential_init(stages: int) -> None:
    """2**stages reconverging paths must initialize and execute in bounded linear work."""
    runtime_state = _build_runtime_state(execution_id=f"wf-exec-diamond-{stages}")
    graph = _build_diamond_graph(stages=stages, runtime_state=runtime_state)
    response_filter = ResponseStreamFilter()
    engine = GraphEngine(
        workflow_id="wf",
        graph=graph,
        graph_runtime_state=runtime_state,
        command_channel=InMemoryChannel(),
        config=GraphEngineConfig(),
    )

    events = list(iter_dify_graph_engine_events(engine, response_filter))

    assert any(isinstance(e, GraphRunSucceededEvent) for e in events)
    chunks = [e for e in events if isinstance(e, NodeRunStreamChunkEvent)]
    assert "".join(e.chunk for e in chunks) == "diamond-ok"

    snapshot = response_filter.dumps()
    assert len(snapshot) <= 1024 * (len(graph.nodes) + len(graph.edges))
    payload = json.loads(snapshot)
    assert payload["version"] == "2.0"
    assert payload["paths_map"] == {}
    assert len(payload["taken_edges"]) == stages + 1


def test_reconverging_if_else_diamond_pause_and_resume_with_v2_snapshot() -> None:
    """Pausing midway through a 24-stage reconverging diamond preserves bounded v2.0 state."""
    stages = 24
    pause_after_stage = 12

    runtime_state_1 = _build_runtime_state(execution_id="wf-exec-diamond-pause")
    graph_1 = _build_diamond_graph(
        stages=stages,
        runtime_state=runtime_state_1,
        pause_after_stage=pause_after_stage,
        form_repository=_mock_repo_paused(),
    )
    engine_1 = GraphEngine(
        workflow_id="wf",
        graph=graph_1,
        graph_runtime_state=runtime_state_1,
        command_channel=InMemoryChannel(),
        config=GraphEngineConfig(),
    )
    filter_1 = ResponseStreamFilter()
    phase1_events = list(iter_dify_graph_engine_events(engine_1, filter_1))

    assert any(isinstance(e, GraphRunPausedEvent) for e in phase1_events)
    assert not any(isinstance(e, NodeRunStreamChunkEvent) for e in phase1_events)

    filter_snapshot = filter_1.dumps()
    assert len(filter_snapshot) <= 1024 * (len(graph_1.nodes) + len(graph_1.edges))
    payload = json.loads(filter_snapshot)
    assert payload["version"] == "2.0"
    assert payload["paths_map"] == {}
    assert len(payload["taken_edges"]) == pause_after_stage + 1

    runtime_state_2 = GraphRuntimeState.from_snapshot(runtime_state_1.dumps())
    graph_2 = _build_diamond_graph(
        stages=stages,
        runtime_state=runtime_state_2,
        pause_after_stage=pause_after_stage,
        form_repository=_mock_repo_resumed(action_id="continue"),
    )
    engine_2 = GraphEngine(
        workflow_id="wf",
        graph=graph_2,
        graph_runtime_state=runtime_state_2,
        command_channel=InMemoryChannel(),
        config=GraphEngineConfig(),
    )
    filter_2 = ResponseStreamFilter()
    filter_2.loads(filter_snapshot)

    phase2_events = list(iter_dify_graph_engine_events(engine_2, filter_2))

    assert any(isinstance(e, GraphRunSucceededEvent) for e in phase2_events)
    chunks = [e for e in phase2_events if isinstance(e, NodeRunStreamChunkEvent)]
    assert "".join(e.chunk for e in chunks) == "diamond-ok"


def test_legacy_v1_snapshot_resumes_through_dify_event_stream() -> None:
    """A pre-upgrade version 1.0 snapshot with residual paths_map resumes cleanly on 0.7.0.post2."""
    runtime_state_1 = _build_runtime_state(execution_id="wf-exec-legacy-v1")
    graph_1 = _build_diamond_graph(
        stages=1,
        runtime_state=runtime_state_1,
        pause_after_stage=1,
        form_repository=_mock_repo_paused(),
    )
    engine_1 = GraphEngine(
        workflow_id="wf",
        graph=graph_1,
        graph_runtime_state=runtime_state_1,
        command_channel=InMemoryChannel(),
        config=GraphEngineConfig(),
    )
    filter_1 = ResponseStreamFilter()
    phase1_events = list(iter_dify_graph_engine_events(engine_1, filter_1))
    assert any(isinstance(e, GraphRunPausedEvent) for e in phase1_events)

    # Identify the remaining post-pause blocking edge from human_input -> answer.
    remaining_edges = [
        edge.id for edge in graph_1.edges.values() if edge.tail == "human_input" and edge.head == "answer"
    ]
    assert len(remaining_edges) == 1

    # Craft a v1.0 snapshot matching graphon 0.7.0 / 0.7.0.post1 (no taken_edges field).
    v2_payload = json.loads(filter_1.dumps())
    legacy_v1_snapshot = json.dumps(
        {
            "type": "ResponseStreamFilter",
            "version": "1.0",
            "response_nodes": v2_payload["response_nodes"],
            "active_session": v2_payload["active_session"],
            "waiting_sessions": v2_payload["waiting_sessions"],
            "pending_sessions": v2_payload["pending_sessions"],
            "node_execution_ids": v2_payload["node_execution_ids"],
            "paths_map": {"answer": [remaining_edges]},
            "stream_buffers": v2_payload["stream_buffers"],
            "stream_positions": v2_payload["stream_positions"],
            "closed_streams": v2_payload["closed_streams"],
        }
    )

    runtime_state_2 = GraphRuntimeState.from_snapshot(runtime_state_1.dumps())
    graph_2 = _build_diamond_graph(
        stages=1,
        runtime_state=runtime_state_2,
        pause_after_stage=1,
        form_repository=_mock_repo_resumed(action_id="continue"),
    )
    engine_2 = GraphEngine(
        workflow_id="wf",
        graph=graph_2,
        graph_runtime_state=runtime_state_2,
        command_channel=InMemoryChannel(),
        config=GraphEngineConfig(),
    )
    filter_2 = ResponseStreamFilter()
    filter_2.loads(legacy_v1_snapshot)

    phase2_events = list(iter_dify_graph_engine_events(engine_2, filter_2))

    assert any(isinstance(e, GraphRunSucceededEvent) for e in phase2_events)
    chunks = [e for e in phase2_events if isinstance(e, NodeRunStreamChunkEvent)]
    assert "".join(e.chunk for e in chunks) == "diamond-ok"
