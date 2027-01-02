from __future__ import annotations

import errno
import json
import logging
import queue
import socket
import uuid
from collections.abc import Callable, Generator, Iterator, Mapping
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Never
from unittest.mock import create_autospec

import pytest
from flask import Flask
from opentelemetry import trace
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from pydantic import BaseModel
from redis import Connection, ConnectionPool, Redis
from redis import exceptions as redis_errors
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from constants import UUID_NIL
from context.connection_execution import ConnectionExecutionContext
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
from core.app.layers.trigger_post_layer import TriggerPostLayer
from core.logging.context import (
    IdentityContext,
    LoggingContext,
    get_logging_context,
    task_logging_context,
    use_logging_context,
)
from core.workflow.system_variables import build_system_variables
from enums import DeploymentEdition
from enums.creator import CreatorUserRole
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from graphon.engine.filter import ResponseStreamFilter
from graphon.engine.layer import Layer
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
    _PrivateWorkflowPauseEntity,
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
        self.topics: list[tuple[AppMode, str]] = []

    def open_topic(self, app_mode: AppMode, workflow_run_id: str) -> _ResponsePublisher:
        """Record which run's topic was requested."""
        self.topics.append((app_mode, workflow_run_id))
        return self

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
        publisher.open_topic,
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


def _payload_data(payload: Mapping[str, object]) -> dict[str, object]:
    data = payload["data"]
    assert isinstance(data, dict)
    return data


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


def _make_workflow(
    *, workflow_id: str = "workflow-id", app_id: str = "app-id", tenant_id: str = "resource-tenant-id"
) -> Workflow:
    return Workflow(
        id=workflow_id,
        tenant_id=tenant_id,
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


def _make_message(
    *,
    message_id: str = "message-id",
    conversation_id: str = "conversation-id",
    workflow_run_id: str = "workflow-run-id",
) -> Message:
    return Message(
        id=message_id,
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


def _make_runner(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
    args: Mapping[str, object],
) -> _AppRunner:
    """Persist the app and workflow and build a streaming Advanced Chat runner outside a request."""
    with session_factory.begin() as session:
        session.add_all([_make_app(tenant_id="tenant-id"), _make_workflow(tenant_id="tenant-id")])
    runner = _AppRunner(
        session_factory=session_factory,
        exec_params=AppExecutionParams(
            app_id="app-id",
            workflow_id="workflow-id",
            tenant_id="tenant-id",
            app_mode=AppMode.ADVANCED_CHAT,
            user={"TYPE": "account", "user_id": "user-id"},
            args=args,
            invoke_from=InvokeFrom.EXPLORE,
            streaming=True,
            workflow_run_id="workflow-run-id",
        ),
        knowledge_retrieval=knowledge_retrieval,
    )
    monkeypatch.setattr(runner, "_resolve_user", _make_account)
    monkeypatch.setattr(runner, "_setup_flask_context", lambda _user: nullcontext())
    return runner


def _persist_resumption_models(
    session_factory: sessionmaker[Session],
    *,
    workflow_run_id: str,
    conversation_id: str | None = None,
) -> None:
    workflow_run = _make_workflow_run(workflow_run_id=workflow_run_id, workflow_id="wf-id", tenant_id="tenant-id")
    workflow_run.task_id = "task-id"
    with session_factory.begin() as session:
        session.add_all(
            [
                _make_app(tenant_id="tenant-id"),
                _make_workflow(workflow_id="wf-id", tenant_id="tenant-id"),
                workflow_run,
            ]
        )
        if conversation_id is None:
            return

        session.add(_make_conversation(conversation_id=conversation_id))
        for day, (message_id, message_run_id) in enumerate(
            [
                ("older-message-id", workflow_run_id),
                ("expected-message-id", workflow_run_id),
                ("other-run-message-id", "other-run-id"),
            ],
            start=1,
        ):
            message = _make_message(
                message_id=message_id, conversation_id=conversation_id, workflow_run_id=message_run_id
            )
            message.created_at = datetime(2025, 1, day)
            session.add(message)


def _dump_resumption_context(entity: AdvancedChatAppGenerateEntity | WorkflowAppGenerateEntity) -> str:
    """Serialize the state that a paused run of the persisted workflow leaves in storage."""
    wrapper = (
        _AdvancedChatAppGenerateEntityWrapper(entity=entity)
        if isinstance(entity, AdvancedChatAppGenerateEntity)
        else _WorkflowGenerateEntityWrapper(entity=entity)
    )
    runtime_state = RuntimeState(workflow_id="wf-id", variable_pool=VariablePool(), start_at=0.0)
    return WorkflowResumptionContext(
        generate_entity=wrapper, serialized_graph_runtime_state=runtime_state.dumps()
    ).dumps()


def _pause_run(
    monkeypatch: pytest.MonkeyPatch,
    engine: Engine,
    session_factory: sessionmaker[Session],
    entity: AdvancedChatAppGenerateEntity | WorkflowAppGenerateEntity,
    *,
    conversation_id: str | None = None,
) -> list[tuple[str, Mapping[str, object]]]:
    """Persist a paused run "run-id" and record its cancellation reset and app resume in call order.

    Each reset also records the committed run status, which must still be paused while the claim is pending.
    """
    _persist_resumption_models(session_factory, workflow_run_id="run-id", conversation_id=conversation_id)
    with session_factory.begin() as session:
        session.add(_make_account())
        session.get_one(WorkflowRun, "run-id").status = WorkflowExecutionStatus.PAUSED
        session.add(WorkflowPause(workflow_id="wf-id", workflow_run_id="run-id", state_object_key="state"))
    app_mode = AppMode.ADVANCED_CHAT if isinstance(entity, AdvancedChatAppGenerateEntity) else AppMode.WORKFLOW
    entity.app_config = WorkflowUIBasedAppConfig(
        tenant_id="tenant-id", app_id="app-id", app_mode=app_mode, workflow_id="wf-id"
    )
    state = _dump_resumption_context(entity).encode()
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.load", lambda _key: state)
    module = workflow_execute_task_module
    monkeypatch.setattr(module, "db", _DatabaseStub(engine=engine))
    calls: list[tuple[str, Mapping[str, object]]] = []

    def record_clear(task_id: str) -> None:
        with session_factory() as session:
            run = session.get_one(WorkflowRun, "run-id")
            calls.append(("clear", {"task_id": task_id, "run_status": run.status}))

    monkeypatch.setattr(module, "clear_app_task_cancellation_signals", record_clear)
    monkeypatch.setattr(module, "_resume_advanced_chat", lambda **kwargs: calls.append(("chat", kwargs)))
    monkeypatch.setattr(module, "_resume_workflow", lambda **kwargs: calls.append(("workflow", kwargs)))
    return calls


def _assert_run_claimed(session_factory: sessionmaker[Session], *, claimed: bool) -> None:
    """A claimed pause has a resume time and a running run; an unclaimed one stays paused."""
    with session_factory() as session:
        run = session.get_one(WorkflowRun, "run-id")
        pause = session.scalars(select(WorkflowPause)).one()
        assert run.status == (WorkflowExecutionStatus.RUNNING if claimed else WorkflowExecutionStatus.PAUSED)
        assert (pause.resumed_at is not None) is claimed


def _assert_incomplete_stream_published(
    publisher: _ResponsePublisher,
    app_mode: AppMode,
    inputs: Mapping[str, object],
    reason: WorkflowStartReason,
) -> None:
    """A lone message event is followed by fallback events that expose every publishing argument."""
    assert publisher.topics == [(app_mode, "workflow-run-id")]
    message, started, finished = [json.loads(payload) for payload in publisher.attempts]
    assert message == {"event": "message"}
    assert started["event"] == "workflow_started"
    assert started["workflow_run_id"] == "workflow-run-id"
    assert started["data"]["workflow_id"] == "workflow-id"
    assert started["data"]["inputs"] == inputs
    assert started["data"]["reason"] == reason
    assert finished["event"] == "workflow_finished"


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


def test_delayed_workflow_publication_keeps_the_originating_request(
    sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    config_overrides(ENABLE_OTEL=True)
    with task_logging_context("stream-request"):
        params = AppExecutionParams.new(
            app_model=_make_app(),
            workflow=_make_workflow(),
            user=_make_account(),
            args={"inputs": {"request_id": "untrusted"}},
            invoke_from=InvokeFrom.EXPLORE,
        )
        payload = params.model_dump_json()

    # No Flask context remains when the fallback timer dispatches the task.
    monkeypatch.setattr(workflow_execute_task_module, "db", _DatabaseStub(engine=sqlite_engine))
    with task_logging_context(None), TracerProvider().get_tracer(__name__).start_as_current_span("worker") as span:
        workflow_execute_task_module.workflow_based_app_execution_task.run(payload)
        assert get_logging_context().attributes() == {}
    assert isinstance(span, ReadableSpan)
    assert span.attributes is not None
    assert span.attributes["dify.request_id"] == "stream-request"
    assert span.attributes["dify.workflow_run_id"] == params.workflow_run_id


def test_workflow_execution_task_runs_the_generator_with_the_payload(
    config_overrides: Callable[..., None],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    config_overrides(ENABLE_OTEL=True)
    with sqlite_session_factory.begin() as session:
        session.add_all([_make_app(), _make_workflow(), _make_account()])
    exec_params = AppExecutionParams(
        app_id="app-id",
        workflow_id="workflow-id",
        tenant_id="tenant-id",
        app_mode=AppMode.WORKFLOW,
        user={"TYPE": "account", "user_id": "account-id"},
        args={"inputs": {"foo": "bar"}},
        invoke_from=InvokeFrom.EXPLORE,
        streaming=False,
        call_depth=2,
        root_node_id="root-node-id",
        workflow_run_id="workflow-run-id",
    )

    def generate(
        generator: WorkflowAppGenerator,
        *,
        app_model: App,
        workflow: Workflow,
        user: Account,
        args: Mapping[str, object],
        connection_context: ConnectionExecutionContext | None,
        invoke_from: InvokeFrom,
        streaming: bool,
        call_depth: int,
        root_node_id: str | None,
        workflow_run_id: str,
        **_kwargs: object,
    ) -> dict[str, object]:
        context = get_logging_context()
        assert context.identity == ("tenant-id", "account-id", "account")
        assert context.execution_attributes() == {
            "request_id": "from-api",
            "app_id": "app-id",
            "workflow_id": "workflow-id",
            "workflow_run_id": "workflow-run-id",
        }
        return {
            "knowledge_retrieval": generator._knowledge_retrieval,
            "app_id": app_model.id,
            "workflow_id": workflow.id,
            "user_id": user.id,
            "args": args,
            "connection_context": connection_context,
            "invoke_from": invoke_from,
            "streaming": streaming,
            "call_depth": call_depth,
            "root_node_id": root_node_id,
            "workflow_run_id": workflow_run_id,
        }

    monkeypatch.setattr(WorkflowAppGenerator, "generate", generate)
    monkeypatch.setattr(workflow_execute_task_module, "db", _DatabaseStub(engine=sqlite_engine))

    with (
        task_logging_context("from-api"),
        TracerProvider().get_tracer(__name__).start_as_current_span("worker") as span,
        caplog.at_level(logging.INFO, logger=workflow_execute_task_module.__name__),
    ):
        result = workflow_execute_task_module.workflow_based_app_execution_task.run(exec_params.model_dump_json())
        assert get_logging_context().attributes() == {"request_id": "from-api"}
    assert isinstance(span, ReadableSpan)
    assert span.attributes is not None
    assert span.attributes["dify.request_id"] == "from-api"
    assert span.attributes["dify.app_id"] == "app-id"
    assert span.attributes["dify.workflow_run_id"] == "workflow-run-id"
    assert span.attributes["dify.tenant_id"] == "tenant-id"
    assert "workflow-run-id" in caplog.text
    assert "foo" not in caplog.text

    assert result == {
        "knowledge_retrieval": knowledge_retrieval,
        "app_id": "app-id",
        "workflow_id": "workflow-id",
        "user_id": "account-id",
        "args": {"inputs": {"foo": "bar"}},
        "connection_context": None,
        "invoke_from": InvokeFrom.EXPLORE,
        "streaming": False,
        "call_depth": 2,
        "root_node_id": "root-node-id",
        "workflow_run_id": "workflow-run-id",
    }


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
        ({"message": "   "}, None),
        ({"message": 123}, None),
        ({}, None),
        ("workflow error", None),
    ],
)
def test_get_error_message(event: str | Mapping[str, object] | BaseModel, expected: str | None) -> None:
    assert workflow_execute_task_module._get_error_message(event) == expected


@pytest.mark.parametrize(
    ("run_id_type", "events"),
    [
        pytest.param(
            uuid.UUID,
            [
                {"event": "workflow_started", "task_id": "task-id"},
                {"event": "workflow_finished", "task_id": "task-id", "data": {"status": "succeeded"}},
            ],
            id="uuid-finished",
        ),
        pytest.param(str, [{"event": "workflow_paused", "task_id": "task-id"}], id="string-paused"),
    ],
)
def test_terminal_event_ends_stream_without_synthetic_events(
    response_publisher: _ResponsePublisher,
    run_id_type: type[uuid.UUID] | type[str],
    events: list[Mapping[str, object]],
) -> None:
    run_id = str(uuid.uuid4())

    _publish_streaming_response(
        iter(events), run_id_type(run_id), AppMode.ADVANCED_CHAT, "workflow-id", {}, WorkflowStartReason.INITIAL
    )

    assert [json.loads(payload) for payload in response_publisher.attempts] == events
    assert response_publisher.topics == [(AppMode.ADVANCED_CHAT, run_id)]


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


def _resume_chat_stream(
    monkeypatch: pytest.MonkeyPatch,
    session: Session,
    session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
    events: list[Mapping[str, object]],
) -> Mapping[str, object]:
    """Resume an originally blocking chat whose generator emits events, and return what the generator received."""
    received: dict[str, object] = {}

    def resume(generator: AdvancedChatAppGenerator, **kwargs: object) -> Generator[Mapping[str, object]]:
        received.update(kwargs, knowledge_retrieval=generator._knowledge_retrieval)
        return (event for event in events)

    monkeypatch.setattr(AdvancedChatAppGenerator, "resume", resume)
    entity = _build_advanced_chat_generate_entity("conversation-id")
    entity.stream = False
    entity.inputs = {"topic": "resume"}
    _resume_advanced_chat(
        knowledge_retrieval=knowledge_retrieval,
        app_model=_make_app(),
        workflow=_make_workflow(),
        user=_make_account(),
        conversation=_make_conversation(),
        message=_make_message(),
        generate_entity=entity,
        graph_runtime_state=RuntimeState(workflow_id="workflow-id", variable_pool=VariablePool(), start_at=0.0),
        response_stream_filter=ResponseStreamFilter(),
        session_factory=session_factory,
        pause_state_config=PauseStateLayerConfig(session_factory=session_factory, state_owner_user_id="account-id"),
        workflow_run_id="workflow-run-id",
        workflow_run=_make_workflow_run(),
        session=session,
    )
    return received


def test_resume_chatflow_reaches_pause_after_broken_pipe(
    monkeypatch: pytest.MonkeyPatch,
    response_publisher: _ResponsePublisher,
    sqlite_session_factory: sessionmaker[Session],
    sqlite_session: Session,
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    """A resumed stream can pause again after an intermediate event was dropped."""
    response_publisher.failures[2] = BrokenPipeError()

    _resume_chat_stream(
        monkeypatch,
        sqlite_session,
        sqlite_session_factory,
        knowledge_retrieval,
        [{"event": "workflow_started"}, {"event": "message"}, {"event": "workflow_paused"}],
    )

    assert len(response_publisher.attempts) == 3
    assert json.loads(response_publisher.get_nowait()) == {"event": "workflow_started"}
    assert json.loads(response_publisher.get_nowait()) == {"event": "workflow_paused"}


@pytest.mark.parametrize("events", [[], [{"event": "message_end"}]], ids=["before-output", "after-message-end"])
def test_iteration_failure_publishes_started_then_failed_terminal(
    response_publisher: _ResponsePublisher, events: list[Mapping[str, object]]
) -> None:
    def response_stream() -> Generator[Mapping[str, object]]:
        yield from events
        raise RuntimeError("stream exploded")

    with pytest.raises(RuntimeError, match="stream exploded"):
        _publish_streaming_response(
            response_stream(),
            "workflow-run-id",
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_id="workflow-id",
            inputs={"foo": "bar"},
            started_reason=WorkflowStartReason.INITIAL,
        )

    *streamed, started, finished = [json.loads(payload) for payload in response_publisher.attempts]
    assert streamed == events
    assert started["event"] == "workflow_started"
    assert started["data"]["workflow_id"] == "workflow-id"
    assert started["data"]["inputs"] == {"foo": "bar"}
    assert finished["event"] == "workflow_finished"
    assert finished["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert finished["data"]["error"] == "stream exploded"


@pytest.mark.parametrize(
    ("events", "failed_attempt"),
    [
        pytest.param([{"event": "workflow_started", "task_id": "task-id"}], 1, id="workflow-started"),
        pytest.param(
            [{"event": "workflow_started", "task_id": "task-id"}, {"event": "node_started", "task_id": "task-id"}],
            2,
            id="node-started",
        ),
        pytest.param(
            [
                {"event": "workflow_started", "task_id": "task-id"},
                {"event": "workflow_finished", "task_id": "task-id", "data": {"status": "succeeded"}},
            ],
            2,
            id="workflow-finished",
        ),
    ],
)
def test_publish_failure_recovers_missing_lifecycle_events_once(
    response_publisher: _ResponsePublisher,
    caplog: pytest.LogCaptureFixture,
    events: list[Mapping[str, object]],
    failed_attempt: int,
) -> None:
    """The fallback repeats workflow_started only if its first publication failed."""
    caplog.set_level(logging.ERROR, logger="tasks.app_generate.workflow_execute_task")
    response_publisher.failures[failed_attempt] = RuntimeError("broker write failed")
    file = object()

    with pytest.raises(RuntimeError, match="broker write failed"):
        _publish_streaming_response(
            iter(events),
            "workflow-run-id",
            app_mode=AppMode.ADVANCED_CHAT,
            workflow_id="workflow-id",
            inputs={"file": file},
            started_reason=WorkflowStartReason.INITIAL,
        )

    assert len(response_publisher.attempts) == 3
    started, finished = [json.loads(response_publisher.get_nowait()) for _ in range(response_publisher.qsize())]
    if failed_attempt == 1:
        assert started["event"] == "workflow_started"
        assert started["task_id"] == "task-id"
        assert started["data"]["inputs"] == {"file": str(file)}
    else:
        assert started == events[0]
    assert finished["event"] == "workflow_finished"
    assert finished["task_id"] == "task-id"
    assert finished["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert finished["data"]["error"] == "broker write failed"
    assert "workflow-run-id" in caplog.text
    assert "publishing fallback terminal event" in caplog.text


def test_publish_streaming_response_publishes_failed_terminal_on_exhaustion_without_terminal_event(
    response_publisher: _ResponsePublisher,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="tasks.app_generate.workflow_execute_task")
    event = {"event": "workflow_started", "task_id": "task-id"}

    _publish_streaming_response(
        iter([event]), "workflow-run-id", AppMode.ADVANCED_CHAT, "workflow-id", {}, WorkflowStartReason.INITIAL
    )

    started, finished = [json.loads(payload) for payload in response_publisher.attempts]
    assert started == event
    assert finished["event"] == "workflow_finished"
    assert finished["task_id"] == "task-id"
    assert finished["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert finished["data"]["error"] == "Workflow stream ended without a terminal event"
    assert "workflow-run-id" in caplog.text
    assert "ended without a terminal event" in caplog.text


_MISSING_TERMINAL = "Workflow stream ended without a terminal event"


@pytest.mark.parametrize(
    ("events", "app_mode", "expected_error"),
    [
        pytest.param([], AppMode.ADVANCED_CHAT, _MISSING_TERMINAL, id="empty-stream"),
        pytest.param(
            [{"event": "message", "answer": "answer"}],
            AppMode.ADVANCED_CHAT,
            _MISSING_TERMINAL,
            id="missing-message-end",
        ),
        pytest.param(
            [{"event": "workflow_started"}, {"event": "message_end"}],
            AppMode.ADVANCED_CHAT,
            _MISSING_TERMINAL,
            id="incomplete-workflow",
        ),
        pytest.param(
            [{"event": "message_end"}, {"event": "error", "message": "provider failed"}],
            AppMode.ADVANCED_CHAT,
            "provider failed",
            id="error-after-message-end",
        ),
        pytest.param(
            [{"event": "message_end"}, {"event": "error", "message": ""}],
            AppMode.ADVANCED_CHAT,
            _MISSING_TERMINAL,
            id="empty-error-message",
        ),
        pytest.param(
            [{"event": "message_end"}, {"event": "error", "message": 123}],
            AppMode.ADVANCED_CHAT,
            _MISSING_TERMINAL,
            id="invalid-error-message",
        ),
        pytest.param(
            [{"event": "message_end"}, {"event": "error"}],
            AppMode.ADVANCED_CHAT,
            _MISSING_TERMINAL,
            id="missing-error-message",
        ),
        pytest.param([{"event": "message_end"}], AppMode.WORKFLOW, _MISSING_TERMINAL, id="workflow-app"),
        pytest.param(
            [
                {
                    "event": "error",
                    "workflow_run_id": "workflow-run-id",
                    "code": "invalid_param",
                    "message": "LLM provider and model are required.",
                    "status": 400,
                }
            ],
            AppMode.WORKFLOW,
            "LLM provider and model are required.",
            id="workflow-app-error",
        ),
    ],
)
def test_publish_streaming_response_preserves_failure_for_incomplete_or_failed_chat(
    response_publisher: _ResponsePublisher,
    events: list[Mapping[str, object]],
    app_mode: AppMode,
    expected_error: str,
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


@pytest.mark.parametrize(
    ("args", "expected_inputs"),
    [
        ({"inputs": {}, "query": "test"}, {}),
        ({"inputs": {"foo": "bar"}, "query": "test"}, {"foo": "bar"}),
        ({"query": "test"}, {}),
    ],
    ids=["empty-inputs", "inputs", "absent-inputs"],
)
def test_app_runner_streaming_failure_publishes_started_then_failed_workflow_finished(
    response_publisher: _ResponsePublisher,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
    args: Mapping[str, object],
    expected_inputs: Mapping[str, object],
) -> None:
    runner = _make_runner(monkeypatch, sqlite_session_factory, knowledge_retrieval, args)

    def fail(**_kwargs: object) -> Never:
        raise ValueError("Invalid upload file")

    def reject_normalization(_value: object) -> Never:
        raise AssertionError("pre-runtime helper should not normalize inputs")

    monkeypatch.setattr(runner, "_run_app", fail)
    monkeypatch.setattr("core.workflow.workflow_entry.WorkflowEntry.handle_special_values", reject_normalization)

    with pytest.raises(ValueError, match="Invalid upload file"):
        runner.run()

    assert response_publisher.topics == [(AppMode.ADVANCED_CHAT, "workflow-run-id")]
    started_payload, finished_payload = [json.loads(payload) for payload in response_publisher.attempts]
    assert started_payload["event"] == "workflow_started"
    assert started_payload["workflow_run_id"] == "workflow-run-id"
    assert started_payload["task_id"] == "workflow-run-id"
    assert started_payload["data"]["id"] == "workflow-run-id"
    assert started_payload["data"]["workflow_id"] == "workflow-id"
    assert started_payload["data"]["inputs"] == expected_inputs
    assert started_payload["data"]["reason"] == "initial"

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


@pytest.mark.parametrize(
    ("exc_factory", "expected_error"),
    [
        pytest.param(
            lambda: _make_conversation_not_exists_error(),
            "ConversationNotExistsError",
            id="messageless-service-error",
        ),
        pytest.param(
            lambda: _make_provider_token_not_init_error(),
            "Provider Token Not Init",
            id="description-only-error",
        ),
        pytest.param(lambda: RuntimeError(), "RuntimeError", id="messageless-runtime-error"),
        pytest.param(lambda: RuntimeError("   "), "RuntimeError", id="whitespace-runtime-error"),
    ],
)
def test_app_runner_streaming_failure_formats_blank_and_description_exceptions(
    response_publisher: _ResponsePublisher,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
    exc_factory: Callable[[], Exception],
    expected_error: str,
) -> None:
    runner = _make_runner(monkeypatch, sqlite_session_factory, knowledge_retrieval, {"inputs": {}, "query": "test"})
    raised_exc = exc_factory()

    def fail(**_kwargs: object) -> Never:
        raise raised_exc

    monkeypatch.setattr(runner, "_run_app", fail)

    with pytest.raises(type(raised_exc)):
        runner.run()

    _, finished_payload = [json.loads(payload) for payload in response_publisher.attempts]
    assert finished_payload["event"] == "workflow_finished"
    assert finished_payload["data"]["status"] == WorkflowExecutionStatus.FAILED
    assert finished_payload["data"]["error"] == expected_error


def _make_conversation_not_exists_error() -> Exception:
    from services.errors.conversation import ConversationNotExistsError

    return ConversationNotExistsError()


def _make_provider_token_not_init_error() -> Exception:
    from core.errors.error import ProviderTokenNotInitError

    return ProviderTokenNotInitError()


def test_iteration_failure_formats_description_and_blank_exceptions(
    response_publisher: _ResponsePublisher,
) -> None:
    from core.errors.error import ProviderTokenNotInitError
    from services.errors.conversation import ConversationNotExistsError

    for exc, expected_error in [
        (ConversationNotExistsError(), "ConversationNotExistsError"),
        (ProviderTokenNotInitError(), "Provider Token Not Init"),
        (RuntimeError("   "), "RuntimeError"),
    ]:
        response_publisher.attempts.clear()

        def response_stream(current_exc: Exception = exc) -> Generator[Mapping[str, object]]:
            raise current_exc
            yield  # pragma: no cover

        with pytest.raises(type(exc)):
            _publish_streaming_response(
                response_stream(),
                "workflow-run-id",
                app_mode=AppMode.ADVANCED_CHAT,
                workflow_id="workflow-id",
                inputs={},
                started_reason=WorkflowStartReason.INITIAL,
            )

        _, finished = [json.loads(payload) for payload in response_publisher.attempts]
        assert finished["event"] == "workflow_finished"
        assert finished["data"]["status"] == WorkflowExecutionStatus.FAILED
        assert finished["data"]["error"] == expected_error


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


def test_app_runner_streaming_success_publishes_response_with_run_context(
    monkeypatch: pytest.MonkeyPatch,
    response_publisher: _ResponsePublisher,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    runner = _make_runner(
        monkeypatch, sqlite_session_factory, knowledge_retrieval, {"inputs": {"foo": "bar"}, "query": "test"}
    )
    monkeypatch.setattr(runner, "_run_app", lambda **_kwargs: (event for event in [{"event": "message"}]))

    runner.run()

    _assert_incomplete_stream_published(
        response_publisher, AppMode.ADVANCED_CHAT, {"foo": "bar"}, WorkflowStartReason.INITIAL
    )


def test_resume_app_execution_queries_message_by_conversation_and_workflow_run(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    calls = _pause_run(
        monkeypatch,
        sqlite_engine,
        sqlite_session_factory,
        _build_advanced_chat_generate_entity("conversation-id"),
        conversation_id="conversation-id",
    )

    _resume_app_execution({"workflow_run_id": "run-id"}, knowledge_retrieval=knowledge_retrieval)

    _assert_run_claimed(sqlite_session_factory, claimed=True)
    assert [name for name, _ in calls] == ["clear", "chat"]
    assert calls[0][1] == {"task_id": "task-id", "run_status": WorkflowExecutionStatus.PAUSED}
    resumed = calls[1][1]
    conversation, message = resumed["conversation"], resumed["message"]
    assert isinstance(conversation, Conversation)
    assert conversation.id == "conversation-id"
    assert isinstance(message, Message)
    assert message.id == "expected-message-id"
    assert resumed["knowledge_retrieval"] is knowledge_retrieval


def test_resume_app_execution_propagates_pause_state_load_failure(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    calls = _pause_run(
        monkeypatch, sqlite_engine, sqlite_session_factory, _build_workflow_generate_entity(stream=False)
    )

    def fail_load(_key: str) -> Never:
        raise OSError("pause storage unavailable")

    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.load", fail_load)

    with pytest.raises(OSError, match="pause storage unavailable"):
        _resume_app_execution({"workflow_run_id": "run-id"}, knowledge_retrieval=knowledge_retrieval)

    _assert_run_claimed(sqlite_session_factory, claimed=False)
    assert calls == []


def test_resume_app_execution_abandons_advanced_chat_without_conversation_id(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    """No attempt is starting, so nothing may claim the pause or clear the signals guarding this task."""
    calls = _pause_run(
        monkeypatch,
        sqlite_engine,
        sqlite_session_factory,
        _build_advanced_chat_generate_entity(conversation_id=None),
    )

    _resume_app_execution({"workflow_run_id": "run-id"}, knowledge_retrieval=knowledge_retrieval)

    _assert_run_claimed(sqlite_session_factory, claimed=False)
    assert calls == []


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
    calls = _pause_run(
        monkeypatch, sqlite_engine, sqlite_session_factory, _build_workflow_generate_entity(stream=False)
    )

    _resume_app_execution({"workflow_run_id": "run-id"}, knowledge_retrieval=knowledge_retrieval)

    _assert_run_claimed(sqlite_session_factory, claimed=True)
    # Clearing after the engine started would let it observe the stale abort first.
    assert [name for name, _ in calls] == ["clear", "workflow"]
    # Clearing after the claim could drop a stop request that arrived once the run was active.
    assert calls[0][1] == {"task_id": "task-id", "run_status": WorkflowExecutionStatus.PAUSED}
    assert calls[1][1]["knowledge_retrieval"] is knowledge_retrieval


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
    state = json.loads(_dump_resumption_context(generate_entity))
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

    cleared_task_ids: list[str] = []
    monkeypatch.setattr(module, "clear_app_task_cancellation_signals", cleared_task_ids.append)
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
            assert cleared_task_ids == [task_id]
        elif scenario == "concurrent-stop":
            assert persisted.task_id == task_id
            assert persisted.status == WorkflowExecutionStatus.STOPPED
            assert resumed_pause_runs == [workflow_run_id]
            assert resumed_entities == []
            # The stop won the race, so its signals must survive the rejected claim.
            assert cleared_task_ids == []
        else:
            assert persisted.task_id is None
            assert persisted.status == WorkflowExecutionStatus.PAUSED
            persisted_pause = session.get(WorkflowPause, pause.id)
            assert persisted_pause is not None
            assert persisted_pause.resumed_at is None
            assert resumed_pause_runs == []
            assert resumed_entities == []
            assert cleared_task_ids == []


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
    response_publisher: _ResponsePublisher,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    received = _resume_chat_stream(
        monkeypatch, sqlite_session, sqlite_session_factory, knowledge_retrieval, [{"event": "message"}]
    )

    resumed_entity = received["application_generate_entity"]
    assert isinstance(resumed_entity, AdvancedChatAppGenerateEntity)
    assert resumed_entity.stream is True
    assert received["session"] is sqlite_session
    assert received["knowledge_retrieval"] is knowledge_retrieval
    _assert_incomplete_stream_published(
        response_publisher, AppMode.ADVANCED_CHAT, {"topic": "resume"}, WorkflowStartReason.RESUMPTION
    )


def _resume_workflow_stream(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
    events: list[Mapping[str, object]],
    pause: WorkflowPause,
    layers: tuple[Layer, ...] = (),
) -> Mapping[str, object]:
    """Resume an originally blocking workflow whose generator emits events.

    Return what the generator received, plus the pause IDs whose deletion was attempted as "deleted_pauses".
    """
    deleted_pauses: list[str] = []
    received: dict[str, object] = {"deleted_pauses": deleted_pauses}
    repository = DifyAPISQLAlchemyWorkflowRunRepository(session_factory)
    delete_pause = repository.delete_workflow_pause

    def record_delete_pause(pause_entity: WorkflowPauseEntity) -> None:
        deleted_pauses.append(pause_entity.id)
        delete_pause(pause_entity)

    def resume(generator: WorkflowAppGenerator, **kwargs: object) -> Generator[Mapping[str, object]]:
        received.update(kwargs, knowledge_retrieval=generator._knowledge_retrieval)
        return (event for event in events)

    monkeypatch.setattr(repository, "delete_workflow_pause", record_delete_pause)
    monkeypatch.setattr(WorkflowAppGenerator, "resume", resume)
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.delete", lambda _key: None)
    entity = _build_workflow_generate_entity(stream=False)
    entity.inputs = {"topic": "resume"}
    _resume_workflow(
        knowledge_retrieval=knowledge_retrieval,
        app_model=_make_app(),
        workflow=_make_workflow(),
        user=_make_account(),
        generate_entity=entity,
        graph_runtime_state=RuntimeState(workflow_id="workflow-id", variable_pool=VariablePool(), start_at=0.0),
        response_stream_filter=ResponseStreamFilter(),
        session_factory=session_factory,
        pause_state_config=PauseStateLayerConfig(session_factory=session_factory, state_owner_user_id="account-id"),
        workflow_run_id="workflow-run-id",
        workflow_run=_make_workflow_run(),
        workflow_run_repo=repository,
        pause_entity=_PrivateWorkflowPauseEntity(pause_model=pause),
        graph_engine_layers=layers,
    )
    return received


@pytest.mark.parametrize("triggered", [False, True], ids=["app-run", "triggered-run"])
def test_resume_workflow_publishes_events_for_originally_blocking_runs(
    monkeypatch: pytest.MonkeyPatch,
    response_publisher: _ResponsePublisher,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
    triggered: bool,
) -> None:
    pause = WorkflowPause(workflow_id="workflow-id", workflow_run_id="workflow-run-id", state_object_key="state")
    with sqlite_session_factory.begin() as session:
        session.add(pause)
    trigger_layer = TriggerPostLayer(datetime.now(), "resume-trigger")
    events_before_terminal: list[int] = []
    monkeypatch.setattr(
        trigger_layer,
        "publish_pending_terminal",
        lambda: events_before_terminal.append(len(response_publisher.attempts)),
    )
    layers = (trigger_layer,) if triggered else ()

    received = _resume_workflow_stream(
        monkeypatch, sqlite_session_factory, knowledge_retrieval, [{"event": "message"}], pause, layers
    )

    resumed_entity = received["application_generate_entity"]
    assert isinstance(resumed_entity, WorkflowAppGenerateEntity)
    assert resumed_entity.stream is True
    assert received["graph_engine_layers"] == layers
    assert received["knowledge_retrieval"] is knowledge_retrieval
    _assert_incomplete_stream_published(
        response_publisher, AppMode.WORKFLOW, {"topic": "resume"}, WorkflowStartReason.RESUMPTION
    )
    # A trigger result is published once, after all three stream events.
    assert events_before_terminal == ([3] if triggered else [])
    assert received["deleted_pauses"] == [pause.id]
    with sqlite_session_factory() as session:
        assert session.scalar(select(WorkflowPause.id)) is None


def test_resume_workflow_ignores_missing_old_pause_after_repause(
    monkeypatch: pytest.MonkeyPatch,
    response_publisher: _ResponsePublisher,
    sqlite_session_factory: sessionmaker[Session],
    knowledge_retrieval: KnowledgeRetriever,
) -> None:
    """Pausing again replaces the old pause row, and cleanup must leave the new one in place."""
    old_pause = WorkflowPause(workflow_id="workflow-id", workflow_run_id="workflow-run-id", state_object_key="old")
    new_pause = WorkflowPause(workflow_id="workflow-id", workflow_run_id="workflow-run-id", state_object_key="new")
    with sqlite_session_factory.begin() as session:
        session.add(new_pause)

    received = _resume_workflow_stream(
        monkeypatch, sqlite_session_factory, knowledge_retrieval, [{"event": "workflow_paused"}], old_pause
    )

    assert received["deleted_pauses"] == [old_pause.id]
    assert received["knowledge_retrieval"] is knowledge_retrieval
    assert [json.loads(payload) for payload in response_publisher.attempts] == [{"event": "workflow_paused"}]
    with sqlite_session_factory() as session:
        assert session.scalars(select(WorkflowPause.id)).all() == [new_pause.id]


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
    state = _dump_resumption_context(entity).encode()
    monkeypatch.setitem(workflow_execute_task_module.db._app_engines, app, {None: sqlite_engine})
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.load", lambda _key: state)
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
    from context.connection_execution import ExecutionConnectionSelection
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
    state = _dump_resumption_context(entity).encode()
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.load", lambda _key: state)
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


def test_rejected_messageless_connection_resume_uses_class_name_error(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    response_publisher: _ResponsePublisher,
) -> None:
    from services.end_user_connections.errors import ConnectionError as EndUserConnectionError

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
    state = _dump_resumption_context(entity).encode()
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.load", lambda _key: state)
    monkeypatch.setattr(workflow_execute_task_module, "_resolve_user_for_run", lambda *_args: _make_account())

    def reject(*_args: object, **_kwargs: object) -> None:
        raise EndUserConnectionError()

    monkeypatch.setattr(workflow_execute_task_module, "validate_connection_execution", reject)
    monkeypatch.setattr("repositories.sqlalchemy_api_workflow_run_repository.storage.delete", lambda _key: None)
    _resume_app_execution({"workflow_run_id": "run-id"}, knowledge_retrieval=make_knowledge_retriever())

    with sqlite_session_factory() as session:
        run = session.get(WorkflowRun, "run-id")
        assert run is not None
        assert run.status == WorkflowExecutionStatus.FAILED
        assert run.error == "ConnectionError"
    event = json.loads(response_publisher.get_nowait())
    assert event["event"] == "workflow_finished"
    assert event["data"]["status"] == "failed"
    assert event["data"]["error"] == "ConnectionError"


def test_task_restores_trusted_w3c_and_nested_lineage_on_worker_failure(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_engine: Engine,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(ENABLE_OTEL=False)
    monkeypatch.setenv("ENABLE_OTEL_FOR_INSTRUMENT", "true")
    monkeypatch.setattr(workflow_execute_task_module, "db", _DatabaseStub(engine=sqlite_engine))
    parent = trace.SpanContext(321, 123, False, trace.TraceFlags(1), trace.TraceState([("vendor", "one")]))
    context = LoggingContext(
        request_id="origin",
        identity=IdentityContext("resource-tenant-id"),
        app_id="caller",
        workflow_id="outer",
        workflow_run_id="outer-run",
        node_id="tool",
        node_execution_id="outer-node",
        invocation_id="agent",
        parent_invocation_id="parent",
    )
    with use_logging_context(context), trace.use_span(trace.NonRecordingSpan(parent)):
        params = AppExecutionParams.new(
            app_model=_make_app(),
            workflow=_make_workflow(),
            user=_make_account(),
            args={"traceparent": "forged", "caller_workflow_id": "forged"},
            invoke_from=InvokeFrom.SERVICE_API,
        )
        serialized = params.model_dump_json()
    assert params.tracestate == "vendor=one"
    assert params.traceparent == f"00-{321:032x}-{123:016x}-01"

    def run(_runner: _AppRunner) -> None:
        restored = trace.get_current_span().get_span_context()
        assert restored.is_remote
        assert restored.trace_state == parent.trace_state
        assert restored.trace_id == parent.trace_id
        with TracerProvider().get_tracer(__name__).start_as_current_span("child") as child:
            assert isinstance(child, ReadableSpan)
            assert child.parent == restored
            snapshot = get_logging_context()
            assert snapshot.request_id == "origin"
            assert snapshot.workflow_id == "workflow-id"
            assert snapshot.workflow_run_id == params.workflow_run_id
            assert (snapshot.caller_workflow_id, snapshot.caller_node_execution_id) == ("outer", "outer-node")
            assert (snapshot.invocation_id, snapshot.parent_invocation_id) == ("agent", "parent")
            assert not snapshot.node_execution_id
        raise RuntimeError("worker failure")

    monkeypatch.setattr(_AppRunner, "run", run)
    with task_logging_context(None), TracerProvider().get_tracer(__name__).start_as_current_span("unrelated") as worker:
        with pytest.raises(RuntimeError, match="worker failure"):
            workflow_execute_task_module.workflow_based_app_execution_task.run(serialized)
        assert trace.get_current_span() is worker
        assert not get_logging_context().execution_attributes()
    with (
        task_logging_context("origin", suppress_trace_correlation=True),
        trace.use_span(trace.NonRecordingSpan(parent)),
    ):
        suppressed = AppExecutionParams.new(
            app_model=_make_app(),
            workflow=_make_workflow(),
            user=_make_account(),
            args={},
            invoke_from=InvokeFrom.DEBUGGER,
        )
        assert not suppressed.traceparent
        assert not suppressed.tracestate
