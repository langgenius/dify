"""Run the EasyUI pipeline from queued events to client events and committed rows.

The queue, message cycle manager, moderation rules, URL signing and SQLite sessions are real.
Only speech synthesis and the model plugin daemon are replaced.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from threading import Timer
from typing import Protocol, override
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from blinker import Signal
from dify_agent.protocol.tool_call_limits import AGENT_TOOL_ACTIVITY_META_KEY, AgentToolActivity, ToolCallLimitMetadata
from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import MessageCompleted, TraceCorrelation, TraceEvent
from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.orm import Session

from core.app.app_config.entities import (
    AppAdditionalFeatures,
    EasyUIBasedAppConfig,
    EasyUIBasedAppModelConfigFrom,
    ModelConfigEntity,
    PromptTemplateEntity,
    SensitiveWordAvoidanceEntity,
)
from core.app.apps.base_app_queue_manager import PublishFrom
from core.app.apps.execution_coordinator import AppExecutionState
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import (
    AgentAppGenerateEntity,
    ChatAppGenerateEntity,
    CompletionAppGenerateEntity,
    InvokeFrom,
)
from core.app.entities.queue_entities import (
    AppQueueEvent,
    MessageQueueMessage,
    QueueAgentMessageEvent,
    QueueAgentThoughtEvent,
    QueueAnnotationReplyEvent,
    QueueErrorEvent,
    QueueLLMChunkEvent,
    QueueMessageEndEvent,
    QueueMessageFileEvent,
    QueueMessageReplaceEvent,
    QueuePingEvent,
    QueueRetrieverResourcesEvent,
    QueueStopEvent,
    QueueTextChunkEvent,
    WorkflowQueueMessage,
)
from core.app.entities.task_entities import (
    AgentMessageStreamResponse,
    AgentThoughtStreamResponse,
    ChatbotAppBlockingResponse,
    ChatbotAppStreamResponse,
    CompletionAppBlockingResponse,
    CompletionAppStreamResponse,
    ErrorStreamResponse,
    MessageAudioEndStreamResponse,
    MessageAudioStreamResponse,
    MessageEndStreamResponse,
    MessageFileStreamResponse,
    MessageReplaceStreamResponse,
    MessageStreamResponse,
    PingStreamResponse,
    StreamResponse,
)
from core.app.task_pipeline import easy_ui_based_generate_task_pipeline as pipeline_module
from core.app.task_pipeline import message_cycle_manager as message_cycle_manager_module
from core.app.task_pipeline.easy_ui_based_generate_task_pipeline import (
    EasyUIAppGenerateEntity,
    EasyUIBasedGenerateTaskPipeline,
)
from core.base.tts import AppGeneratorTTSPublisher, AudioTrunk
from core.credit_usage import CreditUsageAppType
from core.entities.provider_entities import CustomConfiguration, CustomProviderConfiguration
from core.moderation.output_moderation import ModerationRule, OutputModeration
from core.plugin.impl.model_runtime import PluginModelRuntime
from core.tools.signature import verify_tool_file_signature
from core.workflow.file_reference import build_file_reference
from extensions.ext_code_based_extension import code_based_extension
from fields.conversation_fields import AgentThought
from graphon.file import FileTransferMethod, FileType
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    PromptMessageContentUnionTypes,
    PromptMessageTool,
    TextPromptMessageContent,
    UserPromptMessage,
)
from graphon.model_runtime.entities.model_entities import AIModelEntity, ModelType, PriceConfig
from models.account import Account
from models.enums import ConversationFromSource, CreatorUserRole, MessageFileBelongsTo, MessageStatus
from models.model import AppMode, Message, MessageAgentThought, MessageAnnotation, MessageFile
from models.tools import ToolFile
from repositories.conversation_access import ConversationAccessDeniedError
from repositories.file.upload_file_repository import UploadFileReferenceNotFoundError
from repositories.message_projection import snapshot_agent_thought
from services.entities.message_entities import MessageAccount, MessageEndUser, MessageFileRecord
from services.knowledge.entities.citation import RetrievalSourceMetadata
from services.moderation_invocation_errors import ModerationUnavailableInvocationError
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.model_factories import (
    make_app,
    make_conversation,
    make_end_user,
    make_message,
    make_upload_file,
)

_CREATED_AT = datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)
_CREATED_TIMESTAMP = 1704164645
_USAGE = LLMUsage(
    prompt_tokens=3,
    prompt_unit_price=Decimal("0.25"),
    prompt_price_unit=Decimal("0.01"),
    prompt_price=Decimal("0.0075"),
    completion_tokens=5,
    completion_unit_price=Decimal("0.5"),
    completion_price_unit=Decimal("0.02"),
    completion_price=Decimal("0.05"),
    total_tokens=8,
    total_price=Decimal("0.0575"),
    currency="EUR",
    latency=0.0,
)


def _make_entity[EntityT: (ChatAppGenerateEntity, CompletionAppGenerateEntity)](
    entity_cls: type[EntityT],
    app_mode: AppMode,
    *,
    app_model_config_dict: dict[str, object] | None = None,
    sensitive_word_avoidance: SensitiveWordAvoidanceEntity | None = None,
) -> EntityT:
    return entity_cls(
        task_id="task",
        app_config=EasyUIBasedAppConfig(
            tenant_id="tenant",
            app_id="app",
            app_mode=app_mode,
            app_model_config_from=EasyUIBasedAppModelConfigFrom.APP_LATEST_CONFIG,
            app_model_config_dict=app_model_config_dict or {},
            model=ModelConfigEntity(provider="test-provider", model="test-model"),
            prompt_template=PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE),
            additional_features=AppAdditionalFeatures(show_retrieve_source=True),
            sensitive_word_avoidance=sensitive_word_avoidance,
        ),
        model_conf=make_model_config(provider="test-provider", model="test-model", mode="chat"),
        inputs={},
        query="hello",
        files=[],
        user_id="user",
        stream=True,
        invoke_from=InvokeFrom.WEB_APP,
    )


def _make_pipeline(
    entity: ChatAppGenerateEntity | CompletionAppGenerateEntity | None = None, *, stream: bool = True
) -> EasyUIBasedGenerateTaskPipeline:
    entity = entity or _make_entity(ChatAppGenerateEntity, AppMode.CHAT)
    app_mode = entity.app_config.app_mode
    return EasyUIBasedGenerateTaskPipeline(
        application_generate_entity=entity,
        queue_manager=MessageBasedAppQueueManager(
            task_id="task",
            user_id="user",
            invoke_from=entity.invoke_from,
            conversation_id="conv",
            app_mode=app_mode,
            message_id="msg",
        ),
        conversation=make_conversation(conversation_id="conv", app_id="app", mode=app_mode),
        message=make_message(message_id="msg", created_at=_CREATED_AT),
        stream=stream,
    )


def _message_row(
    *,
    answer: str = "",
    message_tokens: int | None = None,
    answer_tokens: int | None = None,
    total_price: Decimal | None = None,
    currency: str | None = None,
    provider_response_latency: float | None = None,
    message_metadata: str | None = None,
) -> Message:
    message = make_message(
        message_id="msg",
        app_id="app",
        conversation_id="conv",
        query="hello",
        message={},
        answer=answer,
        message_tokens=message_tokens,
        answer_tokens=answer_tokens,
        total_price=total_price,
        currency=currency,
        provider_response_latency=provider_response_latency,
        from_source=ConversationFromSource.API,
        from_end_user_id="user",
        created_at=datetime(2024, 1, 2, 3, 4, 5),
    )
    message.message_metadata = message_metadata
    return message


class _StoreMessage(Protocol):
    def __call__(self, message: Message | None = None, *, owner_id: str = "user") -> None: ...


@pytest.fixture
def stored_message(sqlite_session: Session) -> _StoreMessage:
    """Commit the pipeline's conversation and its message, which is unanswered unless one is given."""

    def store(message: Message | None = None, *, owner_id: str = "user") -> None:
        sqlite_session.add_all(
            [
                make_conversation(
                    conversation_id="conv",
                    app_id="app",
                    from_source=ConversationFromSource.API,
                    from_end_user_id=owner_id,
                ),
                message or _message_row(),
            ]
        )
        sqlite_session.commit()

    return store


@dataclass(frozen=True)
class _SQLiteDb:
    """Stand in for the Flask-SQLAlchemy extension, which unit tests do not register."""

    engine: Engine


@pytest.fixture(autouse=True)
def created_messages(monkeypatch: pytest.MonkeyPatch) -> Signal:
    """Replace the message-created signal so the application's billing subscribers do not run."""
    signal = Signal()
    monkeypatch.setattr(pipeline_module, "message_was_created", signal)
    return signal


@pytest.fixture
def statements(sqlite_engine: Engine) -> Iterator[list[str]]:
    """Record SQL sent to the test database; tests clear it after their setup."""
    recorded: list[str] = []

    def record(
        _connection: Connection,
        _cursor: DBAPICursor,
        statement: str,
        _parameters: Sequence[object] | Mapping[str, object],
        _context: ExecutionContext | None,
        _executemany: bool,
    ) -> None:
        recorded.append(statement)

    event.listen(sqlite_engine, "before_cursor_execute", record)
    yield recorded
    event.remove(sqlite_engine, "before_cursor_execute", record)


def _saved(session: Session) -> Message:
    """Read the committed message, ignoring anything cached or left uncommitted."""
    session.rollback()
    session.expire_all()
    message = session.get(Message, "msg")
    assert message is not None
    return message


def _metadata(message: Message) -> dict[str, object]:
    assert message.message_metadata is not None
    return json.loads(message.message_metadata)


def _publish(pipeline: EasyUIBasedGenerateTaskPipeline, *events: AppQueueEvent) -> None:
    for item in events:
        pipeline.queue_manager.publish(item, PublishFrom.APPLICATION_MANAGER)


def _stream(pipeline: EasyUIBasedGenerateTaskPipeline, *events: AppQueueEvent) -> list[StreamResponse]:
    """Publish the events and return what the client receives, without the per-app envelope."""
    _publish(pipeline, *events)
    responses = pipeline.process()
    assert isinstance(responses, Generator)
    return [response.stream_response for response in responses]


def _chunk(content: str | None, *, prompt: Sequence[PromptMessage] = ()) -> LLMResultChunk:
    return LLMResultChunk(
        model="test-model",
        prompt_messages=prompt,
        delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content=content)),
    )


def _llm(content: str | None) -> QueueLLMChunkEvent:
    return QueueLLMChunkEvent(chunk=_chunk(content))


def _end(content: str = "done", *, usage: LLMUsage | None = None) -> QueueMessageEndEvent:
    return QueueMessageEndEvent(
        llm_result=LLMResult(
            model="test-model",
            prompt_messages=[UserPromptMessage(content="question")],
            message=AssistantPromptMessage(content=content),
            usage=usage or LLMUsage.empty_usage(),
        )
    )


def _message(answer: str) -> MessageStreamResponse:
    return MessageStreamResponse(task_id="task", id="msg", answer=answer)


def _replacement(answer: str) -> MessageReplaceStreamResponse:
    return MessageReplaceStreamResponse(task_id="task", answer=answer, reason="")


class _TimelineRecorder:
    """Order commits, message signals and trace events on one timeline."""

    def __init__(self) -> None:
        self.timeline: list[str] = []
        self.trace_events: list[TraceEvent] = []

    def emit(self, event: TraceEvent) -> None:
        self.trace_events.append(event)
        self.timeline.append("trace")

    def scope(self) -> TraceScope:
        return TraceScope(
            emitter=self,
            tenant_id="tenant",
            app_id="app",
            user_id="user",
            correlation=TraceCorrelation(
                external_trace_id=None, session_id=None, parent_workflow_run_id=None, parent_node_execution_id=None
            ),
        )


@pytest.fixture
def recorder(created_messages: Signal) -> Iterator[_TimelineRecorder]:
    recorder = _TimelineRecorder()

    def record_commit(_session: Session) -> None:
        recorder.timeline.append("commit")

    def record_message(sender: Message, *, application_generate_entity: EasyUIAppGenerateEntity) -> None:
        assert sender.id == "msg"
        assert isinstance(application_generate_entity, ChatAppGenerateEntity)
        recorder.timeline.append("message_created")

    created_messages.connect(record_message, weak=False)
    event.listen(Session, "after_commit", record_commit)
    yield recorder
    event.remove(Session, "after_commit", record_commit)


def _run_with_timeline(
    pipeline: EasyUIBasedGenerateTaskPipeline, recorder: _TimelineRecorder, *events: AppQueueEvent
) -> list[str]:
    """Run the pipeline and place each client event on the recorder's timeline."""
    pipeline._application_generate_entity.trace_scope = recorder.scope()
    _publish(pipeline, *events)
    responses = pipeline.process()
    assert isinstance(responses, Generator)
    for response in responses:
        recorder.timeline.append(response.stream_response.event.value)
    return recorder.timeline


@pytest.fixture
def priced_model(monkeypatch: pytest.MonkeyPatch) -> Callable[[EasyUIBasedGenerateTaskPipeline], None]:
    """Count one token per prompt character and price input at 2 and output at 4 per 1000 tokens."""

    def count_tokens(
        _runtime: PluginModelRuntime,
        *,
        provider: str,
        model_type: ModelType,
        model: str,
        credentials: dict[str, object],
        prompt_messages: Sequence[PromptMessage],
        tools: Sequence[PromptMessageTool] | None,
    ) -> int:
        return sum(len(message.get_text_content()) for message in prompt_messages)

    def apply(pipeline: EasyUIBasedGenerateTaskPipeline) -> None:
        model_config = pipeline._model_config
        model_config.provider_model_bundle.configuration.custom_configuration = CustomConfiguration(
            provider=CustomProviderConfiguration(credentials={"api_key": "test"})
        )
        schema = model_config.model_schema.model_copy(
            update={"pricing": PriceConfig(input=Decimal(2), output=Decimal(4), unit=Decimal("0.001"), currency="EUR")}
        )

        def get_schema(
            _runtime: PluginModelRuntime,
            *,
            provider: str,
            model_type: ModelType,
            model: str,
            credentials: dict[str, object],
        ) -> AIModelEntity:
            return schema

        monkeypatch.setattr(PluginModelRuntime, "get_model_schema", get_schema)

    monkeypatch.setattr(PluginModelRuntime, "get_llm_num_tokens", count_tokens)
    return apply


@pytest.mark.parametrize(
    ("app_mode", "invoke_from", "enabled", "expected"),
    [
        (AppMode.CHAT, InvokeFrom.WEB_APP, True, True),
        (AppMode.CHAT, InvokeFrom.WEB_APP, False, False),
        (AppMode.CHAT, InvokeFrom.SERVICE_API, True, False),
        (AppMode.CHAT, InvokeFrom.DEBUGGER, True, False),
        (AppMode.CHAT, InvokeFrom.EXPLORE, True, False),
        (AppMode.AGENT, InvokeFrom.WEB_APP, True, False),
        (AppMode.AGENT_CHAT, InvokeFrom.WEB_APP, True, False),
        (AppMode.COMPLETION, InvokeFrom.WEB_APP, True, False),
    ],
)
def test_web_chat_ownership_check_uses_original_execution_metadata(
    app_mode: AppMode,
    invoke_from: InvokeFrom,
    enabled: bool,
    expected: bool,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(WEBAPP_ACCOUNT_PASSPORT_ENABLED=enabled)
    entity = _make_entity(ChatAppGenerateEntity, app_mode)
    entity.invoke_from = invoke_from

    assert _make_pipeline(entity)._requires_web_chat_ownership_check() is expected


class TestStreamEvents:
    def test_queue_events_become_client_events_in_order(
        self,
        sqlite_session: Session,
        sqlite_engine: Engine,
        stored_message: _StoreMessage,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setattr(message_cycle_manager_module, "db", _SQLiteDb(sqlite_engine))
        stored_message()
        generated_file = MessageFile(
            message_id="msg",
            type=FileType.IMAGE,
            transfer_method=FileTransferMethod.TOOL_FILE,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="user",
            belongs_to=MessageFileBelongsTo.ASSISTANT,
            url="https://example.com/image.png",
        )
        generated_file.id = "file"
        thought = _agent_thought()
        sqlite_session.add_all([generated_file, thought])
        sqlite_session.commit()
        source = RetrievalSourceMetadata(dataset_id="dataset", document_id="document")

        responses = _stream(
            _make_pipeline(),
            _llm("Hel"),
            QueuePingEvent(),
            # The message now has a generated file, but its text must stay plain message events.
            QueueMessageFileEvent(message_file_id="file"),
            _llm("lo"),
            _llm(None),
            QueueAgentMessageEvent(chunk=_chunk("thinking")),
            QueueAgentMessageEvent(chunk=_chunk(None)),
            QueueAgentThoughtEvent(agent_thought_id="thought"),
            QueueAgentThoughtEvent(agent_thought_id="missing"),
            QueueMessageFileEvent(message_file_id="missing"),
            QueueTextChunkEvent(text="workflow only"),
            QueueRetrieverResourcesEvent(retriever_resources=[source]),
            QueueMessageReplaceEvent(text="replaced", reason="output_moderation"),
            QueueMessageEndEvent(),
        )

        end = responses.pop()
        assert responses == [
            _message("Hel"),
            PingStreamResponse(task_id="task"),
            MessageFileStreamResponse(
                task_id="task",
                id="file",
                type="image",
                belongs_to="assistant",
                url="https://example.com/image.png",
                transfer_method=FileTransferMethod.TOOL_FILE,
            ),
            _message("lo"),
            AgentMessageStreamResponse(task_id="task", id="msg", answer="thinking"),
            AgentThoughtStreamResponse(
                task_id="task",
                id="thought",
                position=1,
                thought="t",
                observation="o",
                tool="tool",
                tool_labels={},
                tool_input="input",
                message_files=[],
            ),
            _replacement("replaced"),
        ]
        assert isinstance(end, MessageEndStreamResponse)
        assert (end.task_id, end.id) == ("task", "msg")
        assert [file["related_id"] for file in end.files] == ["file"]
        assert end.metadata["retriever_resources"] == [
            {"position": 1, "dataset_id": "dataset", "document_id": "document"}
        ]
        assert _saved(sqlite_session).answer == "Hello"

    def test_text_chunks_do_not_look_up_message_files(
        self, stored_message: _StoreMessage, statements: list[str]
    ) -> None:
        stored_message()
        pipeline = _make_pipeline()
        _publish(
            pipeline, _llm("Hel"), _llm("lo"), QueueAgentMessageEvent(chunk=_chunk("thinking")), QueueMessageEndEvent()
        )
        statements.clear()
        responses = pipeline.process()
        assert isinstance(responses, Generator)

        # Read the SQL after each chunk, because the end of the message does list its files.
        for expected in [
            _message("Hel"),
            _message("lo"),
            AgentMessageStreamResponse(task_id="task", id="msg", answer="thinking"),
        ]:
            assert next(responses).stream_response == expected
            assert [statement for statement in statements if "message_files" in statement] == []

        [end] = responses
        assert isinstance(end.stream_response, MessageEndStreamResponse)
        assert [statement for statement in statements if "message_files" in statement] != []

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            pytest.param(
                [TextPromptMessageContent(data="hi"), TextPromptMessageContent(data="yo")], "hiyo", id="text-parts"
            ),
            pytest.param([TextPromptMessageContent(data="Hello"), " world!"], "Hello world!", id="plain-string-part"),
            pytest.param([object(), "ok"], "ok", id="unsupported-part"),
        ],
    )
    def test_structured_chunk_streams_and_saves_its_text(
        self,
        sqlite_session: Session,
        stored_message: _StoreMessage,
        content: list[PromptMessageContentUnionTypes],
        expected: str,
    ) -> None:
        stored_message()
        chunk = _chunk("")
        # Plugins may send plain strings or unknown parts that the validated message type does not accept.
        chunk.delta.message = AssistantPromptMessage.model_construct(content=content)

        responses = _stream(_make_pipeline(), QueueLLMChunkEvent(chunk=chunk), QueueMessageEndEvent())

        assert responses[:-1] == [_message(expected)]
        assert _saved(sqlite_session).answer == expected

    @pytest.mark.parametrize("app_mode", [AppMode.CHAT, AppMode.COMPLETION])
    def test_stream_envelope(self, app_mode: AppMode) -> None:
        entity = (
            _make_entity(ChatAppGenerateEntity, app_mode)
            if app_mode == AppMode.CHAT
            else _make_entity(CompletionAppGenerateEntity, app_mode)
        )
        pipeline = _make_pipeline(entity)
        _publish(pipeline, QueuePingEvent())
        pipeline.queue_manager.stop_listen(execution_state=AppExecutionState.TERMINAL)

        responses = pipeline.process()

        assert isinstance(responses, Generator)
        ping = PingStreamResponse(task_id="task")
        assert list(responses) == [
            ChatbotAppStreamResponse(
                conversation_id="conv", message_id="msg", created_at=_CREATED_TIMESTAMP, stream_response=ping
            )
            if app_mode == AppMode.CHAT
            else CompletionAppStreamResponse(message_id="msg", created_at=_CREATED_TIMESTAMP, stream_response=ping)
        ]

    def test_new_conversation_is_named_from_its_first_query(self) -> None:
        entity = _make_entity(ChatAppGenerateEntity, AppMode.CHAT)
        entity.is_new_conversation = True
        pipeline = _make_pipeline(entity)

        pipeline.process()

        timer = pipeline._conversation_name_generate_thread
        assert isinstance(timer, Timer)
        timer.cancel()
        assert timer.kwargs["conversation_id"] == "conv"
        assert timer.kwargs["query"] == "hello"
        assert timer.kwargs["message_id"] == "msg"


class TestBlockingResponse:
    @pytest.mark.parametrize("app_mode", [AppMode.CHAT, AppMode.COMPLETION])
    def test_returns_the_finished_answer(self, stored_message: _StoreMessage, app_mode: AppMode) -> None:
        stored_message()
        entity = (
            _make_entity(ChatAppGenerateEntity, app_mode)
            if app_mode == AppMode.CHAT
            else _make_entity(CompletionAppGenerateEntity, app_mode)
        )
        pipeline = _make_pipeline(entity, stream=False)
        _publish(pipeline, _llm("partial"), _end("answer", usage=_USAGE))

        response = pipeline.process()

        assert isinstance(response, ChatbotAppBlockingResponse | CompletionAppBlockingResponse)
        usage = response.data.metadata["usage"]
        assert isinstance(usage, dict)
        metadata: dict[str, object] = {
            "annotation_reply": None,
            "retriever_resources": [],
            "usage": usage,
            "reasoning": {},
        }
        assert usage == {**_USAGE.model_dump(), "latency": usage["latency"]}
        data = {
            "id": "msg",
            "mode": app_mode.value,
            "message_id": "msg",
            "answer": "answer",
            "created_at": _CREATED_TIMESTAMP,
            "metadata": metadata,
        }
        if app_mode == AppMode.CHAT:
            assert response == ChatbotAppBlockingResponse(
                task_id="task", data=ChatbotAppBlockingResponse.Data(conversation_id="conv", **data)
            )
        else:
            assert response == CompletionAppBlockingResponse(
                task_id="task", data=CompletionAppBlockingResponse.Data(**data)
            )

    def test_raises_the_generation_error(self) -> None:
        pipeline = _make_pipeline(stream=False)
        error = ValueError("generation failed")
        _publish(pipeline, _llm("partial"), QueueErrorEvent(error=error))

        with pytest.raises(ValueError, match="generation failed") as raised:
            pipeline.process()

        assert raised.value is error

    def test_raises_when_the_queue_closes_without_a_result(self) -> None:
        pipeline = _make_pipeline(stream=False)
        _publish(pipeline, QueuePingEvent())
        pipeline.queue_manager.stop_listen(execution_state=AppExecutionState.TERMINAL)

        with pytest.raises(RuntimeError, match="queue listening stopped unexpectedly"):
            pipeline.process()


class TestTransactionOrder:
    """Subscribers and clients must not hear about a message before its row is committed."""

    @pytest.mark.parametrize(
        ("app_mode", "stopped", "expected"),
        [
            (AppMode.CHAT, False, ["message_created", "commit", "trace", "message_end"]),
            (AppMode.CHAT, True, ["message_created", "commit", "trace", "message_end"]),
            (AppMode.AGENT, False, ["message_created", "commit", "trace", "message_end"]),
            # The Agent worker reports a stopped Agent run's terminal itself.
            (AppMode.AGENT, True, ["commit", "message_created", "message_end"]),
        ],
    )
    def test_finished_message(
        self,
        stored_message: _StoreMessage,
        recorder: _TimelineRecorder,
        priced_model: Callable[[EasyUIBasedGenerateTaskPipeline], None],
        app_mode: AppMode,
        stopped: bool,
        expected: list[str],
    ) -> None:
        stored_message()
        recorder.timeline.clear()
        pipeline = _make_pipeline(_make_entity(ChatAppGenerateEntity, app_mode))
        priced_model(pipeline)
        terminal = QueueStopEvent(stopped_by=QueueStopEvent.StopBy.USER_MANUAL) if stopped else _end()

        assert _run_with_timeline(pipeline, recorder, terminal) == expected
        assert [item.payload for item in recorder.trace_events] == (
            [MessageCompleted(message_id="msg", conversation_id="conv")] if "trace" in expected else []
        )

    def test_failed_message(
        self, sqlite_session: Session, stored_message: _StoreMessage, recorder: _TimelineRecorder
    ) -> None:
        stored_message()
        recorder.timeline.clear()

        timeline = _run_with_timeline(_make_pipeline(), recorder, QueueErrorEvent(error=ValueError("boom")))

        assert timeline == ["commit", "trace", "error"]
        assert [item.payload for item in recorder.trace_events] == [
            MessageCompleted(message_id="msg", conversation_id="conv")
        ]
        saved = _saved(sqlite_session)
        assert (saved.status, saved.error) == (MessageStatus.ERROR, "boom")

    def test_failure_raised_while_translating_events_is_persisted(
        self, sqlite_session: Session, stored_message: _StoreMessage
    ) -> None:
        stored_message()
        error = ModerationUnavailableInvocationError()

        def unavailable(_text: str) -> None:
            raise error

        pipeline = _make_pipeline()
        pipeline.output_moderation_handler = OutputModeration(
            tenant_id="tenant",
            app_id="app",
            rule=ModerationRule(type="openai_moderation", config={}),
            output_evaluator=unavailable,
        )

        assert _stream(pipeline, _end("unchecked")) == [ErrorStreamResponse(task_id="task", err=error)]
        saved = _saved(sqlite_session)
        assert (saved.status, saved.error, saved.answer) == (MessageStatus.ERROR, str(error), "")

    def test_web_chat_owner_is_released_before_subscribers_run(
        self,
        sqlite_session: Session,
        stored_message: _StoreMessage,
        recorder: _TimelineRecorder,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(WEBAPP_ACCOUNT_PASSPORT_ENABLED=True)
        sqlite_session.add_all(
            [
                make_app(app_id="app", tenant_id="tenant"),
                make_end_user(end_user_id="user", tenant_id="tenant", app_id="app"),
            ]
        )
        stored_message()
        recorder.timeline.clear()

        timeline = _run_with_timeline(_make_pipeline(), recorder, _end("answer"))

        assert timeline == ["commit", "message_created", "trace", "message_end"]
        assert _saved(sqlite_session).answer == "answer"

    @pytest.mark.parametrize("terminal", [_end("late"), QueueErrorEvent(error=ValueError("late"))])
    def test_web_chat_is_not_changed_after_its_owner_changed(
        self,
        sqlite_session: Session,
        stored_message: _StoreMessage,
        recorder: _TimelineRecorder,
        config_overrides: Callable[..., None],
        terminal: AppQueueEvent,
    ) -> None:
        config_overrides(WEBAPP_ACCOUNT_PASSPORT_ENABLED=True)
        sqlite_session.add_all(
            [
                make_app(app_id="app", tenant_id="tenant"),
                make_end_user(end_user_id="user", tenant_id="tenant", app_id="app"),
            ]
        )
        stored_message(owner_id="other-user")
        recorder.timeline.clear()
        pipeline = _make_pipeline()

        responses = _stream(pipeline, terminal)

        assert len(responses) == 1
        assert isinstance(responses[0], ErrorStreamResponse)
        assert isinstance(responses[0].err, ConversationAccessDeniedError)
        assert recorder.timeline == []
        saved = _saved(sqlite_session)
        assert (saved.answer, saved.status, saved.error) == ("", MessageStatus.NORMAL, None)


class TestSaveMessage:
    def test_finished_message_is_persisted_with_its_usage(
        self, sqlite_session: Session, stored_message: _StoreMessage
    ) -> None:
        # Usage left by an earlier attempt must not survive a normal completion.
        stored_message(_message_row(message_tokens=100, answer_tokens=100, total_price=Decimal(9)))
        pipeline = _make_pipeline()
        pipeline.start_at -= 5

        shortest_latency = time.perf_counter() - pipeline.start_at
        responses = _stream(pipeline, _llm("draft"), _end("  {{name}} hello  ", usage=_USAGE.model_copy()))
        longest_latency = time.perf_counter() - pipeline.start_at

        saved = _saved(sqlite_session)
        assert saved.message == [{"role": "user", "text": "question", "files": []}]
        assert saved.answer == "{name} hello"
        assert saved.message_tokens == 3
        assert saved.message_unit_price == Decimal("0.25")
        assert saved.message_price_unit == Decimal("0.01")
        assert saved.answer_tokens == 5
        assert saved.answer_unit_price == Decimal("0.5")
        assert saved.answer_price_unit == Decimal("0.02")
        assert saved.total_price == Decimal("0.0575")
        assert saved.currency == "EUR"
        assert shortest_latency <= saved.provider_response_latency <= longest_latency
        usage = _USAGE.model_copy(update={"latency": saved.provider_response_latency})
        assert _metadata(saved) == {
            "annotation_reply": None,
            "retriever_resources": [],
            "usage": usage.model_dump(mode="json"),
            "reasoning": {},
        }
        assert isinstance(responses[-1], MessageEndStreamResponse)
        assert responses[-1].metadata == {
            "retriever_resources": [],
            "usage": usage.model_dump(exclude_none=True),
            "reasoning": {},
        }
        assert responses[-1].files == []

    @pytest.mark.parametrize(
        ("stopped_by", "prompt_tokens", "answer_tokens", "total_price"),
        [
            # The prompt has 8 characters and the partial answer 6.
            (QueueStopEvent.StopBy.USER_MANUAL, 8, 6, Decimal("0.04")),
            (QueueStopEvent.StopBy.OUTPUT_MODERATION, 8, 0, Decimal("0.016")),
            (QueueStopEvent.StopBy.INPUT_MODERATION, 8, 0, Decimal("0.016")),
            (QueueStopEvent.StopBy.ANNOTATION_REPLY, 0, 0, Decimal(0)),
        ],
    )
    def test_stop_charges_only_for_work_the_model_did(
        self,
        sqlite_session: Session,
        stored_message: _StoreMessage,
        priced_model: Callable[[EasyUIBasedGenerateTaskPipeline], None],
        stopped_by: QueueStopEvent.StopBy,
        prompt_tokens: int,
        answer_tokens: int,
        total_price: Decimal,
    ) -> None:
        stored_message()
        pipeline = _make_pipeline()
        priced_model(pipeline)
        first_prompt = [UserPromptMessage(content="question")]

        _stream(
            pipeline,
            QueueLLMChunkEvent(chunk=_chunk("par", prompt=first_prompt)),
            QueueLLMChunkEvent(chunk=_chunk("tly", prompt=[UserPromptMessage(content="a later prompt")])),
            QueueStopEvent(stopped_by=stopped_by),
        )

        saved = _saved(sqlite_session)
        assert saved.answer == "partly"
        assert saved.message == [{"role": "user", "text": "question", "files": []}]
        assert (saved.message_tokens, saved.answer_tokens) == (prompt_tokens, answer_tokens)
        assert (saved.message_unit_price, saved.answer_unit_price) == (Decimal(2), Decimal(4))
        assert (saved.total_price, saved.currency) == (total_price, "EUR")
        assert "agent_stop_requested" not in _metadata(saved)

    @pytest.mark.parametrize("app_mode", [AppMode.CHAT, AppMode.AGENT])
    @pytest.mark.parametrize(
        ("message_tokens", "answer_tokens", "total_price"),
        [(13, 8, Decimal("0.21")), (0, 1, Decimal(0)), (0, 0, Decimal("0.21"))],
        ids=["tokens-and-price", "single-token", "price-only"],
    )
    def test_stop_keeps_usage_the_backend_already_reported(
        self,
        sqlite_session: Session,
        stored_message: _StoreMessage,
        priced_model: Callable[[EasyUIBasedGenerateTaskPipeline], None],
        app_mode: AppMode,
        message_tokens: int,
        answer_tokens: int,
        total_price: Decimal,
    ) -> None:
        stored_message(
            _message_row(
                message_tokens=message_tokens,
                answer_tokens=answer_tokens,
                total_price=total_price,
                currency="GBP",
                provider_response_latency=7,
                message_metadata=json.dumps({"usage": {"total_tokens": 21}}),
            )
        )
        pipeline = _make_pipeline(_make_entity(ChatAppGenerateEntity, app_mode))
        priced_model(pipeline)

        _stream(pipeline, _llm("partly"), QueueStopEvent(stopped_by=QueueStopEvent.StopBy.USER_MANUAL))

        saved = _saved(sqlite_session)
        assert saved.answer == "partly"
        assert (saved.message_tokens, saved.answer_tokens, saved.total_price) == (
            message_tokens,
            answer_tokens,
            total_price,
        )
        assert (saved.currency, saved.provider_response_latency) == ("GBP", 7)
        assert _metadata(saved) == {
            "annotation_reply": None,
            "retriever_resources": [],
            "usage": {"total_tokens": 21},
            "reasoning": {},
            **({"agent_stop_requested": True} if app_mode == AppMode.AGENT else {}),
        }

    @pytest.mark.parametrize("metadata", ["{", "[]"])
    def test_stop_recovers_invalid_existing_metadata(
        self,
        sqlite_session: Session,
        stored_message: _StoreMessage,
        priced_model: Callable[[EasyUIBasedGenerateTaskPipeline], None],
        metadata: str,
    ) -> None:
        stored_message(
            _message_row(message_tokens=13, answer_tokens=8, total_price=Decimal("0.21"), message_metadata=metadata)
        )
        pipeline = _make_pipeline()
        priced_model(pipeline)

        _stream(pipeline, _llm("partly"), QueueStopEvent(stopped_by=QueueStopEvent.StopBy.USER_MANUAL))

        saved = _saved(sqlite_session)
        assert (saved.message_tokens, saved.answer_tokens, saved.total_price) == (13, 8, Decimal("0.21"))
        assert _metadata(saved) == {
            "annotation_reply": None,
            "retriever_resources": [],
            "usage": None,
            "reasoning": {},
        }

    def test_annotation_reply_replaces_the_answer(
        self,
        sqlite_session: Session,
        stored_message: _StoreMessage,
        priced_model: Callable[[EasyUIBasedGenerateTaskPipeline], None],
    ) -> None:
        annotation = MessageAnnotation(app_id="app", question="q", content="annotated", account_id="author")
        annotation.id = "annotation"
        author = Account(name="作者", email="author@example.com")
        author.id = "author"
        sqlite_session.add_all([annotation, author])
        stored_message()
        pipeline = _make_pipeline()
        priced_model(pipeline)

        _stream(
            pipeline,
            QueueAnnotationReplyEvent(message_annotation_id="annotation"),
            QueueAnnotationReplyEvent(message_annotation_id="missing"),
            QueueStopEvent(stopped_by=QueueStopEvent.StopBy.ANNOTATION_REPLY),
        )

        saved = _saved(sqlite_session)
        assert saved.answer == "annotated"
        assert _metadata(saved)["annotation_reply"] == {
            "id": "annotation",
            "account": {"id": "author", "name": "作者"},
        }
        assert saved.message_metadata is not None
        assert "作者" in saved.message_metadata

    @pytest.mark.parametrize(
        ("owner", "already_referenced", "accepted"),
        [("tenant", False, True), ("other-tenant", False, False), ("other-tenant", True, True)],
    )
    def test_answer_cannot_introduce_another_tenants_file(
        self,
        sqlite_session: Session,
        stored_message: _StoreMessage,
        owner: str,
        already_referenced: bool,
        accepted: bool,
    ) -> None:
        reference = build_file_reference(record_id="upload")
        original = f"Earlier: {reference}" if already_referenced else ""
        sqlite_session.add(make_upload_file(file_id="upload", tenant_id=owner))
        stored_message(_message_row(answer=original))
        pipeline = _make_pipeline()

        if accepted:
            _stream(pipeline, _end(f"See {reference}"))
            assert _saved(sqlite_session).answer == f"See {reference}"
        else:
            with pytest.raises(UploadFileReferenceNotFoundError):
                _stream(pipeline, _end(f"See {reference}"))
            assert _saved(sqlite_session).answer == original

    def test_missing_message_is_an_error(self) -> None:
        with pytest.raises(ValueError, match="message msg not found"):
            _stream(_make_pipeline(), _end())

    def test_missing_conversation_is_an_error(self, sqlite_session: Session) -> None:
        sqlite_session.add(_message_row())
        sqlite_session.commit()

        with pytest.raises(ValueError, match="Conversation conv not found"):
            _stream(_make_pipeline(), _end("lost"))

        assert _saved(sqlite_session).answer == ""


class TestOutputModeration:
    """Check streamed answers with the real keyword rule in segments of five characters."""

    @pytest.fixture(autouse=True)
    def five_character_segments(self, config_overrides: Callable[..., None]) -> None:
        code_based_extension.init()
        config_overrides(MODERATION_BUFFER_SIZE=5)

    @pytest.fixture
    def pipeline(
        self,
        stored_message: _StoreMessage,
        priced_model: Callable[[EasyUIBasedGenerateTaskPipeline], None],
    ) -> EasyUIBasedGenerateTaskPipeline:
        stored_message()
        rule = SensitiveWordAvoidanceEntity(
            type="keywords",
            config={
                "keywords": "secret",
                "inputs_config": {"enabled": False},
                "outputs_config": {"enabled": True, "preset_response": "Blocked."},
            },
        )
        pipeline = _make_pipeline(_make_entity(ChatAppGenerateEntity, AppMode.CHAT, sensitive_word_avoidance=rule))
        priced_model(pipeline)
        return pipeline

    @pytest.mark.parametrize(
        ("chunks", "final", "expected", "saved_answer"),
        [
            pytest.param(
                ["safe", " text", " end"],
                "safe text end",
                [_message("safe text"), _message(" end")],
                "safe text end",
                id="checked-segments-then-tail",
            ),
            pytest.param([], "never streamed", [_message("never streamed")], "never streamed", id="only-final"),
            pytest.param(
                ["safe!", "sec"],
                "safe!secret",
                [_message("safe!"), _replacement("Blocked.")],
                "Blocked.",
                id="flagged-tail",
            ),
            pytest.param(["sec"], "secret", [_message("Blocked.")], "Blocked.", id="flagged-before-any-output"),
        ],
    )
    def test_finished_stream(
        self,
        sqlite_session: Session,
        pipeline: EasyUIBasedGenerateTaskPipeline,
        chunks: list[str],
        final: str,
        expected: list[StreamResponse],
        saved_answer: str,
    ) -> None:
        responses = _stream(pipeline, *(_llm(chunk) for chunk in chunks), _end(final))

        assert responses[:-1] == expected
        assert isinstance(responses[-1], MessageEndStreamResponse)
        assert _saved(sqlite_session).answer == saved_answer

    @pytest.mark.parametrize(
        ("tail", "expected", "saved_answer"),
        [
            (" bye", _message(" bye"), "all safe bye"),
            (" secret", _replacement("Blocked."), "Blocked."),
        ],
    )
    def test_user_stop_checks_the_unsent_tail(
        self,
        sqlite_session: Session,
        pipeline: EasyUIBasedGenerateTaskPipeline,
        config_overrides: Callable[..., None],
        tail: str,
        expected: StreamResponse,
        saved_answer: str,
    ) -> None:
        # The first chunk fills a segment; the tail is still unchecked when the user stops.
        config_overrides(MODERATION_BUFFER_SIZE=8)

        responses = _stream(
            pipeline,
            _llm("all safe"),
            _llm(tail),
            QueueStopEvent(stopped_by=QueueStopEvent.StopBy.USER_MANUAL),
        )

        assert responses[:-1] == [_message("all safe"), expected]
        assert isinstance(responses[-1], MessageEndStreamResponse)
        assert _saved(sqlite_session).answer == saved_answer

    @pytest.mark.parametrize(
        ("chunks", "expected"),
        [
            (["secret"], [_message("Blocked.")]),
            (["safe!", "secret"], [_message("safe!"), _replacement("Blocked.")]),
        ],
    )
    def test_flagged_segment_stops_generation(
        self,
        sqlite_session: Session,
        pipeline: EasyUIBasedGenerateTaskPipeline,
        chunks: list[str],
        expected: list[StreamResponse],
    ) -> None:
        prompt = [UserPromptMessage(content="question")]

        # No terminal event is queued: the pipeline itself must stop the run.
        responses = _stream(
            pipeline,
            *(QueueLLMChunkEvent(chunk=_chunk(chunk, prompt=prompt)) for chunk in chunks),
            _llm("ignored after the block"),
        )

        assert responses[:-1] == expected
        assert isinstance(responses[-1], MessageEndStreamResponse)
        saved = _saved(sqlite_session)
        assert saved.answer == "Blocked."
        # Output moderation stops charge the prompt, not the withheld answer.
        assert (saved.message_tokens, saved.answer_tokens) == (8, 0)
        # Text that arrives after the block must not queue a second stop.
        assert pipeline.queue_manager._q.empty()


class _ScriptedPublisher(AppGeneratorTTSPublisher):
    """Replay synthesized audio and record what the pipeline sends to speech synthesis."""

    def __init__(self) -> None:
        self.arguments: tuple[str, str, str | None, CreditUsageAppType] | None = None
        self.inline: list[AudioTrunk | None] = []
        self.final: list[AudioTrunk] = [AudioTrunk("finish", b"")]
        self.published: list[AppQueueEvent | None] = []
        self.cancelled = False

    @override
    def publish(self, message: WorkflowQueueMessage | MessageQueueMessage | None, /) -> None:
        self.published.append(message.event if message is not None else None)

    @override
    def cancel(self) -> None:
        self.cancelled = True

    @override
    def check_and_get_audio(self, *, block: bool = False) -> AudioTrunk | None:
        if block:
            return self.final.pop(0)
        return self.inline.pop(0) if self.inline else None


class TestSpeech:
    @pytest.fixture(autouse=True)
    def publisher(self, monkeypatch: pytest.MonkeyPatch) -> _ScriptedPublisher:
        """Provide the publisher the pipeline will use; it has no arguments until it is requested."""
        publisher = _ScriptedPublisher()

        def create(
            tenant_id: str, voice: str, language: str | None, app_type: CreditUsageAppType
        ) -> _ScriptedPublisher:
            assert publisher.arguments is None
            publisher.arguments = (tenant_id, voice, language, app_type)
            return publisher

        monkeypatch.setattr(pipeline_module, "AppGeneratorTTSPublisher", create)
        return publisher

    @staticmethod
    def _pipeline(
        text_to_speech: Mapping[str, object] | None = None, *, stream: bool = True
    ) -> EasyUIBasedGenerateTaskPipeline:
        settings = {"autoPlay": "enabled", "enabled": True, "voice": "alloy", "language": "en"}
        return _make_pipeline(
            _make_entity(
                ChatAppGenerateEntity,
                AppMode.CHAT,
                app_model_config_dict={"text_to_speech": {**settings, **(text_to_speech or {})}},
            ),
            stream=stream,
        )

    @staticmethod
    def _audio(audio: str) -> MessageAudioStreamResponse:
        return MessageAudioStreamResponse(task_id="task", audio=audio, audio_type="audio/wav")

    def test_audio_is_interleaved_and_ends_after_synthesis(
        self, stored_message: _StoreMessage, publisher: _ScriptedPublisher
    ) -> None:
        stored_message()
        # Audio on a finish frame is never sent.
        publisher.inline = [
            AudioTrunk("responding", "one", "audio/wav"),
            AudioTrunk("responding", "two", "audio/wav"),
            None,
            AudioTrunk("finish", "unsent"),
        ]
        publisher.final = [AudioTrunk("responding", "three", "audio/wav"), AudioTrunk("finish", "unsent")]
        chunk, end = _llm("Hi"), _end("Hi")

        responses = _stream(self._pipeline(), chunk, end)

        assert isinstance(responses[3], MessageEndStreamResponse)
        assert [*responses[:3], *responses[4:]] == [
            self._audio("one"),
            self._audio("two"),
            _message("Hi"),
            self._audio("three"),
            MessageAudioEndStreamResponse(task_id="task", audio=""),
        ]
        assert "audio_type" not in responses[-1].model_dump()
        assert publisher.published == [chunk, end, None]
        assert publisher.cancelled
        # Synthesis is billed to the app type that requested it.
        assert publisher.arguments == ("tenant", "alloy", "en", CreditUsageAppType.CHATBOT)

    def test_synthesis_failure_is_reported_after_the_audio_ends(
        self, stored_message: _StoreMessage, publisher: _ScriptedPublisher
    ) -> None:
        stored_message()
        error = RuntimeError("tts failed")
        publisher.final = [AudioTrunk("error", b"", error=error)]

        responses = _stream(self._pipeline(), _end())

        assert responses[1:] == [
            MessageAudioEndStreamResponse(task_id="task", audio=""),
            ErrorStreamResponse(task_id="task", err=error),
        ]
        assert publisher.cancelled

    def test_generation_failure_ends_the_audio_first(
        self, stored_message: _StoreMessage, publisher: _ScriptedPublisher
    ) -> None:
        stored_message()
        error = ValueError("generation failed")
        failure = QueueErrorEvent(error=error)

        assert _stream(self._pipeline(), failure) == [
            MessageAudioEndStreamResponse(task_id="task", audio=""),
            ErrorStreamResponse(task_id="task", err=error),
        ]
        assert publisher.cancelled
        # Nothing asks for the remaining speech.
        assert publisher.published == [failure]

    @pytest.mark.parametrize(
        ("inline", "final", "message"),
        [
            ([AudioTrunk("paused", "")], [], "TTS publisher returned an unknown status: paused"),
            ([], [AudioTrunk("paused", "")], "TTS publisher returned an unknown status: paused"),
            ([], [AudioTrunk("error", b"")], "TTS publisher returned an error terminal without an exception"),
        ],
    )
    def test_invalid_publisher_result_is_an_error(
        self,
        stored_message: _StoreMessage,
        publisher: _ScriptedPublisher,
        inline: list[AudioTrunk | None],
        final: list[AudioTrunk],
        message: str,
    ) -> None:
        stored_message()
        publisher.inline, publisher.final = [*inline], [*final]

        with pytest.raises(RuntimeError, match=message):
            _stream(self._pipeline(), _end())

        assert publisher.cancelled

    @pytest.mark.parametrize("text_to_speech", [{"autoPlay": "disabled"}, {"enabled": False}])
    def test_speech_must_be_enabled_and_automatic(
        self,
        stored_message: _StoreMessage,
        publisher: _ScriptedPublisher,
        text_to_speech: dict[str, object],
    ) -> None:
        stored_message()

        responses = _stream(self._pipeline(text_to_speech), _end())

        assert [type(response) for response in responses] == [MessageEndStreamResponse]
        assert publisher.arguments is None

    def test_blocking_response_is_not_spoken(
        self, stored_message: _StoreMessage, publisher: _ScriptedPublisher
    ) -> None:
        stored_message()
        pipeline = self._pipeline(stream=False)
        _publish(pipeline, _end())

        pipeline.process()

        assert publisher.arguments is None

    def test_only_moderated_text_is_spoken(
        self,
        stored_message: _StoreMessage,
        publisher: _ScriptedPublisher,
        config_overrides: Callable[..., None],
    ) -> None:
        config_overrides(MODERATION_BUFFER_SIZE=5)
        stored_message()
        pipeline = self._pipeline()
        pipeline.output_moderation_handler = OutputModeration(
            tenant_id="tenant",
            app_id="app",
            rule=ModerationRule(type="keywords", config={}),
            output_evaluator=lambda _text: None,
        )
        ping, end = QueuePingEvent(), _end("safe text end")

        _stream(pipeline, _llm("safe"), ping, _llm(" text"), _llm(" end"), end)

        assert publisher.published == [
            ping,
            QueueTextChunkEvent(text="safe text"),
            end,
            QueueTextChunkEvent(text=" end"),
            None,
        ]


def _agent_thought() -> MessageAgentThought:
    thought = MessageAgentThought(
        message_id="msg",
        position=1,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="user",
        thought="t",
        observation="o",
        tool="tool",
        tool_labels_str="{}",
        tool_meta_str="{}",
        tool_input="input",
        answer="answer",
        message_files="[]",
    )
    thought.id = "thought"
    return thought


class TestAgentThought:
    @staticmethod
    def _response(session: Session, thought: MessageAgentThought) -> AgentThoughtStreamResponse:
        session.add(thought)
        session.commit()
        response = _make_pipeline()._agent_thought_to_stream_response(
            QueueAgentThoughtEvent(agent_thought_id="thought")
        )
        assert response is not None
        return response

    @pytest.mark.parametrize("repeated", [False, True])
    def test_classic_thought_keeps_public_json_projections(self, sqlite_session: Session, repeated: bool) -> None:
        thought = _agent_thought()
        thought.tool = "search;search" if repeated else "search"
        thought.tool_input = '{"search": {"query": ["JS"]}}'
        thought.observation = '{"search": "result"}'
        thought.tool_labels_str = '{"search": {"en_US": "Search"}}'
        thought.tool_meta_str = '{"search": {"time_cost": 1}}'
        if repeated:
            thought.tool_process_data = json.dumps(
                {
                    "fc_tool_calls_v1": [
                        {
                            "tool_name": "search",
                            "tool_call_id": call_id,
                            "input": {"query": [query]},
                            "output": output,
                            "meta": {"time_cost": 1},
                        }
                        for call_id, query, output in [("one", "Python", "first"), ("two", "JS", "result")]
                    ]
                }
            )
        response = self._response(sqlite_session, thought)
        for payload in (
            response.model_dump(mode="json"),
            AgentThought.model_validate(thought).model_dump(mode="json"),
            AgentThought.model_validate(snapshot_agent_thought(thought)).model_dump(mode="json"),
        ):
            assert payload["tool"] == thought.tool
            assert payload["tool_input"] == '{"search": {"query": ["JS"]}}'
            assert payload["observation"] == '{"search": "result"}'
            assert payload["tool_labels"] == {"search": {"en_US": "Search"}}
            assert {"tool_process_data", "tool_meta", "ordered_tool_calls", "tool_activity"}.isdisjoint(payload)
            assert "fc_tool_calls_v1" not in json.dumps(payload)

    @pytest.mark.parametrize("valid", [True, False])
    def test_only_validated_tool_activity_is_exposed(self, sqlite_session: Session, valid: bool) -> None:
        activity = AgentToolActivity(
            id="run:call",
            run_id="run",
            tool_call_id="call",
            tool_name="search",
            status="not_executed",
            call_limit=ToolCallLimitMetadata(
                tool_identity="operation",
                limit=3,
                used=3,
                execution_status="not_executed",
                reason="call_limit_reached",
            ),
        )
        thought = _agent_thought()
        thought.message_files = '["file"]'
        thought.tool_meta_str = json.dumps(
            {
                AGENT_TOOL_ACTIVITY_META_KEY: activity.model_dump(mode="json") if valid else {"status": "success"},
                "legacy_config": {"credential": "must-not-be-exposed"},
            }
        )

        payload = self._response(sqlite_session, thought).model_dump(mode="json")

        assert payload == {
            "event": "agent_thought",
            "task_id": "task",
            "id": "thought",
            "position": 1,
            "thought": "t",
            "observation": "o",
            "tool": "tool",
            "tool_labels": {},
            "tool_input": "input",
            "message_files": ["file"],
            **({"tool_activity": activity.model_dump(mode="json")} if valid else {}),
        }

    def test_null_display_fields_become_empty(self, sqlite_session: Session) -> None:
        thought = _agent_thought()
        thought.thought = None
        thought.observation = None
        thought.tool = None
        thought.tool_input = None
        thought.answer = None
        thought.message_files = None

        assert self._response(sqlite_session, thought) == AgentThoughtStreamResponse(
            task_id="task",
            id="thought",
            position=1,
            thought="",
            observation="",
            tool="",
            tool_input="",
            message_files=[],
        )


class TestMessageEndFiles:
    @pytest.fixture(autouse=True)
    def files_url(self, config_overrides: Callable[..., None]) -> None:
        config_overrides(FILES_URL="https://files.example.com")

    @staticmethod
    def _file(
        file_id: str,
        transfer_method: FileTransferMethod,
        *,
        message_id: str = "msg",
        file_type: FileType = FileType.IMAGE,
        url: str | None = None,
        upload_file_id: str | None = None,
    ) -> MessageFile:
        message_file = MessageFile(
            message_id=message_id,
            type=file_type,
            transfer_method=transfer_method,
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="user",
            url=url,
            upload_file_id=upload_file_id,
        )
        message_file.id = file_id
        return message_file

    @pytest.mark.parametrize(
        ("transfer_method", "file_type", "url", "upload_file_id", "signed", "expected"),
        [
            pytest.param(
                FileTransferMethod.LOCAL_FILE,
                FileType.DOCUMENT,
                None,
                "upload",
                True,
                {
                    "url": "https://files.example.com/files/upload/file-preview",
                    "filename": "report.pdf",
                    "extension": ".pdf",
                    "mime_type": "application/pdf",
                    "size": 1024,
                    "upload_file_id": "upload",
                },
                id="local",
            ),
            pytest.param(
                FileTransferMethod.LOCAL_FILE,
                FileType.CUSTOM,
                None,
                "upload-lost",
                True,
                {
                    "url": "https://files.example.com/files/upload-lost/file-preview",
                    "filename": "file",
                    "extension": "",
                    "upload_file_id": "upload-lost",
                },
                id="local-without-upload-row",
            ),
            pytest.param(
                FileTransferMethod.REMOTE_URL,
                FileType.IMAGE,
                "http://example.com/image.jpg",
                None,
                False,
                {
                    "url": "http://example.com/image.jpg",
                    "remote_url": "http://example.com/image.jpg",
                    "filename": "image.jpg",
                    "extension": ".jpg",
                },
                id="remote",
            ),
            pytest.param(
                FileTransferMethod.TOOL_FILE,
                FileType.CUSTOM,
                "http://cdn.example.com/file.txt?x=1",
                None,
                False,
                {"url": "http://cdn.example.com/file.txt?x=1", "filename": "file.txt", "extension": ".txt"},
                id="external-tool-file",
            ),
            pytest.param(
                FileTransferMethod.TOOL_FILE,
                FileType.IMAGE,
                "tool/chart.png",
                None,
                True,
                {
                    "url": "https://files.example.com/files/tools/chart.png",
                    "filename": "chart.png",
                    "extension": ".png",
                },
                id="stored-tool-file",
            ),
            pytest.param(
                FileTransferMethod.TOOL_FILE,
                FileType.CUSTOM,
                "tool/path/toolid",
                None,
                True,
                {"url": "https://files.example.com/files/tools/toolid.bin", "filename": "toolid", "extension": ".bin"},
                id="stored-tool-file-without-extension",
            ),
            pytest.param(
                FileTransferMethod.TOOL_FILE,
                FileType.IMAGE,
                "tool.verylongextension",
                None,
                True,
                {
                    "url": "https://files.example.com/files/tools/tool.bin",
                    "filename": "tool.verylongextension",
                    "extension": ".bin",
                },
                id="stored-tool-file-with-overlong-extension",
            ),
        ],
    )
    def test_file_payload(
        self,
        sqlite_session: Session,
        transfer_method: FileTransferMethod,
        file_type: FileType,
        url: str | None,
        upload_file_id: str | None,
        signed: bool,
        expected: dict[str, str | int],
    ) -> None:
        sqlite_session.add_all(
            [
                self._file("file", transfer_method, file_type=file_type, url=url, upload_file_id=upload_file_id),
                make_upload_file(
                    file_id="upload", name="report.pdf", size=1024, extension="pdf", mime_type="application/pdf"
                ),
            ]
        )
        sqlite_session.commit()

        files = _make_pipeline()._message_end_to_stream_response().files

        assert len(files) == 1
        payload = dict(files[0])
        if signed:
            signed_url = urlsplit(str(payload["url"]))
            assert set(parse_qs(signed_url.query)) == {"timestamp", "nonce", "sign"}
            payload["url"] = signed_url._replace(query="").geturl()
        assert payload == {
            "related_id": "file",
            "type": file_type.value,
            "transfer_method": transfer_method.value,
            "mime_type": "application/octet-stream",
            "size": 0,
            "upload_file_id": "file",
            "remote_url": "",
            **expected,
        }

    def test_lists_only_this_messages_files_and_loads_uploads_once(
        self, sqlite_session: Session, statements: list[str]
    ) -> None:
        sqlite_session.add_all(
            [
                self._file("local-1", FileTransferMethod.LOCAL_FILE, upload_file_id="upload-1"),
                self._file("local-2", FileTransferMethod.LOCAL_FILE, upload_file_id="upload-2"),
                self._file("local-lost", FileTransferMethod.LOCAL_FILE, upload_file_id="upload-lost"),
                self._file("remote", FileTransferMethod.REMOTE_URL, url="https://example.com/remote.jpg"),
                self._file("tool", FileTransferMethod.TOOL_FILE, url="tool/chart.png"),
                self._file("other", FileTransferMethod.REMOTE_URL, message_id="other", url="https://example.com/x.png"),
                make_upload_file(
                    file_id="upload-1", name="one.pdf", size=123, extension="pdf", mime_type="application/pdf"
                ),
                make_upload_file(file_id="upload-2", name="two.png", size=456, extension="png", mime_type="image/png"),
            ]
        )
        sqlite_session.commit()
        statements.clear()

        response = _make_pipeline()._message_end_to_stream_response()

        listed = {file["related_id"]: (file["filename"], file["mime_type"], file["size"]) for file in response.files}
        assert listed == {
            "local-1": ("one.pdf", "application/pdf", 123),
            "local-2": ("two.png", "image/png", 456),
            "local-lost": ("file", "application/octet-stream", 0),
            "remote": ("remote.jpg", "application/octet-stream", 0),
            "tool": ("chart.png", "application/octet-stream", 0),
        }
        assert len(response.files) == 5
        assert len(statements) == 2

    def test_message_without_files(self, sqlite_session: Session) -> None:
        sqlite_session.add(
            self._file("other", FileTransferMethod.REMOTE_URL, message_id="other", url="https://example.com/x.png")
        )
        sqlite_session.commit()

        assert _make_pipeline()._message_end_to_stream_response().files == []

    def test_tool_file_backfills_metadata_for_same_tenant(self, sqlite_session: Session, statements: list[str]) -> None:
        """Same-tenant ToolFile rows backfill filename, MIME type, size, and upload_file_id in one batch."""
        report_tool = ToolFile(
            tenant_id="tenant",
            user_id="user",
            conversation_id=None,
            file_key="generated/report",
            name="../nested/report.pdf",
            mimetype="application/pdf",
            size=4096,
        )
        uppercase_tool = ToolFile(
            tenant_id="tenant",
            user_id="user",
            conversation_id=None,
            file_key="generated/uppercase",
            name="uppercase-report.pdf",
            mimetype="application/pdf",
            size=1234,
        )
        sqlite_session.add_all([report_tool, uppercase_tool])
        sqlite_session.flush()

        sqlite_session.add_all(
            [
                self._file(
                    "report-mf",
                    FileTransferMethod.TOOL_FILE,
                    file_type=FileType.DOCUMENT,
                    url=f"/files/tools/{report_tool.id}.pdf",
                    upload_file_id=report_tool.id,
                ),
                self._file(
                    "uppercase-mf",
                    FileTransferMethod.TOOL_FILE,
                    file_type=FileType.DOCUMENT,
                    url=f"/files/tools/{uppercase_tool.id.upper()}.pdf",
                    upload_file_id=None,
                ),
            ]
        )
        sqlite_session.commit()
        statements.clear()

        result = _make_pipeline()._message_end_to_stream_response()

        assert len(statements) == 2
        by_related_id = {file_dict["related_id"]: file_dict for file_dict in result.files}
        report_dict = by_related_id["report-mf"]
        uppercase_dict = by_related_id["uppercase-mf"]

        assert (
            report_dict["filename"],
            report_dict["mime_type"],
            report_dict["size"],
            report_dict["extension"],
            report_dict["upload_file_id"],
            report_dict["transfer_method"],
        ) == ("report.pdf", "application/pdf", 4096, ".pdf", report_tool.id, FileTransferMethod.TOOL_FILE.value)

        assert (
            uppercase_dict["filename"],
            uppercase_dict["mime_type"],
            uppercase_dict["size"],
            uppercase_dict["extension"],
            uppercase_dict["upload_file_id"],
        ) == ("uppercase-report.pdf", "application/pdf", 1234, ".pdf", uppercase_tool.id)

        for file_dict, expected_id in (
            (report_dict, report_tool.id),
            (uppercase_dict, uppercase_tool.id),
        ):
            parsed = urlsplit(str(file_dict["url"]))
            assert parsed.path.endswith(f"/files/tools/{expected_id}.pdf")
            path_stem = parsed.path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
            assert path_stem == expected_id
            params = parse_qs(parsed.query)
            assert verify_tool_file_signature(
                str(UUID(path_stem)),
                params["timestamp"][0],
                params["nonce"][0],
                params["sign"][0],
            )

    @pytest.mark.parametrize("missing_tenant_id", [None, ""])
    def test_tool_file_lookup_fails_closed_without_tenant_id(
        self,
        sqlite_session: Session,
        statements: list[str],
        monkeypatch: pytest.MonkeyPatch,
        missing_tenant_id: str | None,
    ) -> None:
        """Skip ToolFile SQL lookups and emit fallback metadata when app_config.tenant_id is missing or empty."""
        tool_file = ToolFile(
            tenant_id="tenant",
            user_id="user",
            conversation_id=None,
            file_key="generated/report",
            name="report.pdf",
            mimetype="application/pdf",
            size=4096,
        )
        sqlite_session.add(tool_file)
        sqlite_session.flush()
        sqlite_session.add(
            self._file(
                "missing-tenant-mf",
                FileTransferMethod.TOOL_FILE,
                file_type=FileType.DOCUMENT,
                url=f"/files/tools/{tool_file.id}.pdf",
                upload_file_id=tool_file.id,
            )
        )
        sqlite_session.commit()
        statements.clear()

        entity = _make_entity(ChatAppGenerateEntity, AppMode.CHAT)
        monkeypatch.setattr(entity.app_config, "tenant_id", missing_tenant_id)

        result = _make_pipeline(entity)._message_end_to_stream_response()

        assert len(statements) == 1
        assert "message_files" in statements[0]
        assert "tool_files" not in statements[0]
        assert len(result.files) == 1
        file_dict = result.files[0]
        assert (
            file_dict["related_id"],
            file_dict["filename"],
            file_dict["mime_type"],
            file_dict["size"],
            file_dict["extension"],
            file_dict["transfer_method"],
        ) == (
            "missing-tenant-mf",
            f"{tool_file.id}.pdf",
            "application/octet-stream",
            0,
            ".pdf",
            FileTransferMethod.TOOL_FILE.value,
        )

    @pytest.mark.parametrize(
        ("message_file_id", "tenant_id", "agent_run_id"),
        [
            pytest.param("foreign-mf", "other-tenant", None, id="cross-tenant"),
            pytest.param("scoped-mf", "tenant", "scoped-agent-call-run-1", id="scoped-agent-call"),
        ],
    )
    def test_tool_file_isolates_foreign_and_scoped_agent_call_metadata(
        self,
        sqlite_session: Session,
        message_file_id: str,
        tenant_id: str,
        agent_run_id: str | None,
    ) -> None:
        """Cross-tenant and run-scoped Agent Call ToolFile rows must not backfill metadata in message_end."""
        tool_file = ToolFile(
            tenant_id=tenant_id,
            user_id="user",
            conversation_id=None,
            agent_run_id=agent_run_id,
            file_key=f"generated/{message_file_id}",
            name="secret.pdf",
            mimetype="application/pdf",
            size=2048,
        )
        sqlite_session.add(tool_file)
        sqlite_session.flush()
        sqlite_session.add(
            self._file(
                message_file_id,
                FileTransferMethod.TOOL_FILE,
                file_type=FileType.DOCUMENT,
                url=f"/files/tools/{tool_file.id}.pdf",
                upload_file_id=tool_file.id,
            )
        )
        sqlite_session.commit()

        result = _make_pipeline()._message_end_to_stream_response()

        assert len(result.files) == 1
        file_dict = result.files[0]
        assert (
            file_dict["related_id"],
            file_dict["filename"],
            file_dict["mime_type"],
            file_dict["size"],
            file_dict["extension"],
            file_dict["transfer_method"],
        ) == (
            message_file_id,
            f"{tool_file.id}.pdf",
            "application/octet-stream",
            0,
            ".pdf",
            FileTransferMethod.TOOL_FILE.value,
        )

    @pytest.mark.parametrize("invoke_from", [InvokeFrom.DEBUGGER, InvokeFrom.WEB_APP])
    def test_agent_app_ui_turn_excludes_user_inputs_and_combines_assistant_tool_files_with_reply_cards(
        self,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        invoke_from: InvokeFrom,
    ) -> None:
        """Agent UI message_end keeps persisted assistant ToolFiles alongside reply cards while dropping user inputs."""
        user_upload = make_upload_file(
            tenant_id="tenant",
            file_id="upload-input",
            name="question.pdf",
            size=100,
            extension="pdf",
            mime_type="application/pdf",
        )
        assistant_tool = ToolFile(
            tenant_id="tenant",
            user_id="user",
            conversation_id="conv",
            file_key="generated/chart",
            name="chart.png",
            mimetype="image/png",
            size=512,
        )
        scoped_tool = ToolFile(
            tenant_id="tenant",
            user_id="user",
            conversation_id="conv",
            agent_run_id="scoped-run-1",
            file_key="generated/scoped",
            name="scoped.pdf",
            mimetype="application/pdf",
            size=256,
        )
        sqlite_session.add_all([user_upload, assistant_tool, scoped_tool])
        sqlite_session.flush()

        user_mf = self._file(
            "user-input-mf",
            FileTransferMethod.LOCAL_FILE,
            file_type=FileType.DOCUMENT,
            upload_file_id=user_upload.id,
        )
        user_mf.belongs_to = MessageFileBelongsTo.USER
        assistant_mf = self._file(
            "assistant-blob-mf",
            FileTransferMethod.TOOL_FILE,
            file_type=FileType.IMAGE,
            url=f"/files/tools/{assistant_tool.id}.png",
            upload_file_id=assistant_tool.id,
        )
        assistant_mf.belongs_to = MessageFileBelongsTo.ASSISTANT
        scoped_assistant_mf = self._file(
            "scoped-assistant-mf",
            FileTransferMethod.TOOL_FILE,
            file_type=FileType.DOCUMENT,
            url=f"/files/tools/{scoped_tool.id}.pdf",
            upload_file_id=scoped_tool.id,
        )
        scoped_assistant_mf.belongs_to = MessageFileBelongsTo.ASSISTANT
        sqlite_session.add_all([user_mf, assistant_mf, scoped_assistant_mf])
        sqlite_session.commit()

        seen_calls: list[dict[str, object]] = []

        class _FakeAgentCallFiles:
            def reply_files(
                self,
                *,
                tenant_id: str,
                app_id: str,
                conversation_id: str,
                actor: MessageAccount | MessageEndUser,
                message_ids: tuple[str, ...],
            ) -> dict[str, list[MessageFileRecord]]:
                seen_calls.append(
                    {
                        "tenant_id": tenant_id,
                        "app_id": app_id,
                        "conversation_id": conversation_id,
                        "actor": actor,
                        "message_ids": message_ids,
                    }
                )
                return {
                    "msg": [
                        MessageFileRecord(
                            id="call-card-1",
                            filename="delegated-report.txt",
                            type=FileType.DOCUMENT.value,
                            url="/files/agent-call/download?ticket=card-ticket",
                            mime_type="text/plain",
                            size=42,
                            transfer_method=FileTransferMethod.TOOL_FILE.value,
                            belongs_to=MessageFileBelongsTo.ASSISTANT.value,
                            upload_file_id=None,
                        )
                    ]
                }

        @dataclass(frozen=True)
        class _FakeServices:
            agent_call_files: _FakeAgentCallFiles

        monkeypatch.setattr(
            "extensions.ext_application_services.application_services",
            lambda: _FakeServices(agent_call_files=_FakeAgentCallFiles()),
        )

        entity = AgentAppGenerateEntity(
            task_id="task",
            app_config=EasyUIBasedAppConfig(
                tenant_id="tenant",
                app_id="app",
                app_mode=AppMode.AGENT,
                app_model_config_from=EasyUIBasedAppModelConfigFrom.APP_LATEST_CONFIG,
                app_model_config_dict={},
                model=ModelConfigEntity(provider="test-provider", model="test-model"),
                prompt_template=PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE),
                additional_features=AppAdditionalFeatures(show_retrieve_source=True),
            ),
            model_conf=make_model_config(provider="test-provider", model="test-model", mode="chat"),
            inputs={},
            query="hello",
            files=[],
            user_id="user",
            stream=True,
            invoke_from=invoke_from,
            agent_id="agent-1",
            agent_config_snapshot_id="snap-1",
        )
        result = _make_pipeline(entity)._message_end_to_stream_response()

        expected_actor = (
            MessageAccount("user") if invoke_from == InvokeFrom.DEBUGGER else MessageEndUser("user", is_web_app=True)
        )
        assert seen_calls == [
            {
                "tenant_id": "tenant",
                "app_id": "app",
                "conversation_id": "conv",
                "actor": expected_actor,
                "message_ids": ("msg",),
            }
        ]
        assert [item["related_id"] for item in result.files] == [
            "assistant-blob-mf",
            "scoped-assistant-mf",
            "call-card-1",
        ]
        blob_file, scoped_file, card_file = result.files
        assert (
            blob_file["filename"],
            blob_file["mime_type"],
            blob_file["size"],
            blob_file["extension"],
            blob_file["transfer_method"],
            blob_file["upload_file_id"],
        ) == ("chart.png", "image/png", 512, ".png", FileTransferMethod.TOOL_FILE.value, assistant_tool.id)
        # Scoped ToolFile metadata must not be backfilled from ToolFile.
        assert (
            scoped_file["filename"],
            scoped_file["mime_type"],
            scoped_file["size"],
        ) == (f"{scoped_tool.id}.pdf", "application/octet-stream", 0)
        assert (
            card_file["filename"],
            card_file["mime_type"],
            card_file["size"],
            card_file["extension"],
            card_file["belongs_to"],
            card_file["url"],
        ) == (
            "delegated-report.txt",
            "text/plain",
            42,
            ".txt",
            MessageFileBelongsTo.ASSISTANT.value,
            "/files/agent-call/download?ticket=card-ticket",
        )
