from __future__ import annotations

import errno
import json
import logging
import queue
import socket
import uuid
from collections.abc import Callable, Generator, Iterator, Mapping
from contextlib import nullcontext
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Never
from unittest.mock import ANY, MagicMock

import pytest
from flask import Flask
from pydantic import BaseModel
from redis import Connection, ConnectionPool, Redis
from redis import exceptions as redis_errors
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.apps.advanced_chat.app_generator import AdvancedChatAppGenerator
from core.app.apps.advanced_chat.generate_task_pipeline import (
    AdvancedChatAppGenerateTaskPipeline,
    ConversationSnapshot,
    MessageSnapshot,
    WorkflowSnapshot,
)
from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.base_app_queue_manager import PublishFrom
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.apps.streaming_utils import STREAM_COMPLETE_SIGNAL
from core.app.apps.workflow.app_generator import WorkflowAppGenerator
from core.app.entities.app_invoke_entities import (
    AdvancedChatAppGenerateEntity,
    InvokeFrom,
    UserFrom,
    WorkflowAppGenerateEntity,
)
from core.app.entities.queue_entities import QueueTextChunkEvent, QueueWorkflowPausedEvent, QueueWorkflowStartedEvent
from core.app.layers.pause_state_persist_layer import (
    PauseStateLayerConfig,
    WorkflowResumptionContext,
    _AdvancedChatAppGenerateEntityWrapper,
    _WorkflowGenerateEntityWrapper,
)
from core.workflow.system_variables import build_system_variables
from enums import DeploymentEdition
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from graphon.engine.filter import ResponseStreamFilter
from graphon.entities import WorkflowStartReason
from graphon.enums import WorkflowExecutionStatus
from graphon.runtime import RuntimeState, VariablePool
from libs.broadcast_channel.redis.sharded_channel import ShardedTopic
from libs.broadcast_channel.redis.streams_channel import StreamsTopic
from models.account import Account
from models.enums import ConversationFromSource, CreatorUserRole, MessageStatus, WorkflowRunTriggeredFrom
from models.model import App, AppMode, Conversation, Message
from models.workflow import Workflow, WorkflowPause, WorkflowRun, WorkflowType
from repositories.entities.workflow_pause import WorkflowPauseEntity
from repositories.sqlalchemy_api_workflow_run_repository import (
    DifyAPISQLAlchemyWorkflowRunRepository,
    WorkflowRunNotPausedError,
    _WorkflowRunError,
)
from tasks import async_workflow_tasks
from tasks.app_generate import workflow_execute_task as workflow_execute_task_module
from tasks.app_generate.workflow_execute_task import (
    AppExecutionParams,
    _AppRunner,
    _publish_streaming_response,
    _resume_advanced_chat,
    _resume_app_execution,
    _resume_workflow,
)


@pytest.fixture
def trigger_execution_services(app: Flask, sqlite_session_factory: sessionmaker[Session]) -> Iterator[None]:
    redis = RedisClientWrapper()
    client = Redis()
    redis.initialize(client)
    services = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=DeploymentEdition.COMMUNITY,
        initialization_password="",
        redis=redis,
    )
    previous = app.extensions.get("application_services")
    app.extensions["application_services"] = services
    try:
        yield
    finally:
        client.close()
        if previous is None:
            app.extensions.pop("application_services")
        else:
            app.extensions["application_services"] = previous


class _StreamEventModel(BaseModel):
    event: object | None = None
    task_id: object | None = None
    message: object | None = None


class _ResponsePublisher(queue.Queue[bytes]):
    """Preserve actual published payloads in a FIFO queue without Redis I/O."""

    def __init__(self) -> None:
        """Start with an empty queue and no failures scheduled at one-based publish positions."""
        super().__init__()
        self.attempts: list[bytes] = []
        self.failures: dict[int, Exception] = {}

    def publish(self, payload: bytes) -> None:
        """Record each attempt and enqueue the payload only if its publication succeeds."""
        self.attempts.append(payload)
        error = self.failures.get(len(self.attempts))
        if error is not None:
            raise error
        self.put(payload)


@pytest.fixture
def response_publisher(monkeypatch: pytest.MonkeyPatch) -> _ResponsePublisher:
    publisher = _ResponsePublisher()
    monkeypatch.setattr(
        workflow_execute_task_module.MessageBasedAppGenerator,
        "get_response_topic",
        lambda *_args, **_kwargs: publisher,
    )
    return publisher


def _build_advanced_chat_generate_entity(conversation_id: str | None) -> AdvancedChatAppGenerateEntity:
    return AdvancedChatAppGenerateEntity(
        task_id="task-id",
        inputs={},
        files=[],
        user_id="user-id",
        stream=True,
        invoke_from=InvokeFrom.WEB_APP,
        query="query",
        conversation_id=conversation_id,
    )


def _build_workflow_generate_entity(stream: bool) -> WorkflowAppGenerateEntity:
    return WorkflowAppGenerateEntity(
        user_from=UserFrom.END_USER,
        task_id="task-id",
        inputs={},
        files=[],
        user_id="user-id",
        stream=stream,
        invoke_from=InvokeFrom.WEB_APP,
        workflow_execution_id="workflow-run-id",
    )


def _single_event_generator(payload):
    yield payload


def _decode_published_payload(payload: bytes) -> dict[str, object] | str:
    return json.loads(payload.decode())


def _published_payloads(topic: MagicMock) -> list[dict[str, object] | str]:
    return [_decode_published_payload(call.args[0]) for call in topic.publish.call_args_list]


def _make_account(*, account_id: str = "account-id") -> Account:
    account = Account(name="Workflow Runner", email=f"{account_id}@example.com")
    account.id = account_id
    return account


def _make_app(*, app_id: str = "app-id", tenant_id: str = "resource-tenant-id") -> App:
    return App(
        id=app_id,
        tenant_id=tenant_id,
        name="Test App",
        mode=AppMode.ADVANCED_CHAT,
        enable_site=True,
        enable_api=True,
    )


def _make_workflow(*, workflow_id: str = "workflow-id", app_id: str = "app-id") -> Workflow:
    return Workflow(
        id=workflow_id,
        tenant_id="resource-tenant-id",
        app_id=app_id,
        type=WorkflowType.CHAT,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        _features="{}",
        created_by="workflow-owner",
        _environment_variables=[],
        _conversation_variables=[],
        _rag_pipeline_variables=[],
    )


def _make_conversation(*, conversation_id: str = "conversation-id", app_id: str = "app-id") -> Conversation:
    return Conversation(
        id=conversation_id,
        app_id=app_id,
        mode=AppMode.ADVANCED_CHAT,
        name="Test Conversation",
        _inputs={},
        from_source=ConversationFromSource.API,
    )


def _make_message(*, conversation_id: str = "conversation-id", workflow_run_id: str = "workflow-run-id") -> Message:
    return Message(
        id="message-id",
        app_id="app-id",
        conversation_id=conversation_id,
        _inputs={},
        query="query",
        message={"role": "user", "content": "query"},
        answer="answer",
        message_unit_price=Decimal(0),
        answer_unit_price=Decimal(0),
        currency="USD",
        from_source=ConversationFromSource.API,
        workflow_run_id=workflow_run_id,
    )


def _make_workflow_run(
    *,
    workflow_run_id: str = "workflow-run-id",
    workflow_id: str = "workflow-id",
    created_by: str = "account-id",
    tenant_id: str = "resource-tenant-id",
) -> WorkflowRun:
    return WorkflowRun(
        id=workflow_run_id,
        tenant_id=tenant_id,
        app_id="app-id",
        workflow_id=workflow_id,
        type=WorkflowType.CHAT,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.RUNNING,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=created_by,
    )


def _persist_app_and_workflow(session_factory: sessionmaker[Session]) -> None:
    app = App(
        id="app-id",
        tenant_id="tenant-id",
        name="Test App",
        mode=AppMode.ADVANCED_CHAT,
        enable_site=True,
        enable_api=True,
    )
    workflow = Workflow(
        id="workflow-id",
        tenant_id="tenant-id",
        app_id=app.id,
        type=WorkflowType.CHAT,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        _features="{}",
        created_by="workflow-owner",
        _environment_variables=[],
        _conversation_variables=[],
        _rag_pipeline_variables=[],
    )
    with session_factory.begin() as session:
        session.add_all([app, workflow])


def _persist_resumption_models(
    session_factory: sessionmaker[Session],
    *,
    workflow_run_id: str,
    conversation_id: str | None = None,
) -> None:
    app = App(
        id="app-id",
        tenant_id="tenant-id",
        name="Test App",
        mode=AppMode.ADVANCED_CHAT,
        enable_site=True,
        enable_api=True,
    )
    workflow = Workflow(
        id="wf-id",
        tenant_id="tenant-id",
        app_id=app.id,
        type=WorkflowType.CHAT,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        _features="{}",
        created_by="workflow-owner",
        _environment_variables=[],
        _conversation_variables=[],
        _rag_pipeline_variables=[],
    )
    workflow_run = WorkflowRun(
        id=workflow_run_id,
        task_id="task-id",
        tenant_id="tenant-id",
        app_id=app.id,
        workflow_id=workflow.id,
        type=WorkflowType.CHAT,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version=workflow.version,
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.RUNNING,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-id",
    )

    with session_factory.begin() as session:
        session.add_all([app, workflow, workflow_run])
        if conversation_id is None:
            return

        conversation = Conversation(
            id=conversation_id,
            app_id=app.id,
            mode=AppMode.ADVANCED_CHAT,
            name="Test Conversation",
            _inputs={},
            from_source=ConversationFromSource.API,
        )
        messages = [
            Message(
                id="older-message-id",
                app_id=app.id,
                conversation_id=conversation.id,
                _inputs={},
                query="older matching message",
                message={"role": "user", "content": "older"},
                answer="older",
                message_unit_price=Decimal(0),
                answer_unit_price=Decimal(0),
                currency="USD",
                from_source=ConversationFromSource.API,
                workflow_run_id=workflow_run_id,
            ),
            Message(
                id="expected-message-id",
                app_id=app.id,
                conversation_id=conversation.id,
                _inputs={},
                query="newer matching message",
                message={"role": "user", "content": "expected"},
                answer="expected",
                message_unit_price=Decimal(0),
                answer_unit_price=Decimal(0),
                currency="USD",
                from_source=ConversationFromSource.API,
                workflow_run_id=workflow_run_id,
            ),
            Message(
                id="other-run-message-id",
                app_id=app.id,
                conversation_id=conversation.id,
                _inputs={},
                query="newest message from another run",
                message={"role": "user", "content": "other run"},
                answer="other run",
                message_unit_price=Decimal(0),
                answer_unit_price=Decimal(0),
                currency="USD",
                from_source=ConversationFromSource.API,
                workflow_run_id="other-run-id",
            ),
        ]
        for message, created_at in zip(
            messages,
            (datetime(2025, 1, 1), datetime(2025, 1, 2), datetime(2025, 1, 3)),
            strict=True,
        ):
            message.created_at = created_at
        session.add(conversation)
        session.add_all(messages)


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        ({"event": "workflow_started"}, "workflow_started"),
        ({"event": 123}, "123"),
        (_StreamEventModel(event="workflow_started"), "workflow_started"),
        (_StreamEventModel(event=123), "123"),
        ({}, None),
        (_StreamEventModel(), None),
        ("workflow_started", None),
    ],
)
def test_get_event_name(event: object, expected: str | None):
    assert workflow_execute_task_module._get_event_name(event) == expected


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        ({"task_id": "task-id"}, "task-id"),
        (_StreamEventModel(task_id="task-id"), "task-id"),
        ({"task_id": 123}, None),
        (_StreamEventModel(task_id=123), None),
        ({"task_id": ""}, None),
        (_StreamEventModel(), None),
        ("task-id", None),
    ],
)
def test_get_task_id(event: object, expected: str | None):
    assert workflow_execute_task_module._get_task_id(event) == expected


@pytest.mark.parametrize(
    ("event", "expected"),
    [
        ({"message": "workflow error"}, "workflow error"),
        (_StreamEventModel(message="workflow error"), "workflow error"),
        ({"message": ""}, None),
        ({"message": 123}, None),
        ({}, None),
        ("workflow error", None),
    ],
)
def test_get_error_message(event: str | Mapping[str, object] | BaseModel, expected: str | None):
    assert workflow_execute_task_module._get_error_message(event) == expected


@pytest.fixture
def mock_topic(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    topic = MagicMock()
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.MessageBasedAppGenerator.get_response_topic",
        lambda *_args, **_kwargs: topic,
    )
    return topic


def test_publish_streaming_response_with_uuid(mock_topic: MagicMock):
    workflow_run_id = uuid.uuid4()
    response_stream = iter(
        [
            {"event": "workflow_started", "task_id": "task-id"},
            {"event": "workflow_finished", "task_id": "task-id", "data": {"status": "succeeded"}},
        ]
    )

    _publish_streaming_response(
        response_stream,
        workflow_run_id,
        app_mode=AppMode.ADVANCED_CHAT,
        workflow_id="workflow-id",
        inputs={},
        started_reason=WorkflowStartReason.INITIAL,
    )

    payloads = _published_payloads(mock_topic)
    assert [payload["event"] for payload in payloads] == ["workflow_started", "workflow_finished"]


def test_publish_streaming_response_coerces_string_uuid(mock_topic: MagicMock):
    workflow_run_id = uuid.uuid4()
    response_stream = iter([{"event": "workflow_paused", "task_id": "task-id"}])

    _publish_streaming_response(
        response_stream,
        str(workflow_run_id),
        app_mode=AppMode.ADVANCED_CHAT,
        workflow_id="workflow-id",
        inputs={},
        started_reason=WorkflowStartReason.INITIAL,
    )

    payloads = _published_payloads(mock_topic)
    assert [payload["event"] for payload in payloads] == ["workflow_paused"]


@pytest.mark.parametrize("command", ["XADD", "SPUBLISH"])
@pytest.mark.parametrize("failure", ["direct", "errno", "cause", "context"])
def test_chatflow_saves_message_after_stream_publish_broken_pipe(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
    command: str,
    failure: str,
) -> None:
    """A dropped chunk must not stop consumption before the message commit and successful finish."""
    attempts: list[dict[str, object]] = []
    pipe: OSError = BrokenPipeError("private diagnostic")
    if failure in {"errno", "context"}:
        # OSError(errno.EPIPE, ...) would automatically construct a BrokenPipeError.
        pipe = OSError("private diagnostic")
        pipe.errno = errno.EPIPE
    wrapped = redis_errors.ConnectionError("private Redis diagnostic")

    def raise_wrapped() -> Never:
        """Let Python attach the active pipe error as implicit context."""
        raise wrapped

    def execute_command(name: str, *args: object, **_kwargs: object) -> int:
        assert name == command
        payload = args[-1]
        assert isinstance(payload, bytes)
        attempts.append(json.loads(payload))
        if len(attempts) == 2:
            if failure in {"direct", "errno"}:
                raise pipe
            try:
                raise pipe
            except OSError as exc:
                if failure == "cause":
                    raise wrapped from exc
                raise_wrapped()
        return 1

    metadata = {"usage": {"total_tokens": 7}}

    def save_message() -> None:
        with sqlite_session_factory.begin() as session:
            message = session.get_one(Message, "message-id")
            message.answer = "private answer"
            message.message_metadata = json.dumps(metadata)

    def response_stream() -> Generator[Mapping[str, object]]:
        yield {"event": "workflow_started"}
        yield {"event": "message", "answer": "private answer"}
        assert pipe.__traceback__ is None
        assert wrapped.__traceback__ is None
        if failure == "context":
            assert wrapped.__cause__ is None
            assert not wrapped.__suppress_context__
            assert wrapped.__context__ is pipe
        save_message()
        yield {"event": "message_end"}
        yield {"event": "workflow_finished", "data": {"status": "succeeded"}}

    with sqlite_session_factory.begin() as session:
        message = _make_message()
        message.answer = ""
        session.add(message)

    with Redis() as client:
        monkeypatch.setattr(client, "execute_command", execute_command)
        topic = StreamsTopic(client, "test", retention_seconds=0) if command == "XADD" else ShardedTopic(client, "test")
        monkeypatch.setattr(
            workflow_execute_task_module.MessageBasedAppGenerator, "get_response_topic", lambda *_: topic
        )
        _publish_streaming_response(
            response_stream(), "workflow-run-id", AppMode.ADVANCED_CHAT, "workflow-id", {}, WorkflowStartReason.INITIAL
        )

    with sqlite_session_factory() as session:
        saved = session.get_one(Message, "message-id")
        assert saved.answer == "private answer"
        assert saved.message_metadata_dict == metadata
    assert [event["event"] for event in attempts] == ["workflow_started", "message", "message_end", "workflow_finished"]
    terminal = attempts[-1]["data"]
    assert isinstance(terminal, dict)
    assert terminal["status"] == "succeeded"
    assert "workflow-run-id" in caplog.text
    assert "private" not in caplog.text


@pytest.mark.parametrize("fallback_fails", [False, True])
def test_terminal_broken_pipe_attempts_fallback_once(
    response_publisher: _ResponsePublisher, fallback_fails: bool
) -> None:
    """A broken terminal publish leaves the stream unfinished even if message_end was delivered."""
    response_publisher.failures[3] = BrokenPipeError()
    if fallback_fails:
        response_publisher.failures[4] = BrokenPipeError()
    events = [
        {"event": "workflow_started", "task_id": "task-id"},
        {"event": "message_end"},
        {"event": "workflow_finished", "data": {"status": "succeeded"}},
    ]

    _publish_streaming_response(
        events, "workflow-run-id", AppMode.ADVANCED_CHAT, "workflow-id", {}, WorkflowStartReason.INITIAL
    )

    attempts = response_publisher.attempts
    assert len(attempts) == 4
    assert [json.loads(payload) for payload in attempts[:3]] == events
    fallback = json.loads(attempts[-1])
    assert fallback["event"] == "workflow_finished"
    assert fallback["task_id"] == "task-id"
    assert fallback["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert fallback["data"]["error"] == "Workflow stream ended without a terminal event"
    assert response_publisher.qsize() == (2 if fallback_fails else 3)


def test_broken_pause_publish_persists_partial_answer_before_fallback(
    response_publisher: _ResponsePublisher, sqlite_session: Session
) -> None:
    """The Chatflow pipeline saves the partial answer and pause status only after yielding workflow_paused."""
    run = _make_workflow_run()
    run.status = WorkflowExecutionStatus.PAUSED
    message = _make_message()
    message.answer = ""
    sqlite_session.add_all([run, message])
    sqlite_session.commit()

    user = _make_account()
    entity = _build_advanced_chat_generate_entity(message.conversation_id)
    entity.user_id = user.id
    entity.workflow_run_id = run.id
    entity.app_config = WorkflowUIBasedAppConfig(
        tenant_id=run.tenant_id, app_id=run.app_id, app_mode=AppMode.ADVANCED_CHAT, workflow_id=run.workflow_id
    )
    manager = MessageBasedAppQueueManager(
        task_id=entity.task_id,
        user_id=entity.user_id,
        invoke_from=entity.invoke_from,
        conversation_id=message.conversation_id,
        app_mode=AppMode.ADVANCED_CHAT,
        message_id=message.id,
    )
    manager.graph_runtime_state = RuntimeState(
        workflow_id=run.workflow_id,
        variable_pool=VariablePool.from_bootstrap(
            system_variables=build_system_variables(workflow_execution_id=run.id)
        ),
        start_at=0.0,
    )
    pipeline = AdvancedChatAppGenerateTaskPipeline(
        application_generate_entity=entity,
        workflow=WorkflowSnapshot.from_workflow(_make_workflow()),
        queue_manager=manager,
        conversation=ConversationSnapshot.from_conversation(_make_conversation()),
        message=MessageSnapshot.from_message(message),
        user=user,
        stream=True,
        dialogue_count=1,
        draft_var_saver_factory=BaseAppGenerator._get_draft_var_saver_factory(
            entity.invoke_from, user, tenant_id=run.tenant_id
        ),
    )
    manager.publish(QueueWorkflowStartedEvent(), PublishFrom.APPLICATION_MANAGER)
    manager.publish(QueueTextChunkEvent(text="partial answer"), PublishFrom.APPLICATION_MANAGER)
    manager.publish(QueueWorkflowPausedEvent(paused_nodes=["approval"]), PublishFrom.APPLICATION_MANAGER)
    response_publisher.failures[3] = BrokenPipeError()

    _publish_streaming_response(
        pipeline._process_stream_response(),
        run.id,
        AppMode.ADVANCED_CHAT,
        run.workflow_id,
        {},
        WorkflowStartReason.INITIAL,
    )

    sqlite_session.refresh(message)
    assert message.answer == "partial answer"
    assert message.status == MessageStatus.PAUSED
    assert message.message_metadata_dict["usage"] is not None
    events = [json.loads(payload) for payload in response_publisher.attempts]
    assert [event["event"] for event in events] == [
        "workflow_started",
        "message",
        "workflow_paused",
        "workflow_finished",
    ]
    assert events[-1]["data"]["status"] == WorkflowExecutionStatus.FAILED


def test_dropped_workflow_start_does_not_complete_as_a_direct_reply(response_publisher: _ResponsePublisher) -> None:
    """A missed workflow start still requires a terminal event and a synthetic start on exhaustion."""
    response_publisher.failures[1] = BrokenPipeError()
    _publish_streaming_response(
        [{"event": "workflow_started"}, {"event": "message_end"}],
        "workflow-run-id",
        AppMode.ADVANCED_CHAT,
        "workflow-id",
        {},
        WorkflowStartReason.RESUMPTION,
    )

    events = [json.loads(payload) for payload in response_publisher.attempts]
    assert [event["event"] for event in events] == [
        "workflow_started",
        "message_end",
        "workflow_started",
        "workflow_finished",
    ]
    assert events[2]["data"]["reason"] == WorkflowStartReason.RESUMPTION
    assert events[3]["data"]["status"] == WorkflowExecutionStatus.FAILED


@pytest.mark.parametrize(
    "failure",
    [
        redis_errors.ConnectionError("broken pipe"),
        redis_errors.TimeoutError("timeout"),
        redis_errors.AuthenticationError("authentication failed"),
        redis_errors.ResponseError("command rejected"),
        ConnectionResetError("connection reset"),
        RuntimeError("non-Redis error"),
    ],
)
def test_non_pipe_publish_failure_propagates_after_fallback(
    response_publisher: _ResponsePublisher, failure: Exception
) -> None:
    """Only Redis connection errors can wrap a pipe failure, and cycles must terminate."""
    if isinstance(failure, RuntimeError | ConnectionResetError):
        failure.__cause__ = BrokenPipeError()
    elif isinstance(failure, redis_errors.ConnectionError):
        failure.__cause__ = failure
    _assert_publish_failure_propagates(response_publisher, failure)


@pytest.mark.parametrize(
    "failure",
    [
        redis_errors.AuthenticationError("authentication failed"),
        redis_errors.AuthorizationError("unauthorized"),
        redis_errors.BusyLoadingError("loading"),
        redis_errors.MaxConnectionsError("pool exhausted"),
        redis_errors.ExternalAuthProviderError("authentication provider failed"),
        ConnectionRefusedError(errno.ECONNREFUSED, "refused"),
    ],
    ids=lambda failure: type(failure).__name__,
)
def test_redis_reconnect_failure_propagates_after_old_socket_breaks(
    monkeypatch: pytest.MonkeyPatch, response_publisher: _ResponsePublisher, failure: Exception
) -> None:
    """Redis reconnects inside the old socket's error handler. Only the new failure explains the publish."""
    connection = Connection()
    pipe = BrokenPipeError("old socket")

    def can_read() -> Never:
        raise pipe

    def reconnect() -> Never:
        raise failure

    monkeypatch.setattr(connection, "can_read", can_read)
    monkeypatch.setattr(connection, "_connect", reconnect)
    pool = ConnectionPool()
    monkeypatch.setattr(pool, "make_connection", lambda: connection)
    with socket.socket() as old_socket:
        monkeypatch.setattr(connection, "_sock", old_socket)
        with pytest.raises(redis_errors.ConnectionError) as reconnect_error:
            pool.get_connection()

    assert failure.__context__ is pipe
    if isinstance(failure, ConnectionRefusedError):
        # redis-py 7.4 wraps socket failures with implicit context.
        assert reconnect_error.value.__context__ is failure
    else:
        assert reconnect_error.value is failure
    _assert_publish_failure_propagates(response_publisher, reconnect_error.value)
    assert pipe.__traceback__ is not None


def test_redis_failure_with_suppressed_pipe_context_propagates(response_publisher: _ResponsePublisher) -> None:
    """An explicitly suppressed context must not turn the current failure into a dropped publication."""

    def reconnect() -> Never:
        try:
            raise BrokenPipeError("old socket")
        except BrokenPipeError:
            raise redis_errors.ConnectionError("reconnect failed") from None

    with pytest.raises(redis_errors.ConnectionError) as raised:
        reconnect()

    assert isinstance(raised.value.__context__, BrokenPipeError)
    assert raised.value.__suppress_context__
    _assert_publish_failure_propagates(response_publisher, raised.value)


def _assert_publish_failure_propagates(response_publisher: _ResponsePublisher, failure: Exception) -> None:
    """Fail the second publish on a fresh topic and expect a failed terminal followed by the original exception."""
    response_publisher.failures[2] = failure

    with pytest.raises(type(failure)) as raised:
        _publish_streaming_response(
            [{"event": "workflow_started"}, {"event": "message"}],
            "workflow-run-id",
            AppMode.ADVANCED_CHAT,
            "workflow-id",
            {},
            WorkflowStartReason.INITIAL,
        )

    assert raised.value is failure
    assert len(response_publisher.attempts) == 3
    fallback = json.loads(response_publisher.attempts[-1])
    assert fallback["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert fallback["data"]["error"] == str(failure)


def test_generator_broken_pipe_propagates_even_if_fallback_breaks(response_publisher: _ResponsePublisher) -> None:
    """A generator failure keeps its own traceback and is never treated as a dropped publication."""
    response_publisher.failures[2] = BrokenPipeError("fallback")

    def response_stream() -> Generator[Mapping[str, object]]:
        yield {"event": "workflow_started"}
        raise BrokenPipeError("generator")

    with pytest.raises(BrokenPipeError, match="generator") as raised:
        _publish_streaming_response(
            response_stream(), "workflow-run-id", AppMode.ADVANCED_CHAT, "workflow-id", {}, WorkflowStartReason.INITIAL
        )

    assert raised.value.__traceback__ is not None
    assert json.loads(response_publisher.attempts[-1])["data"]["error"] == "generator"


def test_fallback_redis_error_propagates_despite_generator_broken_pipe(response_publisher: _ResponsePublisher) -> None:
    """The active generator exception is unrelated to a new fallback publication failure."""
    pipe = BrokenPipeError("generator")
    failure = redis_errors.ConnectionError("fallback")
    response_publisher.failures[2] = failure

    def response_stream() -> Generator[Mapping[str, object]]:
        yield {"event": "workflow_started"}
        raise pipe

    with pytest.raises(redis_errors.ConnectionError) as raised:
        _publish_streaming_response(
            response_stream(), "workflow-run-id", AppMode.ADVANCED_CHAT, "workflow-id", {}, WorkflowStartReason.INITIAL
        )

    assert raised.value is failure
    assert failure.__context__ is pipe
    assert pipe.__traceback__ is not None
    assert len(response_publisher.attempts) == 2
    assert json.loads(response_publisher.attempts[-1])["data"]["error"] == "generator"


def test_direct_reply_completes_after_broken_pipe(response_publisher: _ResponsePublisher) -> None:
    """A dropped chunk does not turn a completed direct reply into a workflow."""
    response_publisher.failures[1] = BrokenPipeError()
    _publish_streaming_response(
        [{"event": "message"}, {"event": "message_end"}],
        "workflow-run-id",
        AppMode.ADVANCED_CHAT,
        "workflow-id",
        {},
        WorkflowStartReason.INITIAL,
    )

    assert len(response_publisher.attempts) == 3
    assert json.loads(response_publisher.get_nowait()) == {"event": "message_end"}
    assert response_publisher.get_nowait() == STREAM_COMPLETE_SIGNAL


def test_resume_chatflow_reaches_pause_after_broken_pipe(
    monkeypatch: pytest.MonkeyPatch,
    response_publisher: _ResponsePublisher,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_session: Session,
) -> None:
    """A resumed stream can pause again after an intermediate event was dropped."""
    response_publisher.failures[2] = BrokenPipeError()

    def resume(*_args: object, **_kwargs: object) -> Generator[Mapping[str, object]]:
        yield {"event": "workflow_started"}
        yield {"event": "message"}
        yield {"event": "workflow_paused"}

    monkeypatch.setattr(AdvancedChatAppGenerator, "resume", resume)
    _resume_advanced_chat(
        app_model=_make_app(),
        workflow=_make_workflow(),
        user=_make_account(),
        conversation=_make_conversation(),
        message=_make_message(),
        generate_entity=_build_advanced_chat_generate_entity("conversation-id"),
        graph_runtime_state=RuntimeState(workflow_id="workflow-id", variable_pool=VariablePool(), start_at=0.0),
        response_stream_filter=ResponseStreamFilter(),
        session_factory=sqlite_session_factory,
        pause_state_config=PauseStateLayerConfig(
            session_factory=sqlite_session_factory, state_owner_user_id="account-id"
        ),
        workflow_run_id="workflow-run-id",
        workflow_run=_make_workflow_run(),
        session=sqlite_session,
    )

    assert len(response_publisher.attempts) == 3
    assert json.loads(response_publisher.get_nowait()) == {"event": "workflow_started"}
    assert json.loads(response_publisher.get_nowait()) == {"event": "workflow_paused"}


def test_publish_streaming_response_publishes_started_then_failed_terminal_when_iteration_raises(
    mock_topic: MagicMock,
):
    def _response_stream():
        if False:
            yield None
        raise RuntimeError("stream exploded")

    with pytest.raises(RuntimeError, match="stream exploded"):
        _publish_streaming_response(
            _response_stream(),
            "workflow-run-id",
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_id="workflow-id",
            inputs={"foo": "bar"},
            started_reason=WorkflowStartReason.INITIAL,
        )

    payloads = _published_payloads(mock_topic)
    assert [payload["event"] for payload in payloads] == ["workflow_started", "workflow_finished"]
    assert payloads[0]["data"]["workflow_id"] == "workflow-id"
    assert payloads[0]["data"]["inputs"] == {"foo": "bar"}
    assert payloads[1]["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert payloads[1]["data"]["error"] == "stream exploded"


def test_publish_streaming_response_recovers_when_workflow_started_publish_fails_first(
    mock_topic: MagicMock,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.ERROR, logger="tasks.app_generate.workflow_execute_task")
    response_stream = iter([{"event": "workflow_started", "task_id": "task-id"}])
    successful_payloads: list[dict[str, object] | str] = []
    started_publish_attempts = 0

    def _publish(payload: bytes) -> None:
        nonlocal started_publish_attempts

        decoded = _decode_published_payload(payload)
        if isinstance(decoded, dict) and decoded.get("event") == "workflow_started":
            started_publish_attempts += 1
            if started_publish_attempts == 1:
                raise RuntimeError("started publish failed")
        successful_payloads.append(decoded)

    mock_topic.publish.side_effect = _publish

    with pytest.raises(RuntimeError, match="started publish failed"):
        _publish_streaming_response(
            response_stream,
            "workflow-run-id",
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_id="workflow-id",
            inputs={"file": object()},
            started_reason=WorkflowStartReason.INITIAL,
        )

    assert [payload["event"] for payload in successful_payloads] == ["workflow_started", "workflow_finished"]
    assert successful_payloads[0]["task_id"] == "task-id"
    assert isinstance(successful_payloads[0]["data"]["inputs"]["file"], str)
    assert successful_payloads[1]["task_id"] == "task-id"
    assert successful_payloads[1]["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert successful_payloads[1]["data"]["error"] == "started publish failed"
    assert "workflow-run-id" in caplog.text
    assert "publishing fallback terminal event" in caplog.text


def test_publish_streaming_response_publishes_failed_terminal_without_duplicate_started_on_publish_error(
    mock_topic: MagicMock,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.ERROR, logger="tasks.app_generate.workflow_execute_task")
    response_stream = iter(
        [
            {
                "event": "workflow_started",
                "task_id": "task-id",
                "workflow_run_id": "workflow-run-id",
                "data": {"id": "workflow-run-id", "workflow_id": "workflow-id", "inputs": {}, "created_at": 1},
            },
            {"event": "node_started", "task_id": "task-id"},
        ]
    )
    successful_payloads: list[dict[str, object] | str] = []

    def _publish(payload: bytes) -> None:
        decoded = _decode_published_payload(payload)
        if isinstance(decoded, dict) and decoded.get("event") == "node_started":
            raise RuntimeError("broker write failed")
        successful_payloads.append(decoded)

    mock_topic.publish.side_effect = _publish

    with pytest.raises(RuntimeError, match="broker write failed"):
        _publish_streaming_response(
            response_stream,
            "workflow-run-id",
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_id="workflow-id",
            inputs={},
            started_reason=WorkflowStartReason.INITIAL,
        )

    assert [payload["event"] for payload in successful_payloads] == ["workflow_started", "workflow_finished"]
    assert successful_payloads[1]["task_id"] == "task-id"
    assert successful_payloads[1]["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert successful_payloads[1]["data"]["error"] == "broker write failed"
    assert "workflow-run-id" in caplog.text
    assert "publishing fallback terminal event" in caplog.text


def test_publish_streaming_response_recovers_when_workflow_finished_publish_fails_first(
    mock_topic: MagicMock,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.ERROR, logger="tasks.app_generate.workflow_execute_task")
    response_stream = iter(
        [
            {"event": "workflow_started", "task_id": "task-id"},
            {"event": "workflow_finished", "task_id": "task-id", "data": {"status": "succeeded"}},
        ]
    )
    successful_payloads: list[dict[str, object] | str] = []
    finished_publish_attempts = 0

    def _publish(payload: bytes) -> None:
        nonlocal finished_publish_attempts

        decoded = _decode_published_payload(payload)
        if isinstance(decoded, dict) and decoded.get("event") == "workflow_finished":
            finished_publish_attempts += 1
            if finished_publish_attempts == 1:
                raise RuntimeError("finished publish failed")
        successful_payloads.append(decoded)

    mock_topic.publish.side_effect = _publish

    with pytest.raises(RuntimeError, match="finished publish failed"):
        _publish_streaming_response(
            response_stream,
            "workflow-run-id",
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_id="workflow-id",
            inputs={},
            started_reason=WorkflowStartReason.INITIAL,
        )

    assert [payload["event"] for payload in successful_payloads] == ["workflow_started", "workflow_finished"]
    assert successful_payloads[1]["task_id"] == "task-id"
    assert successful_payloads[1]["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert successful_payloads[1]["data"]["error"] == "finished publish failed"
    assert "workflow-run-id" in caplog.text
    assert "publishing fallback terminal event" in caplog.text


def test_publish_streaming_response_publishes_failed_terminal_on_exhaustion_without_terminal_event(
    mock_topic: MagicMock,
    caplog: pytest.LogCaptureFixture,
):
    caplog.set_level(logging.WARNING, logger="tasks.app_generate.workflow_execute_task")
    response_stream = iter(
        [
            {
                "event": "workflow_started",
                "task_id": "task-id",
                "workflow_run_id": "workflow-run-id",
                "data": {"id": "workflow-run-id", "workflow_id": "workflow-id", "inputs": {}, "created_at": 1},
            }
        ]
    )

    _publish_streaming_response(
        response_stream,
        "workflow-run-id",
        app_mode=AppMode.ADVANCED_CHAT,
        workflow_id="workflow-id",
        inputs={},
        started_reason=WorkflowStartReason.INITIAL,
    )

    payloads = _published_payloads(mock_topic)
    assert [payload["event"] for payload in payloads] == ["workflow_started", "workflow_finished"]
    assert payloads[1]["task_id"] == "task-id"
    assert payloads[1]["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert payloads[1]["data"]["error"] == "Workflow stream ended without a terminal event"
    assert "workflow-run-id" in caplog.text
    assert "ended without a terminal event" in caplog.text


def test_publish_streaming_response_uses_error_message_for_failed_terminal(mock_topic: MagicMock):
    def response_stream() -> Generator[str | Mapping[str, object] | BaseModel]:
        yield {
            "event": "error",
            "workflow_run_id": "workflow-run-id",
            "code": "invalid_param",
            "message": "LLM provider and model are required.",
            "status": 400,
        }

    _publish_streaming_response(
        response_stream(),
        "workflow-run-id",
        app_mode=AppMode.WORKFLOW,
        workflow_id="workflow-id",
        inputs={},
        started_reason=WorkflowStartReason.INITIAL,
    )

    payloads = _published_payloads(mock_topic)
    error_payload = payloads[0]
    finished_payload = payloads[-1]
    assert isinstance(error_payload, dict)
    assert isinstance(finished_payload, dict)
    assert error_payload["status"] == 400
    assert error_payload["message"] == "LLM provider and model are required."
    finished_data = finished_payload["data"]
    assert isinstance(finished_data, dict)
    assert finished_data["status"] == WorkflowExecutionStatus.FAILED
    assert finished_data["error"] == "LLM provider and model are required."


def test_publish_streaming_response_does_not_publish_synthetic_failure_after_terminal_event(mock_topic: MagicMock):
    response_stream = iter(
        [
            {
                "event": "workflow_started",
                "task_id": "task-id",
                "workflow_run_id": "workflow-run-id",
                "data": {"id": "workflow-run-id", "workflow_id": "workflow-id", "inputs": {}, "created_at": 1},
            },
            {
                "event": "workflow_finished",
                "task_id": "task-id",
                "workflow_run_id": "workflow-run-id",
                "data": {
                    "id": "workflow-run-id",
                    "workflow_id": "workflow-id",
                    "status": WorkflowExecutionStatus.SUCCEEDED,
                    "outputs": {},
                    "error": None,
                    "elapsed_time": 0.1,
                    "total_tokens": 1,
                    "total_steps": 1,
                    "created_by": {},
                    "created_at": 1,
                    "finished_at": 2,
                    "exceptions_count": 0,
                    "files": [],
                },
            },
        ]
    )

    _publish_streaming_response(
        response_stream,
        "workflow-run-id",
        app_mode=AppMode.ADVANCED_CHAT,
        workflow_id="workflow-id",
        inputs={},
        started_reason=WorkflowStartReason.INITIAL,
    )

    payloads = _published_payloads(mock_topic)
    assert [payload["event"] for payload in payloads] == ["workflow_started", "workflow_finished"]


@pytest.mark.parametrize(
    ("events", "app_mode"),
    [
        pytest.param([], AppMode.ADVANCED_CHAT, id="empty-stream"),
        pytest.param([{"event": "message", "answer": "answer"}], AppMode.ADVANCED_CHAT, id="missing-message-end"),
        pytest.param(
            [{"event": "workflow_started"}, {"event": "message_end"}],
            AppMode.ADVANCED_CHAT,
            id="incomplete-workflow",
        ),
        pytest.param(
            [{"event": "message_end"}, {"event": "error", "message": "provider failed"}],
            AppMode.ADVANCED_CHAT,
            id="error-after-message-end",
        ),
        pytest.param(
            [{"event": "message_end"}, {"event": "error", "message": ""}],
            AppMode.ADVANCED_CHAT,
            id="empty-error-message",
        ),
        pytest.param(
            [{"event": "message_end"}, {"event": "error", "message": 123}],
            AppMode.ADVANCED_CHAT,
            id="invalid-error-message",
        ),
        pytest.param(
            [{"event": "message_end"}, {"event": "error"}],
            AppMode.ADVANCED_CHAT,
            id="missing-error-message",
        ),
        pytest.param([{"event": "message_end"}], AppMode.WORKFLOW, id="workflow-app"),
    ],
)
def test_publish_streaming_response_preserves_failure_for_incomplete_or_failed_chat(
    response_publisher: _ResponsePublisher,
    events: list[Mapping[str, object]],
    app_mode: AppMode,
):
    def response_stream() -> Generator[Mapping[str, object]]:
        yield from events

    _publish_streaming_response(
        response_stream(),
        "workflow-run-id",
        app_mode=app_mode,
        workflow_id="workflow-id",
        inputs={},
        started_reason=WorkflowStartReason.INITIAL,
    )

    payloads = [json.loads(response_publisher.get_nowait()) for _ in range(response_publisher.qsize())]
    assert payloads[: len(events)] == events
    assert [payload["event"] for payload in payloads].count("workflow_started") == 1
    assert payloads[-1]["event"] == "workflow_finished"
    assert payloads[-1]["data"]["status"] == WorkflowExecutionStatus.FAILED
    expected_error = (
        "provider failed"
        if events and events[-1].get("message") == "provider failed"
        else "Workflow stream ended without a terminal event"
    )
    assert payloads[-1]["data"]["error"] == expected_error


def test_publish_streaming_response_does_not_complete_chat_after_event_encoding_failure(
    response_publisher: _ResponsePublisher,
):
    unencodable_event: dict[str, object] = {"event": "workflow_started"}
    unencodable_event["data"] = unencodable_event

    def response_stream() -> Generator[Mapping[str, object]]:
        yield unencodable_event
        yield {"event": "message_end"}

    _publish_streaming_response(
        response_stream(),
        "workflow-run-id",
        app_mode=AppMode.ADVANCED_CHAT,
        workflow_id="workflow-id",
        inputs={},
        started_reason=WorkflowStartReason.INITIAL,
    )

    payloads = [json.loads(response_publisher.get_nowait()) for _ in range(response_publisher.qsize())]
    assert [payload["event"] for payload in payloads] == ["message_end", "workflow_started", "workflow_finished"]
    assert payloads[-1]["data"]["status"] == WorkflowExecutionStatus.FAILED


def test_publish_streaming_response_preserves_failure_when_iteration_raises_after_message_end(
    response_publisher: _ResponsePublisher,
):
    def response_stream() -> Generator[Mapping[str, object]]:
        yield {"event": "message_end"}
        raise RuntimeError("stream exploded")

    with pytest.raises(RuntimeError, match="stream exploded"):
        _publish_streaming_response(
            response_stream(),
            "workflow-run-id",
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_id="workflow-id",
            inputs={},
            started_reason=WorkflowStartReason.INITIAL,
        )

    payloads = [json.loads(response_publisher.get_nowait()) for _ in range(response_publisher.qsize())]
    assert [payload["event"] for payload in payloads] == ["message_end", "workflow_started", "workflow_finished"]
    assert payloads[-1]["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert payloads[-1]["data"]["error"] == "stream exploded"


def test_app_runner_streaming_failure_publishes_started_then_failed_workflow_finished(
    mock_topic: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
):
    exec_params = AppExecutionParams(
        app_id="app-id",
        workflow_id="workflow-id",
        tenant_id="tenant-id",
        app_mode=AppMode.ADVANCED_CHAT,
        user={"TYPE": "account", "user_id": "user-id"},
        args={"inputs": {}, "query": "test"},
        invoke_from=InvokeFrom.EXPLORE,
        streaming=True,
        workflow_run_id="workflow-run-id",
    )
    _persist_app_and_workflow(sqlite_session_factory)
    runner = _AppRunner(session_factory=sqlite_session_factory, exec_params=exec_params)

    monkeypatch.setattr(runner, "_resolve_user", _make_account)
    monkeypatch.setattr(runner, "_setup_flask_context", lambda _user: nullcontext())
    monkeypatch.setattr(runner, "_run_app", lambda **_kwargs: (_ for _ in ()).throw(ValueError("Invalid upload file")))

    with pytest.raises(ValueError, match="Invalid upload file"):
        runner.run()

    assert mock_topic.publish.call_count == 2
    started_payload = json.loads(mock_topic.publish.call_args_list[0].args[0].decode())
    assert started_payload["event"] == "workflow_started"
    assert started_payload["workflow_run_id"] == "workflow-run-id"
    assert started_payload["task_id"] == "workflow-run-id"
    assert started_payload["data"]["id"] == "workflow-run-id"
    assert started_payload["data"]["workflow_id"] == "workflow-id"
    assert started_payload["data"]["reason"] == "initial"

    finished_payload = json.loads(mock_topic.publish.call_args_list[1].args[0].decode())
    assert finished_payload["event"] == "workflow_finished"
    assert finished_payload["workflow_run_id"] == "workflow-run-id"
    assert finished_payload["task_id"] == "workflow-run-id"
    assert finished_payload["data"]["id"] == "workflow-run-id"
    assert finished_payload["data"]["workflow_id"] == "workflow-id"
    assert finished_payload["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert finished_payload["data"]["error"] == "Invalid upload file"
    assert finished_payload["data"]["outputs"] is None
    assert finished_payload["data"]["total_tokens"] == 0
    assert finished_payload["data"]["total_steps"] == 0
    assert finished_payload["data"]["exceptions_count"] == 1
    assert finished_payload["data"]["created_by"] == {}
    assert finished_payload["data"]["created_at"] == finished_payload["data"]["finished_at"]
    assert finished_payload["data"]["files"] == []


def test_app_runner_resolves_account_without_switching_tenant(
    sqlite_session_factory: sessionmaker[Session],
):
    account_id = str(uuid.uuid4())
    exec_params = AppExecutionParams(
        app_id="app-id",
        workflow_id="workflow-id",
        tenant_id="resource-tenant-id",
        app_mode=AppMode.WORKFLOW,
        user={"TYPE": "account", "user_id": account_id},
        args={"inputs": {}},
        invoke_from=InvokeFrom.EXPLORE,
        streaming=True,
        workflow_run_id="workflow-run-id",
    )
    with sqlite_session_factory() as session:
        account = Account(name="Runner Account", email="runner@example.com")
        account.id = account_id
        session.add(account)
        session.commit()
    runner = _AppRunner(session_factory=sqlite_session_factory, exec_params=exec_params)

    resolved_user = runner._resolve_user()

    assert resolved_user.id == account_id
    assert resolved_user.current_tenant is None


def test_resolve_account_for_run_without_switching_tenant(sqlite_session: Session):
    account_id = str(uuid.uuid4())
    account = Account(name="Run Account", email="run@example.com")
    account.id = account_id
    sqlite_session.add(account)
    sqlite_session.commit()
    workflow_run = _make_workflow_run(created_by=account_id)

    resolved_user = workflow_execute_task_module._resolve_user_for_run(sqlite_session, workflow_run)

    assert resolved_user is account
    assert account.current_tenant is None


def test_app_runner_streaming_failure_keeps_existing_pre_runtime_helper_behavior(
    mock_topic: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
):
    exec_params = AppExecutionParams(
        app_id="app-id",
        workflow_id="workflow-id",
        tenant_id="tenant-id",
        app_mode=AppMode.ADVANCED_CHAT,
        user={"TYPE": "account", "user_id": "user-id"},
        args={"inputs": {}, "query": "test"},
        invoke_from=InvokeFrom.EXPLORE,
        streaming=True,
        workflow_run_id="workflow-run-id",
    )
    _persist_app_and_workflow(sqlite_session_factory)
    runner = _AppRunner(session_factory=sqlite_session_factory, exec_params=exec_params)

    monkeypatch.setattr(runner, "_resolve_user", _make_account)
    monkeypatch.setattr(runner, "_setup_flask_context", lambda _user: nullcontext())
    monkeypatch.setattr(runner, "_run_app", lambda **_kwargs: (_ for _ in ()).throw(ValueError("Invalid upload file")))
    monkeypatch.setattr(
        "core.workflow.workflow_entry.WorkflowEntry.handle_special_values",
        lambda value: (_ for _ in ()).throw(AssertionError("pre-runtime helper should not normalize inputs")),
    )

    with pytest.raises(ValueError, match="Invalid upload file"):
        runner.run()

    payloads = _published_payloads(mock_topic)
    assert payloads[0]["data"]["inputs"] == {}
    assert payloads[0]["data"]["reason"] == WorkflowStartReason.INITIAL


def test_app_runner_streaming_success_calls_publish_streaming_response_with_full_signature(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
):
    exec_params = AppExecutionParams(
        app_id="app-id",
        workflow_id="workflow-id",
        tenant_id="tenant-id",
        app_mode=AppMode.ADVANCED_CHAT,
        user={"TYPE": "account", "user_id": "user-id"},
        args={"inputs": {"foo": "bar"}, "query": "test"},
        invoke_from=InvokeFrom.EXPLORE,
        streaming=True,
        workflow_run_id="workflow-run-id",
    )
    _persist_app_and_workflow(sqlite_session_factory)
    runner = _AppRunner(session_factory=sqlite_session_factory, exec_params=exec_params)
    response_stream = _single_event_generator({"event": "message"})
    publish_streaming_response = MagicMock()

    monkeypatch.setattr(runner, "_resolve_user", _make_account)
    monkeypatch.setattr(runner, "_setup_flask_context", lambda _user: nullcontext())
    monkeypatch.setattr(runner, "_run_app", lambda **_kwargs: response_stream)
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._publish_streaming_response",
        publish_streaming_response,
    )

    runner.run()

    publish_streaming_response.assert_called_once_with(
        response_stream,
        exec_params.workflow_run_id,
        exec_params.app_mode,
        exec_params.workflow_id,
        exec_params.args.get("inputs", {}),
        WorkflowStartReason.INITIAL,
    )


def test_resume_app_execution_queries_message_by_conversation_and_workflow_run(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
):
    workflow_run_id = "run-id"
    conversation_id = "conversation-id"
    _persist_resumption_models(
        sqlite_session_factory,
        workflow_run_id=workflow_run_id,
        conversation_id=conversation_id,
    )

    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.db", SimpleNamespace(engine=sqlite_engine))

    pause_entity = MagicMock()
    pause_entity.get_state.return_value = b"state"

    workflow_run_repo = MagicMock()
    workflow_run_repo.get_workflow_pause.return_value = pause_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyAPIRepositoryFactory.create_api_workflow_run_repository",
        lambda *_args, **_kwargs: workflow_run_repo,
    )

    generate_entity = _build_advanced_chat_generate_entity(conversation_id)
    resumption_context = MagicMock()
    resumption_context.serialized_graph_runtime_state = "{}"
    resumption_context.get_generate_entity.return_value = generate_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowResumptionContext.loads",
        lambda *_args, **_kwargs: resumption_context,
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.RuntimeState.from_snapshot",
        lambda *_args, **_kwargs: MagicMock(),
    )

    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._resolve_user_for_run", lambda *_args, **_kwargs: _make_account()
    )
    resume_advanced_chat = MagicMock()
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task._resume_advanced_chat", resume_advanced_chat)
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task._resume_workflow", MagicMock())

    _resume_app_execution({"workflow_run_id": workflow_run_id})

    workflow_run_repo.resume_workflow_pause.assert_called_once_with(workflow_run_id, pause_entity, before_resume=ANY)
    resume_advanced_chat.assert_called_once()
    assert resume_advanced_chat.call_args.kwargs["conversation"].id == conversation_id
    assert resume_advanced_chat.call_args.kwargs["message"].id == "expected-message-id"


def test_resume_app_execution_returns_early_when_advanced_chat_missing_conversation_id(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
):
    workflow_run_id = "run-id"
    _persist_resumption_models(sqlite_session_factory, workflow_run_id=workflow_run_id)

    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.db", SimpleNamespace(engine=sqlite_engine))

    pause_entity = MagicMock()
    pause_entity.get_state.return_value = b"state"

    workflow_run_repo = MagicMock()
    workflow_run_repo.get_workflow_pause.return_value = pause_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyAPIRepositoryFactory.create_api_workflow_run_repository",
        lambda *_args, **_kwargs: workflow_run_repo,
    )

    generate_entity = _build_advanced_chat_generate_entity(conversation_id=None)
    resumption_context = MagicMock()
    resumption_context.serialized_graph_runtime_state = "{}"
    resumption_context.get_generate_entity.return_value = generate_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowResumptionContext.loads",
        lambda *_args, **_kwargs: resumption_context,
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.RuntimeState.from_snapshot",
        lambda *_args, **_kwargs: MagicMock(),
    )

    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._resolve_user_for_run", lambda *_args, **_kwargs: _make_account()
    )
    resume_advanced_chat = MagicMock()
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task._resume_advanced_chat", resume_advanced_chat)

    _resume_app_execution({"workflow_run_id": workflow_run_id})

    workflow_run_repo.resume_workflow_pause.assert_not_called()
    resume_advanced_chat.assert_not_called()


def test_resume_app_execution_clears_stale_cancellation_signals_before_resuming(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
):
    """A resumed run reuses the paused task ID, so it must not inherit its cancellation signals.

    Regression test for #40878: a stop flag or queued AbortCommand left over from
    an earlier attempt of the same task aborted the resumed run, which then
    finished as "Stopped by user".
    """
    workflow_run_id = "run-id"
    _persist_resumption_models(sqlite_session_factory, workflow_run_id=workflow_run_id)

    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.db", SimpleNamespace(engine=sqlite_engine))

    pause_entity = MagicMock()
    pause_entity.get_state.return_value = b"state"

    workflow_run_repo = MagicMock()
    workflow_run_repo.get_workflow_pause.return_value = pause_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyAPIRepositoryFactory.create_api_workflow_run_repository",
        lambda *_args, **_kwargs: workflow_run_repo,
    )

    generate_entity = _build_workflow_generate_entity(stream=False)
    resumption_context = MagicMock()
    resumption_context.serialized_graph_runtime_state = "{}"
    resumption_context.get_generate_entity.return_value = generate_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowResumptionContext.loads",
        lambda *_args, **_kwargs: resumption_context,
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.RuntimeState.from_snapshot",
        lambda *_args, **_kwargs: MagicMock(),
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._resolve_user_for_run", lambda *_args, **_kwargs: MagicMock()
    )

    calls: list[str] = []
    clear_signals = MagicMock(side_effect=lambda task_id: calls.append(f"clear:{task_id}"))
    workflow_run_repo.resume_workflow_pause.side_effect = lambda *_, before_resume: before_resume()
    resume_workflow = MagicMock(side_effect=lambda **_kwargs: calls.append("resume"))
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.clear_app_task_cancellation_signals", clear_signals)
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task._resume_workflow", resume_workflow)

    _resume_app_execution({"workflow_run_id": workflow_run_id})

    clear_signals.assert_called_once_with(generate_entity.task_id)
    # Clearing after the engine started would let it observe the stale abort first.
    assert calls == [f"clear:{generate_entity.task_id}", "resume"]


def test_resume_app_execution_keeps_cancellation_signals_when_resume_is_abandoned(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
):
    """No attempt is starting, so nothing may clear the signals guarding this task."""
    workflow_run_id = "run-id"
    _persist_resumption_models(sqlite_session_factory, workflow_run_id=workflow_run_id)

    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.db", SimpleNamespace(engine=sqlite_engine))

    pause_entity = MagicMock()
    pause_entity.get_state.return_value = b"state"

    workflow_run_repo = MagicMock()
    workflow_run_repo.get_workflow_pause.return_value = pause_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyAPIRepositoryFactory.create_api_workflow_run_repository",
        lambda *_args, **_kwargs: workflow_run_repo,
    )

    # Missing conversation id makes the advanced-chat resume bail out before running.
    generate_entity = _build_advanced_chat_generate_entity(conversation_id=None)
    resumption_context = MagicMock()
    resumption_context.serialized_graph_runtime_state = "{}"
    resumption_context.get_generate_entity.return_value = generate_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowResumptionContext.loads",
        lambda *_args, **_kwargs: resumption_context,
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.RuntimeState.from_snapshot",
        lambda *_args, **_kwargs: MagicMock(),
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._resolve_user_for_run", lambda *_args, **_kwargs: MagicMock()
    )

    clear_signals = MagicMock()
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.clear_app_task_cancellation_signals", clear_signals)
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task._resume_advanced_chat", MagicMock())

    _resume_app_execution({"workflow_run_id": workflow_run_id})

    clear_signals.assert_not_called()


@pytest.mark.parametrize("entry_point", ["workflow", "chat", "async"])
@pytest.mark.parametrize(
    "scenario",
    [
        "valid",
        "canonical-task",
        "already-indexed-uppercase",
        "concurrent-index",
        "concurrent-stop",
        "task_id",
        "run_id",
        "tenant_id",
        "app_id",
        "user_id",
    ],
)
@pytest.mark.usefixtures("trigger_execution_services")
def test_resume_recovers_legacy_task_before_claiming_pause(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    entry_point: str,
    scenario: str,
) -> None:
    workflow_run_id = str(uuid.uuid4())
    task_id = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
    app_mode = AppMode.ADVANCED_CHAT if entry_point == "chat" else AppMode.WORKFLOW
    _persist_resumption_models(
        sqlite_session_factory,
        workflow_run_id=workflow_run_id,
        conversation_id="conversation-id" if entry_point == "chat" else None,
    )
    with sqlite_session_factory.begin() as session:
        run = session.get(WorkflowRun, workflow_run_id)
        assert run is not None
        run.task_id = task_id if scenario == "already-indexed-uppercase" else None
        run.status = WorkflowExecutionStatus.PAUSED
        pause = WorkflowPause(workflow_id=run.workflow_id, workflow_run_id=run.id, state_object_key="legacy-pause")
        session.add(pause)

    config = WorkflowUIBasedAppConfig(tenant_id="tenant-id", app_id="app-id", app_mode=app_mode, workflow_id="wf-id")
    if entry_point == "chat":
        generate_entity = _build_advanced_chat_generate_entity("conversation-id")
        generate_entity.workflow_run_id = workflow_run_id
    else:
        generate_entity = _build_workflow_generate_entity(stream=False)
        generate_entity.workflow_execution_id = workflow_run_id
    generate_entity.app_config = config
    generate_entity.task_id = task_id
    generate_entity.user_id = "account-id"
    generate_entity.invoke_from = InvokeFrom.DEBUGGER
    wrapper = (
        _AdvancedChatAppGenerateEntityWrapper(entity=generate_entity)
        if isinstance(generate_entity, AdvancedChatAppGenerateEntity)
        else _WorkflowGenerateEntityWrapper(entity=generate_entity)
    )
    runtime_state = RuntimeState(workflow_id="wf-id", variable_pool=VariablePool(), start_at=0.0)
    context = WorkflowResumptionContext(generate_entity=wrapper, serialized_graph_runtime_state=runtime_state.dumps())
    state = json.loads(context.dumps())
    saved_entity = state["generate_entity"]["entity"]
    if scenario in {"canonical-task", "already-indexed-uppercase"}:
        saved_entity["task_id"] = task_id.upper()
    elif scenario in {"tenant_id", "app_id"}:
        saved_entity["app_config"][scenario] = "other-owner"
    elif scenario == "run_id":
        saved_entity["workflow_run_id" if entry_point == "chat" else "workflow_execution_id"] = str(uuid.uuid4())
    elif scenario in {"task_id", "user_id"}:
        saved_entity[scenario] = "invalid-task-or-owner"
    monkeypatch.setattr(
        "repositories.sqlalchemy_api_workflow_run_repository.storage.load", lambda _: json.dumps(state).encode()
    )
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.delete", lambda _: None)
    repository = DifyAPISQLAlchemyWorkflowRunRepository(sqlite_session_factory)
    module = async_workflow_tasks if entry_point == "async" else workflow_execute_task_module
    monkeypatch.setattr(type(module.db), "engine", property(lambda _: sqlite_engine))
    monkeypatch.setattr(
        module.DifyAPIRepositoryFactory, "create_api_workflow_run_repository", lambda *_args, **_kwargs: repository
    )
    monkeypatch.setattr(
        module, "_get_user" if entry_point == "async" else "_resolve_user_for_run", lambda *_args: _make_account()
    )
    resumed_entities: list[AdvancedChatAppGenerateEntity | WorkflowAppGenerateEntity] = []

    def record_app_resume(
        *, generate_entity: AdvancedChatAppGenerateEntity | WorkflowAppGenerateEntity, **_kwargs: object
    ) -> None:
        resumed_entities.append(generate_entity)

    def record_workflow_resume(
        _self: WorkflowAppGenerator, *, application_generate_entity: WorkflowAppGenerateEntity, **_kwargs: object
    ) -> dict[str, object]:
        resumed_entities.append(application_generate_entity)
        return {}

    if entry_point == "async":
        monkeypatch.setattr(WorkflowAppGenerator, "resume", record_workflow_resume)
    else:
        monkeypatch.setattr(module, "clear_app_task_cancellation_signals", lambda _: None)
        monkeypatch.setattr(
            module, "_resume_advanced_chat" if entry_point == "chat" else "_resume_workflow", record_app_resume
        )

    if scenario in {"concurrent-index", "concurrent-stop"}:
        index_pause = repository.backfill_workflow_pause_task_id

        def concurrent_index(**kwargs: str) -> bool:
            assert index_pause(**kwargs)
            if scenario == "concurrent-stop":
                with sqlite_session_factory.begin() as session:
                    run = session.get(WorkflowRun, workflow_run_id)
                    assert run is not None
                    run.status = WorkflowExecutionStatus.STOPPED
                    run.stop_requested_at = datetime(2026, 10, 19)
            return index_pause(**kwargs)

        monkeypatch.setattr(repository, "backfill_workflow_pause_task_id", concurrent_index)

    resume_pause = repository.resume_workflow_pause
    resumed_pause_runs: list[str] = []

    def record_resume_pause(
        workflow_run_id: str, pause_entity: WorkflowPauseEntity, *, before_resume: Callable[[], None] | None = None
    ) -> WorkflowPauseEntity:
        resumed_pause_runs.append(workflow_run_id)
        return resume_pause(workflow_run_id, pause_entity, before_resume=before_resume)

    monkeypatch.setattr(repository, "resume_workflow_pause", record_resume_pause)
    invoke = async_workflow_tasks.resume_workflow_execution.run if entry_point == "async" else _resume_app_execution
    if entry_point == "async" and scenario == "concurrent-stop":
        with pytest.raises(WorkflowRunNotPausedError):
            invoke({"workflow_run_id": workflow_run_id})
    else:
        invoke({"workflow_run_id": workflow_run_id})

    with sqlite_session_factory() as session:
        persisted = session.get(WorkflowRun, workflow_run_id)
        assert persisted is not None
        if scenario in {"valid", "canonical-task", "already-indexed-uppercase", "concurrent-index"}:
            assert persisted.task_id == task_id
            assert persisted.status == WorkflowExecutionStatus.RUNNING
            assert resumed_pause_runs == [workflow_run_id]
            assert len(resumed_entities) == 1
            assert resumed_entities[0].task_id == task_id
        elif scenario == "concurrent-stop":
            assert persisted.task_id == task_id
            assert persisted.status == WorkflowExecutionStatus.STOPPED
            assert resumed_pause_runs == [workflow_run_id]
            assert resumed_entities == []
        else:
            assert persisted.task_id is None
            assert persisted.status == WorkflowExecutionStatus.PAUSED
            persisted_pause = session.get(WorkflowPause, pause.id)
            assert persisted_pause is not None
            assert persisted_pause.resumed_at is None
            assert resumed_pause_runs == []
            assert resumed_entities == []


def test_resume_advanced_chat_publishes_events_for_originally_blocking_runs(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
):
    generate_entity = _build_advanced_chat_generate_entity(conversation_id="conversation-id")
    generate_entity.stream = False
    workflow = _make_workflow()

    generator_instance = MagicMock()
    response_stream = _single_event_generator({"event": "message"})
    generator_instance.resume.return_value = response_stream
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.AdvancedChatAppGenerator",
        lambda *, execution_driver: generator_instance,
    )

    publish_streaming_response = MagicMock()
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._publish_streaming_response", publish_streaming_response
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyCoreRepositoryFactory.create_workflow_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyCoreRepositoryFactory.create_workflow_node_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    _resume_advanced_chat(
        app_model=_make_app(),
        workflow=workflow,
        user=_make_account(),
        conversation=_make_conversation(),
        message=_make_message(),
        generate_entity=generate_entity,
        graph_runtime_state=MagicMock(),
        response_stream_filter=MagicMock(),
        session_factory=sqlite_session_factory,
        pause_state_config=MagicMock(),
        workflow_run_id="workflow-run-id",
        workflow_run=_make_workflow_run(),
        session=sqlite_session,
    )

    resumed_entity = generator_instance.resume.call_args.kwargs["application_generate_entity"]
    assert resumed_entity.stream is True
    assert generator_instance.resume.call_args.kwargs["session"] is sqlite_session
    publish_streaming_response.assert_called_once_with(
        response_stream,
        "workflow-run-id",
        AppMode.ADVANCED_CHAT,
        workflow.id,
        generate_entity.inputs,
        WorkflowStartReason.RESUMPTION,
    )


def test_resume_workflow_publishes_events_for_originally_blocking_runs(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
):
    generate_entity = _build_workflow_generate_entity(stream=False)
    workflow = _make_workflow()

    generator_instance = MagicMock()
    response_stream = _single_event_generator({"event": "workflow_finished"})
    generator_instance.resume.return_value = response_stream
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowAppGenerator",
        lambda *, execution_driver: generator_instance,
    )

    publish_streaming_response = MagicMock()
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._publish_streaming_response", publish_streaming_response
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyCoreRepositoryFactory.create_workflow_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyCoreRepositoryFactory.create_workflow_node_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    workflow_run_repo = MagicMock()
    pause_entity = MagicMock()

    _resume_workflow(
        app_model=_make_app(),
        workflow=workflow,
        user=_make_account(),
        generate_entity=generate_entity,
        graph_runtime_state=MagicMock(),
        response_stream_filter=MagicMock(),
        session_factory=sqlite_session_factory,
        pause_state_config=MagicMock(),
        workflow_run_id="workflow-run-id",
        workflow_run=_make_workflow_run(),
        workflow_run_repo=workflow_run_repo,
        pause_entity=pause_entity,
    )

    resumed_entity = generator_instance.resume.call_args.kwargs["application_generate_entity"]
    assert resumed_entity.stream is True
    publish_streaming_response.assert_called_once_with(
        response_stream,
        "workflow-run-id",
        AppMode.WORKFLOW,
        workflow.id,
        generate_entity.inputs,
        WorkflowStartReason.RESUMPTION,
    )
    workflow_run_repo.delete_workflow_pause.assert_called_once_with(pause_entity)


def test_resume_workflow_ignores_missing_old_pause_after_repause(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
):
    generate_entity = _build_workflow_generate_entity(stream=False)
    workflow = _make_workflow()

    generator_instance = MagicMock()
    response_stream = _single_event_generator({"event": "workflow_paused"})
    generator_instance.resume.return_value = response_stream
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowAppGenerator",
        lambda *, execution_driver: generator_instance,
    )

    publish_streaming_response = MagicMock()
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._publish_streaming_response", publish_streaming_response
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyCoreRepositoryFactory.create_workflow_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.DifyCoreRepositoryFactory.create_workflow_node_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    workflow_run_repo = MagicMock()
    workflow_run_repo.delete_workflow_pause.side_effect = _WorkflowRunError("WorkflowPause not found: old-pause")
    pause_entity = MagicMock()

    _resume_workflow(
        app_model=_make_app(),
        workflow=workflow,
        user=_make_account(),
        generate_entity=generate_entity,
        graph_runtime_state=MagicMock(),
        response_stream_filter=MagicMock(),
        session_factory=sqlite_session_factory,
        pause_state_config=MagicMock(),
        workflow_run_id="workflow-run-id",
        workflow_run=_make_workflow_run(),
        workflow_run_repo=workflow_run_repo,
        pause_entity=pause_entity,
    )

    publish_streaming_response.assert_called_once_with(
        response_stream,
        "workflow-run-id",
        AppMode.WORKFLOW,
        workflow.id,
        generate_entity.inputs,
        WorkflowStartReason.RESUMPTION,
    )
    workflow_run_repo.delete_workflow_pause.assert_called_once_with(pause_entity)
