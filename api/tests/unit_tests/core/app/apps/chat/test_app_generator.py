from collections.abc import Generator
from decimal import Decimal
from typing import override
from unittest.mock import Mock, patch

import pytest
from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import TraceCorrelation, TraceEvent
from flask import Flask
from pydantic import BaseModel
from sqlalchemy import event, select
from sqlalchemy.orm import Session

import core.app.apps.chat.app_generator as generator_module
from constants import UUID_NIL
from core.app.app_config.entities import EasyUIBasedAppModelConfigFrom, ModelConfigEntity, PromptTemplateEntity
from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.chat.app_config_manager import ChatAppConfig
from core.app.apps.chat.app_generator import ChatAppGenerator
from core.app.apps.chat.app_runner import ChatAppRunner
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.entities.app_invoke_entities import ChatAppGenerateEntity, InvokeFrom
from core.app.entities.queue_entities import (
    AppQueueEvent,
    QueueAnnotationReplyEvent,
    QueueLLMChunkEvent,
    QueueMessageEndEvent,
)
from core.entities.provider_entities import CustomProviderConfiguration
from core.model_manager import ModelInstance
from core.moderation.base import ModerationError
from core.plugin.impl.model import PluginModelClient
from extensions.tracing import ExecutionTraceScopes, bind_tracing
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage, PromptMessage
from graphon.model_runtime.entities.model_entities import ModelPropertyKey
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError
from models import Account
from models.enums import ConversationFromSource, ConversationStatus
from models.enums import InvokeFrom as ModelInvokeFrom
from models.model import App, AppMode, AppModelConfig, Conversation, IconType, Message, MessageAnnotation
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


def _generator() -> ChatAppGenerator:
    return ChatAppGenerator(knowledge_retrieval=make_knowledge_retriever())


def _runner() -> ChatAppRunner:
    return ChatAppRunner(
        knowledge_retrieval=make_knowledge_retriever(),
    )


class _PersistedModelOverride(BaseModel):
    provider: str
    name: str
    mode: str


class _PersistedRetrieverResource(BaseModel):
    enabled: bool


class _PersistedOverrideModelConfigs(BaseModel):
    model: _PersistedModelOverride
    retriever_resource: _PersistedRetrieverResource


class _TraceRecorder:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def emit(self, event: TraceEvent) -> None:
        self.events.append(event)


def _trace_scope() -> TraceScope:
    return TraceScope(
        emitter=_TraceRecorder(),
        tenant_id="tenant-1",
        app_id="app-1",
        user_id="user-1",
        correlation=TraceCorrelation(
            external_trace_id=None, session_id="session-1", parent_workflow_run_id=None, parent_node_execution_id=None
        ),
    )


class _RecordingTraceScopes(ExecutionTraceScopes):
    """Record the typed inputs from the real Flask tracing boundary."""

    def __init__(self, scope: TraceScope) -> None:
        self.scope = scope
        self.calls: list[tuple[str, str | None, str | None, str | None, TraceCorrelation]] = []

    @override
    def for_execution(
        self,
        *,
        tenant_id: str,
        app_id: str | None,
        app_tracing: str | None,
        user_id: str | None,
        correlation: TraceCorrelation,
    ) -> TraceScope:
        self.calls.append((tenant_id, app_id, app_tracing, user_id, correlation))
        return self.scope

    @override
    def for_app(
        self, *, tenant_id: str, app_id: str | None, user_id: str | None, correlation: TraceCorrelation
    ) -> None:
        return None


class DummyQueueManager(AppQueueManager):
    def __init__(self, *args: object, **kwargs: object) -> None:
        self.published: list[tuple[object, object]] = []
        self.invoke_from = InvokeFrom.SERVICE_API

    @override
    def _publish(self, event: AppQueueEvent, pub_from: PublishFrom) -> None:
        self.published.append((event, pub_from))


def _app() -> App:
    return App(
        id="app-1",
        tenant_id="tenant-1",
        name="Chat app",
        mode=AppMode.CHAT,
        icon_type=IconType.EMOJI,
        icon="chat",
        icon_background="#ffffff",
        enable_site=False,
        enable_api=True,
    )


def _account() -> Account:
    account = Account(name="User", email="user-1@example.com")
    account.id = "user-1"
    return account


def _generate_entity(*, model: str = "mock-model", stream: bool = False) -> ChatAppGenerateEntity:
    """Build a validated service-API chat request with no external tools or datasets."""
    model_config = make_model_config(provider="mock-provider", model=model, mode="chat")
    return ChatAppGenerateEntity(
        task_id="t1",
        app_config=ChatAppConfig(
            app_id="app-1",
            tenant_id="tenant-1",
            app_mode=AppMode.CHAT,
            app_model_config_from=EasyUIBasedAppModelConfigFrom.APP_LATEST_CONFIG,
            app_model_config_dict={},
            model=ModelConfigEntity(provider=model_config.provider, model=model_config.model, mode="chat"),
            prompt_template=PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE),
        ),
        model_conf=model_config,
        inputs={},
        query="hi",
        files=[],
        parent_message_id=UUID_NIL,
        stream=stream,
        user_id="user-1",
        invoke_from=InvokeFrom.SERVICE_API,
    )


def _conversation() -> Conversation:
    conversation = Conversation(
        id="c1",
        app_id="app-1",
        app_model_config_id=None,
        model_provider=None,
        override_model_configs=None,
        model_id=None,
        mode=AppMode.CHAT,
        name="Conversation",
        _inputs={},
        introduction="",
        system_instruction="",
        system_instruction_tokens=0,
        status=ConversationStatus.NORMAL,
        invoke_from=ModelInvokeFrom.SERVICE_API,
        from_source=ConversationFromSource.API,
        from_end_user_id=None,
        from_account_id="user-1",
    )
    return conversation


def _message() -> Message:
    return Message(
        id="m1",
        app_id="app-1",
        conversation_id="c1",
        _inputs={},
        query="hi",
        message={},
        message_tokens=0,
        message_unit_price=Decimal(0),
        message_price_unit=Decimal(0),
        answer="",
        answer_tokens=0,
        answer_unit_price=Decimal(0),
        answer_price_unit=Decimal(0),
        provider_response_latency=0,
        total_price=Decimal(0),
        currency="USD",
        invoke_from=ModelInvokeFrom.SERVICE_API,
        from_source=ConversationFromSource.API,
        from_end_user_id=None,
        from_account_id="user-1",
        app_mode=AppMode.CHAT,
    )


def _persist_records(session: Session) -> tuple[App, Conversation, Message]:
    app = _app()
    conversation = _conversation()
    message = _message()
    session.add_all([app, conversation, message])
    session.commit()
    return app, conversation, message


@pytest.fixture(autouse=True)
def _bind_db_session(sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(generator_module.db, "session", sqlite_session)


class TestChatAppGenerator:
    def test_generate_requires_query(self, unbound_session: Session) -> None:
        generator = _generator()
        with pytest.raises(ValueError, match="query is required"):
            generator.generate(
                session=unbound_session,
                app_model=_app(),
                user=_account(),
                args={"inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
            )

    def test_generate_rejects_non_string_query(self, unbound_session: Session) -> None:
        generator = _generator()
        with pytest.raises(ValueError, match="query must be a string"):
            generator.generate(
                session=unbound_session,
                app_model=_app(),
                user=_account(),
                args={"query": 1, "inputs": {}},
                invoke_from=InvokeFrom.SERVICE_API,
                streaming=False,
            )

    def test_generate_debugger_overrides_model_config(self, sqlite_session: Session) -> None:
        generator = _generator()
        app_model = _app()
        app_model.tracing = '{"enabled": true, "tracing_provider": "langfuse"}'
        user = _account()
        app_model_config = AppModelConfig(app_id=app_model.id)
        sqlite_session.add_all([app_model, app_model_config])
        sqlite_session.flush()
        conversation = Conversation(
            id="conversation-1",
            app_id=app_model.id,
            app_model_config_id=app_model_config.id,
            model_provider=None,
            override_model_configs=None,
            model_id=None,
            mode=AppMode.CHAT,
            name="Debug conversation",
            _inputs={},
            introduction="",
            system_instruction="",
            system_instruction_tokens=0,
            status=ConversationStatus.NORMAL,
            invoke_from=ModelInvokeFrom.DEBUGGER,
            from_source=ConversationFromSource.CONSOLE,
            from_end_user_id=None,
            from_account_id=user.id,
        )
        sqlite_session.add(conversation)
        sqlite_session.commit()

        trace_scope = _trace_scope()
        scopes = _RecordingTraceScopes(trace_scope)
        flask_app = Flask(__name__)
        bind_tracing(flask_app, scopes=scopes, hooks=None)
        expected_extras = {"auto_generate_conversation_name": True, "trace_session_id": "session-1"}
        model_config = make_model_config(provider="mock-provider", model="mock-model", mode="chat")
        override_config = app_model_config.to_dict(annotation_reply={"enabled": False})
        override_config["model"] = {
            "provider": model_config.provider,
            "name": model_config.model,
            "mode": model_config.mode,
        }
        handled_entities: list[ChatAppGenerateEntity] = []

        class _NoOpThread:
            def __init__(self, *, target: object) -> None:
                self.target = target

            def start(self) -> None:
                return None

        def capture_response(
            *,
            application_generate_entity: ChatAppGenerateEntity,
            queue_manager: AppQueueManager,
            conversation: Conversation,
            message: Message,
            stream: bool = False,
        ) -> dict[str, bool]:
            handled_entities.append(application_generate_entity)
            return {"response": True}

        with (
            flask_app.app_context(),
            patch(
                "core.app.apps.chat.app_generator.ChatAppConfigManager.config_validate", return_value=override_config
            ),
            patch("core.app.apps.chat.app_generator.ModelConfigConverter.convert", return_value=model_config),
            patch("core.app.apps.chat.app_generator.MessageBasedAppQueueManager", DummyQueueManager),
            patch(
                "core.app.apps.chat.app_generator.ChatAppGenerateResponseConverter.convert", return_value={"ok": True}
            ),
            patch.object(ChatAppGenerator, "_handle_response", side_effect=capture_response),
            patch("core.app.apps.chat.app_generator.copy_current_request_context", side_effect=lambda f: f),
            patch("core.app.apps.chat.app_generator.threading.Thread", _NoOpThread),
        ):
            result = generator.generate(
                app_model,
                user,
                {
                    "query": "hi",
                    "inputs": {},
                    "conversation_id": conversation.id,
                    "model_config": {"foo": "bar"},
                    "trace_session_id": "session-1",
                },
                InvokeFrom.DEBUGGER,
                streaming=False,
                session=sqlite_session,
            )

        assert result == {"ok": True}
        assert len(handled_entities) == 1
        entity = handled_entities[0]
        assert entity.conversation_id == conversation.id
        assert entity.extras == expected_extras
        assert entity.trace_scope is trace_scope
        assert entity.model_conf is model_config
        assert scopes.calls == [
            (trace_scope.tenant_id, trace_scope.app_id, app_model.tracing, trace_scope.user_id, trace_scope.correlation)
        ]
        assert isinstance(entity.app_config, ChatAppConfig)
        assert entity.app_config.app_model_config_from is EasyUIBasedAppModelConfigFrom.ARGS
        assert entity.app_config.model.provider == model_config.provider
        assert entity.app_config.model.model == model_config.model
        assert entity.app_config.additional_features is not None
        assert entity.app_config.additional_features.show_retrieve_source is True

        persisted_message = sqlite_session.scalar(select(Message).where(Message.conversation_id == conversation.id))
        assert persisted_message is not None
        assert persisted_message.query == "hi"
        assert persisted_message.model_provider == model_config.provider
        assert persisted_message.model_id == model_config.model
        assert persisted_message.override_model_configs is not None
        persisted_override = _PersistedOverrideModelConfigs.model_validate_json(
            persisted_message.override_model_configs
        )
        assert persisted_override.retriever_resource.enabled is True
        assert persisted_override.model.provider == model_config.provider
        assert persisted_override.model.name == model_config.model

    def test_generate_uses_session_for_annotation_reply(self, unbound_session: Session) -> None:
        generator = _generator()
        app_model = _app()
        app_model_config = AppModelConfig(app_id="app-1")
        annotation_reply = {"enabled": False}
        user = _account()

        with (
            patch.object(ChatAppGenerator, "_get_app_model_config", return_value=app_model_config),
            patch.object(AppModelConfig, "to_dict", return_value={}) as to_dict,
            patch(
                "core.app.apps.chat.app_generator.load_annotation_reply_config",
                return_value=annotation_reply,
            ) as load_annotation_reply_config,
            patch("core.app.apps.chat.app_generator.FileUploadConfigManager.convert", return_value=None),
            patch(
                "core.app.apps.chat.app_generator.ChatAppConfigManager.get_app_config",
                side_effect=RuntimeError("stop after app config"),
            ) as get_app_config,
        ):
            with pytest.raises(RuntimeError, match="stop after app config"):
                generator.generate(
                    app_model,
                    user,
                    {"query": "hi", "inputs": {}},
                    InvokeFrom.WEB_APP,
                    streaming=False,
                    session=unbound_session,
                )

        load_annotation_reply_config.assert_called_once_with(unbound_session, "app-1")
        to_dict.assert_called_once_with(annotation_reply=annotation_reply)
        assert get_app_config.call_args.kwargs["annotation_reply"] is annotation_reply

    def test_generate_rejects_model_config_override_for_non_debugger(self, unbound_session: Session) -> None:
        generator = _generator()
        with pytest.raises(ValueError, match="Only in App debug mode can override model config"):
            with (
                patch.object(ChatAppGenerator, "_get_app_model_config", return_value=AppModelConfig(app_id="app-1")),
                patch.object(AppModelConfig, "to_dict", return_value={}),
            ):
                generator.generate(
                    session=unbound_session,
                    app_model=_app(),
                    user=_account(),
                    args={"query": "hi", "inputs": {}, "model_config": {"foo": "bar"}},
                    invoke_from=InvokeFrom.SERVICE_API,
                    streaming=False,
                )

    def test_generate_worker_handles_exceptions(self) -> None:
        generator = _generator()
        queue_manager = DummyQueueManager()
        entity = _generate_entity()

        with (
            patch.object(ChatAppGenerator, "_get_conversation", return_value=_conversation()),
            patch.object(ChatAppGenerator, "_get_message", return_value=_message()),
            patch("core.app.apps.chat.app_generator.ChatAppRunner.run", side_effect=InvokeAuthorizationError()),
        ):
            generator._generate_worker(
                flask_app=Mock(app_context=Mock(return_value=Mock(__enter__=Mock(), __exit__=Mock()))),
                application_generate_entity=entity,
                queue_manager=queue_manager,
                conversation_id="c1",
                message_id="m1",
            )

        assert queue_manager.published

        with (
            patch.object(ChatAppGenerator, "_get_conversation", return_value=_conversation()),
            patch.object(ChatAppGenerator, "_get_message", return_value=_message()),
            patch("core.app.apps.chat.app_generator.ChatAppRunner.run", side_effect=GenerateTaskStoppedError()),
        ):
            generator._generate_worker(
                flask_app=Mock(app_context=Mock(return_value=Mock(__enter__=Mock(), __exit__=Mock()))),
                application_generate_entity=entity,
                queue_manager=queue_manager,
                conversation_id="c1",
                message_id="m1",
            )


class TestChatAppRunner:
    def test_run_raises_when_app_missing(self, sqlite_session: Session) -> None:
        runner = _runner()
        app_generate_entity = _generate_entity()

        with pytest.raises(ValueError, match="App not found"):
            runner.run(
                app_generate_entity,
                DummyQueueManager(),
                _conversation(),
                _message(),
                sqlite_session,
            )

    def test_run_moderation_error_direct_output(self, sqlite_session: Session) -> None:
        _, conversation, message = _persist_records(sqlite_session)
        runner = _runner()
        app_generate_entity = _generate_entity()

        with (
            patch.object(ChatAppRunner, "organize_prompt_messages", return_value=([], [])),
            patch.object(ChatAppRunner, "moderation_for_inputs", side_effect=ModerationError("blocked")),
            patch.object(ChatAppRunner, "direct_output") as mock_direct,
        ):
            runner.run(
                app_generate_entity,
                DummyQueueManager(),
                conversation,
                message,
                sqlite_session,
            )

        mock_direct.assert_called_once()

    # spec: classic-apps/count-the-moderated-question
    def test_history_counts_only_the_moderated_query(
        self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _, conversation, message = _persist_records(sqlite_session)
        runner = _runner()
        entity = _generate_entity()
        entity.conversation_id = conversation.id
        monkeypatch.setattr(generator_module.db, "session", lambda: sqlite_session)
        config = entity.model_conf
        config.model_schema.model_properties[ModelPropertyKey.CONTEXT_SIZE] = 1024
        bundle = config.provider_model_bundle
        bundle.configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={})
        monkeypatch.setattr(bundle.model_type_instance, "get_model_schema", lambda **_kwargs: config.model_schema)
        apply_config_overrides(monkeypatch, PLUGIN_BASED_TOKEN_COUNTING_ENABLED=True)
        counted: list[str] = []

        def count(_client: PluginModelClient, *, prompt_messages: list[PromptMessage], **_kwargs: object) -> int:
            counted.extend(m.get_text_content() for m in prompt_messages)
            return 1

        monkeypatch.setattr(PluginModelClient, "get_llm_num_tokens", count)
        monkeypatch.setattr(runner, "moderation_for_inputs", lambda **_kwargs: (True, {}, "approved"))
        monkeypatch.setattr(runner, "query_app_annotations_to_reply", lambda **_kwargs: None)
        result = LLMResult(
            model=config.model, message=AssistantPromptMessage(content="answer"), usage=LLMUsage.empty_usage()
        )
        monkeypatch.setattr(ModelInstance, "invoke_llm", lambda *_args, **_kwargs: result)
        runner.run(entity, DummyQueueManager(), conversation, message, sqlite_session)

        # Both history budgeting and the final output limit must use the replacement.
        assert counted == ["approved", "approved"]

    def test_run_annotation_reply_short_circuits(self, sqlite_session: Session) -> None:
        _, conversation, message = _persist_records(sqlite_session)
        runner = _runner()
        app_generate_entity = _generate_entity()

        annotation = MessageAnnotation(
            app_id="app-1",
            question="hi",
            content="answer",
            account_id="user-1",
        )

        with (
            patch.object(ChatAppRunner, "organize_prompt_messages", return_value=([], [])),
            patch.object(ChatAppRunner, "moderation_for_inputs", return_value=(None, {}, "hi")),
            patch.object(ChatAppRunner, "query_app_annotations_to_reply", return_value=annotation) as annotation_query,
            patch.object(ChatAppRunner, "direct_output") as mock_direct,
        ):
            queue_manager = DummyQueueManager()
            runner.run(app_generate_entity, queue_manager, conversation, message, sqlite_session)

        assert any(isinstance(item[0], QueueAnnotationReplyEvent) for item in queue_manager.published)
        assert annotation_query.call_args.kwargs["session"] is sqlite_session
        mock_direct.assert_called_once()

    def test_run_closes_explicit_session_before_stream_consumption(self, sqlite_session: Session) -> None:
        _, conversation, message = _persist_records(sqlite_session)
        runner = _runner()
        app_generate_entity = _generate_entity(model="model-1", stream=True)
        model_config = app_generate_entity.model_conf

        events: list[str] = []
        queue_manager = DummyQueueManager()

        def record_commit(_session: Session) -> None:
            events.append("commit")

        class _StubModelInstance:
            def __init__(self, *, provider_model_bundle: object, model: str) -> None:
                self.provider_model_bundle = provider_model_bundle
                self.model = model

            def invoke_llm(self, **kwargs: object) -> Generator[LLMResultChunk]:
                assert not sqlite_session.in_transaction()
                events.append("invoke")
                return self._invoke_stream()

            def _invoke_stream(self) -> Generator[LLMResultChunk]:
                assert not sqlite_session.in_transaction()
                events.append("first-chunk")
                yield LLMResultChunk(
                    model=self.model,
                    prompt_messages=[],
                    delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="chunk")),
                )

        event.listen(sqlite_session, "after_commit", record_commit)
        try:
            with (
                patch.object(ChatAppRunner, "organize_prompt_messages", return_value=([], [])),
                patch.object(ChatAppRunner, "moderation_for_inputs", return_value=(None, {}, "hi")),
                patch.object(ChatAppRunner, "query_app_annotations_to_reply", return_value=None),
                patch.object(ChatAppRunner, "recalc_llm_max_tokens"),
                patch("core.app.apps.chat.app_runner.ModelInstance", _StubModelInstance),
            ):
                runner.run(app_generate_entity, queue_manager, conversation, message, sqlite_session)
        finally:
            event.remove(sqlite_session, "after_commit", record_commit)

        assert events == ["commit", "commit", "invoke", "first-chunk"]
        assert len(queue_manager.published) == 2
        chunk_event, chunk_pub_from = queue_manager.published[0]
        end_event, end_pub_from = queue_manager.published[1]
        assert isinstance(chunk_event, QueueLLMChunkEvent)
        assert chunk_pub_from is PublishFrom.APPLICATION_MANAGER
        assert chunk_event.chunk.model == model_config.model
        assert chunk_event.chunk.delta.message.content == "chunk"
        assert isinstance(end_event, QueueMessageEndEvent)
        assert end_pub_from is PublishFrom.APPLICATION_MANAGER
        assert end_event.llm_result is not None
        assert end_event.llm_result.model == model_config.model
        assert end_event.llm_result.message.content == "chunk"
