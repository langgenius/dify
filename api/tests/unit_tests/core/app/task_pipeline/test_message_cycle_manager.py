import json
import logging
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from threading import Timer
from unittest.mock import MagicMock
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from dify_agent.protocol.knowledge_fs import KnowledgeFsCitation
from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import TraceCorrelation, TraceEvent
from flask import Flask
from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.orm import Session

from core.app.app_config.entities import (
    AppAdditionalFeatures,
    EasyUIBasedAppConfig,
    EasyUIBasedAppModelConfigFrom,
    ModelConfigEntity,
    PromptTemplateEntity,
)
from core.app.entities.app_invoke_entities import ChatAppGenerateEntity, CompletionAppGenerateEntity, InvokeFrom
from core.app.entities.queue_entities import (
    QueueAnnotationReplyEvent,
    QueueMessageFileEvent,
    QueueRetrieverResourcesEvent,
)
from core.app.entities.task_entities import (
    AnnotationReply,
    AnnotationReplyAccount,
    MessageFileStreamResponse,
    MessageReplaceStreamResponse,
    MessageStreamResponse,
    StreamEvent,
    TaskStateMetadata,
    WorkflowTaskState,
)
from core.app.task_pipeline import message_cycle_manager as message_cycle_manager_module
from core.app.task_pipeline.message_cycle_manager import MessageCycleManager
from core.llm_generator.llm_generator import LLMGenerator
from core.model_manager import ModelInstance
from core.tools.signature import verify_tool_file_signature
from extensions.ext_redis import RedisClientWrapper
from graphon.file import FileTransferMethod, FileType
from models.account import Account
from models.enums import ConversationFromSource, CreatorUserRole, MessageFileBelongsTo
from models.model import AppMode, Conversation, MessageAnnotation, MessageFile
from models.tools import ToolFile
from services.knowledge.entities.citation import RetrievalSourceMetadata
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.model_factories import make_app, make_conversation, make_end_user, make_upload_file


@dataclass(frozen=True)
class _SQLiteDb:
    """Stand in for the Flask-SQLAlchemy extension, which unit tests do not register."""

    engine: Engine


class _SilentTraceEmitter:
    def emit(self, event: TraceEvent) -> None:
        raise AssertionError(f"Unexpected trace event: {event}")


def _app_config(app_mode: AppMode, features: AppAdditionalFeatures | None) -> EasyUIBasedAppConfig:
    return EasyUIBasedAppConfig(
        tenant_id="tenant-1",
        app_id="app-1",
        app_mode=app_mode,
        app_model_config_from=EasyUIBasedAppModelConfigFrom.APP_LATEST_CONFIG,
        app_model_config_dict={},
        model=ModelConfigEntity(provider="test-provider", model="test-model"),
        prompt_template=PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE),
        additional_features=features,
    )


def _entity(
    *,
    is_new_conversation: bool = True,
    auto_generate_name: bool | None = None,
    features: AppAdditionalFeatures | None = None,
) -> ChatAppGenerateEntity:
    return ChatAppGenerateEntity(
        task_id="task-1",
        app_config=_app_config(AppMode.CHAT, features),
        model_conf=make_model_config(provider="test-provider", model="test-model", mode="chat"),
        inputs={},
        files=[],
        user_id="end-user-1",
        stream=True,
        invoke_from=InvokeFrom.WEB_APP,
        is_new_conversation=is_new_conversation,
        extras={} if auto_generate_name is None else {"auto_generate_conversation_name": auto_generate_name},
    )


def _manager(entity: ChatAppGenerateEntity | CompletionAppGenerateEntity | None = None) -> MessageCycleManager:
    return MessageCycleManager(application_generate_entity=entity or _entity(), task_state=WorkflowTaskState())


def _message_file(
    *,
    file_id: str = "file-1",
    message_id: str = "message-1",
    url: str | None = "https://example.com/image.png",
    belongs_to: MessageFileBelongsTo | None = None,
    file_type: FileType = FileType.IMAGE,
    transfer_method: FileTransferMethod = FileTransferMethod.TOOL_FILE,
    upload_file_id: str | None = None,
) -> MessageFile:
    message_file = MessageFile(
        message_id=message_id,
        type=file_type,
        transfer_method=transfer_method,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        belongs_to=belongs_to,
        url=url,
        upload_file_id=upload_file_id,
    )
    message_file.id = file_id
    return message_file


@pytest.fixture
def statements(sqlite_engine: Engine) -> list[str]:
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
    return recorded


class TestMessageEventType:
    def test_generated_file_is_looked_up_once(self, sqlite_session: Session, statements: list[str]) -> None:
        sqlite_session.add(_message_file(belongs_to=MessageFileBelongsTo.ASSISTANT))
        sqlite_session.commit()
        statements.clear()
        manager = _manager()

        assert manager.get_message_event_type("message-1") == StreamEvent.MESSAGE_FILE
        assert manager.get_message_event_type("message-1") == StreamEvent.MESSAGE_FILE
        assert len(statements) == 1
        assert manager.get_message_event_type("message-2") == StreamEvent.MESSAGE
        assert len(statements) == 2

    def test_user_upload_does_not_turn_the_answer_into_a_file_event(self, sqlite_session: Session) -> None:
        sqlite_session.add(_message_file(belongs_to=MessageFileBelongsTo.USER))
        sqlite_session.commit()

        manager = _manager()
        assert manager.get_message_event_type("message-1") == StreamEvent.MESSAGE
        # The first lookup must not mark the message as having a generated file.
        assert manager.get_message_event_type("message-1") == StreamEvent.MESSAGE


class TestMessageResponses:
    def test_message_defaults(self, statements: list[str]) -> None:
        response = _manager().message_to_stream_response(answer="Hello", message_id="message-1")

        assert response == MessageStreamResponse(
            task_id="task-1", id="message-1", answer="Hello", from_variable_selector=[], event=StreamEvent.MESSAGE
        )
        assert statements == []

    def test_message_with_precomputed_event_type_and_selector(self, statements: list[str]) -> None:
        response = _manager().message_to_stream_response(
            answer="Hello",
            message_id="message-1",
            from_variable_selector=["node", "text"],
            event_type=StreamEvent.MESSAGE_FILE,
        )

        assert response == MessageStreamResponse(
            task_id="task-1",
            id="message-1",
            answer="Hello",
            from_variable_selector=["node", "text"],
            event=StreamEvent.MESSAGE_FILE,
        )
        assert statements == []

    def test_replacement(self) -> None:
        manager = _manager()

        assert manager.message_replace_to_stream_response("safe", reason="moderation") == MessageReplaceStreamResponse(
            task_id="task-1", answer="safe", reason="moderation"
        )
        assert manager.message_replace_to_stream_response("safe").reason == ""


class TestScheduleConversationName:
    @pytest.mark.parametrize("auto_generate_name", [None, True])
    def test_first_message_schedules_naming_once(self, app: Flask, auto_generate_name: bool | None) -> None:
        entity = _entity(auto_generate_name=auto_generate_name)
        manager = _manager(entity)

        timer = manager.generate_conversation_name(conversation_id="conv-1", query="hello", message_id="message-1")

        assert isinstance(timer, Timer)
        try:
            assert timer.is_alive()
            assert timer.daemon
            assert timer.interval == 1
            assert timer.function == manager._generate_conversation_name_worker
            assert timer.kwargs == {
                "flask_app": app,
                "conversation_id": "conv-1",
                "query": "hello",
                "message_id": "message-1",
            }
        finally:
            timer.cancel()
        assert entity.is_new_conversation is False
        assert manager.generate_conversation_name(conversation_id="conv-1", query="again") is None

    def test_disabled_naming_still_ends_the_new_conversation(self) -> None:
        entity = _entity(auto_generate_name=False)

        assert _manager(entity).generate_conversation_name(conversation_id="conv-1", query="hello") is None
        assert entity.is_new_conversation is False

    def test_completion_is_never_named(self) -> None:
        entity = CompletionAppGenerateEntity(
            task_id="task-1",
            app_config=_app_config(AppMode.COMPLETION, None),
            model_conf=make_model_config(provider="test-provider", model="test-model", mode="chat"),
            inputs={},
            files=[],
            user_id="end-user-1",
            stream=True,
            invoke_from=InvokeFrom.WEB_APP,
        )

        assert _manager(entity).generate_conversation_name(conversation_id="conv-1", query="hello") is None


class _TitleCache:
    """Answer the Redis commands of a string cache and keep each value with its lifetime in seconds."""

    def __init__(self) -> None:
        self.entries: dict[str, tuple[bytes, int]] = {}

    def __call__(
        self, command: str, key: str, seconds: int | None = None, value: str | None = None, *, keys: Sequence[str] = ()
    ) -> bytes | bool | None:
        if command == "GET" and list(keys) == [key]:
            entry = self.entries.get(key)
            return entry[0] if entry is not None else None
        if command == "SETEX" and seconds is not None and value is not None:
            self.entries[key] = (value.encode(), seconds)
            return True
        raise AssertionError(f"Unexpected Redis command: {command} {key} {seconds} {value}")


@dataclass(frozen=True)
class _TitleRequest:
    tenant_id: str
    query: str
    conversation_id: str | None
    app_id: str | None
    message_id: str | None
    trace_scope: TraceScope | None


class _TitleModel:
    """Record title requests and answer them, or raise the configured error."""

    def __init__(self) -> None:
        self.requests: list[_TitleRequest] = []
        self.error: Exception | None = None

    def generate(
        self,
        tenant_id: str,
        query: str,
        conversation_id: str | None = None,
        app_id: str | None = None,
        message_id: str | None = None,
        *,
        model_instance: ModelInstance | None = None,
        trace_scope: TraceScope | None,
    ) -> str:
        assert model_instance is None
        self.requests.append(_TitleRequest(tenant_id, query, conversation_id, app_id, message_id, trace_scope))
        if self.error is not None:
            raise self.error
        return "generated title"


class TestConversationNameWorker:
    """Name conversations through a real Redis client and SQLite; only the model call is replaced."""

    # md5("hello") starts with these 16 hexadecimal digits.
    CACHE_KEY = "conv_name:conv-1:5d41402abc4b2a76"

    @pytest.fixture
    def title_cache(
        self, redis_transport: tuple[RedisClientWrapper, MagicMock], monkeypatch: pytest.MonkeyPatch
    ) -> _TitleCache:
        redis, commands = redis_transport
        cache = _TitleCache()
        commands.side_effect = cache
        monkeypatch.setattr(message_cycle_manager_module, "redis_client", redis)
        return cache

    @pytest.fixture
    def title_model(self, monkeypatch: pytest.MonkeyPatch) -> _TitleModel:
        model = _TitleModel()
        monkeypatch.setattr(LLMGenerator, "generate_conversation_name", model.generate)
        return model

    @staticmethod
    def _persist(
        session: Session, *, mode: AppMode = AppMode.CHAT, with_app: bool = True, owner_id: str = "end-user-1"
    ) -> None:
        session.add(
            make_conversation(
                conversation_id="conv-1",
                mode=mode,
                name="original",
                from_source=ConversationFromSource.API,
                from_end_user_id=owner_id,
            )
        )
        if with_app:
            session.add_all([make_app(), make_end_user(app_id="app-1")])
        session.commit()

    @staticmethod
    def _name(session: Session) -> str:
        session.expire_all()
        conversation = session.get(Conversation, "conv-1")
        assert conversation is not None
        return conversation.name

    def test_generated_name_is_cached_and_saved(
        self,
        app: Flask,
        sqlite_session: Session,
        title_cache: _TitleCache,
        title_model: _TitleModel,
    ) -> None:
        self._persist(sqlite_session)
        trace_scope = TraceScope(
            emitter=_SilentTraceEmitter(),
            tenant_id="tenant-1",
            app_id="app-1",
            user_id="end-user-1",
            correlation=TraceCorrelation(
                external_trace_id=None, session_id=None, parent_workflow_run_id=None, parent_node_execution_id=None
            ),
        )
        entity = _entity()
        entity.trace_scope = trace_scope

        _manager(entity)._generate_conversation_name_worker(app, "conv-1", "hello", "message-1")

        assert self._name(sqlite_session) == "generated title"
        request = _TitleRequest("tenant-1", "hello", "conv-1", "app-1", "message-1", trace_scope)
        assert title_model.requests == [request]
        assert title_cache.entries == {self.CACHE_KEY: (b"generated title", 3600)}

        # The same query reuses the stored title instead of asking the model again.
        _manager(entity)._generate_conversation_name_worker(app, "conv-1", "hello", "message-2")

        assert self._name(sqlite_session) == "generated title"
        assert title_model.requests == [request]

    def test_cached_name_skips_the_model(
        self,
        app: Flask,
        sqlite_session: Session,
        title_cache: _TitleCache,
        title_model: _TitleModel,
    ) -> None:
        self._persist(sqlite_session)
        cached = {self.CACHE_KEY: ("缓存标题".encode(), 120)}
        title_cache.entries.update(cached)

        _manager()._generate_conversation_name_worker(app, "conv-1", "hello")

        assert self._name(sqlite_session) == "缓存标题"
        assert title_model.requests == []
        # Reading a title neither rewrites it nor extends its lifetime.
        assert title_cache.entries == cached

    @pytest.mark.parametrize(
        ("query", "expected"), [("q" * 50, "q" * 50), ("q" * 51, "q" * 47 + "...")], ids=["short", "long"]
    )
    @pytest.mark.parametrize("debug", [False, True])
    def test_failed_generation_falls_back_to_the_query(
        self,
        app: Flask,
        sqlite_session: Session,
        title_cache: _TitleCache,
        title_model: _TitleModel,
        caplog: pytest.LogCaptureFixture,
        config_overrides: Callable[..., None],
        query: str,
        expected: str,
        debug: bool,
    ) -> None:
        config_overrides(DEBUG=debug)
        self._persist(sqlite_session)
        title_model.error = RuntimeError("generation failed")

        with caplog.at_level(logging.ERROR, logger=message_cycle_manager_module.__name__):
            _manager()._generate_conversation_name_worker(app, "conv-1", query)

        assert self._name(sqlite_session) == expected
        assert [record.getMessage() for record in caplog.records] == (
            ["generate conversation name failed, conversation_id: conv-1"] if debug else []
        )
        # A fallback must not be cached as if the model had produced it.
        assert title_cache.entries == {}

    def test_missing_conversation_is_ignored(
        self,
        app: Flask,
        title_cache: _TitleCache,
        title_model: _TitleModel,
    ) -> None:
        _manager()._generate_conversation_name_worker(app, "conv-1", "hello")

        assert title_model.requests == []
        assert title_cache.entries == {}

    @pytest.mark.parametrize(("mode", "with_app"), [(AppMode.COMPLETION, True), (AppMode.CHAT, False)])
    def test_completion_or_orphaned_conversation_keeps_its_name(
        self,
        app: Flask,
        sqlite_session: Session,
        title_cache: _TitleCache,
        title_model: _TitleModel,
        mode: AppMode,
        with_app: bool,
    ) -> None:
        self._persist(sqlite_session, mode=mode, with_app=with_app)
        cached = {self.CACHE_KEY: (b"cached title", 120)}
        title_cache.entries.update(cached)

        _manager()._generate_conversation_name_worker(app, "conv-1", "hello")

        assert self._name(sqlite_session) == "original"
        assert title_model.requests == []
        assert title_cache.entries == cached

    @pytest.mark.usefixtures("title_cache", "title_model")
    @pytest.mark.parametrize(
        ("passport_enabled", "owner_id", "expected"),
        [
            (True, "end-user-1", "generated title"),
            (True, "end-user-2", "original"),
            (False, "end-user-2", "generated title"),
        ],
    )
    def test_web_chat_title_is_discarded_after_the_owner_changed(
        self,
        app: Flask,
        sqlite_session: Session,
        config_overrides: Callable[..., None],
        passport_enabled: bool,
        owner_id: str,
        expected: str,
    ) -> None:
        config_overrides(WEBAPP_ACCOUNT_PASSPORT_ENABLED=passport_enabled)
        self._persist(sqlite_session, owner_id=owner_id)

        _manager()._generate_conversation_name_worker(app, "conv-1", "hello")

        assert self._name(sqlite_session) == expected


class TestAnnotationReply:
    @pytest.mark.parametrize(("author_name", "expected_name"), [("Alice", "Alice"), ("", ""), (None, "Dify user")])
    def test_reads_annotation_and_author_in_one_query(
        self, sqlite_session: Session, statements: list[str], author_name: str | None, expected_name: str
    ) -> None:
        annotation = MessageAnnotation(app_id="app-1", question="question", content="answer", account_id="author-1")
        annotation.id = "annotation-1"
        sqlite_session.add(annotation)
        if author_name is not None:
            author = Account(name=author_name, email="author@example.com")
            author.id = "author-1"
            sqlite_session.add(author)
        sqlite_session.commit()
        sqlite_session.expunge_all()
        statements.clear()
        manager = _manager()

        result = manager.handle_annotation_reply(
            QueueAnnotationReplyEvent(message_annotation_id="annotation-1"), sqlite_session
        )

        assert result is not None
        assert (result.id, result.content) == ("annotation-1", "answer")
        assert manager._task_state.metadata.annotation_reply == AnnotationReply(
            id="annotation-1", account=AnnotationReplyAccount(id="author-1", name=expected_name)
        )
        assert len(statements) == 1

    def test_missing_annotation_leaves_metadata_unchanged(self, sqlite_session: Session) -> None:
        manager = _manager()

        assert (
            manager.handle_annotation_reply(QueueAnnotationReplyEvent(message_annotation_id="missing"), sqlite_session)
            is None
        )
        assert manager._task_state.metadata.annotation_reply is None


class TestRetrieverResources:
    @staticmethod
    def _manager(*, show_source: bool = True) -> MessageCycleManager:
        return _manager(_entity(features=AppAdditionalFeatures(show_retrieve_source=show_source)))

    @staticmethod
    def _identities(manager: MessageCycleManager) -> list[tuple[int | None, str | None, str | None]]:
        return [
            (source.position, source.dataset_id, source.document_id)
            for source in manager._task_state.metadata.retriever_resources
        ]

    def test_later_events_add_only_new_documents(self) -> None:
        manager = self._manager()
        first = RetrievalSourceMetadata(dataset_id="d1", document_id="doc1")
        manager.handle_retriever_resources(QueueRetrieverResourcesEvent(retriever_resources=[first]))

        manager.handle_retriever_resources(
            QueueRetrieverResourcesEvent(
                retriever_resources=[
                    RetrievalSourceMetadata(dataset_id="d1", document_id="doc1"),
                    RetrievalSourceMetadata(dataset_id="d1", document_id="doc2"),
                    RetrievalSourceMetadata(dataset_id="d2", document_id="doc1"),
                ]
            )
        )

        assert self._identities(manager) == [(1, "d1", "doc1"), (2, "d1", "doc2"), (3, "d2", "doc1")]

    def test_sources_without_a_document_identity_are_never_duplicates(self) -> None:
        manager = self._manager()
        event = QueueRetrieverResourcesEvent(
            retriever_resources=[RetrievalSourceMetadata(dataset_id="d1"), RetrievalSourceMetadata(document_id="doc1")]
        )

        manager.handle_retriever_resources(event)
        manager.handle_retriever_resources(
            QueueRetrieverResourcesEvent(
                retriever_resources=[
                    RetrievalSourceMetadata(dataset_id="d1"),
                    RetrievalSourceMetadata(document_id="doc1"),
                ]
            )
        )

        assert self._identities(manager) == [(1, "d1", None), (2, None, "doc1"), (3, "d1", None), (4, None, "doc1")]

    def test_null_entries_are_skipped(self) -> None:
        manager = self._manager()
        source = RetrievalSourceMetadata(dataset_id="d1", document_id="doc1")
        # Legacy producers can put nulls in a list that is typed without them.
        sources = [source]
        sources[:0] = json.loads("[null]")

        manager.handle_retriever_resources(QueueRetrieverResourcesEvent(retriever_resources=sources))

        assert self._identities(manager) == [(1, "d1", "doc1")]

    def test_sources_stay_hidden_when_the_app_does_not_show_them(self) -> None:
        manager = self._manager(show_source=False)

        manager.handle_retriever_resources(
            QueueRetrieverResourcesEvent(
                retriever_resources=[RetrievalSourceMetadata(dataset_id="d1", document_id="doc1")]
            )
        )

        assert manager._task_state.metadata.retriever_resources == []

    def test_missing_features_are_an_error(self) -> None:
        with pytest.raises(ValueError, match="Additional features not found"):
            _manager().handle_retriever_resources(QueueRetrieverResourcesEvent(retriever_resources=[]))

    def test_knowledge_receipts_survive_message_metadata_without_collapsing_same_document(self) -> None:
        manager = self._manager()
        sources = [
            RetrievalSourceMetadata(
                dataset_id="space",
                document_id="doc",
                data_source_type="knowledge_fs",
                knowledge_fs_citation=KnowledgeFsCitation(
                    id="kfs_" + char * 32,
                    control_space_id="00000000-0000-4000-8000-000000000001",
                    space_name="Docs",
                    node_id=f"node-{char}",
                    document_asset_id="doc",
                    artifact_hash="hash",
                ),
            )
            for char in ("a", "b")
        ]
        event = QueueRetrieverResourcesEvent(retriever_resources=[*sources, sources[0]])
        manager.handle_retriever_resources(event)
        manager.handle_retriever_resources(event)

        restored = TaskStateMetadata.model_validate_json(manager._task_state.metadata.model_dump_json())
        receipts = [source.knowledge_fs_citation for source in restored.retriever_resources]
        assert [receipt.id for receipt in receipts if receipt is not None] == ["kfs_" + "a" * 32, "kfs_" + "b" * 32]
        assert [source.position for source in restored.retriever_resources] == [1, 2]


class TestMessageFileResponse:
    @pytest.fixture(autouse=True)
    def database(
        self, sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
    ) -> None:
        monkeypatch.setattr(message_cycle_manager_module, "db", _SQLiteDb(sqlite_engine))
        config_overrides(FILES_URL="https://files.example.com")

    @pytest.mark.parametrize("scheme", ["http", "https"])
    def test_external_url_is_returned_unchanged(
        self, sqlite_session: Session, statements: list[str], scheme: str
    ) -> None:
        url = f"{scheme}://example.com/image.png"
        sqlite_session.add(_message_file(url=url, belongs_to=MessageFileBelongsTo.ASSISTANT))
        sqlite_session.commit()
        manager = _manager()

        response = manager.message_file_to_stream_response(QueueMessageFileEvent(message_file_id="file-1"))

        assert response == MessageFileStreamResponse(
            task_id="task-1",
            id="file-1",
            type="image",
            belongs_to="assistant",
            url=url,
            transfer_method=FileTransferMethod.TOOL_FILE,
        )
        # The message is now known to have a file, so its event type needs no lookup.
        statements.clear()
        assert manager.get_message_event_type("message-1") == StreamEvent.MESSAGE_FILE
        assert statements == []

    @pytest.mark.parametrize(
        ("url", "path"),
        [
            ("/files/tools/tool-1.png", "/files/tools/tool-1.png"),
            ("tool-1", "/files/tools/tool-1.bin"),
            ("tool-1.123456789", "/files/tools/tool-1.123456789"),
            ("tool-1.1234567890", "/files/tools/tool-1.bin"),
        ],
        ids=["path", "no-extension", "longest-extension", "overlong-extension"],
    )
    def test_stored_tool_file_is_signed(self, sqlite_session: Session, url: str, path: str) -> None:
        sqlite_session.add(_message_file(url=url))
        sqlite_session.commit()

        response = _manager().message_file_to_stream_response(QueueMessageFileEvent(message_file_id="file-1"))

        assert response is not None
        # Files without a recorded owner are treated as the user's.
        assert response.belongs_to == "user"
        signed = urlsplit(response.url)
        assert f"{signed.scheme}://{signed.netloc}{signed.path}" == f"https://files.example.com{path}"
        assert "sign=" in signed.query

    @pytest.mark.parametrize("message_file_id", ["file-1", "missing"])
    def test_file_without_a_url_or_row_is_skipped(self, sqlite_session: Session, message_file_id: str) -> None:
        sqlite_session.add(_message_file(url=None))
        sqlite_session.commit()

        assert (
            _manager().message_file_to_stream_response(QueueMessageFileEvent(message_file_id=message_file_id)) is None
        )

    def test_tool_file_metadata_is_scoped_to_tenant_and_signed_with_canonical_uuid(
        self, sqlite_session: Session
    ) -> None:
        """Include ToolFile metadata when the attachment belongs to the app tenant and canonicalize signed UUIDs."""
        report_tool = ToolFile(
            tenant_id="tenant-1",
            user_id="account-1",
            conversation_id=None,
            file_key="generated/report",
            name="../dir/report.pdf",
            mimetype="application/pdf",
            size=4096,
        )
        unnamed_tool = ToolFile(
            tenant_id="tenant-1",
            user_id="account-1",
            conversation_id=None,
            file_key="generated/unnamed",
            name="..",
            mimetype="application/pdf",
            size=-1,
        )
        uppercase_tool = ToolFile(
            tenant_id="tenant-1",
            user_id="account-1",
            conversation_id=None,
            file_key="generated/uppercase",
            name="uppercase-live.pdf",
            mimetype="application/pdf",
            size=1536,
        )
        foreign_tool = ToolFile(
            tenant_id="tenant-2",
            user_id="account-1",
            conversation_id=None,
            file_key="generated/secret",
            name="secret.pdf",
            mimetype="application/pdf",
            size=1024,
        )
        scoped_tool = ToolFile(
            tenant_id="tenant-1",
            user_id="account-1",
            conversation_id=None,
            agent_run_id="scoped-agent-call-run-1",
            file_key="generated/scoped-secret",
            name="scoped-secret.pdf",
            mimetype="application/pdf",
            size=2048,
        )
        sqlite_session.add_all([report_tool, unnamed_tool, uppercase_tool, foreign_tool, scoped_tool])
        sqlite_session.flush()

        sqlite_session.add_all(
            [
                _message_file(
                    file_id="file-report",
                    message_id="msg-meta",
                    belongs_to=MessageFileBelongsTo.ASSISTANT,
                    url=f"/files/tools/{report_tool.id}.pdf",
                    file_type=FileType.DOCUMENT,
                    upload_file_id=report_tool.id,
                ),
                _message_file(
                    file_id="file-unnamed",
                    message_id="msg-meta",
                    belongs_to=MessageFileBelongsTo.ASSISTANT,
                    url=f"/files/tools/{unnamed_tool.id}.pdf",
                    file_type=FileType.DOCUMENT,
                    upload_file_id=unnamed_tool.id,
                ),
                _message_file(
                    file_id="file-uppercase",
                    message_id="msg-meta",
                    belongs_to=MessageFileBelongsTo.ASSISTANT,
                    url=f"/files/tools/{uppercase_tool.id.upper()}.pdf",
                    file_type=FileType.DOCUMENT,
                ),
                _message_file(
                    file_id="file-foreign",
                    message_id="msg-meta",
                    belongs_to=MessageFileBelongsTo.ASSISTANT,
                    url=f"/files/tools/{foreign_tool.id}.pdf",
                    file_type=FileType.DOCUMENT,
                    upload_file_id=foreign_tool.id,
                ),
                _message_file(
                    file_id="file-scoped",
                    message_id="msg-meta",
                    belongs_to=MessageFileBelongsTo.ASSISTANT,
                    url=f"/files/tools/{scoped_tool.id}.pdf",
                    file_type=FileType.DOCUMENT,
                    upload_file_id=scoped_tool.id,
                ),
            ]
        )
        sqlite_session.commit()

        manager = _manager()
        report_resp = manager.message_file_to_stream_response(QueueMessageFileEvent(message_file_id="file-report"))
        unnamed_resp = manager.message_file_to_stream_response(QueueMessageFileEvent(message_file_id="file-unnamed"))
        uppercase_resp = manager.message_file_to_stream_response(
            QueueMessageFileEvent(message_file_id="file-uppercase")
        )
        foreign_resp = manager.message_file_to_stream_response(QueueMessageFileEvent(message_file_id="file-foreign"))
        scoped_resp = manager.message_file_to_stream_response(QueueMessageFileEvent(message_file_id="file-scoped"))

        assert report_resp is not None
        assert (
            report_resp.filename,
            report_resp.mime_type,
            report_resp.size,
            report_resp.transfer_method,
            report_resp.upload_file_id,
        ) == ("report.pdf", "application/pdf", 4096, FileTransferMethod.TOOL_FILE, report_tool.id)

        assert unnamed_resp is not None
        assert (
            unnamed_resp.filename,
            unnamed_resp.mime_type,
            unnamed_resp.size,
            unnamed_resp.transfer_method,
            unnamed_resp.upload_file_id,
        ) == (f"{unnamed_tool.id}.pdf", "application/pdf", None, FileTransferMethod.TOOL_FILE, unnamed_tool.id)

        assert uppercase_resp is not None
        assert (
            uppercase_resp.filename,
            uppercase_resp.mime_type,
            uppercase_resp.size,
            uppercase_resp.transfer_method,
            uppercase_resp.upload_file_id,
        ) == ("uppercase-live.pdf", "application/pdf", 1536, FileTransferMethod.TOOL_FILE, uppercase_tool.id)

        assert foreign_resp is not None
        assert (
            foreign_resp.filename,
            foreign_resp.mime_type,
            foreign_resp.size,
            foreign_resp.transfer_method,
            foreign_resp.upload_file_id,
        ) == (None, None, None, FileTransferMethod.TOOL_FILE, foreign_tool.id)

        assert scoped_resp is not None
        assert (
            scoped_resp.filename,
            scoped_resp.mime_type,
            scoped_resp.size,
            scoped_resp.transfer_method,
            scoped_resp.upload_file_id,
        ) == (None, None, None, FileTransferMethod.TOOL_FILE, scoped_tool.id)

        for resp, expected_id in (
            (report_resp, report_tool.id),
            (uppercase_resp, uppercase_tool.id),
        ):
            parsed = urlsplit(resp.url)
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

    def test_upload_file_metadata_is_scoped_to_tenant(self, sqlite_session: Session) -> None:
        """Include UploadFile metadata only when the upload belongs to the app tenant."""
        upload = make_upload_file(
            tenant_id="tenant-1", name="brief.pdf", mime_type="application/pdf", size=2048, extension="pdf"
        )
        foreign_upload = make_upload_file(
            tenant_id="tenant-2", name="secret.pdf", mime_type="application/pdf", size=999, extension="pdf"
        )
        sqlite_session.add_all([upload, foreign_upload])
        sqlite_session.flush()
        sqlite_session.add_all(
            [
                _message_file(
                    file_id="file-local",
                    message_id="msg-upload",
                    file_type=FileType.DOCUMENT,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    belongs_to=MessageFileBelongsTo.USER,
                    url=f"http://example.com/files/{upload.id}/file-preview",
                    upload_file_id=upload.id,
                ),
                _message_file(
                    file_id="file-foreign-local",
                    message_id="msg-upload",
                    file_type=FileType.DOCUMENT,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    belongs_to=MessageFileBelongsTo.USER,
                    url=f"http://example.com/files/{foreign_upload.id}/file-preview",
                    upload_file_id=foreign_upload.id,
                ),
            ]
        )
        sqlite_session.commit()

        manager = _manager()
        response = manager.message_file_to_stream_response(QueueMessageFileEvent(message_file_id="file-local"))
        foreign_response = manager.message_file_to_stream_response(
            QueueMessageFileEvent(message_file_id="file-foreign-local")
        )

        assert response is not None
        assert (
            response.filename,
            response.mime_type,
            response.size,
            response.transfer_method,
            response.upload_file_id,
        ) == ("brief.pdf", "application/pdf", 2048, FileTransferMethod.LOCAL_FILE, upload.id)

        assert foreign_response is not None
        assert (
            foreign_response.filename,
            foreign_response.mime_type,
            foreign_response.size,
            foreign_response.transfer_method,
            foreign_response.upload_file_id,
        ) == (None, None, None, FileTransferMethod.LOCAL_FILE, foreign_upload.id)

    @pytest.mark.parametrize("missing_tenant_id", [None, ""])
    def test_metadata_lookup_fails_closed_without_tenant_id(
        self,
        sqlite_session: Session,
        statements: list[str],
        monkeypatch: pytest.MonkeyPatch,
        missing_tenant_id: str | None,
    ) -> None:
        """Skip ToolFile and UploadFile SQL metadata lookups when tenant_id is missing or empty."""
        tool_file = ToolFile(
            tenant_id="tenant-1",
            user_id="account-1",
            conversation_id=None,
            file_key="generated/report",
            name="report.pdf",
            mimetype="application/pdf",
            size=4096,
        )
        upload = make_upload_file(
            tenant_id="tenant-1", name="brief.pdf", mime_type="application/pdf", size=2048, extension="pdf"
        )
        sqlite_session.add_all([tool_file, upload])
        sqlite_session.flush()
        sqlite_session.add_all(
            [
                _message_file(
                    file_id="file-tool-no-tenant",
                    message_id="msg-no-tenant",
                    file_type=FileType.DOCUMENT,
                    belongs_to=MessageFileBelongsTo.ASSISTANT,
                    url=f"/files/tools/{tool_file.id}.pdf",
                    upload_file_id=tool_file.id,
                ),
                _message_file(
                    file_id="file-upload-no-tenant",
                    message_id="msg-no-tenant",
                    file_type=FileType.DOCUMENT,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    belongs_to=MessageFileBelongsTo.USER,
                    url=f"http://example.com/files/{upload.id}/file-preview",
                    upload_file_id=upload.id,
                ),
            ]
        )
        sqlite_session.commit()
        statements.clear()

        entity = _entity()
        monkeypatch.setattr(entity.app_config, "tenant_id", missing_tenant_id)
        manager = _manager(entity)

        tool_response = manager.message_file_to_stream_response(
            QueueMessageFileEvent(message_file_id="file-tool-no-tenant")
        )
        upload_response = manager.message_file_to_stream_response(
            QueueMessageFileEvent(message_file_id="file-upload-no-tenant")
        )

        assert len(statements) == 2
        assert all(
            "message_files" in stmt and "tool_files" not in stmt and "upload_files" not in stmt for stmt in statements
        )
        assert tool_response is not None
        assert (tool_response.filename, tool_response.mime_type, tool_response.size, tool_response.upload_file_id) == (
            None,
            None,
            None,
            tool_file.id,
        )
        assert upload_response is not None
        assert (
            upload_response.filename,
            upload_response.mime_type,
            upload_response.size,
            upload_response.upload_file_id,
        ) == (None, None, None, upload.id)

    def test_non_uuid_identifiers_skip_tool_and_upload_sql_lookups(
        self, sqlite_session: Session, statements: list[str]
    ) -> None:
        """Skip ToolFile and UploadFile SQL queries before execution when identifiers are not valid UUIDs."""
        sqlite_session.add_all(
            [
                _message_file(
                    file_id="file-tool-bad-uuid",
                    message_id="msg-bad-uuid",
                    file_type=FileType.DOCUMENT,
                    belongs_to=MessageFileBelongsTo.ASSISTANT,
                    url="/files/tools/not-a-uuid.pdf",
                    upload_file_id=None,
                ),
                _message_file(
                    file_id="file-upload-bad-uuid",
                    message_id="msg-bad-uuid",
                    file_type=FileType.DOCUMENT,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    belongs_to=MessageFileBelongsTo.USER,
                    url="http://example.com/files/not-a-uuid/file-preview",
                    upload_file_id="not-a-uuid",
                ),
            ]
        )
        sqlite_session.commit()
        statements.clear()

        manager = _manager()
        tool_response = manager.message_file_to_stream_response(
            QueueMessageFileEvent(message_file_id="file-tool-bad-uuid")
        )
        upload_response = manager.message_file_to_stream_response(
            QueueMessageFileEvent(message_file_id="file-upload-bad-uuid")
        )

        assert len(statements) == 2
        assert all(
            "message_files" in stmt and "tool_files" not in stmt and "upload_files" not in stmt for stmt in statements
        )
        assert tool_response is not None
        assert (tool_response.filename, tool_response.mime_type, tool_response.size, tool_response.upload_file_id) == (
            None,
            None,
            None,
            None,
        )
        assert upload_response is not None
        assert (
            upload_response.filename,
            upload_response.mime_type,
            upload_response.size,
            upload_response.upload_file_id,
        ) == (None, None, None, "not-a-uuid")
