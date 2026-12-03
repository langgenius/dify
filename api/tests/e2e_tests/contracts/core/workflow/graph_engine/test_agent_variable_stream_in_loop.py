from collections.abc import Generator
from typing import Any

import pytest
from sqlalchemy.orm import Session

from core.app.app_config.workflow_ui_based_app.variables.manager import WorkflowVariablesConfigManager
from core.app.apps.base_app_generator import BaseAppGenerator
from core.tools.entities.tool_entities import ToolInvokeMessage
from core.workflow.nodes.agent.message_transformer import AgentMessageTransformer
from core.workflow.workflow_entry import iter_dify_graph_engine_events
from graphon.engine import Engine
from graphon.engine.command import InMemoryChannel
from graphon.engine_events import EngineEvent, GraphRunSucceededEvent, NodeRunStreamChunkEvent, NodeRunSucceededEvent
from graphon.enums import BuiltinNodeTypes
from graphon.node_events import NodeEventPayload
from models.workflow import WorkflowType
from tests.helpers.unit.model_factories import make_workflow
from tests.helpers.workflow.mock_nodes import MockAgentNode
from tests.helpers.workflow.table_runner import TableTestRunner

_AGENT_ID = "agent"
_CONTAINER_ID = "container"
_CHILD_ANSWER_ID = "child-answer"
_OUTER_ANSWER_ID = "answer"


def _agent_node(node_id: str, *, parent_id: str | None = None) -> dict[str, Any]:
    """Place a v1 plugin Agent at the root or inside the given container."""
    node: dict[str, Any] = {
        "id": node_id,
        "data": {
            "type": "agent",
            "version": "1",
            "title": "Agent",
            "agent_strategy_provider_name": "mock-provider",
            "agent_strategy_name": "mock-strategy",
            "agent_strategy_label": "Mock",
            "output_schema": {"type": "object", "properties": {"result": {"type": "string"}}},
        },
    }
    if parent_id is not None:
        node["parentId"] = parent_id
    return node


def _root_graph_config() -> dict[str, Any]:
    """Build a chatflow that replies with the root Agent's custom output."""
    return {
        "edges": [
            {"source": "start", "target": _AGENT_ID},
            {"source": _AGENT_ID, "target": _OUTER_ANSWER_ID},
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


def _container_graph_config(container_type: str) -> dict[str, Any]:
    """Run the Agent and child Answer for each loop pass or input item, then echo the query."""
    payload_input = {
        "type": "json_object",
        "variable": "payload",
        "label": "Payload",
        "required": True,
        "json_schema": {
            "type": "object",
            "properties": {"items": {"type": "array", "items": {"type": "string"}}},
            "required": ["items"],
        },
    }
    settings = (
        {"loop_count": 2, "break_conditions": [], "logical_operator": "and"}
        if container_type == BuiltinNodeTypes.LOOP
        else {"iterator_selector": ["start", "payload", "items"], "output_selector": [_AGENT_ID, "result"]}
    )
    return {
        "edges": [
            {"source": "start", "target": _CONTAINER_ID},
            {"source": "container-start", "target": _AGENT_ID},
            {"source": _AGENT_ID, "target": _CHILD_ANSWER_ID},
            {"source": _CONTAINER_ID, "target": _OUTER_ANSWER_ID},
        ],
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "Start", "variables": [payload_input]}},
            {
                "id": _CONTAINER_ID,
                "data": {
                    "type": container_type,
                    "title": "Container",
                    "start_node_id": "container-start",
                    **settings,
                },
            },
            {
                "id": "container-start",
                "parentId": _CONTAINER_ID,
                "data": {"type": f"{container_type}-start", "title": "Container start"},
            },
            _agent_node(_AGENT_ID, parent_id=_CONTAINER_ID),
            {
                "id": _CHILD_ANSWER_ID,
                "parentId": _CONTAINER_ID,
                "data": {
                    "type": "answer",
                    "title": "Answer",
                    "answer": "HEAD{{#agent.result#}}TAIL",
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
    *,
    inputs: dict[str, Any] | None = None,
) -> list[EngineEvent]:
    """Prepare inputs as Chatflow does and return the filtered events from a successful run."""
    monkeypatch.setattr(MockAgentNode, "_run", _run_with_real_transformer)
    workflow = make_workflow(workflow_type=WorkflowType.CHAT, graph=graph_config)
    prepared_inputs = BaseAppGenerator()._prepare_user_inputs(
        user_inputs=inputs, variables=WorkflowVariablesConfigManager.convert(workflow), tenant_id=workflow.tenant_id
    )
    graph, graph_runtime_state = TableTestRunner().workflow_runner.create_graph_from_fixture(
        fixture_data={"workflow": {"graph": graph_config}},
        query="hello",
        inputs=dict(prepared_inputs),
        use_mock_factory=True,
    )
    engine = Engine(
        graph=graph,
        runtime_state=graph_runtime_state,
        command_channel=InMemoryChannel(),
    )
    events = list(iter_dify_graph_engine_events(engine))
    assert isinstance(events[-1], GraphRunSucceededEvent)
    return events


def _streamed_reply(events: list[EngineEvent]) -> str:
    """Join the filtered text chunks in the order Dify forwards them to the reply queue."""
    return "".join(event.chunk for event in events if isinstance(event, NodeRunStreamChunkEvent))


def test_non_streamed_custom_output_reaches_the_streamed_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A single Agent assignment must appear between the two literal parts of the reply."""
    events = _run_workflow(monkeypatch, _root_graph_config())

    assert _streamed_reply(events) == "HEADFINALTAIL"


@pytest.mark.parametrize("container_type", [BuiltinNodeTypes.LOOP, BuiltinNodeTypes.ITERATION])
def test_non_streamed_custom_output_reaches_each_container_reply(
    monkeypatch: pytest.MonkeyPatch,
    container_type: str,
) -> None:
    """Both child replies must reach the user in full before the outer Answer echoes the query."""
    events = _run_workflow(
        monkeypatch, _container_graph_config(container_type), inputs={"payload": {"items": ["one", "two"]}}
    )
    child_answers = [
        event.node_run_result.outputs["answer"]
        for event in events
        if isinstance(event, NodeRunSucceededEvent) and event.node_id == _CHILD_ANSWER_ID
    ]
    assert child_answers == ["HEADFINALTAIL", "HEADFINALTAIL"]
    assert _streamed_reply(events) == "HEADFINALTAILHEADFINALTAILhello"
