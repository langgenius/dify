from __future__ import annotations

import io
import json
from collections.abc import Callable, Iterator
from http import HTTPStatus
from inspect import unwrap
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from flask import Blueprint, Flask
from redis import Redis
from sqlalchemy import Engine, event
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import InternalServerError
from werkzeug.test import TestResponse

from constants import HEADER_NAME_CSRF_TOKEN
from controllers.console.app import audio as audio_module
from controllers.console.app.audio import (
    ChatMessageAudioApi,
    ChatMessageTextApi,
    TextModesApi,
    TextToSpeechPayload,
    TextToSpeechVoiceQuery,
)
from controllers.console.app.error import (
    AppUnavailableError,
    AudioTooLargeError,
    CompletionRequestError,
    NoAudioUploadedError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderNotSupportSpeechToTextError,
    ProviderQuotaExceededError,
    SpeechToTextDisabledError,
    UnsupportedAudioTypeError,
)
from controllers.console.wraps import _is_setup_completed
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from enums import DeploymentEdition
from extensions.ext_application_services import application_services, build_application_services
from extensions.ext_login import DifyLoginManager, bind_account_loader, load_user_from_request, unauthorized_handler
from extensions.ext_redis import RedisClientWrapper
from graphon.model_runtime.errors.invoke import InvokeError
from libs.datetime_utils import naive_utc_now
from libs.external_api import ExternalApi
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models import Account, AppModelConfig, DifySetup, Message, Tenant, TenantAccountJoin
from models import App as _audio_App
from models import AppMode as _audio_AppMode
from models.account import AccountStatus, TenantAccountRole
from models.agent import Agent, AgentKind, AgentScope, AgentSource, AgentStatus
from models.engine import db
from models.enums import ConversationFromSource
from models.model import App as _agent_audio_readonly_App
from models.model import AppMode as _agent_audio_readonly_AppMode
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.app_ref_service import AppRef, MessageRef
from services.audio_service import AudioService
from services.audio_types import AudioAppRef
from services.errors.app_model_config import AppModelConfigBrokenError
from services.errors.audio import (
    AudioTooLargeServiceError,
    NoAudioUploadedServiceError,
    ProviderNotSupportSpeechToTextServiceError,
    SpeechToTextDisabledServiceError,
    UnsupportedAudioTypeServiceError,
)
from tests.helpers.unit.audio_runtime_fixtures import AudioRuntimeObservations
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_account, make_app, make_conversation, make_message
from tests.unit_tests.controllers.console.agent.test_api_access import Harness

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)

AGENT_ID = UUID("019ef3d2-b24c-7803-b428-18b5ee8fb853")


def _agent(harness: Harness, scope: AgentScope = AgentScope.WORKFLOW_ONLY) -> Agent:
    workflow_only = scope == AgentScope.WORKFLOW_ONLY
    return Agent(
        id=str(AGENT_ID),
        tenant_id=harness.tenant_id,
        name="Audio agent",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=scope,
        source=AgentSource.WORKFLOW if workflow_only else AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        app_id="parent-app-1" if workflow_only else "runtime-app-1",
        backing_app_id="runtime-app-1" if workflow_only else None,
        workflow_id="workflow-1" if workflow_only else None,
        workflow_node_id="node-1" if workflow_only else None,
        created_by="account-1",
        updated_by="account-1",
    )


def test_agent_asr_rejects_rebound_app_after_admission(sqlite_session: Session, harness: Harness) -> None:
    """Reject a stale APP-scoped authorization before reading the Agent's draft or upload."""
    admitted_app = make_app(
        tenant_id=harness.tenant_id, app_id="runtime-app-1", mode=_agent_audio_readonly_AppMode.AGENT
    )
    replacement_app = make_app(
        tenant_id=harness.tenant_id, app_id="runtime-app-2", mode=_agent_audio_readonly_AppMode.AGENT
    )
    agent = _agent(harness)
    sqlite_session.add_all([agent, admitted_app, replacement_app])
    sqlite_session.commit()
    admitted = AudioAppRef(app_id=admitted_app.id, tenant_id=admitted_app.tenant_id, app_mode=admitted_app.mode.value)
    agent.backing_app_id = replacement_app.id
    sqlite_session.commit()

    with harness.client.application.app_context(), pytest.raises(AgentAppNotFoundError):
        application_services().app_audio.transcript_agent_asr(
            app=admitted, agent_id=str(AGENT_ID), account_id=harness.account_id, build=True, audio=None
        )


def test_agent_tts_keeps_same_account_messages_within_their_app(
    harness: Harness, audio_runtime: AudioRuntimeObservations
) -> None:
    """Return JSON null without resolving a provider for an owned message from a different App."""
    target_agent_id, _ = harness.create_agent()
    source_app = make_app(tenant_id=harness.tenant_id, app_id=str(uuid4()), mode=_audio_AppMode.AGENT)
    source_agent = Agent(
        tenant_id=harness.tenant_id,
        name="Source Agent",
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        app_id=source_app.id,
        created_by=harness.account_id,
    )
    conversation = make_conversation(
        conversation_id=None,
        app_id=source_app.id,
        mode=_audio_AppMode.AGENT,
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=harness.account_id,
    )
    message = make_message(
        message_id=None,
        app_id=source_app.id,
        conversation_id=conversation.id,
        query="What did the source Agent say?",
        message=[],
        answer="An answer from the source Agent.",
        from_source=ConversationFromSource.CONSOLE,
        from_account_id=harness.account_id,
    )
    with harness.sessions.begin() as session:
        session.add_all([source_app, source_agent, conversation, message])
    payload = {"message_id": message.id, "text": "Fallback text", "voice": "echo"}

    response = harness.client.post(
        f"/console/api/agent/{target_agent_id}/text-to-audio", headers=harness.headers, json=payload
    )

    assert response.status_code == HTTPStatus.OK
    assert response.mimetype == "application/json"
    assert response.get_data().strip() == b"null"
    assert audio_runtime.resolutions == []
    assert audio_runtime.daemon_calls == []

    audio_runtime.tts_result = b"ID3audio"
    source_response = harness.client.post(
        f"/console/api/agent/{source_agent.id}/text-to-audio", headers=harness.headers, json=payload, buffered=True
    )
    assert source_response.status_code == HTTPStatus.OK
    assert source_response.get_data() == b"ID3audio"
    assert audio_runtime.tts_calls == [{"content_text": message.answer, "voice": "echo"}]


class TestAgentAudioReadonlyCases:
    @staticmethod
    @pytest.fixture
    def persistence_events(sqlite_engine: Engine) -> Iterator[list[str]]:
        observed: list[str] = []

        def record_statement(
            _connection: object,
            _cursor: object,
            statement: str,
            _parameters: object,
            _context: object,
            _executemany: bool,
        ) -> None:
            operation = statement.lstrip().split(maxsplit=1)[0].upper()
            if operation in {"INSERT", "UPDATE", "DELETE"}:
                observed.append(operation)

        def record_commit(_session: Session) -> None:
            observed.append("COMMIT")

        event.listen(sqlite_engine, "before_cursor_execute", record_statement)
        event.listen(Session, "before_commit", record_commit)
        try:
            yield observed
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", record_statement)
            event.remove(Session, "before_commit", record_commit)

    @pytest.fixture(params=["voices", "preview"])
    @staticmethod
    def request_audio(
        request: pytest.FixtureRequest, harness: Harness, audio_runtime: AudioRuntimeObservations
    ) -> tuple[Callable[[], TestResponse], AudioRuntimeObservations]:
        """Exercise the mounted voice and TTS endpoints with the provider test transport."""
        path = f"/console/api/agent/{AGENT_ID}/text-to-audio"
        if request.param == "voices":
            audio_runtime.voices = [{"name": "Echo", "value": "echo"}]

            def invoke() -> TestResponse:
                return harness.client.get(f"{path}/voices?language=en-US", headers=harness.headers)

        else:
            audio_runtime.tts_result = b"ID3audio"

            def invoke() -> TestResponse:
                return harness.client.post(path, headers=harness.headers, json={"text": "Preview", "voice": "echo"})

        return invoke, audio_runtime

    @staticmethod
    @pytest.mark.parametrize("scope", [AgentScope.ROSTER, AgentScope.WORKFLOW_ONLY])
    def test_audio_uses_existing_runtime_state_without_writes(
        sqlite_session: Session,
        harness: Harness,
        request_audio: tuple[Callable[[], TestResponse], AudioRuntimeObservations],
        persistence_events: list[str],
        scope: AgentScope,
    ) -> None:
        agent = _agent(harness, scope)
        runtime_app = make_app(
            tenant_id=harness.tenant_id, app_id="runtime-app-1", mode=_agent_audio_readonly_AppMode.AGENT
        )
        sqlite_session.add_all([agent, runtime_app])
        sqlite_session.commit()
        persistence_events.clear()
        invoke, provider = request_audio

        response = invoke()

        assert len(provider.resolutions) == 1
        assert response.status_code == HTTPStatus.OK
        if response.content_type == "audio/mpeg":
            assert response.get_data() == b"ID3audio"
        else:
            assert response.get_json() == [{"name": "Echo", "value": "echo"}]
        response.close()
        assert persistence_events == []

    @staticmethod
    def test_audio_does_not_materialize_a_missing_workflow_backing_app(
        sqlite_session: Session,
        harness: Harness,
        request_audio: tuple[Callable[[], TestResponse], AudioRuntimeObservations],
        persistence_events: list[str],
    ) -> None:
        agent = _agent(harness)
        agent.backing_app_id = None
        parent_app = make_app(
            tenant_id=harness.tenant_id, app_id="parent-app-1", mode=_agent_audio_readonly_AppMode.WORKFLOW
        )
        sqlite_session.add_all([agent, parent_app])
        sqlite_session.commit()
        persistence_events.clear()
        invoke, provider = request_audio

        response = invoke()
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert response.get_json()["code"] == "agent_not_found_error"

        assert provider.resolutions == []
        assert provider.daemon_calls == []
        assert persistence_events == []
        sqlite_session.refresh(agent)
        assert agent.backing_app_id is None
        assert sqlite_session.get(_agent_audio_readonly_App, "runtime-app-1") is None

    @staticmethod
    @pytest.mark.parametrize("foreign_owner", ["agent", "app"])
    def test_audio_scopes_both_agent_and_runtime_app_to_the_current_tenant(
        sqlite_session: Session,
        harness: Harness,
        request_audio: tuple[Callable[[], TestResponse], AudioRuntimeObservations],
        persistence_events: list[str],
        foreign_owner: str,
    ) -> None:
        agent = _agent(harness)
        runtime_app = make_app(
            tenant_id=harness.tenant_id, app_id="runtime-app-1", mode=_agent_audio_readonly_AppMode.AGENT
        )
        if foreign_owner == "agent":
            agent.tenant_id = "tenant-2"
        else:
            runtime_app.tenant_id = "tenant-2"
        sqlite_session.add_all([agent, runtime_app])
        sqlite_session.commit()
        persistence_events.clear()
        invoke, provider = request_audio

        response = invoke()
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert response.get_json()["code"] == "agent_not_found_error"

        assert provider.resolutions == []
        assert provider.daemon_calls == []
        assert persistence_events == []

    @staticmethod
    @pytest.mark.parametrize(
        ("provider_error", "expected_status"),
        [
            (ProviderTokenNotInitError("No TTS model configured"), HTTPStatus.BAD_REQUEST),
            (QuotaExceededError(), HTTPStatus.BAD_REQUEST),
            (ModelCurrentlyNotSupportError(), HTTPStatus.BAD_REQUEST),
            (InvokeError("TTS provider unavailable"), HTTPStatus.BAD_REQUEST),
            (ValueError("Unknown voice"), HTTPStatus.BAD_REQUEST),
            (RuntimeError("Unexpected provider failure"), HTTPStatus.INTERNAL_SERVER_ERROR),
        ],
    )
    def test_provider_failures_preserve_error_contract_and_readonly_state(
        sqlite_session: Session,
        harness: Harness,
        request_audio: tuple[Callable[[], TestResponse], AudioRuntimeObservations],
        persistence_events: list[str],
        provider_error: Exception,
        expected_status: HTTPStatus,
    ) -> None:
        sqlite_session.add_all(
            [
                _agent(harness, AgentScope.ROSTER),
                make_app(tenant_id=harness.tenant_id, app_id="runtime-app-1", mode=_agent_audio_readonly_AppMode.AGENT),
            ]
        )
        sqlite_session.commit()
        persistence_events.clear()
        invoke, provider = request_audio
        provider.lookup_error = provider_error

        assert invoke().status_code == expected_status

        assert len(provider.resolutions) == 1
        assert persistence_events == []


def _file_data() -> FileStorage:
    return FileStorage(stream=io.BytesIO(b"audio"), filename="audio.wav", content_type="audio/wav")


def _app(*, app_id: str = "a1", tenant_id: str = "tenant-1") -> _audio_App:
    return make_app(app_id=app_id, tenant_id=tenant_id, name="Audio app", icon_type=None, max_active_requests=0)


def _account(account_id: str = "account-1") -> Account:
    return make_account(account_id=account_id, name="Audio account", email=f"{account_id}@example.com")


class TestAudioCases:
    @staticmethod
    def test_console_audio_api_success(
        app: Flask, sqlite_session: Session, audio_runtime: AudioRuntimeObservations
    ) -> None:
        app_model = _seed_chat_app(sqlite_session, app_id=str(uuid4()), commit=False)
        audio_runtime.speech_to_text_result = "ok"
        api = ChatMessageAudioApi()
        handler = unwrap(api.post)

        with app.test_request_context(
            "/console/api/apps/app/audio-to-text", method="POST", data={"file": _file_data()}
        ):
            response = handler(api, sqlite_session, app_model=app_model)

        assert response == {"text": "ok"}
        assert audio_runtime.speech_to_text_calls == [b"audio"]

    @staticmethod
    def test_console_audio_api_accepts_published_agent_apps() -> None:
        assert _audio_AppMode.AGENT in audio_module._CONSOLE_AUDIO_TRANSCRIPT_APP_MODES

    @staticmethod
    @pytest.mark.parametrize(
        ("exc", "expected"),
        [
            (AppModelConfigBrokenError(), AppUnavailableError),
            (NoAudioUploadedServiceError(), NoAudioUploadedError),
            (AudioTooLargeServiceError("too big"), AudioTooLargeError),
            (UnsupportedAudioTypeServiceError(), UnsupportedAudioTypeError),
            (ProviderNotSupportSpeechToTextServiceError(), ProviderNotSupportSpeechToTextError),
            (SpeechToTextDisabledServiceError(), SpeechToTextDisabledError),
            (ProviderTokenNotInitError("token"), ProviderNotInitializeError),
            (QuotaExceededError(), ProviderQuotaExceededError),
            (ModelCurrentlyNotSupportError(), ProviderModelCurrentlyNotSupportError),
            (InvokeError("invoke"), CompletionRequestError),
        ],
    )
    def test_console_audio_api_error_mapping(
        app: Flask,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        exc: Exception,
        expected: type[Exception],
    ) -> None:
        monkeypatch.setattr(AudioService, "transcript_asr", lambda **_kwargs: (_ for _ in ()).throw(exc))
        api = ChatMessageAudioApi()
        handler = unwrap(api.post)
        app_model = _app()

        with app.test_request_context(
            "/console/api/apps/app/audio-to-text", method="POST", data={"file": _file_data()}
        ):
            with pytest.raises(expected):
                handler(api, sqlite_session, app_model=app_model)

    @staticmethod
    def test_console_audio_api_unhandled_error(
        app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            AudioService, "transcript_asr", lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("boom"))
        )
        api = ChatMessageAudioApi()
        handler = unwrap(api.post)
        app_model = _app()

        with app.test_request_context(
            "/console/api/apps/app/audio-to-text", method="POST", data={"file": _file_data()}
        ):
            with pytest.raises(InternalServerError):
                handler(api, sqlite_session, app_model=app_model)

    @staticmethod
    def test_console_text_api_success(app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(AudioService, "transcript_tts", lambda **_kwargs: {"audio": "ok"})

        api = ChatMessageTextApi()
        handler = unwrap(api.post)
        app_model = _app()

        with app.test_request_context(
            "/console/api/apps/app/text-to-audio",
            method="POST",
            json={"text": "hello", "voice": "v"},
        ):
            response = handler(api, TextToSpeechPayload(text="hello"), sqlite_session, app_model=app_model)

        assert response == {"audio": "ok"}

    @staticmethod
    def test_console_text_api_builds_message_ref(
        app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        api = ChatMessageTextApi()
        handler = unwrap(api.post)
        app_model = _app(app_id="app-1")
        calls: dict[str, object] = {}

        def fake_transcript_tts(**kwargs: object) -> dict[str, str]:
            calls.update(kwargs)
            return {"audio": "ok"}

        monkeypatch.setattr(AudioService, "transcript_tts", fake_transcript_tts)

        with (
            app.test_request_context(
                "/console/api/apps/app-1/text-to-audio",
                method="POST",
                json={"text": "hello", "message_id": "message-1"},
            ),
            patch("controllers.console.app.audio.current_user", _account()),
        ):
            response = handler(
                api, TextToSpeechPayload(text="hello", message_id="message-1"), sqlite_session, app_model=app_model
            )

        assert response == {"audio": "ok"}
        assert calls["session"] is sqlite_session
        assert calls["message_ref"] == MessageRef(AppRef("tenant-1", "app-1"), "message-1", account_id="account-1")

    @staticmethod
    def test_console_text_api_error_mapping(
        app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            AudioService, "transcript_tts", lambda **_kwargs: (_ for _ in ()).throw(QuotaExceededError())
        )

        api = ChatMessageTextApi()
        handler = unwrap(api.post)
        app_model = _app()

        with app.test_request_context(
            "/console/api/apps/app/text-to-audio",
            method="POST",
            json={"text": "hello"},
        ):
            with pytest.raises(ProviderQuotaExceededError):
                handler(api, TextToSpeechPayload(text="hello"), sqlite_session, app_model=app_model)

    @staticmethod
    def test_console_text_modes_success(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        expected_voices = [{"name": "Voice 1", "value": "voice-1"}]
        monkeypatch.setattr(AudioService, "transcript_tts_voices", lambda **_kwargs: expected_voices)

        api = TextModesApi()
        handler = unwrap(api.get)
        app_model = _app(tenant_id="t1")

        with app.test_request_context("/console/api/apps/app/text-to-audio/voices?language=en", method="GET"):
            response = handler(api, TextToSpeechVoiceQuery(language="en-US"), app_model=app_model)

        assert response == expected_voices

    @staticmethod
    def test_audio_to_text_success(app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        api = ChatMessageAudioApi()
        method = unwrap(api.post)

        response_payload = {"text": "hello"}
        monkeypatch.setattr(AudioService, "transcript_asr", lambda **_kwargs: response_payload)

        app_model = _app(app_id="app-1")

        data = {"file": (io.BytesIO(b"x"), "sample.wav")}
        with app.test_request_context(
            "/console/api/apps/app-1/audio-to-text",
            method="POST",
            data=data,
            content_type="multipart/form-data",
        ):
            response = method(api, sqlite_session, app_model=app_model)

        assert response == response_payload

    @staticmethod
    def test_audio_to_text_maps_audio_too_large(
        app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        api = ChatMessageAudioApi()
        method = unwrap(api.post)

        monkeypatch.setattr(
            AudioService,
            "transcript_asr",
            lambda **_kwargs: (_ for _ in ()).throw(AudioTooLargeServiceError("too large")),
        )

        app_model = _app(app_id="app-1")

        data = {"file": (io.BytesIO(b"x"), "sample.wav")}
        with app.test_request_context(
            "/console/api/apps/app-1/audio-to-text",
            method="POST",
            data=data,
            content_type="multipart/form-data",
        ):
            with pytest.raises(AudioTooLargeError):
                method(api, sqlite_session, app_model=app_model)

    @staticmethod
    def test_text_to_audio_success(app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        api = ChatMessageTextApi()
        method = unwrap(api.post)

        monkeypatch.setattr(AudioService, "transcript_tts", lambda **_kwargs: {"audio": "ok"})

        app_model = _app(app_id="app-1")

        with app.test_request_context(
            "/console/api/apps/app-1/text-to-audio",
            method="POST",
            json={"text": "hello"},
        ):
            response = method(api, TextToSpeechPayload(text="hello"), sqlite_session, app_model=app_model)

        assert response == {"audio": "ok"}

    @staticmethod
    def test_text_to_audio_voices_success(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        api = TextModesApi()
        method = unwrap(api.get)

        expected_voices = [{"name": "Voice 1", "value": "voice-1"}]
        monkeypatch.setattr(AudioService, "transcript_tts_voices", lambda **_kwargs: expected_voices)

        app_model = _app()

        with app.test_request_context(
            "/console/api/apps/app-1/text-to-audio/voices",
            method="GET",
            query_string={"language": "en-US"},
        ):
            response = method(api, TextToSpeechVoiceQuery(language="en-US"), app_model=app_model)

        assert response == expected_voices

    @staticmethod
    def test_audio_to_text_with_invalid_file(
        app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        api = ChatMessageAudioApi()
        method = unwrap(api.post)

        monkeypatch.setattr(AudioService, "transcript_asr", lambda **_kwargs: {"text": "test"})

        app_model = _app(app_id="app-1")

        data = {"file": (io.BytesIO(b"invalid"), "sample.xyz")}
        with app.test_request_context(
            "/console/api/apps/app-1/audio-to-text",
            method="POST",
            data=data,
            content_type="multipart/form-data",
        ):
            # Should not raise, AudioService is mocked
            response = method(api, sqlite_session, app_model=app_model)
            assert response == {"text": "test"}

    @staticmethod
    def test_text_to_audio_with_language_param(
        app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        api = ChatMessageTextApi()
        method = unwrap(api.post)

        monkeypatch.setattr(AudioService, "transcript_tts", lambda **_kwargs: {"audio": "test"})

        app_model = _app(app_id="app-1")

        with app.test_request_context(
            "/console/api/apps/app-1/text-to-audio",
            method="POST",
            json={"text": "hello", "language": "en-US"},
        ):
            response = method(api, TextToSpeechPayload(text="hello"), sqlite_session, app_model=app_model)
            assert response == {"audio": "test"}

    @staticmethod
    def test_text_to_audio_voices_with_language_filter(app: Flask, monkeypatch: pytest.MonkeyPatch) -> None:
        api = TextModesApi()
        method = unwrap(api.get)

        monkeypatch.setattr(
            AudioService,
            "transcript_tts_voices",
            lambda **_kwargs: [{"name": "Voice 1", "value": "voice-1"}],
        )

        app_model = _app()

        with app.test_request_context(
            "/console/api/apps/app-1/text-to-audio/voices?language=en-US",
            method="GET",
        ):
            response = method(api, TextToSpeechVoiceQuery(language="en-US"), app_model=app_model)
            assert isinstance(response, list)


def _seed_chat_app(
    sqlite_session: Session,
    *,
    app_id: str,
    tenant_id: str = "tenant-1",
    speech_to_text_enabled: bool = True,
    commit: bool = True,
) -> _audio_App:
    config = AppModelConfig(
        app_id=app_id,
        speech_to_text=json.dumps({"enabled": speech_to_text_enabled}),
        text_to_speech=json.dumps({"enabled": True, "voice": "alloy"}),
    )
    sqlite_session.add(config)
    sqlite_session.flush()
    model = make_app(app_id=app_id, tenant_id=tenant_id, mode=_audio_AppMode.CHAT)
    model.app_model_config_id = config.id
    sqlite_session.add(model)
    if commit:
        sqlite_session.commit()
    else:
        sqlite_session.flush()
    return model


class TestConsoleAudioSessionBoundary:
    @pytest.fixture
    @staticmethod
    def console_audio_harness(
        sqlite_engine: Engine, sqlite_session_factory: sessionmaker[Session]
    ) -> Iterator[Harness]:
        with (
            Redis() as redis_client,
            config_overrides_context(
                DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY,
                RBAC_ENABLED=False,
                LOGIN_DISABLED=False,
                INIT_PASSWORD="",
                SECRET_KEY="console-audio-test-secret-at-least-32-bytes",
                CONSOLE_API_URL="https://console.example.test",
                SERVICE_API_URL="https://api.example.test/v1",
            ),
        ):
            flask_app = Flask(__name__)
            flask_app.config.update(
                TESTING=True,
                SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url),
                RESTX_MASK_HEADER="X-Fields",
            )
            db.init_app(flask_app)
            redis = RedisClientWrapper()
            redis.initialize(redis_client)
            services = build_application_services(
                database_client=sqlite_session_factory,
                deployment_edition=DeploymentEdition.COMMUNITY,
                initialization_password="",
                redis=redis,
            )
            flask_app.extensions["application_services"] = services
            bind_account_loader(flask_app, services.accounts.identity.load_user)
            manager = DifyLoginManager()
            manager.request_loader(load_user_from_request)
            manager.unauthorized_handler(unauthorized_handler)
            manager.init_app(flask_app)
            blueprint = Blueprint("console", __name__, url_prefix="/console/api")
            api = ExternalApi(blueprint)
            api.add_resource(ChatMessageAudioApi, "/apps/<uuid:app_id>/audio-to-text")
            api.add_resource(ChatMessageTextApi, "/apps/<uuid:app_id>/text-to-audio")
            flask_app.register_blueprint(blueprint)

            now = naive_utc_now()
            with sqlite_session_factory.begin() as session:
                account = Account(
                    email="console-audio@example.com",
                    name="Owner",
                    status=AccountStatus.ACTIVE,
                    initialized_at=now,
                )
                account.last_active_at = now
                tenant = Tenant(name="Workspace")
                session.add_all([account, tenant, DifySetup(version="test")])
                session.flush()
                session.add(
                    TenantAccountJoin(
                        tenant_id=tenant.id,
                        account_id=account.id,
                        role=TenantAccountRole.OWNER,
                        current=True,
                    )
                )
                account_id, tenant_id = account.id, tenant.id

            with flask_app.app_context():
                _is_setup_completed.reset_success()
                assert _is_setup_completed()
                db.session.remove()

            client = flask_app.test_client()
            csrf = generate_csrf_token(account_id)
            client.set_cookie(_real_cookie_name("csrf_token"), csrf)
            headers = {
                "Authorization": f"Bearer {PassportService().issue({'user_id': account_id})}",
                HEADER_NAME_CSRF_TOKEN: csrf,
            }
            try:
                yield Harness(client, sqlite_session_factory, account_id, tenant_id, headers)
            finally:
                _is_setup_completed.reset_success()
                with flask_app.app_context():
                    db.session.remove()
                    db.engine.dispose()

    @pytest.fixture
    @staticmethod
    def orm_query_sessions() -> Iterator[list[tuple[type[object], Session]]]:
        observed: list[tuple[type[object], Session]] = []
        tracked_models = (_audio_App, AppModelConfig, Message)

        def record_orm_execute(execute_state: ORMExecuteState) -> None:
            mapper = execute_state.bind_mapper
            if mapper is not None and mapper.class_ in tracked_models:
                observed.append((mapper.class_, execute_state.session))

        event.listen(Session, "do_orm_execute", record_orm_execute)
        try:
            yield observed
        finally:
            event.remove(Session, "do_orm_execute", record_orm_execute)

    @pytest.fixture
    @staticmethod
    def persistence_events(sqlite_engine: Engine) -> Iterator[list[str]]:
        observed: list[str] = []

        def record_statement(
            _connection: object,
            _cursor: object,
            statement: str,
            _parameters: object,
            _context: object,
            _executemany: bool,
        ) -> None:
            operation = statement.lstrip().split(maxsplit=1)[0].upper()
            if operation in {"INSERT", "UPDATE", "DELETE"}:
                observed.append(operation)

        def record_commit(_session: Session) -> None:
            observed.append("COMMIT")

        event.listen(sqlite_engine, "before_cursor_execute", record_statement)
        event.listen(Session, "before_commit", record_commit)
        try:
            yield observed
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", record_statement)
            event.remove(Session, "before_commit", record_commit)

    @staticmethod
    def test_audio_to_text_shares_request_session_across_app_lookup_and_service(
        console_audio_harness: Harness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        orm_query_sessions: list[tuple[type[object], Session]],
        persistence_events: list[str],
    ) -> None:
        app_id = str(uuid4())
        _seed_chat_app(sqlite_session, app_id=app_id, tenant_id=console_audio_harness.tenant_id)
        audio_runtime.speech_to_text_result = "hello from sqlite"
        orm_query_sessions.clear()
        persistence_events.clear()

        response = console_audio_harness.client.post(
            f"/console/api/apps/{app_id}/audio-to-text",
            headers=console_audio_harness.headers,
            data={"file": (io.BytesIO(b"uploaded audio"), "test.mp3", "audio/mp3")},
        )

        assert response.status_code == HTTPStatus.OK
        assert response.get_json() == {"text": "hello from sqlite"}
        assert audio_runtime.speech_to_text_calls == [b"uploaded audio"]
        assert persistence_events == []
        queried_models = {model for model, _ in orm_query_sessions}
        assert {_audio_App, AppModelConfig} <= queried_models
        assert len({session for _, session in orm_query_sessions}) == 1
        assert not db.session.registry.has()

    @staticmethod
    def test_audio_to_text_rejects_disabled_stt_through_request_session(
        console_audio_harness: Harness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        orm_query_sessions: list[tuple[type[object], Session]],
        persistence_events: list[str],
    ) -> None:
        app_id = str(uuid4())
        _seed_chat_app(
            sqlite_session,
            app_id=app_id,
            tenant_id=console_audio_harness.tenant_id,
            speech_to_text_enabled=False,
        )
        orm_query_sessions.clear()
        persistence_events.clear()

        response = console_audio_harness.client.post(
            f"/console/api/apps/{app_id}/audio-to-text",
            headers=console_audio_harness.headers,
            data={"file": (io.BytesIO(b"uploaded audio"), "test.mp3", "audio/mp3")},
        )

        assert response.status_code == HTTPStatus.BAD_REQUEST
        assert response.get_json()["code"] == SpeechToTextDisabledError.error_code
        assert audio_runtime.resolutions == []
        assert audio_runtime.daemon_calls == []
        assert persistence_events == []
        assert len({session for _, session in orm_query_sessions}) == 1
        assert not db.session.registry.has()

    @staticmethod
    @pytest.mark.parametrize("owner", ["current", "other-app", "other-account"])
    def test_text_to_audio_shares_request_session_and_scopes_owned_message(
        owner: str,
        console_audio_harness: Harness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        orm_query_sessions: list[tuple[type[object], Session]],
        persistence_events: list[str],
    ) -> None:
        app_id = str(uuid4())
        other_app_id = str(uuid4())
        message_id = str(uuid4())
        _seed_chat_app(sqlite_session, app_id=app_id, tenant_id=console_audio_harness.tenant_id)
        conversation = make_conversation(
            conversation_id=None,
            app_id=other_app_id if owner == "other-app" else app_id,
            mode=_audio_AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id="account-2" if owner == "other-account" else console_audio_harness.account_id,
        )
        message = make_message(
            message_id=message_id,
            app_id=conversation.app_id,
            conversation_id=conversation.id,
            query="Question",
            message=[],
            answer="persisted console answer",
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=conversation.from_account_id,
        )
        sqlite_session.add_all([conversation, message])
        sqlite_session.commit()

        audio_runtime.tts_result = b"ID3audio"
        orm_query_sessions.clear()
        persistence_events.clear()

        response = console_audio_harness.client.post(
            f"/console/api/apps/{app_id}/text-to-audio",
            headers=console_audio_harness.headers,
            json={"text": "fallback", "voice": "echo", "message_id": message_id},
            buffered=True,
        )
        try:
            assert response.status_code == HTTPStatus.OK
            if owner == "current":
                assert response.get_data() == b"ID3audio"
                assert response.content_type == "audio/mpeg"
            else:
                assert response.mimetype == "application/json"
                assert response.get_data().strip() == b"null"
        finally:
            response.close()

        queried_models = {model for model, _ in orm_query_sessions}
        assert {_audio_App, Message} <= queried_models
        assert len({session for _, session in orm_query_sessions}) == 1
        assert persistence_events == []
        assert not db.session.registry.has()
        if owner == "current":
            assert audio_runtime.tts_calls == [{"content_text": "persisted console answer", "voice": "echo"}]
        else:
            assert audio_runtime.tts_calls == []
            assert audio_runtime.resolutions == []
