from collections.abc import Generator
from typing import Any

import pytest
from sqlalchemy.orm import Session

from core.tools.entities.tool_entities import ToolInvokeMessage
from core.workflow.nodes.agent.message_transformer import AgentMessageTransformer
from core.workflow.workflow_entry import iter_dify_graph_engine_events
from graphon.engine import Engine
from graphon.engine.command import InMemoryChannel
from graphon.engine_events import EngineEvent, GraphRunSucceededEvent, NodeRunStreamChunkEvent, NodeRunSucceededEvent
from graphon.enums import BuiltinNodeTypes
from graphon.node_events import NodeEventPayload
from tests.helpers.workflow.mock_nodes import MockAgentNode
from tests.helpers.workflow.table_runner import TableTestRunner

_AGENT_ID = "agent"
_LOOP_ID = "loop"
_IN_LOOP_ANSWER_ID = "answer-in-loop"
_OUTER_ANSWER_ID = "answer"

_NODE_TYPES = {
    "start": "start",
    _AGENT_ID: "agent",
    _LOOP_ID: "loop",
    "loop-start": "loop-start",
    _IN_LOOP_ANSWER_ID: "answer",
    _OUTER_ANSWER_ID: "answer",
}


def _agent_node(node_id: str, *, parent_id: str | None = None) -> dict[str, Any]:
    node: dict[str, Any] = {
        "id": node_id,
        "data": {
            "type": "agent",
            "version": "1",
            "title": "Agent",
            "agent_strategy_provider_name": "mock-provider",
            "agent_strategy_name": "mock-strategy",
            "agent_strategy_label": "Mock",
        },
    }
    if parent_id is not None:
        node["parentId"] = parent_id
        node["data"].update({"isInLoop": True, "loop_id": parent_id})
    return node


def _edge(source: str, target: str, *, loop_id: str | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {
        "sourceType": _NODE_TYPES[source],
        "targetType": _NODE_TYPES[target],
        "isInLoop": loop_id is not None,
        "isInIteration": False,
    }
    if loop_id is not None:
        data["loop_id"] = loop_id
    return {
        "id": f"{source}-{target}",
        "source": source,
        "sourceHandle": "source",
        "target": target,
        "targetHandle": "target",
        "type": "custom",
        "data": data,
    }


def _root_graph_config() -> dict[str, Any]:
    return {
        "edges": [
            _edge("start", _AGENT_ID),
            _edge(_AGENT_ID, _OUTER_ANSWER_ID),
        ],
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "Start", "variables": []}},
            _agent_node(_AGENT_ID),
            {
                "id": _OUTER_ANSWER_ID,
                "data": {
                    "type": "answer",
                    "title": "Answer",
                    "answer": "HEAD{{#agent.result#}}TAIL",
                    "variables": [],
                },
            },
        ],
    }


def _loop_graph_config() -> dict[str, Any]:
    return {
        "edges": [
            _edge("start", _LOOP_ID),
            {
                "id": "loop-start-agent",
                "source": "loop-start",
                "sourceHandle": "source",
                "target": _AGENT_ID,
                "targetHandle": "target",
                "type": "custom",
                "data": {
                    "sourceType": "loop-start",
                    "targetType": "agent",
                    "isInLoop": True,
                    "loop_id": _LOOP_ID,
                    "isInIteration": False,
                },
            },
            _edge(_AGENT_ID, _IN_LOOP_ANSWER_ID, loop_id=_LOOP_ID),
            _edge(_LOOP_ID, _OUTER_ANSWER_ID),
        ],
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "Start", "variables": []}},
            {
                "id": _LOOP_ID,
                "data": {
                    "type": "loop",
                    "title": "Loop",
                    "loop_count": 1,
                    "break_conditions": [],
                    "loop_variables": [],
                    "start_node_id": "loop-start",
                    "error_handle_mode": "terminated",
                    "logical_operator": "and",
                },
            },
            {
                "id": "loop-start",
                "parentId": _LOOP_ID,
                "data": {"type": "loop-start", "title": "", "isInLoop": True, "loop_id": _LOOP_ID},
            },
            _agent_node(_AGENT_ID, parent_id=_LOOP_ID),
            {
                "id": _IN_LOOP_ANSWER_ID,
                "parentId": _LOOP_ID,
                "data": {
                    "type": "answer",
                    "title": "Answer",
                    "answer": "HEAD{{#agent.result#}}TAIL",
                    "isInLoop": True,
                    "loop_id": _LOOP_ID,
                    "variables": [],
                },
            },
            {
                "id": _OUTER_ANSWER_ID,
                "data": {"type": "answer", "title": "Outer answer", "answer": "{{#sys.query#}}", "variables": []},
            },
        ],
    }


def _variable_message(name: str, value: object, *, stream: bool = False) -> ToolInvokeMessage:
    return ToolInvokeMessage(
        type=ToolInvokeMessage.MessageType.VARIABLE,
        message=ToolInvokeMessage.VariableMessage(variable_name=name, variable_value=value, stream=stream),
    )


def _plugin_message_stream() -> Generator[ToolInvokeMessage]:
    # The strategy returns its custom output once, without streaming it.
    yield _variable_message("result", "FINAL")


def _unused_session_factory() -> Session:
    raise AssertionError("variable messages must not open a database session")


def _run_with_real_transformer(self: MockAgentNode) -> Generator[NodeEventPayload]:
    transformer = AgentMessageTransformer(_unused_session_factory)
    yield from transformer.transform(
        messages=_plugin_message_stream(),
        tool_info={},
        parameters_for_log={},
        user_id="user-id",
        tenant_id="tenant-id",
        conversation_id=None,
        node_type=BuiltinNodeTypes.AGENT,
        node_id=self._node_id,
        node_execution_id=self.execution_id,
    )


def _run_workflow(
    monkeypatch: pytest.MonkeyPatch,
    graph_config: dict[str, Any],
) -> list[EngineEvent]:
    monkeypatch.setattr(MockAgentNode, "_run", _run_with_real_transformer)
    graph, graph_runtime_state = TableTestRunner().workflow_runner.create_graph_from_fixture(
        fixture_data={"workflow": {"graph": graph_config}},
        query="hello",
        use_mock_factory=True,
    )
    engine = Engine(
        graph=graph,
        runtime_state=graph_runtime_state,
        command_channel=InMemoryChannel(),
    )
    return list(iter_dify_graph_engine_events(engine))


def _streamed_reply(events: list[EngineEvent], answer_node_id: str) -> str:
    """Concatenate the answer's text segments and the variable chunks the response stream substitutes."""
    return "".join(
        event.chunk
        for event in events
        if isinstance(event, NodeRunStreamChunkEvent)
        and event.selector in ([answer_node_id, "answer"], [_AGENT_ID, "result"])
    )


def _agent_variable_stream(events: list[EngineEvent]) -> list[NodeRunStreamChunkEvent]:
    return [
        event
        for event in events
        if isinstance(event, NodeRunStreamChunkEvent) and event.selector == [_AGENT_ID, "result"]
    ]


def test_non_streamed_custom_output_reaches_the_streamed_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = _run_workflow(monkeypatch, _root_graph_config())

    assert [event for event in events if isinstance(event, GraphRunSucceededEvent)]
    # The response stream substitutes buffered chunks for the referenced variable, so a closing
    # chunk for a variable that never streamed replaces FINAL with an empty string.
    assert _streamed_reply(events, _OUTER_ANSWER_ID) == "HEADFINALTAIL"


def test_non_streamed_custom_output_survives_the_loop_container(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events = _run_workflow(monkeypatch, _loop_graph_config())

    in_loop_answers = [
        event.node_run_result.outputs["answer"]
        for event in events
        if isinstance(event, NodeRunSucceededEvent) and event.node_id == _IN_LOOP_ANSWER_ID
    ]
    assert in_loop_answers == ["HEADFINALTAIL"]
    assert _agent_variable_stream(events) == []
