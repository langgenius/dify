import json
import queue
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from itertools import cycle
from threading import Event
from types import SimpleNamespace
from typing import Any, cast, override
from unittest.mock import MagicMock

import pytest
from sqlalchemy.orm import Session, sessionmaker

from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    UserFrom,
    WorkflowAppGenerateEntity,
)
from core.app.entities.task_entities import StreamEvent
from core.app.layers.pause_state_persist_layer import (
    WorkflowResumptionContext,
    _AdvancedChatAppGenerateEntityWrapper,
    _WorkflowGenerateEntityWrapper,
)
from core.workflow.human_input_policy import FormDisposition, HumanInputSurface
from core.workflow.nodes.human_input.pause_reason import HumanInputRequired
from enums.creator import CreatorUserRole
from enums.human_input import HumanInputFormStatus, RecipientType, ValueSourceType
from graphon.entities.pause_reason import ExternalWait
from graphon.enums import WorkflowExecutionStatus, WorkflowNodeExecutionStatus
from graphon.runtime import RuntimeState, VariablePool
from libs.broadcast_channel.exc import SubscriptionClosedError
from libs.datetime_utils import to_utc_timestamp
from models.enums import ConversationFromSource, WorkflowRunTriggeredFrom
from models.human_input import HumanInputForm, HumanInputFormRecipient
from models.human_input_entities import FormDefinition, FormInputConfig, SelectInputConfig, StringListSource
from models.model import AppMode, Message
from models.workflow import (
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowPause,
    WorkflowPauseReason,
    WorkflowRun,
)
from models.workflow import WorkflowType as ModelWorkflowType
from repositories.api_workflow_node_execution_repository import WorkflowNodeExecutionSnapshot
from repositories.entities.workflow_pause import WorkflowPauseEntity
from repositories.sqlalchemy_api_workflow_node_execution_repository import (
    DifyAPISQLAlchemyWorkflowNodeExecutionRepository,
)
from repositories.sqlalchemy_api_workflow_run_repository import DifyAPISQLAlchemyWorkflowRunRepository
from services import workflow_event_snapshot_service as service_module
from services.external_agents.contracts import EXTERNAL_AGENT_WAIT_TYPE
from services.workflow_event_snapshot_service import (
    BufferState,
    MessageContext,
    _build_snapshot_events,
    _is_terminal_event,
    _resolve_task_id,
    build_workflow_event_stream,
)
from services.workflow_event_snapshot_service import (
    _build_paused_snapshot_events as _build_checkpoint_snapshot_events,
)


@dataclass
class _CallArgs:
    args: tuple[object, ...]
    kwargs: dict[str, object]


@dataclass
class _CallSpy:
    return_value: object = None
    calls: list[_CallArgs] = field(default_factory=list)

    def __call__(self, *args: object, **kwargs: object) -> object:
        self.calls.append(_CallArgs(args=args, kwargs=kwargs))
        return self.return_value

    @property
    def call_args(self) -> _CallArgs:
        assert self.calls, "Expected at least one call"
        return self.calls[-1]

    def assert_called_once(self) -> None:
        assert len(self.calls) == 1, f"Expected 1 call, got {len(self.calls)}"

    def assert_not_called(self) -> None:
        assert len(self.calls) == 0, f"Expected 0 calls, got {len(self.calls)}"


@dataclass
class _TestToolProviders:
    def icon(self, *args: object, **kwargs: object) -> str | None:
        del args, kwargs
        return None


_TEST_TOOL_PROVIDERS = _TestToolProviders()


@dataclass(frozen=True)
class _FakePauseEntity(WorkflowPauseEntity):
    pause_id: str
    workflow_run_id: str
    paused_at_value: datetime
    pause_reasons: Sequence[HumanInputRequired] | None = None

    @property
    @override
    def id(self) -> str:
        return self.pause_id

    @property
    @override
    def workflow_execution_id(self) -> str:
        return self.workflow_run_id

    @override
    def get_state(self) -> bytes:
        raise AssertionError("state is not required for snapshot tests")

    @property
    @override
    def resumed_at(self) -> datetime | None:
        return None

    @property
    @override
    def paused_at(self) -> datetime:
        return self.paused_at_value


def _build_workflow_run(status: WorkflowExecutionStatus) -> WorkflowRun:
    workflow_run = WorkflowRun(
        id="run-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=ModelWorkflowType("workflow"),
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="v1",
        graph=None,
        inputs=json.dumps({"input": "value"}),
        status=status,
        outputs=json.dumps({}),
        error=None,
        elapsed_time=0.0,
        total_tokens=0,
        total_steps=0,
        created_by_role=CreatorUserRole.END_USER,
        created_by="user-1",
    )
    workflow_run.created_at = datetime(2024, 1, 1, tzinfo=UTC)
    return workflow_run


def _build_snapshot(status: WorkflowNodeExecutionStatus) -> WorkflowNodeExecutionSnapshot:
    created_at = datetime(2024, 1, 1, tzinfo=UTC)
    finished_at = datetime(2024, 1, 1, 0, 0, 5, tzinfo=UTC)
    return WorkflowNodeExecutionSnapshot(
        execution_id="exec-1",
        node_id="node-1",
        node_type="human-input",
        title="Human Input",
        index=1,
        status=status.value,
        elapsed_time=0.5,
        created_at=created_at,
        finished_at=finished_at,
        iteration_id=None,
        loop_id=None,
    )


def _build_resumption_context(
    task_id: str,
    *,
    select_options: list[str] | None = None,
    pause_reasons: Sequence[HumanInputRequired] | None = None,
    invoke_from: InvokeFrom = InvokeFrom.EXPLORE,
) -> WorkflowResumptionContext:
    app_config = WorkflowUIBasedAppConfig(
        tenant_id="tenant-1",
        app_id="app-1",
        app_mode=AppMode.WORKFLOW,
        workflow_id="workflow-1",
    )
    generate_entity = WorkflowAppGenerateEntity(
        user_from=UserFrom.ACCOUNT if invoke_from.runs_as_account() else UserFrom.END_USER,
        task_id=task_id,
        app_config=app_config,
        inputs={},
        files=[],
        user_id="user-1",
        stream=True,
        invoke_from=invoke_from,
        call_depth=0,
        workflow_execution_id="run-1",
    )
    runtime_state = RuntimeState(workflow_id="test-workflow", variable_pool=VariablePool(), start_at=0.0)
    if select_options is not None:
        runtime_state.variable_pool.add(("start", "options"), select_options)
    from graphon.entities.pause_reason import HitlRequired  # pyrefly: ignore[deprecated] - Legacy HITL remains supported.

    reasons = (
        pause_reasons
        if pause_reasons is not None
        else [_human_input_reason("form-1").model_copy(update={"node_id": "node-1"})]
    )
    for reason in reasons:
        runtime_state.graph_execution.pause(
            # pyrefly: ignore[deprecated] - Legacy HITL remains supported.
            HitlRequired(session_id=reason.form_id, node_id=reason.node_id, node_title=reason.node_title)
        )
    runtime_state.set_output("result", "value")
    wrapper = _WorkflowGenerateEntityWrapper(entity=generate_entity)
    return WorkflowResumptionContext(
        generate_entity=wrapper,
        serialized_graph_runtime_state=runtime_state.dumps(),
    )


def test_build_snapshot_events_applies_message_context() -> None:
    workflow_run = _build_workflow_run(WorkflowExecutionStatus.RUNNING)
    snapshot = _build_snapshot(WorkflowNodeExecutionStatus.SUCCEEDED)
    message_context = MessageContext(
        conversation_id="conv-1",
        message_id="msg-1",
        created_at=1700000000,
        answer="snapshot message",
    )

    events = _build_snapshot_events(
        workflow_run=workflow_run,
        node_snapshots=[snapshot],
        task_id="task-1",
        message_context=message_context,
        node_executions={},
        tool_providers=_TEST_TOOL_PROVIDERS,
    )

    assert [event["event"] for event in events] == [
        "workflow_started",
        "message_replace",
        "node_started",
        "node_finished",
    ]
    assert events[1]["answer"] == "snapshot message"
    for event in events:
        assert event["conversation_id"] == "conv-1"
        assert event["message_id"] == "msg-1"
        assert event["created_at"] == 1700000000


@pytest.mark.parametrize(
    ("context_task_id", "buffered_task_id", "expected"),
    [
        ("task-ctx", "task-buffer", "task-ctx"),
        (None, "task-buffer", "task-buffer"),
        (None, None, "run-1"),
    ],
)
def test_resolve_task_id_priority(context_task_id: str | None, buffered_task_id: str | None, expected: str) -> None:
    resumption_context = _build_resumption_context(context_task_id) if context_task_id else None
    buffer_state = BufferState(
        queue=queue.Queue(),
        stop_event=Event(),
        done_event=Event(),
        task_id_ready=Event(),
        task_id_hint=buffered_task_id,
    )
    if buffered_task_id:
        buffer_state.task_id_ready.set()
    task_id = _resolve_task_id(resumption_context, buffer_state, "run-1", wait_timeout=0.0)
    assert task_id == expected


def _build_workflow_run_additional(status: WorkflowExecutionStatus = WorkflowExecutionStatus.RUNNING) -> WorkflowRun:
    workflow_run = WorkflowRun(
        id="run-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        type=ModelWorkflowType("workflow"),
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="v1",
        graph=None,
        inputs=json.dumps({"query": "hello"}),
        status=status,
        outputs=json.dumps({}),
        error=None,
        elapsed_time=1.2,
        total_tokens=5,
        total_steps=2,
        created_by_role=CreatorUserRole.END_USER,
        created_by="user-1",
    )
    workflow_run.created_at = datetime(2024, 1, 1, tzinfo=UTC)
    return workflow_run


def _build_resumption_context_additional(task_id: str) -> WorkflowResumptionContext:
    app_config = WorkflowUIBasedAppConfig(
        tenant_id="tenant-1",
        app_id="app-1",
        app_mode=AppMode.WORKFLOW,
        workflow_id="workflow-1",
    )
    generate_entity = WorkflowAppGenerateEntity(
        user_from=UserFrom.ACCOUNT,
        task_id=task_id,
        app_config=app_config,
        inputs={},
        files=[],
        user_id="user-1",
        stream=True,
        invoke_from=InvokeFrom.EXPLORE,
        call_depth=0,
        workflow_execution_id="run-1",
    )
    runtime_state = RuntimeState(workflow_id="test-workflow", variable_pool=VariablePool(), start_at=0.0)
    runtime_state.set_output("answer", "ok")
    wrapper = _WorkflowGenerateEntityWrapper(entity=generate_entity)
    return WorkflowResumptionContext(
        generate_entity=wrapper,
        serialized_graph_runtime_state=runtime_state.dumps(),
    )


def _build_advanced_chat_resumption_context(conversation_id: str | None) -> WorkflowResumptionContext:
    app_config = WorkflowUIBasedAppConfig(
        tenant_id="tenant-1",
        app_id="app-1",
        app_mode=AppMode.ADVANCED_CHAT,
        workflow_id="workflow-1",
    )
    generate_entity = AdvancedChatAppGenerateEntity(
        task_id="task-ctx",
        app_config=app_config,
        inputs={},
        files=[],
        user_id="user-1",
        stream=True,
        invoke_from=InvokeFrom.EXPLORE,
        call_depth=0,
        conversation_id=conversation_id,
        workflow_run_id="run-1",
        query="hello",
    )
    runtime_state = RuntimeState(workflow_id="test-workflow", variable_pool=VariablePool(), start_at=0.0)
    wrapper = _AdvancedChatAppGenerateEntityWrapper(entity=generate_entity)
    return WorkflowResumptionContext(
        generate_entity=wrapper,
        serialized_graph_runtime_state=runtime_state.dumps(),
    )


def _persist_message(
    session_maker: sessionmaker[Session],
    *,
    message_id: str = "msg-1",
    app_id: str = "app-1",
    conversation_id: str = "conv-1",
    workflow_run_id: str = "run-1",
    answer: str = "answer",
    created_at: datetime | None = None,
) -> None:
    message = Message(
        id=message_id,
        app_id=app_id,
        conversation_id=conversation_id,
        query="question",
        message={"role": "user", "content": "question"},
        answer=answer,
        message_unit_price=Decimal(0),
        answer_unit_price=Decimal(0),
        currency="USD",
        from_source=ConversationFromSource.API,
        workflow_run_id=workflow_run_id,
    )
    message.inputs = {}
    if created_at is not None:
        message.created_at = created_at
    with session_maker.begin() as session:
        session.add(message)


def _persist_human_input_form(
    session_maker: sessionmaker[Session],
    *,
    recipients: Sequence[HumanInputFormRecipient] = (),
    inputs: Sequence[FormInputConfig] = (),
    form_id: str = "form-1",
    node_id: str = "node-1",
    status: HumanInputFormStatus = HumanInputFormStatus.WAITING,
) -> datetime:
    expiration_time = datetime(2024, 1, 1)
    form = HumanInputForm(
        id=form_id,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_run_id="run-1",
        conversation_id=None,
        node_id=node_id,
        form_definition=FormDefinition(
            form_content="content",
            rendered_content="content",
            inputs=list(inputs),
            expiration_time=expiration_time,
            display_in_ui=True,
        ).model_dump_json(),
        rendered_content="content",
        expiration_time=expiration_time,
        status=status,
    )
    with session_maker.begin() as session:
        session.add(form)
        session.add(
            WorkflowPauseReason.from_entity(
                pause_id="pause-1",
                pause_reason=HumanInputRequired(
                    form_id=form_id,
                    node_id=node_id,
                    node_title="Human Input",
                    form_content="content",
                ),
            )
        )
        session.add_all(recipients)
    return expiration_time


class _SubscriptionContext:
    def __init__(self, subscription: Any) -> None:
        self._subscription = subscription

    def __enter__(self) -> Any:
        return self._subscription

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> bool:
        return False


class _Topic:
    def __init__(self, subscription: Any) -> None:
        self._subscription = subscription

    def subscribe(self) -> _SubscriptionContext:
        return _SubscriptionContext(self._subscription)


class _StaticSubscription:
    def receive(self, timeout: int = 1) -> None:
        return None


@dataclass(frozen=True)
class _PauseEntity(WorkflowPauseEntity):
    state: bytes

    @property
    @override
    def id(self) -> str:
        return "pause-1"

    @property
    @override
    def workflow_execution_id(self) -> str:
        return "run-1"

    @property
    @override
    def resumed_at(self) -> datetime | None:
        return None

    @property
    @override
    def paused_at(self) -> datetime:
        return datetime(2024, 1, 1, tzinfo=UTC)

    @override
    def get_state(self) -> bytes:
        return self.state


def test_get_message_context_by_conversation_should_return_none_when_no_message(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    # Act
    result = service_module._get_message_context_by_conversation(
        sqlite_session_factory,
        conversation_id="conv-1",
        workflow_run_id="run-1",
    )

    # Assert
    assert result is None


def test_get_message_context_by_conversation_should_scope_and_bound_message_lookup(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    # Arrange
    _persist_message(
        sqlite_session_factory,
        message_id="older-match",
        created_at=datetime(2024, 1, 1),
    )
    _persist_message(
        sqlite_session_factory,
        message_id="newest-match",
        app_id="other-app",
        answer="newest answer",
        created_at=datetime(2024, 1, 2),
    )
    _persist_message(
        sqlite_session_factory,
        message_id="wrong-workflow",
        workflow_run_id="run-2",
        created_at=datetime(2024, 1, 3),
    )
    _persist_message(
        sqlite_session_factory,
        message_id="wrong-conversation",
        conversation_id="conv-2",
        created_at=datetime(2024, 1, 4),
    )

    # Act
    result = service_module._get_message_context_by_conversation(
        sqlite_session_factory,
        conversation_id="conv-1",
        workflow_run_id="run-1",
    )

    # Assert
    assert result is not None
    assert result.message_id == "newest-match"
    assert result.conversation_id == "conv-1"
    assert result.answer == "newest answer"


def test_get_message_context_by_app_should_scope_and_bound_compatibility_lookup(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    # Arrange
    _persist_message(
        sqlite_session_factory,
        message_id="older-match",
        created_at=datetime(2024, 1, 1),
    )
    _persist_message(
        sqlite_session_factory,
        message_id="newest-match",
        conversation_id="conv-2",
        answer="newest answer",
        created_at=datetime(2024, 1, 2),
    )
    _persist_message(
        sqlite_session_factory,
        message_id="wrong-app",
        app_id="app-2",
        created_at=datetime(2024, 1, 3),
    )
    _persist_message(
        sqlite_session_factory,
        message_id="wrong-workflow",
        workflow_run_id="run-2",
        created_at=datetime(2024, 1, 4),
    )

    # Act
    result = service_module._get_message_context_by_app(
        sqlite_session_factory,
        app_id="app-1",
        workflow_run_id="run-1",
    )

    # Assert
    assert result is not None
    assert result.message_id == "newest-match"
    assert result.conversation_id == "conv-2"
    assert result.answer == "newest answer"


def test_get_message_context_by_conversation_should_default_created_at_to_zero_when_message_has_no_timestamp() -> None:
    session_maker = MagicMock()
    message = Message(id="msg-1", conversation_id="conv-1", answer="answer")
    # Exercise a legacy row without a timestamp.
    message.created_at = None  # pyrefly: ignore[bad-argument-type]
    session_maker.return_value.__enter__.return_value.scalar.return_value = message

    result = service_module._get_message_context_by_conversation(
        session_maker, conversation_id="conv-1", workflow_run_id="run-1"
    )

    assert result == MessageContext(conversation_id="conv-1", message_id="msg-1", created_at=0, answer="answer")


def test_load_resumption_context_should_return_none_when_pause_entity_missing() -> None:
    # Arrange

    # Act
    result = service_module._load_resumption_context(None)

    # Assert
    assert result is None


def test_load_resumption_context_should_return_none_when_pause_entity_state_is_invalid() -> None:
    # Arrange
    pause_entity = _PauseEntity(state=b"not-a-valid-state")

    # Act
    result = service_module._load_resumption_context(pause_entity)

    # Assert
    assert result is None


def test_load_resumption_context_should_parse_valid_state_into_context() -> None:
    # Arrange
    context = _build_resumption_context_additional(task_id="task-ctx")
    pause_entity = _PauseEntity(state=context.dumps().encode())

    # Act
    result = service_module._load_resumption_context(pause_entity)

    # Assert
    assert result is not None
    assert result.get_generate_entity().task_id == "task-ctx"


def test_resolve_task_id_should_return_workflow_run_id_when_buffer_state_is_missing() -> None:
    # Arrange

    # Act
    result = service_module._resolve_task_id(
        resumption_context=None,
        buffer_state=None,
        workflow_run_id="run-1",
    )

    # Assert
    assert result == "run-1"


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (b'{"event":"node_started"}', {"event": "node_started"}),
        (b"invalid-json", None),
        (b"[]", None),
    ],
)
def test_parse_event_message_should_parse_only_json_object(
    payload: bytes,
    expected: dict[str, Any] | None,
) -> None:
    # Arrange

    # Act
    result = service_module._parse_event_message(payload)

    # Assert
    assert result == expected


def test_is_terminal_event_should_recognize_finished_and_optional_paused_events() -> None:
    # Arrange
    finished_event = {"event": StreamEvent.WORKFLOW_FINISHED}
    paused_event = {"event": StreamEvent.WORKFLOW_PAUSED}

    # Act
    is_finished = service_module._is_terminal_event(finished_event, close_on_pause=False)
    paused_without_flag = service_module._is_terminal_event(paused_event, close_on_pause=False)
    paused_with_flag = service_module._is_terminal_event(paused_event, close_on_pause=True)

    # Assert
    assert is_finished is True
    assert paused_without_flag is False
    assert paused_with_flag is True
    assert service_module._is_terminal_event(StreamEvent.PING, close_on_pause=True) is False


def test_apply_message_context_should_update_payload_when_context_exists() -> None:
    # Arrange
    payload: dict[str, Any] = {"event": "workflow_started"}
    context = MessageContext(conversation_id="conv-1", message_id="msg-1", created_at=1700000000)

    # Act
    service_module._apply_message_context(payload, context)

    # Assert
    assert payload["conversation_id"] == "conv-1"
    assert payload["message_id"] == "msg-1"
    assert payload["created_at"] == 1700000000


def test_start_buffering_should_capture_task_id_and_enqueue_event() -> None:
    # Arrange
    class Subscription:
        def __init__(self) -> None:
            self._calls = 0

        def receive(self, timeout: int = 1) -> bytes | None:
            self._calls += 1
            if self._calls == 1:
                return b'{"event":"node_started","task_id":"task-1"}'
            return None

    subscription = Subscription()

    # Act
    buffer_state = service_module._start_buffering(subscription)
    ready = buffer_state.task_id_ready.wait(timeout=1)
    event = buffer_state.queue.get(timeout=1)
    buffer_state.stop_event.set()
    finished = buffer_state.done_event.wait(timeout=1)

    # Assert
    assert ready is True
    assert finished is True
    assert buffer_state.task_id_hint == "task-1"
    assert event["event"] == "node_started"


def test_start_buffering_should_drop_old_event_when_queue_is_full(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    class QueueWithSingleFull:
        def __init__(self) -> None:
            self._first_put = True
            self.items: list[dict[str, Any]] = [{"event": "old"}]

        def put_nowait(self, item: dict[str, Any]) -> None:
            if self._first_put:
                self._first_put = False
                raise queue.Full
            self.items.append(item)

        def get_nowait(self) -> dict[str, Any]:
            if not self.items:
                raise queue.Empty
            return self.items.pop(0)

        def empty(self) -> bool:
            return len(self.items) == 0

    fake_queue = QueueWithSingleFull()
    monkeypatch.setattr(service_module.queue, "Queue", lambda maxsize=2048: fake_queue)

    class Subscription:
        def __init__(self) -> None:
            self._calls = 0

        def receive(self, timeout: int = 1) -> bytes | None:
            self._calls += 1
            if self._calls == 1:
                return b'{"event":"node_started","task_id":"task-2"}'
            return None

    subscription = Subscription()

    # Act
    buffer_state = service_module._start_buffering(subscription)
    ready = buffer_state.task_id_ready.wait(timeout=1)
    buffer_state.stop_event.set()
    finished = buffer_state.done_event.wait(timeout=1)

    # Assert
    assert ready is True
    assert finished is True
    assert fake_queue.items[-1]["task_id"] == "task-2"


def test_start_buffering_should_set_done_event_when_subscription_raises() -> None:
    # Arrange
    class Subscription:
        def receive(self, timeout: int = 1) -> bytes | None:
            raise RuntimeError("subscription failure")

    subscription = Subscription()

    # Act
    buffer_state = service_module._start_buffering(subscription)
    finished = buffer_state.done_event.wait(timeout=1)

    # Assert
    assert finished is True


def test_start_buffering_should_treat_closed_subscription_as_done(caplog: pytest.LogCaptureFixture) -> None:
    class Subscription:
        def receive(self, timeout: int = 1) -> bytes | None:
            raise SubscriptionClosedError("closed")

    buffer_state = service_module._start_buffering(Subscription())

    assert buffer_state.done_event.wait(timeout=1) is True
    assert "Failed while buffering workflow events" not in caplog.text


@pytest.mark.parametrize("include_node_details", [False, True])
def test_console_snapshot_replays_node_details_without_exposing_them_by_default(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    include_node_details: bool,
) -> None:
    snapshot = _build_snapshot(WorkflowNodeExecutionStatus.SUCCEEDED)
    run = _build_workflow_run(WorkflowExecutionStatus.RUNNING)
    execution = WorkflowNodeExecutionModel(
        id="row-1",
        tenant_id=run.tenant_id,
        app_id=run.app_id,
        workflow_id=run.workflow_id,
        workflow_run_id=run.id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        node_execution_id=snapshot.execution_id,
        node_id=snapshot.node_id,
        node_type=snapshot.node_type,
        title=snapshot.title,
        index=snapshot.index,
        status=WorkflowNodeExecutionStatus.SUCCEEDED,
        elapsed_time=snapshot.elapsed_time,
        finished_at=snapshot.finished_at,
        created_by_role=CreatorUserRole.END_USER,
        created_by=run.created_by,
        predecessor_node_id="start",
        inputs=json.dumps({"request": "review"}),
        process_data=json.dumps({"action": "approve"}),
        outputs=json.dumps({"approved_text": "approved"}),
        execution_metadata=json.dumps({"total_tokens": 7}),
    )
    execution.offload_data = []
    execution.created_at = snapshot.created_at
    sqlite_session.add_all([run, execution])
    sqlite_session.commit()
    node_repo = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)
    detail_queries: list[tuple[str, str, str]] = []
    load_executions = node_repo.get_executions_by_workflow_run

    def get_executions(tenant_id: str, app_id: str, workflow_run_id: str) -> Sequence[WorkflowNodeExecutionModel]:
        detail_queries.append((tenant_id, app_id, workflow_run_id))
        return load_executions(tenant_id=tenant_id, app_id=app_id, workflow_run_id=workflow_run_id)

    monkeypatch.setattr(node_repo, "get_executions_by_workflow_run", get_executions)
    monkeypatch.setattr(
        service_module.WorkflowRepositoryFactory, "create_api_workflow_node_execution_repository", lambda _: node_repo
    )
    monkeypatch.setattr(
        service_module.WorkflowEventStream, "get_response_topic", lambda *_args: _Topic(_StaticSubscription())
    )
    buffer_state = BufferState(queue.Queue(), Event(), Event(), Event(), task_id_hint="task-1")
    buffer_state.done_event.set()
    monkeypatch.setattr(service_module, "_start_buffering", lambda _sub: buffer_state)
    extras_builder = _CallSpy(return_value={"icon": "node-icon"})
    monkeypatch.setattr(service_module, "node_execution_extras", extras_builder)

    events = list(
        build_workflow_event_stream(
            app_mode=AppMode.WORKFLOW,
            workflow_run=run,
            tenant_id="tenant-1",
            app_id="app-1",
            session_maker=sqlite_session_factory,
            tool_providers=_TEST_TOOL_PROVIDERS,
            human_input_surface=HumanInputSurface.CONSOLE,
            include_node_details=include_node_details,
        )
    )
    started, finished = [
        event["data"]
        for event in events
        if isinstance(event, Mapping) and event["event"] in (StreamEvent.NODE_STARTED, StreamEvent.NODE_FINISHED)
    ]
    assert started["id"] == finished["id"] == snapshot.execution_id
    assert started["index"] == finished["index"] == 1
    if include_node_details:
        assert detail_queries == [("tenant-1", "app-1", "run-1")]
        assert started["inputs"] == finished["inputs"] == {"request": "review"}
        assert finished["process_data"] == {"action": "approve"}
        assert finished["outputs"] == {"approved_text": "approved"}
        assert finished["execution_metadata"] == {"total_tokens": 7}
        assert started["extras"] == {"icon": "node-icon"}
        extras_builder.assert_called_once()
        replayed_execution = extras_builder.call_args.args[0]
        assert isinstance(replayed_execution, WorkflowNodeExecutionModel)
        assert replayed_execution.id == execution.id
        assert extras_builder.call_args.kwargs == {"tool_providers": _TEST_TOOL_PROVIDERS}
    else:
        assert detail_queries == []
        assert started["inputs"] is None
        assert started["extras"] == {}
        assert all(finished[key] is None for key in ("inputs", "process_data", "outputs", "execution_metadata"))
        extras_builder.assert_not_called()


def test_build_workflow_event_stream_should_emit_ping_and_terminal_snapshot_event(
    monkeypatch: pytest.MonkeyPatch,
    unbound_session_factory: sessionmaker[Session],
) -> None:
    # Arrange
    workflow_run = _build_workflow_run_additional(status=WorkflowExecutionStatus.PAUSED)
    topic = _Topic(_StaticSubscription())
    pause_entity = _PauseEntity(state=b"state")
    resumption_context = _build_advanced_chat_resumption_context(conversation_id="conv-1")
    call_order: list[str] = []
    workflow_run_repo = SimpleNamespace(
        get_workflow_pause=MagicMock(side_effect=lambda _run_id: call_order.append("pause") or pause_entity)
    )
    node_repo = SimpleNamespace(get_execution_snapshots_by_workflow_run=MagicMock(return_value=[]))
    factory = SimpleNamespace(
        create_api_workflow_run_repository=MagicMock(return_value=workflow_run_repo),
        create_api_workflow_node_execution_repository=MagicMock(return_value=node_repo),
    )
    monkeypatch.setattr(service_module, "WorkflowRepositoryFactory", factory)
    monkeypatch.setattr(service_module.WorkflowEventStream, "get_response_topic", MagicMock(return_value=topic))
    message_context_lookup = MagicMock(side_effect=lambda *_args, **_kwargs: call_order.append("message") or None)
    app_lookup = MagicMock(return_value=None)
    monkeypatch.setattr(
        service_module,
        "_get_message_context_by_conversation",
        message_context_lookup,
    )
    monkeypatch.setattr(service_module, "_get_message_context_by_app", app_lookup)
    monkeypatch.setattr(
        service_module,
        "_load_resumption_context",
        MagicMock(side_effect=lambda _pause_entity: call_order.append("state") or resumption_context),
    )
    buffer_state = BufferState(
        queue=queue.Queue(),
        stop_event=Event(),
        done_event=Event(),
        task_id_ready=Event(),
        task_id_hint="task-1",
    )
    monkeypatch.setattr(service_module, "_start_buffering", MagicMock(return_value=buffer_state))
    monkeypatch.setattr(service_module, "_resolve_task_id", MagicMock(return_value="task-1"))
    monkeypatch.setattr(
        service_module,
        "_build_snapshot_events",
        MagicMock(return_value=[{"event": StreamEvent.WORKFLOW_FINISHED, "task_id": "task-1"}]),
    )
    session_maker = unbound_session_factory

    # Act
    events = list(
        build_workflow_event_stream(
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_run=workflow_run,
            tenant_id="tenant-1",
            app_id="app-1",
            session_maker=session_maker,
            tool_providers=_TEST_TOOL_PROVIDERS,
            human_input_surface=HumanInputSurface.CONSOLE,
        )
    )

    # Assert
    assert events[0] == StreamEvent.PING
    finished_event = cast(Mapping[str, Any], events[1])
    assert finished_event["event"] == StreamEvent.WORKFLOW_FINISHED
    assert buffer_state.stop_event.is_set() is True
    node_repo.get_execution_snapshots_by_workflow_run.assert_called_once()
    called_kwargs = node_repo.get_execution_snapshots_by_workflow_run.call_args.kwargs
    assert called_kwargs["workflow_run_id"] == "run-1"
    assert call_order == ["pause", "state", "message"]
    message_context_lookup.assert_called_once_with(
        session_maker,
        conversation_id="conv-1",
        workflow_run_id="run-1",
    )
    app_lookup.assert_not_called()


@pytest.mark.parametrize(
    ("resumption_context", "expected_error"),
    [
        pytest.param(None, "WorkflowResumptionContext.*workflow_run_id=run-1", id="missing-state"),
        pytest.param(
            _build_resumption_context_additional(task_id="task-ctx"),
            "AdvancedChatAppGenerateEntity.*workflow_run_id=run-1",
            id="wrong-entity-type",
        ),
        pytest.param(
            _build_advanced_chat_resumption_context(conversation_id=None),
            "conversation_id.*workflow_run_id=run-1",
            id="missing-conversation-id",
        ),
        pytest.param(
            _build_advanced_chat_resumption_context(conversation_id=""),
            "conversation_id.*workflow_run_id=run-1",
            id="empty-conversation-id",
        ),
    ],
)
def test_build_advanced_chat_snapshot_requires_conversation_context(
    monkeypatch: pytest.MonkeyPatch,
    unbound_session_factory: sessionmaker[Session],
    resumption_context: WorkflowResumptionContext | None,
    expected_error: str,
) -> None:
    # Arrange
    workflow_run = _build_workflow_run_additional(status=WorkflowExecutionStatus.PAUSED)
    pause_entity = _PauseEntity(state=b"state")
    workflow_run_repo = SimpleNamespace(get_workflow_pause=MagicMock(return_value=pause_entity))
    node_repo = SimpleNamespace(get_execution_snapshots_by_workflow_run=MagicMock(return_value=[]))
    factory = SimpleNamespace(
        create_api_workflow_run_repository=MagicMock(return_value=workflow_run_repo),
        create_api_workflow_node_execution_repository=MagicMock(return_value=node_repo),
    )
    monkeypatch.setattr(service_module, "WorkflowRepositoryFactory", factory)
    monkeypatch.setattr(
        service_module.WorkflowEventStream, "get_response_topic", lambda *_args: _Topic(_StaticSubscription())
    )
    monkeypatch.setattr(service_module, "_load_resumption_context", MagicMock(return_value=resumption_context))
    conversation_lookup = MagicMock(return_value=None)
    app_lookup = MagicMock(return_value=None)
    monkeypatch.setattr(
        service_module,
        "_get_message_context_by_conversation",
        conversation_lookup,
    )
    monkeypatch.setattr(service_module, "_get_message_context_by_app", app_lookup)

    # Act / Assert
    with pytest.raises(AssertionError, match=expected_error):
        build_workflow_event_stream(
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_run=workflow_run,
            tenant_id="tenant-1",
            app_id="app-1",
            session_maker=unbound_session_factory,
            tool_providers=_TEST_TOOL_PROVIDERS,
            human_input_surface=HumanInputSurface.CONSOLE,
        )
    conversation_lookup.assert_not_called()
    app_lookup.assert_not_called()


def test_build_non_suspended_advanced_chat_snapshot_uses_app_scoped_fallback(
    monkeypatch: pytest.MonkeyPatch,
    unbound_session_factory: sessionmaker[Session],
) -> None:
    # Arrange
    workflow_run = _build_workflow_run_additional(status=WorkflowExecutionStatus.RUNNING)
    workflow_run_repo = SimpleNamespace(get_workflow_pause=MagicMock())
    node_repo = SimpleNamespace(get_execution_snapshots_by_workflow_run=MagicMock(return_value=[]))
    factory = SimpleNamespace(
        create_api_workflow_run_repository=MagicMock(return_value=workflow_run_repo),
        create_api_workflow_node_execution_repository=MagicMock(return_value=node_repo),
    )
    monkeypatch.setattr(service_module, "WorkflowRepositoryFactory", factory)
    monkeypatch.setattr(
        service_module.WorkflowEventStream, "get_response_topic", lambda *_args: _Topic(_StaticSubscription())
    )
    load_resumption_context = MagicMock(return_value=None)
    monkeypatch.setattr(service_module, "_load_resumption_context", load_resumption_context)
    conversation_lookup = MagicMock(return_value=None)
    app_lookup = MagicMock(return_value=MessageContext("conv-1", "msg-1", 1700000000))
    monkeypatch.setattr(
        service_module,
        "_get_message_context_by_conversation",
        conversation_lookup,
    )
    monkeypatch.setattr(service_module, "_get_message_context_by_app", app_lookup)
    session_maker = unbound_session_factory

    # Act
    event_stream = build_workflow_event_stream(
        app_mode=AppMode.ADVANCED_CHAT,
        workflow_run=workflow_run,
        tenant_id="tenant-1",
        app_id="app-1",
        session_maker=session_maker,
        tool_providers=_TEST_TOOL_PROVIDERS,
        human_input_surface=HumanInputSurface.CONSOLE,
    )

    # Assert
    assert event_stream is not None
    workflow_run_repo.get_workflow_pause.assert_not_called()
    load_resumption_context.assert_called_once_with(None)
    conversation_lookup.assert_not_called()
    app_lookup.assert_called_once_with(
        session_maker,
        app_id="app-1",
        workflow_run_id="run-1",
    )


def test_build_workflow_event_stream_should_emit_periodic_ping_and_stop_after_idle_timeout(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    # Arrange
    workflow_run = _build_workflow_run_additional(status=WorkflowExecutionStatus.RUNNING)
    topic = _Topic(_StaticSubscription())
    workflow_run_repo = SimpleNamespace(get_workflow_pause=MagicMock())
    node_repo = SimpleNamespace(get_execution_snapshots_by_workflow_run=MagicMock(return_value=[]))
    factory = SimpleNamespace(
        create_api_workflow_run_repository=MagicMock(return_value=workflow_run_repo),
        create_api_workflow_node_execution_repository=MagicMock(return_value=node_repo),
    )
    monkeypatch.setattr(service_module, "WorkflowRepositoryFactory", factory)
    monkeypatch.setattr(service_module.WorkflowEventStream, "get_response_topic", MagicMock(return_value=topic))
    monkeypatch.setattr(service_module, "_load_resumption_context", MagicMock(return_value=None))
    monkeypatch.setattr(service_module, "_build_snapshot_events", MagicMock(return_value=[]))
    monkeypatch.setattr(service_module, "_resolve_task_id", MagicMock(return_value="task-1"))

    class AlwaysEmptyQueue:
        def empty(self) -> bool:
            return False

        def get(self, timeout: int = 1) -> None:
            raise queue.Empty

    buffer_state = BufferState(
        queue=AlwaysEmptyQueue(),  # type: ignore[arg-type]
        stop_event=Event(),
        done_event=Event(),
        task_id_ready=Event(),
        task_id_hint="task-1",
    )
    monkeypatch.setattr(service_module, "_start_buffering", MagicMock(return_value=buffer_state))
    time_values = cycle([0.0, 6.0, 21.0, 26.0])
    monkeypatch.setattr(service_module.time, "time", lambda: next(time_values))

    # Act
    events = list(
        build_workflow_event_stream(
            app_mode=AppMode.WORKFLOW,
            workflow_run=workflow_run,
            tenant_id="tenant-1",
            app_id="app-1",
            session_maker=sqlite_session_factory,
            tool_providers=_TEST_TOOL_PROVIDERS,
            human_input_surface=HumanInputSurface.CONSOLE,
            idle_timeout=20.0,
            ping_interval=5.0,
        )
    )

    # Assert
    assert events == [StreamEvent.PING, StreamEvent.PING]
    assert buffer_state.stop_event.is_set() is True


def test_build_workflow_event_stream_should_exit_when_buffer_done_and_empty(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    # Arrange
    workflow_run = _build_workflow_run_additional(status=WorkflowExecutionStatus.RUNNING)
    topic = _Topic(_StaticSubscription())
    workflow_run_repo = SimpleNamespace(get_workflow_pause=MagicMock())
    node_repo = SimpleNamespace(get_execution_snapshots_by_workflow_run=MagicMock(return_value=[]))
    factory = SimpleNamespace(
        create_api_workflow_run_repository=MagicMock(return_value=workflow_run_repo),
        create_api_workflow_node_execution_repository=MagicMock(return_value=node_repo),
    )
    monkeypatch.setattr(service_module, "WorkflowRepositoryFactory", factory)
    monkeypatch.setattr(service_module.WorkflowEventStream, "get_response_topic", MagicMock(return_value=topic))
    monkeypatch.setattr(service_module, "_load_resumption_context", MagicMock(return_value=None))
    monkeypatch.setattr(service_module, "_build_snapshot_events", MagicMock(return_value=[]))
    monkeypatch.setattr(service_module, "_resolve_task_id", MagicMock(return_value="task-1"))
    buffer_state = BufferState(
        queue=queue.Queue(),
        stop_event=Event(),
        done_event=Event(),
        task_id_ready=Event(),
        task_id_hint="task-1",
    )
    buffer_state.done_event.set()
    monkeypatch.setattr(service_module, "_start_buffering", MagicMock(return_value=buffer_state))

    # Act
    events = list(
        build_workflow_event_stream(
            app_mode=AppMode.WORKFLOW,
            workflow_run=workflow_run,
            tenant_id="tenant-1",
            app_id="app-1",
            session_maker=sqlite_session_factory,
            tool_providers=_TEST_TOOL_PROVIDERS,
            human_input_surface=HumanInputSurface.CONSOLE,
        )
    )

    # Assert
    assert events == [StreamEvent.PING]
    assert buffer_state.stop_event.is_set() is True


def test_build_workflow_event_stream_should_continue_when_pause_loading_fails(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    # Arrange
    workflow_run = _build_workflow_run_additional(status=WorkflowExecutionStatus.PAUSED)
    topic = _Topic(_StaticSubscription())
    workflow_run_repo = SimpleNamespace(get_workflow_pause=MagicMock(side_effect=RuntimeError("boom")))
    node_repo = SimpleNamespace(get_execution_snapshots_by_workflow_run=MagicMock(return_value=[]))
    factory = SimpleNamespace(
        create_api_workflow_run_repository=MagicMock(return_value=workflow_run_repo),
        create_api_workflow_node_execution_repository=MagicMock(return_value=node_repo),
    )
    monkeypatch.setattr(service_module, "WorkflowRepositoryFactory", factory)
    monkeypatch.setattr(service_module.WorkflowEventStream, "get_response_topic", MagicMock(return_value=topic))
    monkeypatch.setattr(service_module, "_load_resumption_context", MagicMock(return_value=None))
    monkeypatch.setattr(service_module, "_resolve_task_id", MagicMock(return_value="task-1"))
    snapshot_builder = MagicMock(return_value=[{"event": StreamEvent.WORKFLOW_FINISHED}])
    monkeypatch.setattr(service_module, "_build_snapshot_events", snapshot_builder)
    buffer_state = BufferState(
        queue=queue.Queue(),
        stop_event=Event(),
        done_event=Event(),
        task_id_ready=Event(),
        task_id_hint="task-1",
    )
    monkeypatch.setattr(service_module, "_start_buffering", MagicMock(return_value=buffer_state))

    # Act
    events = list(
        build_workflow_event_stream(
            app_mode=AppMode.WORKFLOW,
            workflow_run=workflow_run,
            tenant_id="tenant-1",
            app_id="app-1",
            session_maker=sqlite_session_factory,
            tool_providers=_TEST_TOOL_PROVIDERS,
            human_input_surface=HumanInputSurface.CONSOLE,
        )
    )

    # Assert
    assert events[0] == StreamEvent.PING
    assert events == [StreamEvent.PING, {"event": StreamEvent.WORKFLOW_FINISHED}]
    assert buffer_state.stop_event.is_set()


def test_is_terminal_event_respects_close_on_pause_flag() -> None:
    pause_event = {"event": "workflow_paused"}
    finish_event = {"event": "workflow_finished"}

    assert _is_terminal_event(pause_event, close_on_pause=True) is True
    assert _is_terminal_event(pause_event, close_on_pause=False) is False
    assert _is_terminal_event(finish_event, close_on_pause=False) is True


def test_build_snapshot_events_preserves_public_form_token(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    workflow_run = _build_workflow_run(WorkflowExecutionStatus.PAUSED)
    snapshot = _build_snapshot(WorkflowNodeExecutionStatus.PAUSED)
    resumption_context = _build_resumption_context("task-ctx")
    monkeypatch.setattr(
        service_module,
        "load_form_dispositions_by_form_id",
        lambda form_ids, session=None, surface=None: {
            "form-1": FormDisposition(form_token="wtok", approval_channels=[])
        },
    )
    expiration_time = _persist_human_input_form(sqlite_session_factory)
    pause_entity = _FakePauseEntity(
        pause_id="pause-1",
        workflow_run_id="run-1",
        paused_at_value=datetime(2024, 1, 1, tzinfo=UTC),
    )

    events = _build_checkpoint_snapshot_events(
        workflow_run=workflow_run,
        node_snapshots=[snapshot],
        task_id="task-ctx",
        message_context=None,
        pause_entity=pause_entity,
        resumption_context=resumption_context,
        session_maker=sqlite_session_factory,
        human_input_surface=HumanInputSurface.CONSOLE,
        node_executions={},
        tool_providers=_TEST_TOOL_PROVIDERS,
    )

    assert events[-2]["event"] == StreamEvent.HUMAN_INPUT_REQUIRED
    assert events[-2]["data"]["form_token"] == "wtok"
    assert events[-2]["data"]["form_version"] == "1"
    assert events[-2]["data"]["expiration_time"] == to_utc_timestamp(expiration_time)
    pause_data = events[-1]["data"]
    assert pause_data["reasons"][0]["form_token"] == "wtok"
    assert pause_data["reasons"][0]["form_version"] == "1"
    assert pause_data["reasons"][0]["expiration_time"] == to_utc_timestamp(expiration_time)


def _build_recipient_snapshot_events(
    session_maker: sessionmaker[Session],
    recipients: Sequence[HumanInputFormRecipient],
    *,
    surface: HumanInputSurface,
) -> list[Mapping[str, Any]]:
    """Replay a Web App run through the requested response surface.

    Persisting the recipients lets the real disposition query derive the same token
    and approval channels as the live path for the same recipient set.
    """
    workflow_run = _build_workflow_run(WorkflowExecutionStatus.PAUSED)
    snapshot = _build_snapshot(WorkflowNodeExecutionStatus.PAUSED)
    resumption_context = _build_resumption_context("task-ctx", invoke_from=InvokeFrom.WEB_APP)
    expiration_time = _persist_human_input_form(session_maker, recipients=recipients)
    pause_entity = _FakePauseEntity(
        pause_id="pause-1",
        workflow_run_id="run-1",
        paused_at_value=expiration_time,
    )

    return _build_checkpoint_snapshot_events(
        workflow_run=workflow_run,
        node_snapshots=[snapshot],
        task_id="task-ctx",
        message_context=None,
        pause_entity=pause_entity,
        resumption_context=resumption_context,
        session_maker=session_maker,
        human_input_surface=surface,
        node_executions={},
        tool_providers=_TEST_TOOL_PROVIDERS,
    )


@pytest.mark.parametrize("surface", [HumanInputSurface.SERVICE_API, HumanInputSurface.OPENAPI])
def test_reconnect_pause_without_web_app_recipient_emits_approval_channels(
    sqlite_session_factory: sessionmaker[Session],
    surface: HumanInputSurface,
) -> None:
    """Given only internal/email recipients, replay channels without an actionable API token."""
    events = _build_recipient_snapshot_events(
        sqlite_session_factory,
        surface=surface,
        recipients=[
            HumanInputFormRecipient(
                form_id="form-1",
                delivery_id="delivery-1",
                recipient_type=RecipientType.EMAIL_MEMBER,
                recipient_payload="{}",
                access_token="email-token",
            ),
            HumanInputFormRecipient(
                form_id="form-1",
                delivery_id="delivery-2",
                recipient_type=RecipientType.BACKSTAGE,
                recipient_payload="{}",
                access_token="backstage-token",
            ),
        ],
    )

    human_input_event = events[-2]
    assert human_input_event["event"] == StreamEvent.HUMAN_INPUT_REQUIRED
    assert human_input_event["data"]["form_token"] is None
    assert human_input_event["data"]["approval_channels"] == ["console", "email"]

    pause_data = events[-1]["data"]
    assert pause_data["reasons"][0]["form_token"] is None
    assert pause_data["reasons"][0]["approval_channels"] == ["console", "email"]


@pytest.mark.parametrize("surface", [HumanInputSurface.SERVICE_API, HumanInputSurface.OPENAPI])
def test_reconnect_pause_with_web_app_recipient_sets_token_and_channels(
    sqlite_session_factory: sessionmaker[Session],
    surface: HumanInputSurface,
) -> None:
    """Given web and backstage recipients, replay the stored web token on either API surface."""
    events = _build_recipient_snapshot_events(
        sqlite_session_factory,
        surface=surface,
        recipients=[
            HumanInputFormRecipient(
                form_id="form-1",
                delivery_id="delivery-1",
                recipient_type=RecipientType.STANDALONE_WEB_APP,
                recipient_payload="{}",
                access_token="web-app-token",
            ),
            HumanInputFormRecipient(
                form_id="form-1",
                delivery_id="delivery-2",
                recipient_type=RecipientType.BACKSTAGE,
                recipient_payload="{}",
                access_token="backstage-token",
            ),
        ],
    )

    human_input_event = events[-2]
    assert human_input_event["event"] == StreamEvent.HUMAN_INPUT_REQUIRED
    assert human_input_event["data"]["form_token"] == "web-app-token"
    assert human_input_event["data"]["approval_channels"] == ["console"]

    pause_data = events[-1]["data"]
    assert pause_data["reasons"][0]["form_token"] == "web-app-token"
    assert pause_data["reasons"][0]["approval_channels"] == ["console"]


@pytest.mark.parametrize(
    ("surface", "include_web_recipient", "expected_token", "expected_channels"),
    [
        (HumanInputSurface.WEB_APP, True, "web-app-token", ["console", "email"]),
        (HumanInputSurface.WEB_APP, False, None, ["console", "email"]),
        (HumanInputSurface.CONSOLE, True, "backstage-token", ["email", "web_app"]),
    ],
)
def test_reconnect_uses_current_surface_for_web_app_run(
    sqlite_session_factory: sessionmaker[Session],
    surface: HumanInputSurface,
    include_web_recipient: bool,
    expected_token: str | None,
    expected_channels: list[str],
) -> None:
    recipient_tokens = [
        (RecipientType.BACKSTAGE, "backstage-token"),
        (RecipientType.EMAIL_MEMBER, "email-token"),
    ]
    if include_web_recipient:
        recipient_tokens.append((RecipientType.STANDALONE_WEB_APP, "web-app-token"))
    events = _build_recipient_snapshot_events(
        sqlite_session_factory,
        recipients=[
            HumanInputFormRecipient(
                form_id="form-1",
                delivery_id=f"delivery-{index}",
                recipient_type=recipient_type,
                recipient_payload="{}",
                access_token=token,
            )
            for index, (recipient_type, token) in enumerate(recipient_tokens)
        ],
        surface=surface,
    )

    human_input_data = events[-2]["data"]
    pause_reason = events[-1]["data"]["reasons"][0]
    assert human_input_data["form_token"] == pause_reason["form_token"] == expected_token
    assert human_input_data["approval_channels"] == pause_reason["approval_channels"] == expected_channels


def test_build_snapshot_events_resolves_pause_reason_select_options(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    workflow_run = _build_workflow_run(WorkflowExecutionStatus.PAUSED)
    snapshot = _build_snapshot(WorkflowNodeExecutionStatus.PAUSED)
    resumption_context = _build_resumption_context("task-ctx", select_options=["approve", "reject"])
    monkeypatch.setattr(
        service_module,
        "load_form_dispositions_by_form_id",
        lambda form_ids, session=None, surface=None: {
            "form-1": FormDisposition(form_token="wtok", approval_channels=[])
        },
    )
    _persist_human_input_form(
        sqlite_session_factory,
        inputs=[
            SelectInputConfig(
                output_variable_name="decision",
                option_source=StringListSource(
                    type=ValueSourceType.VARIABLE,
                    selector=["start", "options"],
                    value=[],
                ),
            )
        ],
    )
    pause_entity = _FakePauseEntity(
        pause_id="pause-1",
        workflow_run_id="run-1",
        paused_at_value=datetime(2024, 1, 1, tzinfo=UTC),
    )

    events = _build_checkpoint_snapshot_events(
        workflow_run=workflow_run,
        node_snapshots=[snapshot],
        task_id="task-ctx",
        message_context=None,
        pause_entity=pause_entity,
        resumption_context=resumption_context,
        session_maker=sqlite_session_factory,
        human_input_surface=HumanInputSurface.CONSOLE,
        node_executions={},
        tool_providers=_TEST_TOOL_PROVIDERS,
    )

    human_input_event = events[-2]
    assert human_input_event["data"]["inputs"][0]["option_source"]["value"] == ["approve", "reject"]

    pause_event = events[-1]
    assert pause_event["data"]["reasons"][0]["inputs"][0]["option_source"]["value"] == ["approve", "reject"]


def test_build_workflow_event_stream_loads_pause_tokens_without_flask_app_context(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    workflow_run = _build_workflow_run_additional(status=WorkflowExecutionStatus.PAUSED)
    topic = _Topic(_StaticSubscription())
    pause_entity = _FakePauseEntity(
        pause_id="pause-1",
        workflow_run_id="run-1",
        paused_at_value=datetime(2024, 1, 1, tzinfo=UTC),
    )
    workflow_run_repo = SimpleNamespace(get_workflow_pause=MagicMock(return_value=pause_entity))
    node_repo = SimpleNamespace(get_execution_snapshots_by_workflow_run=MagicMock(return_value=[]))
    factory = SimpleNamespace(
        create_api_workflow_run_repository=MagicMock(return_value=workflow_run_repo),
        create_api_workflow_node_execution_repository=MagicMock(return_value=node_repo),
    )
    monkeypatch.setattr(service_module, "WorkflowRepositoryFactory", factory)
    monkeypatch.setattr(service_module.WorkflowEventStream, "get_response_topic", MagicMock(return_value=topic))
    monkeypatch.setattr(
        service_module, "_load_resumption_context", MagicMock(return_value=_build_resumption_context("task-1"))
    )
    monkeypatch.setattr(
        service_module,
        "load_form_dispositions_by_form_id",
        lambda form_ids, session=None, surface=None: {
            "form-1": FormDisposition(form_token="wtok", approval_channels=[])
        },
    )

    expiration_time = _persist_human_input_form(sqlite_session_factory)

    events = list(
        build_workflow_event_stream(
            app_mode=AppMode.WORKFLOW,
            workflow_run=workflow_run,
            tenant_id="tenant-1",
            app_id="app-1",
            session_maker=sqlite_session_factory,
            tool_providers=_TEST_TOOL_PROVIDERS,
            human_input_surface=HumanInputSurface.CONSOLE,
        )
    )

    pause_event = cast(Mapping[str, Any], events[-1])
    assert pause_event["event"] == StreamEvent.WORKFLOW_PAUSED
    assert pause_event["data"]["reasons"][0]["form_token"] == "wtok"
    assert pause_event["data"]["reasons"][0]["expiration_time"] == to_utc_timestamp(expiration_time)


def _human_input_reason(form_id: str) -> HumanInputRequired:
    return HumanInputRequired(
        form_id=form_id,
        form_content="content",
        node_id=f"node-{form_id}",
        node_title="Human Input",
    )


def _build_paused_snapshot_events(
    session_maker: sessionmaker[Session],
    forms: Mapping[str, HumanInputFormStatus],
    *,
    pause_reason_form_ids: Sequence[str] | None = None,
    surface: HumanInputSurface = HumanInputSurface.CONSOLE,
) -> list[Mapping[str, Any]]:
    for form_id, status in forms.items():
        _persist_human_input_form(session_maker, form_id=form_id, node_id=f"node-{form_id}", status=status)
    reason_form_ids = list(forms) if pause_reason_form_ids is None else pause_reason_form_ids
    pause_entity = _FakePauseEntity(
        pause_id="pause-1",
        workflow_run_id="run-1",
        paused_at_value=datetime(2024, 1, 1, tzinfo=UTC),
        pause_reasons=[_human_input_reason(form_id) for form_id in reason_form_ids],
    )
    return _build_checkpoint_snapshot_events(
        workflow_run=_build_workflow_run(WorkflowExecutionStatus.PAUSED),
        node_snapshots=[_build_snapshot(WorkflowNodeExecutionStatus.PAUSED)],
        task_id="task-ctx",
        message_context=None,
        pause_entity=pause_entity,
        resumption_context=_build_resumption_context("task-ctx", pause_reasons=pause_entity.pause_reasons),
        session_maker=session_maker,
        human_input_surface=surface,
        node_executions={},
        tool_providers=_TEST_TOOL_PROVIDERS,
    )


def test_reconnect_external_wait_preserves_published_execution_id(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    reason = ExternalWait(
        wait_type=EXTERNAL_AGENT_WAIT_TYPE,
        wait_id="invocation-1",
        node_id="external-1",
        node_title="External Agent",
        node_execution_id="execution-1",
        frame_id="root",
    )
    context = _build_resumption_context("task-ctx", pause_reasons=[])
    state = RuntimeState.from_snapshot(context.serialized_graph_runtime_state)
    state.graph_execution.pause(reason)
    context = context.model_copy(update={"serialized_graph_runtime_state": state.dumps()})
    events = _build_checkpoint_snapshot_events(
        tool_providers=_TEST_TOOL_PROVIDERS,
        workflow_run=_build_workflow_run(WorkflowExecutionStatus.PAUSED),
        node_snapshots=[],
        task_id="task-ctx",
        message_context=None,
        pause_entity=_FakePauseEntity(
            pause_id="pause-1",
            workflow_run_id="run-1",
            paused_at_value=datetime(2024, 1, 1, tzinfo=UTC),
        ),
        resumption_context=context,
        session_maker=sqlite_session_factory,
        human_input_surface=HumanInputSurface.CONSOLE,
        node_executions={},
    )
    assert events[-1]["event"] == StreamEvent.WORKFLOW_PAUSED
    assert events[-1]["data"]["reasons"] == [reason.model_dump(mode="json") | {"execution_id": "execution-1"}]


class _PausedRunRepo:
    def __init__(self, pause_entity: _FakePauseEntity) -> None:
        self._pause_entity = pause_entity

    def get_workflow_pause(self, _workflow_run_id: str) -> WorkflowPauseEntity:
        return self._pause_entity

    def get_legacy_pause_reasons(self, _session: Session, _pause_id: str) -> Sequence[HumanInputRequired]:
        return self._pause_entity.pause_reasons or ()


class _EmptyNodeRepo:
    def get_execution_snapshots_by_workflow_run(self, **_kwargs: object) -> list[WorkflowNodeExecutionSnapshot]:
        return []


def _event_types(events: Sequence[Mapping[str, Any]]) -> list[str]:
    return [event["event"] for event in events]


@pytest.mark.parametrize(
    "closed_status",
    [HumanInputFormStatus.SUBMITTED, HumanInputFormStatus.TIMEOUT, HumanInputFormStatus.EXPIRED],
)
def test_snapshot_omits_forms_that_are_no_longer_waiting(
    sqlite_session_factory: sessionmaker[Session],
    closed_status: HumanInputFormStatus,
) -> None:
    events = _build_paused_snapshot_events(sqlite_session_factory, {"form-1": closed_status})

    assert StreamEvent.HUMAN_INPUT_REQUIRED not in _event_types(events)
    assert StreamEvent.WORKFLOW_PAUSED not in _event_types(events)


def test_snapshot_omits_pause_when_form_row_is_missing(sqlite_session_factory: sessionmaker[Session]) -> None:
    events = _build_paused_snapshot_events(sqlite_session_factory, {}, pause_reason_form_ids=["form-unknown"])

    assert _event_types(events) == ["workflow_started", "node_started", "node_finished"]


def test_snapshot_replays_waiting_form_and_pause(sqlite_session_factory: sessionmaker[Session]) -> None:
    events = _build_paused_snapshot_events(sqlite_session_factory, {"form-1": HumanInputFormStatus.WAITING})

    assert _event_types(events)[-2:] == [StreamEvent.HUMAN_INPUT_REQUIRED, StreamEvent.WORKFLOW_PAUSED]
    assert events[-2]["data"]["form_id"] == "form-1"
    assert [reason["form_id"] for reason in events[-1]["data"]["reasons"]] == ["form-1"]


@pytest.mark.parametrize("surface", list(HumanInputSurface))
def test_published_app_surfaces_replay_a_pause_without_token_usage(
    sqlite_session_factory: sessionmaker[Session], surface: HumanInputSurface
) -> None:
    events = _build_paused_snapshot_events(
        sqlite_session_factory, {"form-1": HumanInputFormStatus.WAITING}, surface=surface
    )
    hidden = surface in {HumanInputSurface.WEB_APP, HumanInputSurface.OPENAPI}
    assert ("total_tokens" not in events[-1]["data"]) is hidden


def test_snapshot_replays_only_waiting_forms_when_mixed(sqlite_session_factory: sessionmaker[Session]) -> None:
    events = _build_paused_snapshot_events(
        sqlite_session_factory,
        {"form-1": HumanInputFormStatus.SUBMITTED, "form-2": HumanInputFormStatus.WAITING},
    )

    human_input_events = [event for event in events if event["event"] == StreamEvent.HUMAN_INPUT_REQUIRED]
    assert [event["data"]["form_id"] for event in human_input_events] == ["form-2"]
    pause_data = events[-1]["data"]
    assert events[-1]["event"] == StreamEvent.WORKFLOW_PAUSED
    assert [reason["form_id"] for reason in pause_data["reasons"]] == ["form-2"]
    assert pause_data["paused_nodes"] == ["node-form-2"]


def test_stream_continues_with_live_events_when_all_forms_submitted(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    workflow_run = _build_workflow_run_additional(status=WorkflowExecutionStatus.PAUSED)
    pause_entity = _FakePauseEntity(
        pause_id="pause-1",
        workflow_run_id="run-1",
        paused_at_value=datetime(2024, 1, 1, tzinfo=UTC),
        pause_reasons=[_human_input_reason("form-1")],
    )
    factory = service_module.WorkflowRepositoryFactory
    monkeypatch.setattr(factory, "create_api_workflow_run_repository", lambda _sm: _PausedRunRepo(pause_entity))
    monkeypatch.setattr(factory, "create_api_workflow_node_execution_repository", lambda _sm: _EmptyNodeRepo())
    topic = _Topic(_StaticSubscription())
    monkeypatch.setattr(service_module.WorkflowEventStream, "get_response_topic", lambda *_args: topic)
    resumption_context = _build_resumption_context("task-1")
    monkeypatch.setattr(service_module, "_load_resumption_context", lambda _pause_entity: resumption_context)
    live_finished = {"event": StreamEvent.WORKFLOW_FINISHED.value, "task_id": "task-1"}
    buffer_state = BufferState(
        queue=queue.Queue(),
        stop_event=Event(),
        done_event=Event(),
        task_id_ready=Event(),
        task_id_hint="task-1",
    )
    buffer_state.queue.put(live_finished)
    monkeypatch.setattr(service_module, "_start_buffering", lambda _subscription: buffer_state)
    _persist_human_input_form(sqlite_session_factory, status=HumanInputFormStatus.SUBMITTED)

    events = list(
        build_workflow_event_stream(
            app_mode=AppMode.WORKFLOW,
            workflow_run=workflow_run,
            tenant_id="tenant-1",
            app_id="app-1",
            session_maker=sqlite_session_factory,
            tool_providers=_TEST_TOOL_PROVIDERS,
            human_input_surface=HumanInputSurface.CONSOLE,
            close_on_pause=True,
        )
    )

    assert events[-1] == live_finished
    snapshot_types = [event["event"] for event in events if isinstance(event, Mapping)]
    assert StreamEvent.WORKFLOW_PAUSED not in snapshot_types
    assert StreamEvent.HUMAN_INPUT_REQUIRED not in snapshot_types


@pytest.mark.parametrize("saved_run_id", ["run-1", "other-run"])
@pytest.mark.parametrize("app_mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
def test_authorized_snapshot_indexes_legacy_pause_for_stop(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    saved_run_id: str,
    app_mode: AppMode,
) -> None:
    task_id = "ccbd2ed3-013f-4de1-82b5-a38356203f8f"
    run = _build_workflow_run(WorkflowExecutionStatus.PAUSED)
    pause = WorkflowPause(workflow_id=run.workflow_id, workflow_run_id=run.id, state_object_key="legacy-state")
    sqlite_session.add_all([run, pause])
    sqlite_session.commit()
    repository = DifyAPISQLAlchemyWorkflowRunRepository(sqlite_session_factory)
    assert (
        repository.stop_paused_workflow_task(tenant_id=run.tenant_id, app_id=run.app_id, task_id=task_id, owner=None)
        is None
    )
    context = (
        _build_resumption_context(task_id)
        if app_mode == AppMode.WORKFLOW
        else _build_advanced_chat_resumption_context("conv-1")
    )
    generate_entity = context.get_generate_entity()
    generate_entity.task_id = task_id
    if isinstance(generate_entity, AdvancedChatAppGenerateEntity):
        generate_entity.workflow_run_id = saved_run_id
    else:
        generate_entity.workflow_execution_id = saved_run_id
    monkeypatch.setattr(service_module, "_load_resumption_context", lambda _: context)
    monkeypatch.setattr(
        service_module.WorkflowRepositoryFactory, "create_api_workflow_run_repository", lambda _: repository
    )
    node_repository = DifyAPISQLAlchemyWorkflowNodeExecutionRepository(sqlite_session_factory)
    monkeypatch.setattr(
        service_module.WorkflowRepositoryFactory,
        "create_api_workflow_node_execution_repository",
        lambda _: node_repository,
    )
    stream = build_workflow_event_stream(
        app_mode=app_mode,
        workflow_run=run,
        tenant_id=run.tenant_id,
        app_id=run.app_id,
        session_maker=sqlite_session_factory,
        tool_providers=_TEST_TOOL_PROVIDERS,
        human_input_surface=HumanInputSurface.CONSOLE,
    )
    stream.close()
    sqlite_session.expire_all()
    assert run.task_id == (task_id if saved_run_id == run.id else None)
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.delete", lambda _: None)
    stopped = repository.stop_paused_workflow_task(
        tenant_id=run.tenant_id, app_id=run.app_id, task_id=task_id, owner=None
    )
    assert (stopped is not None) is (saved_run_id == run.id)
