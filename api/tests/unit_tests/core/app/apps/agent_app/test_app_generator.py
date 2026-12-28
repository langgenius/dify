from __future__ import annotations

import contextlib
import contextvars
import inspect
import json
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, override
from unittest.mock import MagicMock

import httpx
import pytest
from dify_agent.client import Client
from dify_agent.layers.history import State as HistoryState
from dify_agent.protocol import CreateRunRequest, CreateRunResponse, RunEvent, RunFailedEvent, RunFailedEventData
from dify_agent.protocol.snapshot import SessionSnapshot
from dify_trace_sdk.emitter import TraceScope
from dify_trace_sdk.events import TraceCorrelation, TraceEvent
from flask import Flask
from pydantic_ai.messages import ModelRequest, UserPromptPart
from pytest_mock import MockerFixture
from sqlalchemy import event, select
from sqlalchemy.orm import Session, sessionmaker

import core.app.apps.agent_app.app_generator as module
import core.app.features.annotation_reply.annotation_reply as annotation_mod
import core.moderation.input_moderation as input_moderation_mod
from clients.agent_backend import FakeAgentBackendRunClient
from clients.agent_backend import factory as agent_backend_factory
from clients.agent_backend.errors import AgentBackendRunFailedError
from clients.agent_backend.request_builder import DIFY_SHELL_LAYER_ID
from core.agent.workspace import AgentWorkspaceBindingGenerationMismatchError
from core.app.app_config.entities import EasyUIBasedAppModelConfigFrom, ModelConfigEntity, PromptTemplateEntity
from core.app.apps.agent_app import app_generator
from core.app.apps.agent_app.app_config_manager import AgentAppConfig
from core.app.apps.agent_app.app_generator import (
    AgentAppGenerator,
    AgentAppGeneratorError,
    AgentAppNotPublishedError,
)
from core.app.apps.base_app_queue_manager import AppQueueManager, PublishFrom
from core.app.apps.exc import GenerateTaskStoppedError
from core.app.entities.app_invoke_entities import AgentAppGenerateEntity, InvokeFrom, UserFrom
from core.app.entities.queue_entities import (
    AppQueueEvent,
    QueueAnnotationReplyEvent,
    QueueLLMChunkEvent,
    QueueMessageEndEvent,
)
from core.app.file_access import FileAccessControllerProtocol
from core.entities.provider_configuration import ProviderModelBundle
from core.errors.error import ProviderTokenNotInitError
from core.moderation.base import ModerationError
from graphon.file import File, FileTransferMethod, FileType, FileUploadConfig
from graphon.model_runtime.entities.llm_entities import LLMResult
from graphon.model_runtime.errors.invoke import InvokeBadRequestError
from models import Account, AppModelConfig
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentConfigVersionKind,
    AgentDebugConversation,
    AgentScope,
    AgentSource,
    AgentStatus,
    AgentWorkingResourceStatus,
    AgentWorkspace,
    AgentWorkspaceBinding,
    AgentWorkspaceOwnerType,
)
from models.agent_config_entities import AgentSoulConfig
from models.enums import AppStatus, ConversationFromSource
from models.enums import InvokeFrom as ConversationInvokeFrom
from models.model import App, AppMode, Conversation, Message, MessageAgentThought, MessageAnnotation
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.model_factories import make_account, make_app, make_conversation, make_message

"""Unit tests for AgentAppGenerator chat and finalization.

Mirrors the agent_chat generator tests: the collaborators (config manager,
model converter, queue manager, thread, response converter, the agent backend
client stack) are patched at the module level, while generate() builds its real
entity. The worker's flask-context manager is replaced with a no-op so the
thread body can run inline. Finalization cases exercise real config validation,
draft resolution, workspace storage and runner execution with local database
records and deterministic backend transport.
"""


MODULE = "core.app.apps.agent_app.app_generator"


class _TraceRecorder:
    def __init__(self) -> None:
        self.events: list[TraceEvent] = []

    def emit(self, event: TraceEvent) -> None:
        self.events.append(event)


def _trace_scope() -> TraceScope:
    return TraceScope(
        emitter=_TraceRecorder(),
        tenant_id="tenant",
        app_id="app1",
        user_id="user",
        correlation=TraceCorrelation(
            external_trace_id=None, session_id=None, parent_workflow_run_id=None, parent_node_execution_id=None
        ),
    )


def _offer_trace_scope(
    monkeypatch: pytest.MonkeyPatch,
    trace_scope: TraceScope,
    *,
    expected_extras: Mapping[str, object] | None = None,
) -> None:
    """Hand out the scope once, and only for the exact request of the default app and user."""
    offered = [trace_scope]
    expected = {"auto_generate_conversation_name": True} if expected_extras is None else expected_extras

    def create_trace_scope(
        *,
        tenant_id: str,
        app_id: str | None,
        app_tracing: str | None,
        user_id: str | None,
        extras: Mapping[str, object],
    ) -> TraceScope:
        assert (tenant_id, app_id, app_tracing, user_id) == ("tenant", "app1", None, "user")
        assert extras == expected
        return offered.pop()

    monkeypatch.setattr(module, "create_trace_scope", create_trace_scope)


def _app_generator_account(user_id: str = "user") -> Account:
    account = Account(name="User", email=f"{user_id}@example.com")
    account.id = user_id
    return account


def _app_generator_app(*, app_model_config_id: str | None = None) -> App:
    return App(
        id="app1",
        tenant_id="tenant",
        name="Agent App",
        description="",
        mode=AppMode.AGENT,
        app_model_config_id=app_model_config_id,
        status=AppStatus.NORMAL,
        enable_site=False,
        enable_api=False,
        api_rpm=0,
        api_rph=0,
    )


def _agent(*, agent_id: str = "agent1") -> Agent:
    return Agent(
        id=agent_id,
        tenant_id="tenant",
        name="Agent",
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        app_id="app1",
    )


def _app_generator_snapshot(*, snapshot_id: str = "snap1", agent_id: str = "agent1") -> AgentConfigSnapshot:
    return AgentConfigSnapshot(
        id=snapshot_id,
        tenant_id="tenant",
        agent_id=agent_id,
        version=1,
        config_snapshot=AgentSoulConfig(),
        home_snapshot_id="home-1",
    )


def _conversation(*, invoke_from: ConversationInvokeFrom = ConversationInvokeFrom.WEB_APP) -> Conversation:
    conversation = Conversation(
        id="conv",
        app_id="app1",
        mode=AppMode.AGENT,
        name="Conversation",
        invoke_from=invoke_from,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id="user",
        is_deleted=False,
    )
    conversation._inputs = {}
    return conversation


def _message(*, query: str = "query") -> Message:
    message = Message(
        id="msg",
        app_id="app1",
        conversation_id="conv",
        query=query,
        message={"role": "user", "content": query},
        answer="",
        message_unit_price=Decimal(0),
        answer_unit_price=Decimal(0),
        currency="USD",
        from_source=ConversationFromSource.CONSOLE,
        from_account_id="user",
    )
    message._inputs = {}
    return message


class _ThreadStub:
    def __init__(self) -> None:
        self.started = False

    def start(self) -> None:
        self.started = True


def _agent_app_config(*, tenant_id: str, app_id: str) -> AgentAppConfig:
    return AgentAppConfig(
        tenant_id=tenant_id,
        app_id=app_id,
        app_mode=AppMode.AGENT,
        app_model_config_from=EasyUIBasedAppModelConfigFrom.APP_LATEST_CONFIG,
        app_model_config_dict={},
        model=ModelConfigEntity(provider="openai", model="gpt-4o-mini", mode="chat"),
        prompt_template=PromptTemplateEntity(prompt_type=PromptTemplateEntity.PromptType.SIMPLE),
    )


def _wire_generate(
    generator: AgentAppGenerator,
    mocker: MockerFixture,
    *,
    expected_session: Session,
    expected_conversation: Conversation | None,
    check_entity: Callable[[AgentAppGenerateEntity], None],
) -> _ThreadStub:
    """Replace the collaborators of generate() and return the worker thread that it should start.

    Records exist only for the expected session and conversation objects and for an entity that passes the check.
    """

    def init_generate_records(
        application_generate_entity: AgentAppGenerateEntity,
        conversation: Conversation | None = None,
        *,
        session: Session,
    ) -> tuple[Conversation, Message]:
        assert conversation is expected_conversation
        assert session is expected_session
        check_entity(application_generate_entity)
        return _conversation(), _message()

    mocker.patch.object(generator, "_resolve_agent", return_value=(_agent(), "snap1", "snapshot", AgentSoulConfig()))
    mocker.patch.object(generator, "_prepare_user_inputs", return_value={"x": 1})
    mocker.patch.object(generator, "_init_generate_records", init_generate_records)
    mocker.patch.object(generator, "_handle_response", return_value="raw-response")
    mocker.patch(
        f"{MODULE}.AgentAppConfigManager.get_app_config",
        return_value=_agent_app_config(tenant_id="tenant", app_id="app1"),
    )
    mocker.patch(
        f"{MODULE}.ModelConfigConverter.convert",
        return_value=make_model_config(provider="openai", model="gpt-4o-mini", mode="chat"),
    )
    mocker.patch(f"{MODULE}.MessageBasedAppQueueManager", return_value=mocker.MagicMock())
    thread = _ThreadStub()

    def create_thread(*, target: Callable[..., None], kwargs: Mapping[str, object]) -> _ThreadStub:
        inspect.signature(target).bind(**kwargs)
        return thread

    mocker.patch(f"{MODULE}.threading.Thread", create_thread)
    mocker.patch(f"{MODULE}.AgentAppGenerateResponseConverter.convert", return_value={"result": "ok"})
    return thread


_CURRENT_SESSION: Session | None = None


def _session() -> Session:
    assert _CURRENT_SESSION is not None
    return _CURRENT_SESSION


class TestAppGeneratorCases:
    @staticmethod
    @pytest.fixture(autouse=True)
    def _bind_real_session(sqlite_session: Session) -> Generator[None]:
        global _CURRENT_SESSION
        _CURRENT_SESSION = sqlite_session
        yield
        _CURRENT_SESSION = None

    @staticmethod
    @pytest.fixture
    def generator(mocker: MockerFixture) -> AgentAppGenerator:
        gen = AgentAppGenerator()
        mocker.patch(f"{MODULE}.current_app", new=mocker.MagicMock(_get_current_object=mocker.MagicMock()))
        mocker.patch(f"{MODULE}.contextvars.copy_context", return_value="ctx")
        return gen

    class TestGenerateGuards:
        def test_rejects_blocking_mode(self, generator: AgentAppGenerator) -> None:
            with pytest.raises(AgentAppGeneratorError, match="only supports streaming"):
                generator.generate(
                    app_model=_app_generator_app(),
                    user=_app_generator_account("u"),
                    args={},
                    invoke_from=InvokeFrom.WEB_APP,
                    session=_session(),
                    streaming=False,
                )

        @pytest.mark.parametrize("query_args", [{}, {"query": "   "}], ids=["missing", "blank"])
        def test_rejects_missing_or_blank_query(self, generator: AgentAppGenerator, query_args: dict[str, str]) -> None:
            with pytest.raises(AgentAppGeneratorError, match="query is required"):
                generator.generate(
                    app_model=_app_generator_app(),
                    user=_app_generator_account("u"),
                    args={**query_args, "inputs": {}},
                    invoke_from=InvokeFrom.WEB_APP,
                    session=_session(),
                )

    class TestGenerateSuccess:
        def test_session_scope_config_version_id_preserves_draft_or_snapshot_id(self) -> None:
            assert (
                AgentAppGenerator._session_scope_config_version_id(
                    invoke_from=InvokeFrom.DEBUGGER, config_version_id="draft-1"
                )
                == "draft-1"
            )
            assert (
                AgentAppGenerator._session_scope_config_version_id(
                    invoke_from=InvokeFrom.WEB_APP, config_version_id="snapshot-1"
                )
                == "snapshot-1"
            )

        def test_generate_orchestrates_and_starts_worker(
            self, generator: AgentAppGenerator, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            trace_scope = _trace_scope()
            _offer_trace_scope(monkeypatch, trace_scope)
            config = AppModelConfig(app_id="app1")
            config.id = "config-1"
            session = _session()
            session.add(config)
            session.commit()
            app_model = _app_generator_app(app_model_config_id=config.id)
            file_upload_config = FileUploadConfig(number_limits=3)
            mocker.patch(f"{MODULE}.FileUploadConfigManager.convert", return_value=file_upload_config)
            parsed_file = File(
                file_id="file-1",
                file_type=FileType.IMAGE,
                transfer_method=FileTransferMethod.LOCAL_FILE,
                reference="upload-file-1",
                filename="earth.png",
                extension=".png",
                mime_type="image/png",
                size=12,
            )

            def build_from_mappings(
                *,
                mappings: Sequence[Mapping[str, str]],
                tenant_id: str,
                config: FileUploadConfig | None,
                access_controller: FileAccessControllerProtocol,
            ) -> list[File]:
                del access_controller
                assert mappings == [
                    {"type": "image", "transfer_method": "local_file", "url": "", "upload_file_id": "upload-file-1"}
                ]
                assert tenant_id == "tenant"
                assert config is file_upload_config
                return [parsed_file]

            mocker.patch(f"{MODULE}.file_factory.build_from_mappings", build_from_mappings)

            def check_entity(entity: AgentAppGenerateEntity) -> None:
                assert entity.inputs == {"x": 1}
                assert len(entity.files) == 1
                assert entity.files[0] is parsed_file
                assert entity.file_upload_config is file_upload_config
                assert "agent_runtime_exit_intent" not in entity.model_fields_set
                assert entity.trace_scope is trace_scope
                assert entity.extras == {"auto_generate_conversation_name": True}

            thread = _wire_generate(
                generator, mocker, expected_session=session, expected_conversation=None, check_entity=check_entity
            )
            file_mappings = [
                {
                    "type": "image",
                    "transfer_method": "local_file",
                    "url": "",
                    "upload_file_id": "upload-file-1",
                }
            ]

            result = generator.generate(
                app_model=app_model,
                user=_app_generator_account(),
                args={"query": "hello", "inputs": {"name": "world"}, "files": file_mappings},
                invoke_from=InvokeFrom.WEB_APP,
                session=session,
                streaming=True,
            )

            assert result == {"result": "ok"}
            assert thread.started is True
            assert session.get(AppModelConfig, "config-1") is config

        def test_generate_loads_existing_conversation(
            self, generator: AgentAppGenerator, mocker: MockerFixture
        ) -> None:
            conversation = _conversation()
            mocker.patch(f"{MODULE}.ConversationService.get_conversation", return_value=conversation)
            session = _session()

            def check_entity(entity: AgentAppGenerateEntity) -> None:
                assert entity.conversation_id == "conv"

            thread = _wire_generate(
                generator,
                mocker,
                expected_session=session,
                expected_conversation=conversation,
                check_entity=check_entity,
            )

            generator.generate(
                app_model=_app_generator_app(),
                user=_app_generator_account(),
                args={"query": "hi", "inputs": {}, "conversation_id": "conv"},
                invoke_from=InvokeFrom.WEB_APP,
                session=session,
                streaming=True,
            )

            assert thread.started is True

        def test_generate_propagates_trace_correlation_in_extras(
            self, generator: AgentAppGenerator, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            expected_extras: dict[str, object] = {
                "auto_generate_conversation_name": True,
                "external_trace_id": "trace-1",
                "trace_session_id": "session-1",
            }
            trace_scope = _trace_scope()
            _offer_trace_scope(monkeypatch, trace_scope, expected_extras=expected_extras)

            def check_entity(entity: AgentAppGenerateEntity) -> None:
                assert entity.extras == expected_extras
                assert entity.trace_scope is trace_scope

            thread = _wire_generate(
                generator, mocker, expected_session=_session(), expected_conversation=None, check_entity=check_entity
            )

            generator.generate(
                app_model=_app_generator_app(),
                user=_app_generator_account(),
                args={
                    "query": "hello",
                    "inputs": {},
                    "external_trace_id": "trace-1",
                    "trace_session_id": "session-1",
                },
                invoke_from=InvokeFrom.WEB_APP,
                session=_session(),
                streaming=True,
            )

            assert thread.started is True

    class TestGenerateWorker:
        @pytest.fixture(autouse=True)
        def patch_context(self, mocker: MockerFixture) -> None:
            @contextlib.contextmanager
            def ctx_manager[**P](*args: P.args, **kwargs: P.kwargs) -> Generator[None]:
                yield

            mocker.patch("libs.flask_utils.preserve_flask_contexts", ctx_manager)

        def _wire(
            self,
            generator: AgentAppGenerator,
            mocker: MockerFixture,
            *,
            run_side_effect: BaseException | None = None,
            handled: bool = False,
            guard_query: str = "query",
            real_guards: bool = False,
        ) -> tuple[MagicMock, list[Session]]:
            mocker.patch.object(generator, "_get_conversation", return_value=_conversation())
            mocker.patch.object(generator, "_get_message", return_value=_message())
            if not real_guards:
                mocker.patch.object(generator, "_run_input_guards", return_value=(handled, guard_query, None))
            resolved_agent = _agent(agent_id="a")
            resolved_config = _app_generator_snapshot(snapshot_id="s", agent_id="a")
            resolver_sessions: list[Session] = []

            def resolve_agent_by_id(
                *, tenant_id: str, agent_id: str, snapshot_id: str | None, session: Session
            ) -> tuple[Agent, AgentConfigSnapshot | AgentConfigDraft, AgentSoulConfig]:
                resolver_sessions.append(session)
                return resolved_agent, resolved_config, AgentSoulConfig()

            mocker.patch.object(generator, "_resolve_agent_by_id", side_effect=resolve_agent_by_id)
            session = _session()
            if session.get(App, "app1") is None:
                session.add(_app_generator_app())
                session.commit()
            mocker.patch(f"{MODULE}.DifyRunContext", return_value=mocker.MagicMock())
            mocker.patch(f"{MODULE}.AgentAppRuntimeRequestBuilder", return_value=mocker.MagicMock())
            mocker.patch(f"{MODULE}.create_agent_backend_run_client", return_value=mocker.MagicMock())
            mocker.patch(f"{MODULE}.AgentBackendRunEventAdapter", return_value=mocker.MagicMock())
            mocker.patch(f"{MODULE}.AgentAppWorkspaceStore", return_value=mocker.MagicMock())
            runner = mocker.MagicMock()
            if run_side_effect is not None:
                runner.run.side_effect = run_side_effect
            mocker.patch(f"{MODULE}.AgentAppRunner", return_value=runner)
            return runner, resolver_sessions

        def _call(
            self,
            generator: AgentAppGenerator,
            mocker: MockerFixture,
            queue_manager: AppQueueManager,
            *,
            query: str = "query",
            session_scope_config_version_id: str | None = "s",
            files: Sequence[File | MagicMock] = (),
            file_upload_config: FileUploadConfig | None = None,
        ) -> None:
            application_generate_entity = mocker.MagicMock(
                app_config=SimpleNamespace(app_id="app1", tenant_id="tenant"),
                agent_id="a",
                agent_config_snapshot_id="s",
                agent_session_scope_config_version_id=session_scope_config_version_id,
                model_conf=mocker.MagicMock(model="m"),
                query=query,
                files=files,
                file_upload_config=file_upload_config,
            )
            application_generate_entity.task_id = "task-1"
            generator._generate_worker(
                flask_app=mocker.MagicMock(),
                context=mocker.MagicMock(),
                application_generate_entity=application_generate_entity,
                queue_manager=queue_manager,
                conversation_id="conv",
                message_id="msg",
                user_from=UserFrom.END_USER,
                session_cleanup=_session().close,
            )

        def test_happy_path_runs_backend(self, generator: AgentAppGenerator, mocker: MockerFixture) -> None:
            runner, resolver_sessions = self._wire(generator, mocker)
            queue_manager = mocker.MagicMock()
            self._call(generator, mocker, queue_manager)
            assert resolver_sessions[0].get_bind() is not None
            assert runner.run.call_args.kwargs["home_snapshot_id"] == "home-1"
            assert "home_snapshot_ref" not in runner.run.call_args.kwargs

        @pytest.mark.parametrize("overridden", [False, True])
        def test_worker_passes_moderated_inputs_to_runner(
            self,
            generator: AgentAppGenerator,
            mocker: MockerFixture,
            monkeypatch: pytest.MonkeyPatch,
            overridden: bool,
        ) -> None:
            runner, _ = self._wire(generator, mocker, real_guards=True)
            entity = _make_entity("query")
            entity.app_config.app_id = "app1"
            entity.inputs = {"name": "original"}
            expected = {"name": "[redacted]"} if overridden else {"name": "original"}
            calls = _patch_moderation(monkeypatch, returns=(overridden, expected, "query"))
            _patch_annotation(monkeypatch)

            generator._generate_worker(
                flask_app=Flask(__name__),
                context=contextvars.copy_context(),
                application_generate_entity=entity,
                queue_manager=_FakeQueueManager(),
                conversation_id="conv",
                message_id="msg",
                user_from=UserFrom.END_USER,
                session_cleanup=_session().close,
            )

            assert calls[0]["inputs"] == {"name": "original"}
            runner.run.assert_called_once()
            assert runner.run.call_args.kwargs["inputs"] == expected

        def test_worker_passes_session_scope_config_version_to_runner(
            self, generator: AgentAppGenerator, mocker: MockerFixture
        ) -> None:
            runner, _ = self._wire(generator, mocker)
            queue_manager = mocker.MagicMock()

            self._call(generator, mocker, queue_manager, session_scope_config_version_id=None)

            assert runner.run.call_args.kwargs["agent_config_snapshot_id"] == "s"
            assert runner.run.call_args.kwargs["session_scope_snapshot_id"] is None

        def test_worker_forwards_agent_difyctl_pat_encrypted_to_runner(
            self, generator: AgentAppGenerator, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            runner, _ = self._wire(generator, mocker)
            agent_with_pat = _agent(agent_id="a")
            agent_with_pat.difyctl_pat_encrypted = "enc:worker-pat"
            resolved_config = _app_generator_snapshot(snapshot_id="s", agent_id="a")
            monkeypatch.setattr(
                generator,
                "_resolve_agent_by_id",
                lambda *_args, **_kwargs: (agent_with_pat, resolved_config, AgentSoulConfig()),
            )
            queue_manager = _FakeQueueManager()

            self._call(generator, mocker, queue_manager)

            runner.run.assert_called_once()
            assert runner.run.call_args.kwargs["difyctl_pat_encrypted"] == "enc:worker-pat"

        def test_worker_passes_files_to_backend_runner_without_rewriting_query(
            self, generator: AgentAppGenerator, mocker: MockerFixture
        ) -> None:
            runner, _ = self._wire(generator, mocker, guard_query="你看得见这张图片吗")
            queue_manager = mocker.MagicMock()
            files = [mocker.MagicMock(), mocker.MagicMock()]

            self._call(
                generator,
                mocker,
                queue_manager,
                query="你看得见这张图片吗",
                files=files,
            )

            assert runner.run.call_args.kwargs["query"] == "你看得见这张图片吗"
            assert runner.run.call_args.kwargs["files"] == files
            assert runner.run.call_args.kwargs["image_detail_config"] is None

        def test_input_guard_short_circuit_skips_backend(
            self, generator: AgentAppGenerator, mocker: MockerFixture
        ) -> None:
            runner, _ = self._wire(generator, mocker, handled=True)
            queue_manager = mocker.MagicMock()
            self._call(generator, mocker, queue_manager)
            runner.run.assert_not_called()

        def test_annotation_reply_publishes_after_guard_transaction_commits(
            self, generator: AgentAppGenerator, mocker: MockerFixture
        ) -> None:
            runner, _ = self._wire(generator, mocker, handled=True)
            annotation_reply = MessageAnnotation(
                app_id="app1",
                question="query",
                content="annotated answer",
                account_id="user",
            )
            input_guards = generator._run_input_guards
            assert isinstance(input_guards, MagicMock)
            input_guards.return_value = (True, "query", annotation_reply)
            events: list[str] = []
            queue_manager = mocker.MagicMock()

            def record_commit(_session: Session) -> None:
                events.append("commit")

            def publish(event: AppQueueEvent, _pub_from: PublishFrom) -> None:
                if isinstance(event, QueueAnnotationReplyEvent):
                    events.append("publish")

            queue_manager.publish.side_effect = publish

            event.listen(type(_session()), "after_commit", record_commit)
            try:
                self._call(generator, mocker, queue_manager)
            finally:
                event.remove(type(_session()), "after_commit", record_commit)

            assert events == ["commit", "publish"]
            runner.run.assert_not_called()

        def test_generate_task_stopped_is_swallowed(
            self, generator: AgentAppGenerator, mocker: MockerFixture, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            self._wire(generator, mocker, run_side_effect=GenerateTaskStoppedError())

            # A locally stopped consumer does not prove runtime cancellation. The
            # runner must hand off the typed terminal it actually observed.
            def application_tracing_hooks() -> None:
                raise AssertionError("stop intent must not invent a tracing terminal")

            monkeypatch.setattr(module, "application_tracing_hooks", application_tracing_hooks)
            queue_manager = mocker.MagicMock()
            self._call(generator, mocker, queue_manager)
            queue_manager.publish_error.assert_not_called()

        @pytest.mark.parametrize("failure", ["unexpected", "backend", "invoke"])
        def test_unexpected_error_is_published(
            self, generator: AgentAppGenerator, mocker: MockerFixture, caplog: pytest.LogCaptureFixture, failure: str
        ) -> None:
            backend_error = AgentBackendRunFailedError("run-1", {}, reason="CredentialsValidateFailedError")
            error: Exception = ValueError("boom")
            expected_reason = "None"
            if failure == "backend":
                error = backend_error
                expected_reason = "CredentialsValidateFailedError"
            elif failure == "invoke":
                error = InvokeBadRequestError()
                error.__cause__ = backend_error
                expected_reason = "CredentialsValidateFailedError"
            self._wire(generator, mocker, run_side_effect=error)
            queue_manager = mocker.MagicMock()
            self._call(generator, mocker, queue_manager)
            queue_manager.publish_error.assert_called_once()
            assert queue_manager.publish_error.call_args.args[0] is error
            record = next(record for record in caplog.records if "Unknown Error in Agent App" in record.message)
            for field in ("agent_id=a", "app_id=app1", "conversation_id=conv", "message_id=msg", "task_id=task-1"):
                assert field in record.message
            assert f"agent_run_id={'run-1' if failure != 'unexpected' else 'None'}" in record.message
            assert f"agent_run_reason={expected_reason}" in record.message
            assert record.exc_info
            assert record.exc_info[1] is error


"""Unit tests for AgentAppGenerator._run_input_guards.

The guards apply content moderation + annotation reply before the Agent backend
call, mirroring the EasyUI chat runners. They can short-circuit the turn (a
blocked/preset moderation answer or a matched annotation) and publish a direct
answer, or pass through a possibly moderation-sanitized query.
"""


class _FakeQueueManager(AppQueueManager):
    def __init__(self) -> None:
        self.events: list[AppQueueEvent] = []

    @override
    def publish(self, event: AppQueueEvent, pub_from: PublishFrom) -> None:
        _ = pub_from
        self.events.append(event)

    @override
    def _publish(self, event: AppQueueEvent, pub_from: PublishFrom) -> None:
        _ = pub_from
        self.events.append(event)


def _make_entity(query: str) -> AgentAppGenerateEntity:
    return AgentAppGenerateEntity(
        task_id="task-1",
        app_config=_agent_app_config(tenant_id="tenant-1", app_id="app-1"),
        model_conf=make_model_config(provider="openai", model="gpt-4o-mini", mode="chat"),
        inputs={},
        files=[],
        query=query,
        user_id="user-1",
        stream=True,
        invoke_from=InvokeFrom.WEB_APP,
        trace_scope=TraceScope(
            emitter=_TraceRecorder(),
            tenant_id="tenant-1",
            app_id="app-1",
            user_id="user-1",
            correlation=TraceCorrelation(
                external_trace_id=None, session_id=None, parent_workflow_run_id=None, parent_node_execution_id=None
            ),
        ),
        agent_id="agent-1",
        agent_config_snapshot_id="snapshot-1",
    )


def _input_guards_app() -> App:
    return make_app(name="Agent App", mode=AppMode.AGENT_CHAT, icon_type=None)


def _input_guards_message() -> Message:
    return make_message(message_id="msg-1")


def _patch_moderation(
    monkeypatch: pytest.MonkeyPatch,
    *,
    returns: tuple[bool, Mapping[str, Any], str] | None = None,
    raises: Exception | None = None,
) -> list[Mapping[str, Any]]:
    calls: list[Mapping[str, Any]] = []

    class _FakeModeration:
        def check(self, **kwargs: Any) -> tuple[bool, Mapping[str, Any], str]:
            calls.append(kwargs)
            if raises is not None:
                raise raises
            if returns is None:
                return False, kwargs["inputs"], kwargs["query"]
            return returns

    monkeypatch.setattr(input_moderation_mod, "InputModeration", _FakeModeration)
    return calls


def _patch_annotation(monkeypatch: pytest.MonkeyPatch, *, reply: MessageAnnotation | None = None) -> None:
    class _FakeAnnotation:
        def query(self, **kwargs: Any) -> MessageAnnotation | None:
            return reply

    monkeypatch.setattr(annotation_mod, "AnnotationReplyFeature", _FakeAnnotation)


def _run_input_guards(
    session: Session, entity: AgentAppGenerateEntity, queue_manager: _FakeQueueManager
) -> tuple[bool, str, MessageAnnotation | None]:
    return AgentAppGenerator()._run_input_guards(
        session=session,
        application_generate_entity=entity,
        app_model=_input_guards_app(),
        message=_input_guards_message(),
        queue_manager=queue_manager,
    )


def _answer_text(events: list[Any]) -> str:
    end = next(e for e in events if isinstance(e, QueueMessageEndEvent))
    llm_result = end.llm_result
    assert isinstance(llm_result, LLMResult)
    content = llm_result.message.content
    assert isinstance(content, str)
    return content


def _saved_user_query(events: list[Any]) -> str:
    end = next(e for e in events if isinstance(e, QueueMessageEndEvent))
    llm_result = end.llm_result
    assert isinstance(llm_result, LLMResult)
    prompt_messages = llm_result.prompt_messages
    assert len(prompt_messages) == 1
    content = prompt_messages[0].content
    assert isinstance(content, str)
    return content


class TestInputGuardsCases:
    class TestRunInputGuards:
        def test_no_guards_passes_through(self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
            moderation_calls = _patch_moderation(monkeypatch, returns=(False, {}, "hello"))
            _patch_annotation(monkeypatch, reply=None)
            qm = _FakeQueueManager()
            entity = _make_entity("hello")

            handled, query, annotation_reply = _run_input_guards(sqlite_session, entity, qm)

            assert handled is False
            assert query == "hello"
            assert annotation_reply is None
            assert qm.events == []
            assert len(moderation_calls) == 1
            assert moderation_calls[0]["message_id"] == "msg-1"
            assert moderation_calls[0]["trace_scope"] is entity.trace_scope

        def test_moderation_override_sanitizes_query(
            self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
        ) -> None:
            _patch_moderation(monkeypatch, returns=(True, {}, "[redacted]"))
            _patch_annotation(monkeypatch, reply=None)
            qm = _FakeQueueManager()

            handled, query, annotation_reply = _run_input_guards(sqlite_session, _make_entity("leak my secret"), qm)

            assert handled is False
            assert query == "[redacted]"
            assert annotation_reply is None
            assert qm.events == []

        def test_moderation_block_short_circuits(
            self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
        ) -> None:
            _patch_moderation(monkeypatch, raises=ModerationError("blocked preset answer"))
            _patch_annotation(monkeypatch, reply=None)
            qm = _FakeQueueManager()

            handled, _, annotation_reply = _run_input_guards(sqlite_session, _make_entity("forbidden"), qm)

            assert handled is True
            assert annotation_reply is None
            assert any(isinstance(e, QueueLLMChunkEvent) for e in qm.events)
            assert _answer_text(qm.events) == "blocked preset answer"
            assert _saved_user_query(qm.events) == "forbidden"

        def test_annotation_hit_short_circuits(self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
            _patch_moderation(monkeypatch, returns=(False, {}, "what is your name"))
            annotation = MessageAnnotation(
                app_id="app-1",
                question="what is your name",
                content="I am the annotated Iris.",
                account_id="account-1",
            )
            annotation.id = "anno-1"
            _patch_annotation(monkeypatch, reply=annotation)
            qm = _FakeQueueManager()

            handled, _, annotation_reply = _run_input_guards(sqlite_session, _make_entity("what is your name"), qm)

            assert handled is True
            assert annotation_reply is not None
            assert annotation_reply.id == "anno-1"
            assert qm.events == []


"""Unit tests for AgentAppGenerator agent/snapshot resolution.

Covers the DB-backed resolution helpers (the bound roster Agent + its published
Agent Soul snapshot) including every not-found error path, using persisted rows
in the shared SQLite test database.
"""


_SOUL_DICT = {
    "model": {
        "plugin_id": "langgenius/openai",
        "model_provider": "langgenius/openai/openai",
        "model": "gpt-4o-mini",
    },
    "prompt": {"system_prompt": "You are Iris."},
}


def _resolve_agent_agent(
    *,
    agent_id: str = "agent-1",
    scope: AgentScope = AgentScope.ROSTER,
    source: AgentSource = AgentSource.AGENT_APP,
    active_snapshot_id: str | None = "snap-1",
    published: bool = True,
) -> Agent:
    return Agent(
        id=agent_id,
        tenant_id="t1",
        name=f"Agent {agent_id}",
        scope=scope,
        source=source,
        app_id="app-1" if scope == AgentScope.ROSTER else None,
        backing_app_id="app-1" if scope == AgentScope.WORKFLOW_ONLY else None,
        active_config_snapshot_id=active_snapshot_id,
        active_config_has_model=True,
        active_config_is_published=published,
        created_by="creator-1",
        updated_by="updater-1",
    )


def _resolve_agent_snapshot(
    *, snapshot_id: str = "snap-1", agent_id: str = "agent-1", home_snapshot_id: str = "home-1"
) -> AgentConfigSnapshot:
    return AgentConfigSnapshot(
        id=snapshot_id,
        tenant_id="t1",
        agent_id=agent_id,
        version=1,
        config_snapshot=AgentSoulConfig.model_validate(_SOUL_DICT),
        home_snapshot_id=home_snapshot_id,
        created_by="creator-1",
    )


def _resolve_agent_app() -> App:
    return make_app(
        tenant_id="t1",
        name="Agent App",
        mode=AppMode.AGENT_CHAT,
        icon_type=None,
        enable_site=False,
        enable_api=False,
    )


def _resolve_agent_account() -> Account:
    return make_account(account_id="user-1", name="Agent User", email="agent-user@example.com")


def _resolve_agent_conversation(*, binding_id: str) -> Conversation:
    return make_conversation(agent_workspace_binding_id=binding_id)


def _binding(
    *,
    home_snapshot_id: str = "home-1",
    version_id: str = "snap-1",
    version_kind: AgentConfigVersionKind = AgentConfigVersionKind.SNAPSHOT,
) -> AgentWorkspaceBinding:
    return AgentWorkspaceBinding(
        id="binding-1",
        tenant_id="t1",
        app_id="app-1",
        workspace_id="workspace-1",
        agent_id="agent-1",
        base_home_snapshot_id=home_snapshot_id,
        agent_config_version_id=version_id,
        agent_config_version_kind=version_kind,
        backend_binding_ref="backend-binding-1",
        status=AgentWorkingResourceStatus.ACTIVE,
    )


def _binding_workspace(binding: AgentWorkspaceBinding, conversation: Conversation) -> AgentWorkspace:
    """Build the active Workspace owning the conversation's binding."""
    return AgentWorkspace(
        id=binding.workspace_id,
        tenant_id=binding.tenant_id,
        app_id=binding.app_id,
        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
        owner_id=conversation.id,
        owner_scope_key="root",
        backend_workspace_ref="backend-workspace-1",
    )


def _resolve_agent(
    session: Session, *, invoke_from: InvokeFrom = InvokeFrom.WEB_APP, conversation: Conversation | None = None
) -> tuple[Agent, str, str, AgentSoulConfig]:
    return AgentAppGenerator()._resolve_agent(
        _resolve_agent_app(),
        invoke_from=invoke_from,
        draft_type=None,
        user=_resolve_agent_account(),
        session=session,
        conversation=conversation,
    )


def _draft(
    *,
    draft_id: str,
    soul: AgentSoulConfig,
    draft_type: AgentConfigDraftType = AgentConfigDraftType.DRAFT,
    account_id: str | None = None,
    draft_owner_key: str = "",
    base_snapshot_id: str = "snap-1",
    home_snapshot_id: str = "home-1",
) -> AgentConfigDraft:
    return AgentConfigDraft(
        id=draft_id,
        tenant_id="t1",
        agent_id="agent-1",
        draft_type=draft_type,
        account_id=account_id,
        draft_owner_key=draft_owner_key,
        base_snapshot_id=base_snapshot_id,
        home_snapshot_id=home_snapshot_id,
        config_snapshot=soul,
    )


def _persist(session: Session, *models: object) -> None:
    session.add_all(models)
    session.commit()


class TestResolveAgentCases:
    class TestResolveAgentById:
        def test_success_returns_agent_snapshot_soul(self, sqlite_session: Session) -> None:
            agent = _resolve_agent_agent()
            snapshot = _resolve_agent_snapshot()
            _persist(sqlite_session, agent, snapshot)

            resolved_agent, resolved_snapshot, soul = AgentAppGenerator._resolve_agent_by_id(
                tenant_id="t1", agent_id="agent-1", snapshot_id="snap-1", session=sqlite_session
            )

            assert resolved_agent is agent
            assert resolved_snapshot is snapshot
            assert soul.prompt.system_prompt == "You are Iris."
            assert soul.model is not None
            assert soul.model.model == "gpt-4o-mini"

        def test_agent_missing_raises(self, sqlite_session: Session) -> None:
            with pytest.raises(AgentAppGeneratorError, match="Agent not found"):
                AgentAppGenerator._resolve_agent_by_id(
                    tenant_id="t1", agent_id="x", snapshot_id="snap-1", session=sqlite_session
                )

        def test_no_published_version_raises(self, sqlite_session: Session) -> None:
            _persist(sqlite_session, _resolve_agent_agent(active_snapshot_id=None))
            with pytest.raises(AgentAppGeneratorError, match="no published version"):
                AgentAppGenerator._resolve_agent_by_id(
                    tenant_id="t1", agent_id="agent-1", snapshot_id=None, session=sqlite_session
                )

        def test_snapshot_missing_raises(self, sqlite_session: Session) -> None:
            _persist(sqlite_session, _resolve_agent_agent())
            with pytest.raises(AgentAppGeneratorError, match="published version not found"):
                AgentAppGenerator._resolve_agent_by_id(
                    tenant_id="t1",
                    agent_id="agent-1",
                    snapshot_id="snap-1",
                    session=sqlite_session,
                )

    class TestResolveDebugDraft:
        def test_missing_shared_draft_is_created_with_supplied_session(self, sqlite_session: Session) -> None:
            agent = _resolve_agent_agent()
            _persist(sqlite_session, agent, _resolve_agent_snapshot())
            flush_count = 0

            def _record_flush(_session: Session, _context: object) -> None:
                nonlocal flush_count
                flush_count += 1

            event.listen(sqlite_session, "after_flush", _record_flush)

            draft = AgentAppGenerator._resolve_debug_draft(
                tenant_id="t1",
                agent=agent,
                draft_type=None,
                draft_id=None,
                account_id=None,
                session=sqlite_session,
            )

            assert draft.draft_type == AgentConfigDraftType.DRAFT
            assert draft.base_snapshot_id == "snap-1"
            assert sqlite_session.scalar(select(AgentConfigDraft).where(AgentConfigDraft.id == draft.id)) is draft
            assert flush_count == 1

        def test_stale_workflow_only_shared_draft_is_rebased_to_active_snapshot(self, sqlite_session: Session) -> None:
            agent = _resolve_agent_agent(scope=AgentScope.WORKFLOW_ONLY, active_snapshot_id="snap-2")
            draft = _draft(
                draft_id="draft-1",
                soul=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "old"}}),
            )
            active_snapshot = AgentConfigSnapshot(
                id="snap-2",
                tenant_id="t1",
                agent_id="agent-1",
                version=2,
                config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "new"}}),
                home_snapshot_id="home-2",
                created_by="creator-1",
            )
            _persist(sqlite_session, agent, draft, active_snapshot)
            flush_count = 0

            def _record_flush(_session: Session, _context: object) -> None:
                nonlocal flush_count
                flush_count += 1

            event.listen(sqlite_session, "after_flush", _record_flush)

            resolved = AgentAppGenerator._resolve_debug_draft(
                tenant_id="t1",
                agent=agent,
                draft_type=None,
                account_id=None,
                session=sqlite_session,
            )

            assert resolved is draft
            assert resolved.id == "draft-1"
            assert resolved.base_snapshot_id == "snap-2"
            assert resolved.home_snapshot_id == "home-2"
            assert resolved.config_snapshot_dict["prompt"]["system_prompt"] == "new"
            assert flush_count == 1

        def test_build_draft_is_not_rebased_to_active_snapshot(self, sqlite_session: Session) -> None:
            agent = _resolve_agent_agent(scope=AgentScope.WORKFLOW_ONLY, active_snapshot_id="snap-2")
            draft = _draft(
                draft_id="build-draft-1",
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id="account-1",
                draft_owner_key="account-1",
                home_snapshot_id="home-build",
                soul=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "build edit"}}),
            )
            _persist(sqlite_session, agent, draft)

            resolved = AgentAppGenerator._resolve_debug_draft(
                tenant_id="t1",
                agent=agent,
                draft_type=AgentConfigDraftType.DEBUG_BUILD.value,
                account_id="account-1",
                session=sqlite_session,
            )

            assert resolved is draft
            assert resolved.base_snapshot_id == "snap-1"
            assert resolved.config_snapshot_dict["prompt"]["system_prompt"] == "build edit"
            assert not sqlite_session.dirty

        def test_build_draft_uses_exact_draft_id(self, sqlite_session: Session) -> None:
            agent = _resolve_agent_agent(scope=AgentScope.WORKFLOW_ONLY, active_snapshot_id="snap-2")
            draft = _draft(
                draft_id="exact-build-draft",
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id="account-1",
                draft_owner_key="account-1",
                home_snapshot_id="home-build",
                soul=AgentSoulConfig(),
            )
            newer_decoy = _draft(
                draft_id="newer-build-draft",
                draft_type=AgentConfigDraftType.DEBUG_BUILD,
                account_id="account-1",
                draft_owner_key="account-1-decoy",
                base_snapshot_id="snap-2",
                home_snapshot_id="home-decoy",
                soul=AgentSoulConfig(prompt={"system_prompt": "decoy"}),
            )
            _persist(sqlite_session, agent, draft, newer_decoy)

            resolved = AgentAppGenerator._resolve_debug_draft(
                tenant_id="t1",
                agent=agent,
                draft_type=AgentConfigDraftType.DEBUG_BUILD.value,
                draft_id="exact-build-draft",
                account_id="account-1",
                session=sqlite_session,
            )

            assert resolved is draft
            assert resolved.id == "exact-build-draft"

    class TestResolveAgent:
        @pytest.fixture(autouse=True)
        def _publish_visibility(self, monkeypatch: pytest.MonkeyPatch) -> None:
            def is_publish_visible(*, agent: Agent, **_kwargs: object) -> bool:
                return agent.active_config_is_published

            monkeypatch.setattr(
                app_generator,
                "agent_has_workflow_callable_active_snapshot",
                is_publish_visible,
            )

        def test_success_chains_to_resolve_by_id(self, sqlite_session: Session) -> None:
            bound_agent = _resolve_agent_agent()
            snapshot = _resolve_agent_snapshot()
            _persist(sqlite_session, bound_agent, snapshot)

            agent, config_id, config_version_kind, soul = _resolve_agent(sqlite_session)

            assert agent is bound_agent
            assert config_id == snapshot.id
            assert config_version_kind == "snapshot"
            assert soul.model is not None

        def test_unpublished_draft_still_resolves_active_snapshot(
            self, monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
        ) -> None:
            bound_agent = _resolve_agent_agent(published=False)
            snapshot = _resolve_agent_snapshot()
            _persist(sqlite_session, bound_agent, snapshot)
            monkeypatch.setattr(app_generator, "agent_has_workflow_callable_active_snapshot", lambda **_kwargs: True)

            agent, config_id, config_version_kind, soul = _resolve_agent(sqlite_session)

            assert agent is bound_agent
            assert config_id == snapshot.id
            assert config_version_kind == "snapshot"
            assert soul.prompt.system_prompt == "You are Iris."

        def test_existing_conversation_resolves_binding_snapshot_instead_of_latest_active_snapshot(
            self, sqlite_session: Session
        ) -> None:
            """Continue a conversation on its pinned generation after a new publication."""
            bound_agent = _resolve_agent_agent(active_snapshot_id="snap-2")
            pinned_snapshot = _resolve_agent_snapshot()
            active_snapshot = _resolve_agent_snapshot(snapshot_id="snap-2")
            active_snapshot.version = 2
            conversation = _resolve_agent_conversation(binding_id="binding-1")
            binding = _binding()
            workspace = _binding_workspace(binding, conversation)
            _persist(sqlite_session, bound_agent, pinned_snapshot, active_snapshot, workspace, binding)

            _, config_id, config_version_kind, soul = _resolve_agent(sqlite_session, conversation=conversation)

            assert config_id == "snap-1"
            assert config_version_kind == "snapshot"
            assert soul.prompt.system_prompt == "You are Iris."

        def test_existing_conversation_rejects_unavailable_binding(self, sqlite_session: Session) -> None:
            """An unavailable binding still blocks resume when an active snapshot exists."""
            bound_agent = _resolve_agent_agent(active_snapshot_id="snap-active")
            active_snapshot = _resolve_agent_snapshot(snapshot_id="snap-active")
            _persist(sqlite_session, bound_agent, active_snapshot)
            conversation = _resolve_agent_conversation(binding_id="binding-missing")

            with pytest.raises(AgentAppGeneratorError, match="Conversation participant Binding is unavailable"):
                _resolve_agent(sqlite_session, conversation=conversation)

        @pytest.mark.parametrize(
            ("binding_home_id", "binding_version_kind", "snapshot_home_id"),
            [
                ("home-binding", AgentConfigVersionKind.SNAPSHOT, "home-other"),
                ("home-pinned", AgentConfigVersionKind.DRAFT, "home-pinned"),
            ],
        )
        def test_existing_conversation_generation_mismatch_does_not_fallback_to_active_snapshot(
            self,
            sqlite_session: Session,
            binding_home_id: str,
            binding_version_kind: AgentConfigVersionKind,
            snapshot_home_id: str,
        ) -> None:
            """Reject a pinned Home or version-kind mismatch before resuming the conversation."""
            bound_agent = _resolve_agent_agent(active_snapshot_id="snap-active")
            conversation = _resolve_agent_conversation(binding_id="binding-1")
            binding = _binding(
                home_snapshot_id=binding_home_id,
                version_id="snap-pinned",
                version_kind=binding_version_kind,
            )
            pinned_snapshot = _resolve_agent_snapshot(snapshot_id="snap-pinned", home_snapshot_id=snapshot_home_id)
            active_snapshot = _resolve_agent_snapshot(snapshot_id="snap-active")
            active_snapshot.version = 2
            workspace = _binding_workspace(binding, conversation)
            _persist(sqlite_session, bound_agent, pinned_snapshot, active_snapshot, workspace, binding)

            with pytest.raises(AgentWorkspaceBindingGenerationMismatchError):
                _resolve_agent(sqlite_session, conversation=conversation)

        @pytest.mark.parametrize(
            ("source", "active_snapshot_id"),
            [
                (AgentSource.IMPORTED, "snap-1"),
                (AgentSource.AGENT_APP, "snap-1"),
                (AgentSource.AGENT_APP, None),
            ],
            ids=["imported", "agent-app", "no-active-snapshot"],
        )
        def test_unpublished_agent_is_not_available_to_public_runtime(
            self, sqlite_session: Session, source: AgentSource, active_snapshot_id: str | None
        ) -> None:
            _persist(
                sqlite_session,
                _resolve_agent_agent(source=source, active_snapshot_id=active_snapshot_id, published=False),
            )

            with pytest.raises(AgentAppNotPublishedError, match="not been published"):
                _resolve_agent(sqlite_session)

        def test_unpublished_imported_agent_remains_available_to_debugger(self, sqlite_session: Session) -> None:
            bound_agent = _resolve_agent_agent(source=AgentSource.IMPORTED, published=False)
            draft = _draft(draft_id="draft-1", soul=AgentSoulConfig.model_validate(_SOUL_DICT))
            _persist(sqlite_session, bound_agent, draft)

            agent, config_id, config_version_kind, soul = _resolve_agent(
                sqlite_session, invoke_from=InvokeFrom.DEBUGGER
            )

            assert agent is bound_agent
            assert config_id == draft.id
            assert config_version_kind == "draft"
            assert soul.prompt.system_prompt == "You are Iris."

        def test_unbound_app_raises(self, sqlite_session: Session) -> None:
            with pytest.raises(AgentAppGeneratorError, match="has no bound Agent"):
                _resolve_agent(sqlite_session)


@pytest.fixture
def finalization_records(sqlite_session: Session) -> tuple[App, Account, AgentConfigDraft]:
    app_model, user = _app_generator_app(), _app_generator_account()
    soul = AgentSoulConfig.model_validate(
        {
            "model": {
                "plugin_id": "langgenius/openai",
                "model_provider": "langgenius/openai/openai",
                "model": "gpt-4o-mini",
            },
        }
    )
    draft = AgentConfigDraft(
        id="build-1",
        tenant_id="tenant",
        agent_id="agent1",
        draft_type=AgentConfigDraftType.DEBUG_BUILD,
        account_id=user.id,
        draft_owner_key=user.id,
        home_snapshot_id="home-1",
        config_snapshot=soul,
        agent_workspace_binding_id="binding-1",
    )
    workspace = AgentWorkspace(
        id="workspace-1",
        tenant_id="tenant",
        app_id="app1",
        owner_type=AgentWorkspaceOwnerType.BUILD_DRAFT,
        owner_id=draft.id,
        owner_scope_key="root",
        backend_workspace_ref="backend-workspace-1",
    )
    binding = AgentWorkspaceBinding(
        id="binding-1",
        tenant_id="tenant",
        app_id="app1",
        workspace_id=workspace.id,
        agent_id="agent1",
        agent_config_version_id=draft.id,
        agent_config_version_kind=AgentConfigVersionKind.BUILD_DRAFT,
        base_home_snapshot_id=draft.home_snapshot_id,
        backend_binding_ref="backend-binding-1",
        session_snapshot=SessionSnapshot().model_dump_json(),
    )
    sqlite_session.add_all([app_model, _agent(), draft, workspace, binding])
    sqlite_session.commit()
    return app_model, user, draft


def test_finalization_commits_mapping_and_retries_without_creating_chat_state(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    finalization_model_bundle: ProviderModelBundle,
    finalization_records: tuple[App, Account, AgentConfigDraft],
) -> None:
    """Preserve existing history across finalization and retry without input guards or chat writes."""
    app_model, user, draft = finalization_records
    editor_id = user.id
    assert draft.account_id == editor_id
    history = SessionSnapshot(
        layers={
            "history": HistoryState(
                messages=[ModelRequest(parts=[UserPromptPart(content="Preserve this Build chat context.")])]
            ).model_dump(mode="json")
        }
    )
    agent = sqlite_session.get(Agent, "agent1")
    assert agent is not None
    agent.difyctl_pat_encrypted = "enc:unused-pat"
    binding = sqlite_session.get(AgentWorkspaceBinding, "binding-1")
    assert binding is not None
    binding.session_snapshot = history.model_dump_json()
    # An unrelated editor's newer draft must not become this account's runtime.
    sqlite_session.add(
        AgentConfigDraft(
            id="other-build",
            tenant_id="tenant",
            agent_id="agent1",
            draft_type=AgentConfigDraftType.DEBUG_BUILD,
            account_id="other-user",
            draft_owner_key="other-user",
            config_snapshot=AgentSoulConfig(),
        )
    )
    mapping = AgentDebugConversation(
        tenant_id="tenant",
        agent_id="agent1",
        app_id="app1",
        account_id=editor_id,
        draft_type=AgentConfigDraftType.DEBUG_BUILD,
        conversation_id="conv",
    )
    sqlite_session.add(mapping)
    sqlite_session.expire_on_commit = True

    class ObservingClient(FakeAgentBackendRunClient):
        @override
        def create_run(self, request: CreateRunRequest, *, timeout_seconds: float | None = None) -> CreateRunResponse:
            assert not sqlite_session.in_transaction()
            with sqlite_session_factory() as observer:
                assert observer.scalar(select(AgentDebugConversation.conversation_id)) == "conv"
            return super().create_run(request, timeout_seconds=timeout_seconds)

    client = ObservingClient()
    monkeypatch.setattr(module, "create_agent_backend_run_client", lambda **_kwargs: client)

    def reject_input_guard(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Internal finalization invoked input moderation or annotation lookup")

    def reject_pat_decrypt(*_args: object, **_kwargs: object) -> str:
        pytest.fail("Internal finalization must not decrypt Agent difyctl PAT")

    monkeypatch.setattr(input_moderation_mod.InputModeration, "check", reject_input_guard)
    monkeypatch.setattr(annotation_mod.AnnotationReplyFeature, "query", reject_input_guard)
    monkeypatch.setattr("core.workflow.nodes.agent_v2.runtime_request_builder.decrypt_token", reject_pat_decrypt)
    generator = AgentAppGenerator()
    generator.finalize_build_chat(
        app_model=app_model,
        user=user,
        conversation_id="conv",
        session=sqlite_session,
        external_trace_id="trace-1",
    )
    assert client.request is not None
    assert client.request.session_snapshot == history
    first_request_id = client.request.idempotency_key
    context = next(layer for layer in client.request.composition.layers if layer.name == "execution_context")
    assert context.config["agent_config_version_id"] == "build-1"
    assert context.config["user_id"] == editor_id
    assert context.config["user_from"] == "account"
    assert context.config["invoke_from"] == "debugger"
    assert context.config["trace_id"] == "trace-1"
    shell_layer = next(layer for layer in client.request.composition.layers if layer.name == DIFY_SHELL_LAYER_ID)
    assert "difyctl_token" not in shell_layer.config
    generator.finalize_build_chat(app_model=app_model, user=user, conversation_id="conv", session=sqlite_session)
    assert client.request is not None
    assert client.request.session_snapshot == history
    assert client.request.idempotency_key != first_request_id
    with sqlite_session_factory() as observer:
        assert observer.scalars(select(Conversation)).all() == []
        assert observer.scalars(select(Message)).all() == []
        assert observer.scalars(select(MessageAgentThought)).all() == []
        binding = observer.get(AgentWorkspaceBinding, "binding-1")
        assert binding is not None
        assert binding.session_snapshot == history.model_dump_json()


def test_finalization_rejects_unavailable_configuration_before_runtime(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    finalization_model_bundle: ProviderModelBundle,
    finalization_records: tuple[App, Account, AgentConfigDraft],
) -> None:
    """Reject each missing configuration with its own diagnostic before backend admission."""
    app_model, user, draft = finalization_records
    agent = sqlite_session.get(Agent, "agent1")
    assert agent is not None
    original_provider = finalization_model_bundle.configuration.custom_configuration.provider
    original_draft_account = draft.account_id
    cases: list[tuple[str, type[Exception], str]] = [
        ("agent", AgentAppGeneratorError, "Agent App has no bound Agent"),
        ("build_draft", AgentAppGeneratorError, "Agent build draft not found"),
        ("credentials", ProviderTokenNotInitError, "Model gpt-4o-mini credentials is not initialized."),
    ]
    for missing, expected_error, expected_message in cases:
        agent.status = AgentStatus.ACTIVE
        draft.account_id = original_draft_account
        finalization_model_bundle.configuration.custom_configuration.provider = original_provider
        if missing == "agent":
            agent.status = AgentStatus.ARCHIVED
        elif missing == "build_draft":
            draft.account_id = "other-user"
        else:
            finalization_model_bundle.configuration.custom_configuration.provider = None
        sqlite_session.commit()
        client = FakeAgentBackendRunClient()
        monkeypatch.setattr(module, "create_agent_backend_run_client", lambda client=client, **_kwargs: client)
        with pytest.raises(expected_error, match=expected_message):
            AgentAppGenerator().finalize_build_chat(
                app_model=app_model,
                user=user,
                conversation_id="conv",
                session=sqlite_session,
            )
        assert client.request is None
        assert sqlite_session.scalars(select(Message)).all() == []


def test_finalization_before_first_chat_creates_only_build_workspace_state(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    finalization_model_bundle: ProviderModelBundle,
    finalization_records: tuple[App, Account, AgentConfigDraft],
) -> None:
    app_model, user, draft = finalization_records
    draft.agent_workspace_binding_id = None
    draft.home_snapshot_id = None
    binding = sqlite_session.get(AgentWorkspaceBinding, "binding-1")
    workspace = sqlite_session.get(AgentWorkspace, "workspace-1")
    assert binding is not None
    assert workspace is not None
    sqlite_session.delete(binding)
    sqlite_session.delete(workspace)
    sqlite_session.commit()

    def allocate(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/execution-bindings"
        payload = json.loads(request.content)
        assert payload["existing_workspace_ref"] is None
        assert payload["home_snapshot_ref"] is None
        return httpx.Response(200, json={"workspace_ref": "new-workspace", "binding_ref": "new-binding"})

    client = FakeAgentBackendRunClient()
    monkeypatch.setattr(module, "create_agent_backend_run_client", lambda **_kwargs: client)
    with httpx.Client(transport=httpx.MockTransport(allocate)) as http_client:
        monkeypatch.setattr(
            agent_backend_factory,
            "create_workspace_client",
            lambda: Client(base_url="http://agent", sync_http_client=http_client),
        )
        AgentAppGenerator().finalize_build_chat(
            app_model=app_model,
            user=user,
            conversation_id="conv",
            session=sqlite_session,
        )
    assert client.request is not None
    with sqlite_session_factory() as observer:
        saved_draft = observer.get(AgentConfigDraft, "build-1")
        assert saved_draft is not None
        assert saved_draft.agent_workspace_binding_id is not None
        saved_binding = observer.get(AgentWorkspaceBinding, saved_draft.agent_workspace_binding_id)
        assert saved_binding is not None
        assert saved_binding.backend_binding_ref == "new-binding"
        assert saved_binding.session_snapshot is None
        saved_workspace = observer.get(AgentWorkspace, saved_binding.workspace_id)
        assert saved_workspace is not None
        assert saved_workspace.owner_type == AgentWorkspaceOwnerType.BUILD_DRAFT
        assert saved_workspace.owner_id == "build-1"
        assert observer.scalars(select(Conversation)).all() == []
        assert observer.scalars(select(Message)).all() == []
        assert observer.scalars(select(MessageAgentThought)).all() == []


def test_finalization_logs_correlated_backend_failure_and_reraises(
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    finalization_model_bundle: ProviderModelBundle,
    finalization_records: tuple[App, Account, AgentConfigDraft],
) -> None:
    """Log correlated diagnostics through the real runner without reopening expired-commit transactions."""
    del finalization_model_bundle
    app_model, user, _ = finalization_records
    sqlite_session.expire_on_commit = True

    class FailingFinalizationClient(FakeAgentBackendRunClient):
        def __init__(self, mode: str) -> None:
            super().__init__(run_id="run-9")
            self._mode = mode

        @override
        def stream_events(
            self,
            run_id: str,
            *,
            after: str | None = None,
            timeout_seconds: float | None = None,
            should_stop: Callable[[], bool] | None = None,
        ) -> Iterator[RunEvent]:
            del after, timeout_seconds, should_stop
            if self._mode == "stream_error":
                raise RuntimeError("unexpected runner error")
            yield RunFailedEvent(
                id="1-0",
                run_id=run_id,
                data=RunFailedEventData(error="finalization failed", reason=self._mode),
            )

    cases: list[tuple[str, type[Exception], str, str]] = [
        ("unknown", AgentBackendRunFailedError, "run-9", "unknown"),
        ("CredentialsValidateFailedError", InvokeBadRequestError, "run-9", "CredentialsValidateFailedError"),
        ("stream_error", RuntimeError, "None", "None"),
    ]
    generator = AgentAppGenerator()

    for mode, expected_error, expected_run_id, expected_reason in cases:
        caplog.clear()
        client = FailingFinalizationClient(mode)
        monkeypatch.setattr(module, "create_agent_backend_run_client", lambda client=client, **_kwargs: client)
        with pytest.raises(expected_error) as caught:
            generator.finalize_build_chat(
                app_model=app_model,
                user=user,
                conversation_id="conv",
                session=sqlite_session,
            )
        assert not sqlite_session.in_transaction()
        record = next(rec for rec in caplog.records if "Error in Agent App build-chat finalization" in rec.message)
        for field in (
            "agent_id=agent1",
            "app_id=app1",
            "conversation_id=conv",
            f"agent_run_id={expected_run_id}",
            f"agent_run_reason={expected_reason}",
        ):
            assert field in record.message
        assert record.exc_info
        assert record.exc_info[1] is caught.value
