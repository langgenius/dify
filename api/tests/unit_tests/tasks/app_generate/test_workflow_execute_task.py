from __future__ import annotations

import errno
import json
import logging
import queue
import socket
import uuid
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Never
from unittest.mock import ANY, MagicMock, create_autospec

import pytest
from flask import Flask
from pydantic import BaseModel
from redis import Connection, ConnectionPool, Redis
from redis import exceptions as redis_errors
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from constants import UUID_NIL
from core.app.app_config.entities import WorkflowUIBasedAppConfig
from core.app.apps.advanced_chat.app_generator import AdvancedChatAppGenerator
from core.app.apps.advanced_chat.generate_task_pipeline import (
    AdvancedChatAppGenerateTaskPipeline,
    ConversationSnapshot,
    MessageSnapshot,
    WorkflowSnapshot,
)
from core.app.apps.base_app_generator import BaseAppGenerator
from core.app.apps.base_app_queue_manager import PublishFrom, queued_events_hint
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
from core.app.layers.trigger_post_layer import TriggerPostLayer
from core.workflow.system_variables import build_system_variables
from enums import DeploymentEdition
from enums.creator import CreatorUserRole
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from graphon.engine.filter import ResponseStreamFilter
from graphon.entities import WorkflowStartReason
from graphon.enums import WorkflowExecutionStatus
from graphon.runtime import RuntimeState, VariablePool
from libs.broadcast_channel.redis.sharded_channel import ShardedTopic
from libs.broadcast_channel.redis.streams_channel import StreamsTopic
from models.account import Account
from models.enums import (
    AppTriggerType,
    ConversationFromSource,
    MessageStatus,
    WorkflowRunTriggeredFrom,
    WorkflowTriggerStatus,
)
from models.model import App, AppMode, Conversation, Message
from models.trigger import WorkflowTriggerLog
from models.workflow import Workflow, WorkflowPause, WorkflowRun, WorkflowType
from repositories.entities.workflow_pause import WorkflowPauseEntity
from repositories.sqlalchemy_api_workflow_run_repository import (
    DifyAPISQLAlchemyWorkflowRunRepository,
    _WorkflowRunError,
)
from services.app_definition_query_service import ServiceApiEndUserAuthError
from services.knowledge.retrieval.retrieval import KnowledgeRetriever
from services.workflow.queue_dispatcher import QueuePriority
from tasks.app_generate import workflow_execute_task as workflow_execute_task_module
from tasks.app_generate.workflow_execute_task import (
    AppExecutionParams,
    _AppRunner,
    _get_trigger_resume_layers,
    _publish_streaming_response,
    _resume_advanced_chat,
    _resume_app_execution,
    _resume_workflow,
)
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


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


@dataclass(frozen=True, slots=True)
class _KnowledgeServicesStub:
    retrieval: KnowledgeRetriever


@dataclass(frozen=True, slots=True)
class _ApplicationServicesStub:
    knowledge: _KnowledgeServicesStub


@dataclass(frozen=True, slots=True)
class _DatabaseStub:
    engine: Engine


@pytest.fixture(autouse=True)
def knowledge_retrieval(monkeypatch: pytest.MonkeyPatch) -> KnowledgeRetriever:
    retriever = create_autospec(KnowledgeRetriever, instance=True, spec_set=True)
    services = _ApplicationServicesStub(knowledge=_KnowledgeServicesStub(retrieval=retriever))
    monkeypatch.setattr("extensions.ext_application_services.application_services", lambda: services)
    return retriever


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

    def publish_many(self, payloads: Sequence[bytes]) -> None:
        """Record every payload as an attempt; a failure scheduled for any of them drops them all."""
        first = len(self.attempts) + 1
        self.attempts.extend(payloads)
        for position in range(first, len(self.attempts) + 1):
            error = self.failures.get(position)
            if error is not None:
                raise error
        for payload in payloads:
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


def _single_event_generator(
    payload: str | Mapping[str, object] | BaseModel,
) -> Generator[str | Mapping[str, object] | BaseModel]:
    yield payload


class _RecordingTopic:
    """Record what the publisher hands to the transport, one entry per round trip."""

    def __init__(self) -> None:
        self.round_trips: list[list[bytes]] = []
        self.failures: list[Exception] = []

    def publish(self, payload: bytes) -> None:
        self._send([payload])

    def publish_many(self, payloads: Sequence[bytes]) -> None:
        self._send(list(payloads))

    def _send(self, payloads: list[bytes]) -> None:
        if self.failures:
            raise self.failures.pop(0)
        self.round_trips.append(payloads)

    def events(self) -> list[list[object]]:
        return [[json.loads(payload)["event"] for payload in round_trip] for round_trip in self.round_trips]


@pytest.fixture
def recording_topic(monkeypatch: pytest.MonkeyPatch) -> _RecordingTopic:
    topic = _RecordingTopic()
    monkeypatch.setattr(
        workflow_execute_task_module.MessageBasedAppGenerator,
        "get_response_topic",
        lambda *_args, **_kwargs: topic,
    )
    return topic


def _queued_bursts(
    bursts: Sequence[Sequence[Mapping[str, object]]], *, sent_before_each_wait: list[int], topic: _RecordingTopic
) -> Generator[Mapping[str, object]]:
    """Yield events the way `AppQueueManager.listen` does: bursts that are queued together, a wait between bursts."""
    hint = queued_events_hint.get()
    assert hint is not None
    for burst in bursts:
        hint.before_wait()
        sent_before_each_wait.append(sum(len(round_trip) for round_trip in topic.round_trips))
        for index, event in enumerate(burst):
            hint.more_queued = index < len(burst) - 1
            yield event


def _publish_workflow_stream(response_stream: Generator[Mapping[str, object]]) -> None:
    _publish_streaming_response(
        response_stream,
        "workflow-run-id",
        app_mode=AppMode.WORKFLOW,
        workflow_id="workflow-id",
        inputs={},
        started_reason=WorkflowStartReason.INITIAL,
    )


def _chunk(index: int) -> dict[str, object]:
    return {"event": f"text_chunk_{index}", "task_id": "task-id"}


_STARTED: dict[str, object] = {"event": "workflow_started", "task_id": "task-id"}
_FINISHED: dict[str, object] = {"event": "workflow_finished", "task_id": "task-id", "data": {"status": "succeeded"}}


def _decode_published_payload(payload: bytes) -> dict[str, object] | str:
    return json.loads(payload.decode())


def _published_payloads(topic: MagicMock) -> list[dict[str, object]]:
    payloads: list[dict[str, object]] = []
    for call in topic.publish.call_args_list:
        payload = _decode_published_payload(call.args[0])
        assert isinstance(payload, dict)
        payloads.append(payload)
    return payloads


def _payload_data(payload: Mapping[str, object]) -> dict[str, object]:
    data = payload["data"]
    assert isinstance(data, dict)
    return data


def _payload_inputs(payload: Mapping[str, object]) -> dict[str, object]:
    inputs = _payload_data(payload)["inputs"]
    assert isinstance(inputs, dict)
    return inputs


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


@pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
@pytest.mark.parametrize("streaming", [False, True])
def test_worker_rechecks_reconstructed_service_api_workflow_before_dispatch(
    sqlite_session_factory: sessionmaker[Session], mode: AppMode, streaming: bool
) -> None:
    app = _make_app()
    app.mode = mode
    workflow = _make_workflow()
    workflow.graph = json.dumps(
        {"nodes": [{"id": "personal-tool", "data": {"type": "tool", "credential_source": "end_user"}}]}
    )
    user = _make_account()
    with sqlite_session_factory.begin() as session:
        session.add_all([app, workflow, user])
    params = AppExecutionParams.new(
        app_model=app,
        workflow=workflow,
        user=user,
        args={"inputs": {}},
        invoke_from=InvokeFrom.SERVICE_API,
        streaming=streaming,
    )
    runner = _AppRunner(
        sqlite_session_factory,
        AppExecutionParams.model_validate_json(params.model_dump_json()),
        knowledge_retrieval=make_knowledge_retriever(),
    )

    with sqlite_session_factory() as session:
        reloaded_workflow = session.get_one(Workflow, workflow.id)
        with pytest.raises(ServiceApiEndUserAuthError, match="Service API end-user access is unavailable"):
            runner._run_app(
                app=session.get_one(App, app.id),
                workflow=reloaded_workflow,
                user=session.get_one(Account, user.id),
                pause_state_config=PauseStateLayerConfig(
                    session_factory=sqlite_session_factory, state_owner_user_id=workflow.created_by
                ),
                session=session,
            )
        assert session.scalar(select(WorkflowRun.id)) is None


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
    ("app_mode", "generator_class", "generator_name"),
    [
        (AppMode.ADVANCED_CHAT, AdvancedChatAppGenerator, "AdvancedChatAppGenerator"),
        (AppMode.WORKFLOW, WorkflowAppGenerator, "WorkflowAppGenerator"),
    ],
)
def test_app_runner_forwards_knowledge_retrieval_to_generator(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
    app_mode: AppMode,
    generator_class: type[AdvancedChatAppGenerator] | type[WorkflowAppGenerator],
    generator_name: str,
) -> None:
    exec_params = AppExecutionParams(
        app_id="app-id",
        workflow_id="workflow-id",
        tenant_id="tenant-id",
        app_mode=app_mode,
        user={"TYPE": "account", "user_id": "user-id"},
        args={"inputs": {}, "query": "test"},
        invoke_from=InvokeFrom.EXPLORE,
        streaming=False,
        workflow_run_id="workflow-run-id",
    )
    runner = _AppRunner(
        session_factory=sqlite_session_factory,
        exec_params=exec_params,
        knowledge_retrieval=knowledge_retrieval,
    )
    generator = create_autospec(generator_class, spec_set=True)
    generator.return_value.generate.return_value = {"result": "ok"}
    monkeypatch.setattr(workflow_execute_task_module, generator_name, generator)

    result = runner._run_app(
        app=_make_app(),
        workflow=_make_workflow(),
        user=_make_account(),
        pause_state_config=create_autospec(PauseStateLayerConfig, instance=True, spec_set=True),
        session=create_autospec(Session, instance=True, spec_set=True),
    )

    assert result == {"result": "ok"}
    assert generator.call_args.kwargs["knowledge_retrieval"] is knowledge_retrieval


def test_workflow_execution_task_forwards_knowledge_retrieval(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    exec_params = AppExecutionParams(
        app_id="app-id",
        workflow_id="workflow-id",
        tenant_id="tenant-id",
        app_mode=AppMode.WORKFLOW,
        user={"TYPE": "account", "user_id": "user-id"},
        args={"inputs": {}},
        invoke_from=InvokeFrom.EXPLORE,
        streaming=False,
        workflow_run_id="workflow-run-id",
    )
    runner = create_autospec(_AppRunner, spec_set=True)
    monkeypatch.setattr(workflow_execute_task_module, "_AppRunner", runner)
    monkeypatch.setattr(workflow_execute_task_module, "db", _DatabaseStub(engine=sqlite_engine))

    workflow_execute_task_module.workflow_based_app_execution_task.run(exec_params.model_dump_json())

    assert runner.call_args.kwargs["knowledge_retrieval"] is knowledge_retrieval
    runner.return_value.run.assert_called_once_with()


def test_resume_execution_task_forwards_knowledge_retrieval(
    monkeypatch: pytest.MonkeyPatch,
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    resume = create_autospec(_resume_app_execution, spec_set=True)
    monkeypatch.setattr(workflow_execute_task_module, "_resume_app_execution", resume)
    payload = {"workflow_run_id": "workflow-run-id"}

    workflow_execute_task_module.resume_app_execution.run(payload)

    resume.assert_called_once_with(payload, knowledge_retrieval=knowledge_retrieval, reconcile_only=False)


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
def test_get_event_name(event: str | Mapping[str, object] | BaseModel, expected: str | None) -> None:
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
def test_get_task_id(event: str | Mapping[str, object] | BaseModel, expected: str | None) -> None:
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
def test_get_error_message(event: str | Mapping[str, object] | BaseModel, expected: str | None) -> None:
    assert workflow_execute_task_module._get_error_message(event) == expected


@pytest.fixture
def mock_topic(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    topic = MagicMock()
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.MessageBasedAppGenerator.get_response_topic",
        lambda *_args, **_kwargs: topic,
    )
    return topic


def test_publish_streaming_response_with_uuid(mock_topic: MagicMock) -> None:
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


def test_publish_streaming_response_coerces_string_uuid(mock_topic: MagicMock) -> None:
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


def test_publish_streaming_response_sends_events_that_are_queued_together_in_one_round_trip(
    recording_topic: _RecordingTopic,
) -> None:
    sent_before_each_wait: list[int] = []
    bursts = [[_STARTED], [_chunk(1), _chunk(2), _chunk(3)], [_chunk(4)], [_chunk(5), _FINISHED]]

    _publish_workflow_stream(_queued_bursts(bursts, sent_before_each_wait=sent_before_each_wait, topic=recording_topic))

    assert recording_topic.events() == [
        ["workflow_started"],
        ["text_chunk_1", "text_chunk_2", "text_chunk_3"],
        ["text_chunk_4"],
        ["text_chunk_5", "workflow_finished"],
    ]
    # Whenever the listener waited, everything it had yielded before was already sent.
    assert sent_before_each_wait == [0, 1, 4, 5]
    assert queued_events_hint.get() is None


def test_publish_streaming_response_sends_what_it_holds_before_the_listener_waits(
    recording_topic: _RecordingTopic,
) -> None:
    sent_before_the_wait: list[int] = []

    def _response_stream() -> Generator[Mapping[str, object]]:
        hint = queued_events_hint.get()
        assert hint is not None
        hint.more_queued = True
        yield _chunk(1)
        # The event that was queued behind the chunk produced nothing for the stream, and the queue is empty now.
        hint.before_wait()
        sent_before_the_wait.append(len(recording_topic.round_trips))
        hint.more_queued = False
        yield _FINISHED

    _publish_workflow_stream(_response_stream())

    assert sent_before_the_wait == [1]
    assert recording_topic.events() == [["text_chunk_1"], ["workflow_finished"]]


def test_publish_streaming_response_sends_state_events_at_once_even_when_more_are_queued(
    recording_topic: _RecordingTopic,
) -> None:
    sent_before_each_wait: list[int] = []
    bursts = [[_STARTED, _chunk(1), {"event": "error", "task_id": "task-id", "message": "boom"}, _chunk(2), _FINISHED]]

    _publish_workflow_stream(_queued_bursts(bursts, sent_before_each_wait=sent_before_each_wait, topic=recording_topic))

    assert recording_topic.events() == [
        ["workflow_started"],
        ["text_chunk_1", "error"],
        ["text_chunk_2", "workflow_finished"],
    ]


def test_publish_streaming_response_stops_holding_events_at_the_limit(recording_topic: _RecordingTopic) -> None:
    limit = workflow_execute_task_module._MAX_PENDING_STREAM_EVENTS
    bursts = [[_STARTED], [*[_chunk(index) for index in range(limit + 8)], _FINISHED]]

    _publish_workflow_stream(_queued_bursts(bursts, sent_before_each_wait=[], topic=recording_topic))

    assert [len(round_trip) for round_trip in recording_topic.round_trips] == [1, limit, 9]
    assert [name for round_trip in recording_topic.events() for name in round_trip][1:-1] == [
        f"text_chunk_{index}" for index in range(limit + 8)
    ]


def test_publish_streaming_response_publishes_every_event_as_it_arrives_when_the_source_says_nothing(
    recording_topic: _RecordingTopic,
) -> None:
    _publish_workflow_stream(event for event in (_STARTED, _chunk(1), _chunk(2), _FINISHED))

    assert recording_topic.events() == [["workflow_started"], ["text_chunk_1"], ["text_chunk_2"], ["workflow_finished"]]


@pytest.mark.parametrize("events_after_the_failed_send", [[_chunk(2)], []])
def test_publish_streaming_response_falls_back_when_sending_held_events_fails_while_the_listener_waits(
    recording_topic: _RecordingTopic, events_after_the_failed_send: list[dict[str, object]]
) -> None:
    recording_topic.failures.append(RuntimeError("redis went away"))
    events_seen_by_the_listener: list[int] = []

    def _response_stream() -> Generator[Mapping[str, object]]:
        hint = queued_events_hint.get()
        assert hint is not None
        hint.more_queued = True
        yield _chunk(1)
        # Sending the held chunk fails here, inside the listener, which must not see the error.
        hint.before_wait()
        events_seen_by_the_listener.append(1)
        yield from events_after_the_failed_send

    with pytest.raises(RuntimeError, match="redis went away"):
        _publish_workflow_stream(_response_stream())

    assert events_seen_by_the_listener == [1]
    assert recording_topic.events() == [["workflow_started"], ["workflow_finished"]]
    failed = json.loads(recording_topic.round_trips[-1][0])
    assert failed["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert failed["data"]["error"] == "redis went away"


def test_publish_streaming_response_continues_after_a_broken_pipe_drops_held_events(
    recording_topic: _RecordingTopic,
) -> None:
    """Held events lost to a broken pipe while the listener waits must not stop the stream or add a fallback."""

    def _response_stream() -> Generator[Mapping[str, object]]:
        hint = queued_events_hint.get()
        assert hint is not None
        yield _STARTED
        hint.more_queued = True
        yield _chunk(1)
        yield _chunk(2)
        recording_topic.failures.append(BrokenPipeError())
        hint.before_wait()
        yield _chunk(3)
        yield _FINISHED

    _publish_workflow_stream(_response_stream())

    assert recording_topic.failures == []
    assert recording_topic.events() == [["workflow_started"], ["text_chunk_3"], ["workflow_finished"]]


def test_publish_streaming_response_replaces_a_terminal_event_dropped_together_with_held_events(
    recording_topic: _RecordingTopic,
) -> None:
    """A broken pipe that drops a batch with the terminal event in it leaves the stream unfinished."""

    def _response_stream() -> Generator[Mapping[str, object]]:
        hint = queued_events_hint.get()
        assert hint is not None
        yield _STARTED
        hint.more_queued = True
        yield _chunk(1)
        recording_topic.failures.append(BrokenPipeError())
        yield _FINISHED

    _publish_workflow_stream(_response_stream())

    assert recording_topic.events() == [["workflow_started"], ["workflow_finished"]]
    fallback = json.loads(recording_topic.round_trips[-1][0])
    assert fallback["data"]["status"] == WorkflowExecutionStatus.FAILED


def test_publish_streaming_response_adds_no_fallback_when_the_stream_breaks_after_its_terminal_event(
    recording_topic: _RecordingTopic,
) -> None:
    def _response_stream() -> Generator[Mapping[str, object] | BaseModel]:
        yield _STARTED
        yield _StreamEventModel(event="text_chunk", task_id="task-id")
        yield _FINISHED
        raise RuntimeError("stream exploded")

    with pytest.raises(RuntimeError, match="stream exploded"):
        _publish_streaming_response(
            _response_stream(),
            "workflow-run-id",
            app_mode=AppMode.WORKFLOW,
            workflow_id="workflow-id",
            inputs={},
            started_reason=WorkflowStartReason.INITIAL,
        )

    assert recording_topic.events() == [["workflow_started"], ["text_chunk"], ["workflow_finished"]]


def test_publish_streaming_response_sends_held_events_before_the_fallback_when_the_stream_breaks(
    recording_topic: _RecordingTopic,
) -> None:
    def _response_stream() -> Generator[Mapping[str, object]]:
        hint = queued_events_hint.get()
        assert hint is not None
        yield _STARTED
        hint.more_queued = True
        yield _chunk(1)
        raise RuntimeError("stream exploded")

    with pytest.raises(RuntimeError, match="stream exploded"):
        _publish_workflow_stream(_response_stream())

    assert recording_topic.events() == [["workflow_started"], ["text_chunk_1"], ["workflow_finished"]]
    assert queued_events_hint.get() is None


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
    assert _payload_data(attempts[-1])["status"] == "succeeded"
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
        redis_errors.MaxClientsReachedError("server full"),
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
    with socket.socket() as old_socket:
        monkeypatch.setattr(connection, "_sock", old_socket)
        with pytest.raises(redis_errors.ConnectionError) as reconnect_error:
            ConnectionPool().ensure_connection(connection)

    assert failure.__context__ is pipe
    if isinstance(failure, ConnectionRefusedError):
        assert reconnect_error.value.__cause__ is failure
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
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    """A resumed stream can pause again after an intermediate event was dropped."""
    response_publisher.failures[2] = BrokenPipeError()

    def resume(*_args: object, **_kwargs: object) -> Generator[Mapping[str, object]]:
        yield {"event": "workflow_started"}
        yield {"event": "message"}
        yield {"event": "workflow_paused"}

    monkeypatch.setattr(AdvancedChatAppGenerator, "resume", resume)
    _resume_advanced_chat(
        knowledge_retrieval=knowledge_retrieval,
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
) -> None:
    def _response_stream() -> Generator[Mapping[str, object]]:
        if False:
            yield {}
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
    assert _payload_data(payloads[0])["workflow_id"] == "workflow-id"
    assert _payload_inputs(payloads[0]) == {"foo": "bar"}
    assert _payload_data(payloads[1])["status"] == WorkflowExecutionStatus.FAILED
    assert _payload_data(payloads[1])["error"] == "stream exploded"


def test_publish_streaming_response_recovers_when_workflow_started_publish_fails_first(
    mock_topic: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR, logger="tasks.app_generate.workflow_execute_task")
    response_stream = iter([{"event": "workflow_started", "task_id": "task-id"}])
    successful_payloads: list[dict[str, object]] = []
    started_publish_attempts = 0

    def _publish(payload: bytes) -> None:
        nonlocal started_publish_attempts

        decoded = _decode_published_payload(payload)
        assert isinstance(decoded, dict)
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
    assert isinstance(_payload_inputs(successful_payloads[0])["file"], str)
    assert successful_payloads[1]["task_id"] == "task-id"
    assert _payload_data(successful_payloads[1])["status"] == WorkflowExecutionStatus.FAILED
    assert _payload_data(successful_payloads[1])["error"] == "started publish failed"
    assert "workflow-run-id" in caplog.text
    assert "publishing fallback terminal event" in caplog.text


def test_publish_streaming_response_publishes_failed_terminal_without_duplicate_started_on_publish_error(
    mock_topic: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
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
    successful_payloads: list[dict[str, object]] = []

    def _publish(payload: bytes) -> None:
        decoded = _decode_published_payload(payload)
        assert isinstance(decoded, dict)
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
    assert _payload_data(successful_payloads[1])["status"] == WorkflowExecutionStatus.FAILED
    assert _payload_data(successful_payloads[1])["error"] == "broker write failed"
    assert "workflow-run-id" in caplog.text
    assert "publishing fallback terminal event" in caplog.text


def test_publish_streaming_response_recovers_when_workflow_finished_publish_fails_first(
    mock_topic: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.ERROR, logger="tasks.app_generate.workflow_execute_task")
    response_stream = iter(
        [
            {"event": "workflow_started", "task_id": "task-id"},
            {"event": "workflow_finished", "task_id": "task-id", "data": {"status": "succeeded"}},
        ]
    )
    successful_payloads: list[dict[str, object]] = []
    finished_publish_attempts = 0

    def _publish(payload: bytes) -> None:
        nonlocal finished_publish_attempts

        decoded = _decode_published_payload(payload)
        assert isinstance(decoded, dict)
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
    assert _payload_data(successful_payloads[1])["status"] == WorkflowExecutionStatus.FAILED
    assert _payload_data(successful_payloads[1])["error"] == "finished publish failed"
    assert "workflow-run-id" in caplog.text
    assert "publishing fallback terminal event" in caplog.text


def test_publish_streaming_response_publishes_failed_terminal_on_exhaustion_without_terminal_event(
    mock_topic: MagicMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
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
    assert _payload_data(payloads[1])["status"] == WorkflowExecutionStatus.FAILED
    assert _payload_data(payloads[1])["error"] == "Workflow stream ended without a terminal event"
    assert "workflow-run-id" in caplog.text
    assert "ended without a terminal event" in caplog.text


def test_publish_streaming_response_uses_error_message_for_failed_terminal(mock_topic: MagicMock) -> None:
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


def test_publish_streaming_response_does_not_publish_synthetic_failure_after_terminal_event(
    mock_topic: MagicMock,
) -> None:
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
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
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
    runner = _AppRunner(
        session_factory=sqlite_session_factory,
        exec_params=exec_params,
        knowledge_retrieval=knowledge_retrieval,
    )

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
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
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
    runner = _AppRunner(
        session_factory=sqlite_session_factory,
        exec_params=exec_params,
        knowledge_retrieval=knowledge_retrieval,
    )

    resolved_user = runner._resolve_user()

    assert isinstance(resolved_user, Account)
    assert resolved_user.id == account_id
    assert resolved_user.current_tenant is None


def test_resolve_account_for_run_without_switching_tenant(sqlite_session: Session) -> None:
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
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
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
    runner = _AppRunner(
        session_factory=sqlite_session_factory,
        exec_params=exec_params,
        knowledge_retrieval=knowledge_retrieval,
    )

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
    assert _payload_inputs(payloads[0]) == {}
    assert _payload_data(payloads[0])["reason"] == WorkflowStartReason.INITIAL


def test_app_runner_streaming_success_calls_publish_streaming_response_with_full_signature(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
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
    runner = _AppRunner(
        session_factory=sqlite_session_factory,
        exec_params=exec_params,
        knowledge_retrieval=knowledge_retrieval,
    )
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
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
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
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_api_workflow_run_repository",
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

    _resume_app_execution({"workflow_run_id": workflow_run_id}, knowledge_retrieval=knowledge_retrieval)

    workflow_run_repo.resume_workflow_pause.assert_called_once_with(workflow_run_id, pause_entity, before_resume=ANY)
    resume_advanced_chat.assert_called_once()
    assert resume_advanced_chat.call_args.kwargs["conversation"].id == conversation_id
    assert resume_advanced_chat.call_args.kwargs["message"].id == "expected-message-id"
    assert resume_advanced_chat.call_args.kwargs["knowledge_retrieval"] is knowledge_retrieval


def test_resume_app_execution_propagates_pause_state_load_failure(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    workflow_run_id = "run-id"
    _persist_resumption_models(sqlite_session_factory, workflow_run_id=workflow_run_id)
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.db", SimpleNamespace(engine=sqlite_engine))

    pause_entity = MagicMock()
    pause_entity.get_state.side_effect = OSError("pause storage unavailable")
    workflow_run_repo = MagicMock()
    workflow_run_repo.get_workflow_pause.return_value = pause_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_api_workflow_run_repository",
        lambda *_args, **_kwargs: workflow_run_repo,
    )

    with pytest.raises(OSError, match="pause storage unavailable"):
        _resume_app_execution({"workflow_run_id": workflow_run_id}, knowledge_retrieval=knowledge_retrieval)


def test_resume_app_execution_returns_early_when_advanced_chat_missing_conversation_id(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    workflow_run_id = "run-id"
    _persist_resumption_models(sqlite_session_factory, workflow_run_id=workflow_run_id)

    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.db", SimpleNamespace(engine=sqlite_engine))

    pause_entity = MagicMock()
    pause_entity.get_state.return_value = b"state"

    workflow_run_repo = MagicMock()
    workflow_run_repo.get_workflow_pause.return_value = pause_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_api_workflow_run_repository",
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

    _resume_app_execution({"workflow_run_id": workflow_run_id}, knowledge_retrieval=knowledge_retrieval)

    workflow_run_repo.resume_workflow_pause.assert_not_called()
    resume_advanced_chat.assert_not_called()


def test_resume_app_execution_clears_stale_cancellation_signals_before_resuming(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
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
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_api_workflow_run_repository",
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

    _resume_app_execution({"workflow_run_id": workflow_run_id}, knowledge_retrieval=knowledge_retrieval)

    clear_signals.assert_called_once_with(generate_entity.task_id)
    assert resume_workflow.call_args.kwargs["knowledge_retrieval"] is knowledge_retrieval
    # Clearing after the engine started would let it observe the stale abort first.
    assert calls == [f"clear:{generate_entity.task_id}", "resume"]


def test_resume_app_execution_keeps_cancellation_signals_when_resume_is_abandoned(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    """No attempt is starting, so nothing may clear the signals guarding this task."""
    workflow_run_id = "run-id"
    _persist_resumption_models(sqlite_session_factory, workflow_run_id=workflow_run_id)

    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.db", _DatabaseStub(engine=sqlite_engine))

    pause_entity = MagicMock()
    pause_entity.get_state.return_value = b"state"

    workflow_run_repo = MagicMock()
    workflow_run_repo.get_workflow_pause.return_value = pause_entity
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_api_workflow_run_repository",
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

    _resume_app_execution({"workflow_run_id": workflow_run_id}, knowledge_retrieval=knowledge_retrieval)

    clear_signals.assert_not_called()


@pytest.mark.parametrize("entry_point", ["workflow", "chat"])
@pytest.mark.parametrize(
    "scenario",
    [
        "valid",
        "canonical-task",
        "already-indexed-uppercase",
        "concurrent-index",
        "concurrent-stop",
        "invalid-filter",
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
    knowledge_retrieval: KnowledgeRetriever,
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
    if scenario == "invalid-filter":
        state["serialized_response_stream_filter_state"] = ""
    elif scenario in {"canonical-task", "already-indexed-uppercase"}:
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
    module = workflow_execute_task_module
    monkeypatch.setattr(type(module.db), "engine", property(lambda _: sqlite_engine))
    monkeypatch.setattr(
        module.WorkflowRepositoryFactory, "create_api_workflow_run_repository", lambda *_args, **_kwargs: repository
    )
    monkeypatch.setattr(module, "_resolve_user_for_run", lambda *_args: _make_account())
    resumed_entities: list[AdvancedChatAppGenerateEntity | WorkflowAppGenerateEntity] = []

    def record_app_resume(
        *, generate_entity: AdvancedChatAppGenerateEntity | WorkflowAppGenerateEntity, **_kwargs: object
    ) -> None:
        resumed_entities.append(generate_entity)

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

    if scenario == "invalid-filter":
        with pytest.raises(json.JSONDecodeError):
            _resume_app_execution({"workflow_run_id": workflow_run_id}, knowledge_retrieval=knowledge_retrieval)
    else:
        _resume_app_execution({"workflow_run_id": workflow_run_id}, knowledge_retrieval=knowledge_retrieval)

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


def test_triggered_workflow_resume_accepts_community_edition_logical_team_queue(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        trigger_log = WorkflowTriggerLog(
            tenant_id="tenant-id",
            app_id="app-id",
            workflow_id="workflow-id",
            workflow_run_id="workflow-run-id",
            root_node_id="root-node-id",
            trigger_metadata="{}",
            trigger_type=AppTriggerType.UNKNOWN,
            trigger_data="{}",
            inputs="{}",
            outputs=None,
            status=WorkflowTriggerStatus.PAUSED,
            error=None,
            queue_name=QueuePriority.TEAM,
            celery_task_id="celery-task-id",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="account-id",
        )
        trigger_log.id = "trigger-log-id"
        session.add(trigger_log)

    layers = _get_trigger_resume_layers(sqlite_session_factory, "workflow-run-id")

    assert len(layers) == 1
    assert isinstance(layers[0], TriggerPostLayer)
    assert layers[0].trigger_log_id == "trigger-log-id"
    with sqlite_session_factory() as session:
        resumed_trigger = session.get(WorkflowTriggerLog, "trigger-log-id")
        assert resumed_trigger is not None
        assert resumed_trigger.status == WorkflowTriggerStatus.PAUSED


def test_resume_advanced_chat_publishes_events_for_originally_blocking_runs(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    generate_entity = _build_advanced_chat_generate_entity(conversation_id="conversation-id")
    generate_entity.stream = False
    workflow = _make_workflow()

    generator_instance = MagicMock()
    response_stream = _single_event_generator({"event": "message"})
    generator_instance.resume.return_value = response_stream
    generator = create_autospec(AdvancedChatAppGenerator, spec_set=True, return_value=generator_instance)
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.AdvancedChatAppGenerator", generator)

    publish_streaming_response = MagicMock()
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._publish_streaming_response", publish_streaming_response
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_workflow_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    _resume_advanced_chat(
        knowledge_retrieval=knowledge_retrieval,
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
    assert generator.call_args.kwargs["knowledge_retrieval"] is knowledge_retrieval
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
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    generate_entity = _build_workflow_generate_entity(stream=False)
    workflow = _make_workflow()

    generator_instance = MagicMock()
    response_stream = _single_event_generator({"event": "workflow_finished"})
    generator_instance.resume.return_value = response_stream
    generator = create_autospec(WorkflowAppGenerator, spec_set=True, return_value=generator_instance)
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.WorkflowAppGenerator", generator)
    trigger_layer = TriggerPostLayer(datetime.now(), "resume-trigger")
    terminal_publications: list[str] = []
    monkeypatch.setattr(trigger_layer, "publish_pending_terminal", lambda: terminal_publications.append("terminal"))

    publish_streaming_response = MagicMock()
    publish_streaming_response.side_effect = lambda *_args: terminal_publications.append("stream")
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._publish_streaming_response", publish_streaming_response
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_workflow_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    workflow_run_repo = MagicMock()
    pause_entity = MagicMock()

    _resume_workflow(
        knowledge_retrieval=knowledge_retrieval,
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
        graph_engine_layers=(trigger_layer,),
    )

    resumed_entity = generator_instance.resume.call_args.kwargs["application_generate_entity"]
    assert resumed_entity.stream is True
    assert generator_instance.resume.call_args.kwargs["graph_engine_layers"] == (trigger_layer,)
    assert generator.call_args.kwargs["knowledge_retrieval"] is knowledge_retrieval
    publish_streaming_response.assert_called_once_with(
        response_stream,
        "workflow-run-id",
        AppMode.WORKFLOW,
        workflow.id,
        generate_entity.inputs,
        WorkflowStartReason.RESUMPTION,
    )
    assert terminal_publications == ["stream", "terminal"]
    workflow_run_repo.delete_workflow_pause.assert_called_once_with(pause_entity)


def test_resume_workflow_ignores_missing_old_pause_after_repause(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    generate_entity = _build_workflow_generate_entity(stream=False)
    workflow = _make_workflow()

    generator_instance = MagicMock()
    response_stream = _single_event_generator({"event": "workflow_paused"})
    generator_instance.resume.return_value = response_stream
    generator = create_autospec(WorkflowAppGenerator, spec_set=True, return_value=generator_instance)
    monkeypatch.setattr("tasks.app_generate.workflow_execute_task.WorkflowAppGenerator", generator)

    publish_streaming_response = MagicMock()
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task._publish_streaming_response", publish_streaming_response
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_workflow_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    monkeypatch.setattr(
        "tasks.app_generate.workflow_execute_task.WorkflowRepositoryFactory.create_workflow_node_execution_repository",
        lambda **kwargs: MagicMock(),
    )
    workflow_run_repo = MagicMock()
    workflow_run_repo.delete_workflow_pause.side_effect = _WorkflowRunError("WorkflowPause not found: old-pause")
    pause_entity = MagicMock()
    runtime_state = RuntimeState(workflow_id=workflow.id, variable_pool=VariablePool(), start_at=0.0)

    _resume_workflow(
        knowledge_retrieval=knowledge_retrieval,
        app_model=_make_app(),
        workflow=workflow,
        user=_make_account(),
        generate_entity=generate_entity,
        graph_runtime_state=runtime_state,
        response_stream_filter=ResponseStreamFilter(),
        session_factory=sqlite_session_factory,
        pause_state_config=PauseStateLayerConfig(
            session_factory=sqlite_session_factory,
            state_owner_user_id=workflow.created_by,
        ),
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
    assert generator.call_args.kwargs["knowledge_retrieval"] is knowledge_retrieval
    workflow_run_repo.delete_workflow_pause.assert_called_once_with(pause_entity)


@pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
def test_service_api_personal_auth_resume_is_failed_without_running_nodes(
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    response_publisher: _ResponsePublisher,
    monkeypatch: pytest.MonkeyPatch,
    mode: AppMode,
) -> None:
    _persist_resumption_models(
        sqlite_session_factory,
        workflow_run_id="run-id",
        conversation_id="conversation-id" if mode == AppMode.ADVANCED_CHAT else None,
    )
    with sqlite_session_factory.begin() as session:
        session.add(_make_account())
        app_model = session.get_one(App, "app-id")
        app_model.mode = mode
        workflow = session.get_one(Workflow, "wf-id")
        workflow.version = "published"
        workflow.graph = json.dumps(
            {"nodes": [{"id": "personal-tool", "data": {"type": "tool", "credential_source": "end_user"}}]}
        )
        run = session.get_one(WorkflowRun, "run-id")
        run.status = WorkflowExecutionStatus.PAUSED
        session.add(WorkflowPause(workflow_id="wf-id", workflow_run_id="run-id", state_object_key="state"))

    entity = (
        _build_advanced_chat_generate_entity("conversation-id")
        if mode == AppMode.ADVANCED_CHAT
        else _build_workflow_generate_entity(stream=True)
    )
    entity.invoke_from = InvokeFrom.SERVICE_API
    if isinstance(entity, AdvancedChatAppGenerateEntity):
        entity.parent_message_id = UUID_NIL
    entity.user_id = "account-id"
    entity.app_config = WorkflowUIBasedAppConfig(
        tenant_id="tenant-id", app_id="app-id", app_mode=mode, workflow_id="wf-id"
    )
    wrapper = (
        _AdvancedChatAppGenerateEntityWrapper(entity=entity)
        if isinstance(entity, AdvancedChatAppGenerateEntity)
        else _WorkflowGenerateEntityWrapper(entity=entity)
    )
    runtime_state = RuntimeState(workflow_id="wf-id", variable_pool=VariablePool(), start_at=0.0)
    context = WorkflowResumptionContext(generate_entity=wrapper, serialized_graph_runtime_state=runtime_state.dumps())
    monkeypatch.setitem(workflow_execute_task_module.db._app_engines, app, {None: sqlite_engine})
    monkeypatch.setattr(
        "repositories.sqlalchemy_api_workflow_run_repository.storage.load", lambda _key: context.dumps().encode()
    )
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.delete", lambda _key: None)

    _resume_app_execution({"workflow_run_id": "run-id"}, knowledge_retrieval=make_knowledge_retriever())

    with sqlite_session_factory() as session:
        run = session.get_one(WorkflowRun, "run-id")
        assert run.status == WorkflowExecutionStatus.FAILED
        assert run.finished_at is not None
        assert run.error == "Service API end-user access is unavailable for apps that require EndUser authentication."
        assert session.scalar(select(WorkflowPause.id)) is None
    event = json.loads(response_publisher.get_nowait())
    assert event["event"] == "workflow_finished"
    assert event["data"]["status"] == "failed"
    _resume_app_execution({"workflow_run_id": "run-id"}, knowledge_retrieval=make_knowledge_retriever())
    assert response_publisher.empty()


@pytest.mark.parametrize("stored_context", [False, True])
def test_rejected_connection_resume_finishes_run_and_publishes_failure(
    stored_context: bool,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    response_publisher: _ResponsePublisher,
) -> None:
    from context.connection_execution import ConnectionExecutionContext, ExecutionConnectionSelection
    from services.end_user_connections.errors import ConnectionIdentityError

    _persist_resumption_models(sqlite_session_factory, workflow_run_id="run-id")
    with sqlite_session_factory.begin() as session:
        run = session.get(WorkflowRun, "run-id")
        assert run is not None
        run.status = WorkflowExecutionStatus.PAUSED
        pause_model = WorkflowPause(workflow_id="wf-id", workflow_run_id="run-id", state_object_key="state")
        pause_model.id = "pause-id"
        session.add(pause_model)
    monkeypatch.setitem(workflow_execute_task_module.db._app_engines, app, {None: sqlite_engine})
    entity = _build_workflow_generate_entity(stream=True)
    entity.user_id = "account-id"
    entity.app_config = WorkflowUIBasedAppConfig(
        tenant_id="tenant-id", app_id="app-id", app_mode=AppMode.WORKFLOW, workflow_id="wf-id"
    )
    entity.connection_context = ConnectionExecutionContext(
        tenant_id="tenant-id",
        app_id="app-id",
        end_user_id="end-user-id",
        account_id="account-id",
        workflow_id="wf-id",
        connection_revision="connection-revision",
        selections=(),
    )
    expected_context = entity.connection_context
    if stored_context:
        expected_context = expected_context.model_copy(
            update={
                "selections": (
                    ExecutionConnectionSelection(node_id="root", provider="provider", connection_id="persisted-choice"),
                )
            }
        )
        with sqlite_session_factory.begin() as session:
            run = session.get(WorkflowRun, "run-id")
            assert run is not None
            run.connection_context = expected_context.model_dump_json()
        entity.connection_context = None
    runtime = RuntimeState(workflow_id="wf-id", variable_pool=VariablePool(), start_at=0.0)
    snapshot = WorkflowResumptionContext(
        generate_entity=_WorkflowGenerateEntityWrapper(entity=entity),
        serialized_graph_runtime_state=runtime.dumps(),
    )
    monkeypatch.setattr(
        "repositories.sqlalchemy_api_workflow_run_repository.storage.load", lambda _key: snapshot.dumps().encode()
    )
    monkeypatch.setattr(workflow_execute_task_module, "_resolve_user_for_run", lambda *_args: _make_account())
    validated: list[ConnectionExecutionContext] = []

    def reject(context: ConnectionExecutionContext, **_kwargs: object) -> None:
        validated.append(context)
        raise ConnectionIdentityError()

    def unexpected_resume(*_args: object, **_kwargs: object) -> None:
        pytest.fail("A run with rejected credentials must not resume.")

    def fail_cleanup(_key: str) -> None:
        raise RuntimeError("cleanup failed")

    monkeypatch.setattr(workflow_execute_task_module, "validate_connection_execution", reject)
    monkeypatch.setattr(workflow_execute_task_module, "_resume_workflow", unexpected_resume)
    # Storage cleanup failure must not hide the committed failure or prevent its terminal event.
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.delete", fail_cleanup)
    _resume_app_execution({"workflow_run_id": "run-id"}, knowledge_retrieval=make_knowledge_retriever())
    assert validated == [expected_context]
    with sqlite_session_factory() as session:
        run = session.get(WorkflowRun, "run-id")
        assert run is not None
        assert run.status == WorkflowExecutionStatus.FAILED
        assert run.finished_at is not None
        assert run.error == "Invalid connection identity."
    event = json.loads(response_publisher.get_nowait())
    assert event["event"] == "workflow_finished"
    assert event["data"]["status"] == "failed"
    assert event["workflow_run_id"] == "run-id"
    _resume_app_execution({"workflow_run_id": "run-id"}, knowledge_retrieval=make_knowledge_retriever())
    assert response_publisher.empty()
