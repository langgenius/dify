import logging
from collections.abc import Generator, Iterator
from typing import override

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, scoped_session, sessionmaker

from core.agent.plugin_entities import AgentStrategyParameter
from core.app.entities.app_invoke_entities import DIFY_RUN_CONTEXT_KEY, DifyRunContext, InvokeFrom, UserFrom
from core.tools.entities.tool_entities import ToolInvokeMessage
from core.workflow.agent_log_events import AgentLogEvent, NodeRunAgentLogEvent
from core.workflow.nodes.agent import agent_node as agent_node_module
from core.workflow.nodes.agent.agent_node import AgentNode
from core.workflow.nodes.agent.entities import AgentNodeData
from core.workflow.nodes.agent.message_transformer import AgentMessageTransformer
from core.workflow.nodes.agent.runtime_support import AgentRuntimeSupport
from graphon.engine_events import NodeRunStreamChunkEvent
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.node_events import NodeRunResult, StreamChunkEvent, StreamCompletedEvent
from graphon.runtime import InitParams, RuntimeState, VariablePool


class _RecordingStrategy:
    """Supply a deterministic strategy and retain its invocation arguments."""

    meta_version: str | None = None

    def __init__(self) -> None:
        self.invocations: list[dict[str, object]] = []
        self.message_stream: Generator[ToolInvokeMessage] | None = None

    def get_parameters(self) -> list[AgentStrategyParameter]:
        return []

    def invoke(self, **kwargs: object) -> Generator[ToolInvokeMessage]:
        self.invocations.append(kwargs)
        self.message_stream = (message for message in [])
        return self.message_stream


class _StrategyResolver:
    """Resolve the test's concrete strategy."""

    def __init__(self, strategy: _RecordingStrategy) -> None:
        self.strategy = strategy

    def resolve(self, **_kwargs: object) -> _RecordingStrategy:
        return self.strategy


class _PresentationProvider:
    """Expose a stable icon to the node."""

    def get_icon(self, **_kwargs: object) -> str:
        return "agent-icon"


def test_dispatch_converts_agent_events_and_delegates_other_events(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    node = AgentNode(
        node_id="node-id",
        data=AgentNodeData(title="Agent"),
        init_params=InitParams(
            workflow_id="workflow-id",
            graph_config={},
            run_context={},
            call_depth=0,
        ),
        runtime_state=RuntimeState(workflow_id="test-workflow", variable_pool=VariablePool(), start_at=0),
        strategy_resolver=_StrategyResolver(_RecordingStrategy()),
        presentation_provider=_PresentationProvider(),
        runtime_support=AgentRuntimeSupport(),
        message_transformer=AgentMessageTransformer(sqlite_session_factory),
    )
    node._node_execution_id = "execution-id"

    graph_event = node._dispatch(
        AgentLogEvent(
            message_id="message-id",
            label="label",
            node_execution_id="agent-execution-id",
            parent_id="parent-id",
            error=None,
            status="succeeded",
            data={"output": "done"},
            metadata={"provider": "test"},
            node_id="source-node-id",
        )
    )

    assert graph_event == NodeRunAgentLogEvent(
        id="execution-id",
        node_id="node-id",
        node_type=BuiltinNodeTypes.AGENT,
        message_id="message-id",
        label="label",
        node_execution_id="agent-execution-id",
        parent_id="parent-id",
        error=None,
        status="succeeded",
        data={"output": "done"},
        metadata={"provider": "test"},
    )
    assert isinstance(
        node._dispatch(StreamChunkEvent(selector=["node-id", "text"], chunk="hello")),
        NodeRunStreamChunkEvent,
    )


@pytest.mark.parametrize(
    ("capture_evaluation_trace", "fail_capture"),
    [(False, True), (True, False), (True, True)],
)
def test_run_captures_tool_snapshots_only_for_evaluation(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    capture_evaluation_trace: bool,
    fail_capture: bool,
) -> None:
    strategy = _RecordingStrategy()
    parameters = {"query": "hello"}
    parameters_for_log = {"query": "hello"}
    runtime_support = AgentRuntimeSupport()

    def build_parameters(**_kwargs: object) -> dict[str, str]:
        return parameters

    snapshot_calls = 0

    def build_snapshot(**_kwargs: object) -> list[dict[str, str]]:
        nonlocal snapshot_calls
        snapshot_calls += 1
        if fail_capture:
            raise RuntimeError("snapshot failed")
        return [{"tool_ref": "provider/tool"}]

    monkeypatch.setattr(runtime_support, "build_parameters", build_parameters)
    monkeypatch.setattr(runtime_support, "build_model_visible_tool_snapshots", build_snapshot)
    monkeypatch.setattr(runtime_support, "build_credentials", lambda **_kwargs: None)

    completed_event = StreamCompletedEvent(node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED))
    message_transformer = AgentMessageTransformer(sqlite_session_factory)
    transform_calls: list[dict[str, object]] = []

    def transform(**kwargs: object) -> Generator[StreamCompletedEvent]:
        transform_calls.append(kwargs)
        yield completed_event

    monkeypatch.setattr(message_transformer, "transform", transform)

    node = AgentNode(
        node_id="node-id",
        data=AgentNodeData(
            title="Agent",
            agent_strategy_provider_name="provider",
            agent_strategy_name="strategy",
        ),
        init_params=InitParams(
            workflow_id="workflow-id",
            graph_config={},
            run_context={
                DIFY_RUN_CONTEXT_KEY: DifyRunContext(
                    tenant_id="tenant-id",
                    app_id="app-id",
                    user_id="user-id",
                    user_from=UserFrom.ACCOUNT,
                    invoke_from=InvokeFrom.DEBUGGER,
                    capture_agent_evaluation_trace=capture_evaluation_trace,
                )
            },
            call_depth=0,
        ),
        runtime_state=RuntimeState(workflow_id="workflow-id", variable_pool=VariablePool(), start_at=0),
        strategy_resolver=_StrategyResolver(strategy),
        presentation_provider=_PresentationProvider(),
        runtime_support=runtime_support,
        message_transformer=message_transformer,
    )
    node._node_execution_id = "execution-id"

    with caplog.at_level(logging.WARNING, logger="core.workflow.nodes.agent.agent_node"):
        events = list(node._run())

    assert events == [completed_event]
    assert strategy.invocations == [
        {
            "params": parameters,
            "user_id": "user-id",
            "app_id": "app-id",
            "conversation_id": None,
            "credentials": None,
        }
    ]
    assert len(transform_calls) == 1
    transform_kwargs = transform_calls[0]
    assert transform_kwargs["messages"] is strategy.message_stream
    assert transform_kwargs["parameters_for_log"] == parameters_for_log
    assert transform_kwargs["node_execution_id"] == "execution-id"
    expected_tool_info: dict[str, object] = {
        "icon": "agent-icon",
        "agent_strategy": "strategy",
    }
    if capture_evaluation_trace:
        expected_tool_info["available_tools"] = None if fail_capture else [{"tool_ref": "provider/tool"}]
    assert transform_kwargs["tool_info"] == expected_tool_info
    assert snapshot_calls == int(capture_evaluation_trace)
    assert ("continuing without the snapshot" in caplog.text) is (capture_evaluation_trace and fail_capture)


@pytest.fixture
def scoped_db_session(sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[scoped_session[Session]]:
    """Bind Flask-SQLAlchemy's thread-scoped ``db.session`` to the test SQLite database."""
    from extensions.ext_database import db

    registry = scoped_session(sessionmaker(bind=sqlite_engine))
    monkeypatch.setattr(db, "session", registry)
    try:
        yield registry
    finally:
        registry.remove()


def test_release_ends_a_read_only_scoped_transaction(scoped_db_session: scoped_session[Session]) -> None:
    scoped_db_session.execute(text("SELECT 1"))
    assert scoped_db_session().in_transaction()

    agent_node_module._release_scoped_read_transaction()

    assert not scoped_db_session().in_transaction()


def test_release_leaves_pending_changes_alone(scoped_db_session: scoped_session[Session]) -> None:
    from models.account import Tenant

    scoped_db_session.execute(text("SELECT 1"))
    scoped_db_session.add(Tenant(name="pending"))

    agent_node_module._release_scoped_read_transaction()

    assert scoped_db_session().in_transaction()
    assert len(scoped_db_session().new) == 1


def test_run_invokes_the_strategy_without_an_open_scoped_transaction(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    scoped_db_session: scoped_session[Session],
) -> None:
    """Parameter building reads through ``db.session``; the stream must not inherit that transaction."""
    observed: list[bool] = []

    class _ObservingStrategy(_RecordingStrategy):
        @override
        def invoke(self, **kwargs: object) -> Generator[ToolInvokeMessage]:
            observed.append(scoped_db_session().in_transaction())
            return super().invoke(**kwargs)

    runtime_support = AgentRuntimeSupport()

    def build_parameters(**_kwargs: object) -> dict[str, str]:
        scoped_db_session.execute(text("SELECT 1"))
        return {"query": "hello"}

    monkeypatch.setattr(runtime_support, "build_parameters", build_parameters)
    monkeypatch.setattr(runtime_support, "build_credentials", lambda **_kwargs: None)
    message_transformer = AgentMessageTransformer(sqlite_session_factory)
    monkeypatch.setattr(message_transformer, "transform", lambda **_kwargs: iter(()))

    node = AgentNode(
        node_id="node-id",
        data=AgentNodeData(
            title="Agent",
            agent_strategy_provider_name="provider",
            agent_strategy_name="strategy",
        ),
        init_params=InitParams(
            workflow_id="workflow-id",
            graph_config={},
            run_context={
                DIFY_RUN_CONTEXT_KEY: DifyRunContext(
                    tenant_id="tenant-id",
                    app_id="app-id",
                    user_id="user-id",
                    user_from=UserFrom.ACCOUNT,
                    invoke_from=InvokeFrom.DEBUGGER,
                )
            },
            call_depth=0,
        ),
        runtime_state=RuntimeState(workflow_id="workflow-id", variable_pool=VariablePool(), start_at=0),
        strategy_resolver=_StrategyResolver(_ObservingStrategy()),
        presentation_provider=_PresentationProvider(),
        runtime_support=runtime_support,
        message_transformer=message_transformer,
    )
    node._node_execution_id = "execution-id"

    list(node._run())

    assert observed == [False]
