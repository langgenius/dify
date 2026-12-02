from __future__ import annotations

import io
import json
import os
from collections.abc import Callable, Iterator
from http import HTTPStatus
from inspect import unwrap
from unittest.mock import patch
from uuid import UUID, uuid4

import pytest
from flask import Flask, Response
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session, object_session
from werkzeug.datastructures import FileStorage
from werkzeug.exceptions import InternalServerError
from werkzeug.test import TestResponse

from controllers.console.app import audio as audio_module
from controllers.console.app import wraps as app_wraps_module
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
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from extensions.ext_application_services import application_services
from graphon.model_runtime.errors.invoke import InvokeError
from models import Account, AppModelConfig
from models import App as _audio_App
from models import AppMode as _audio_AppMode
from models.agent import Agent, AgentKind, AgentScope, AgentSource, AgentStatus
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
    def test_console_audio_api_success(app: Flask, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: dict[str, object] = {}

        def fake_transcript_asr(**kwargs: object) -> dict[str, str]:
            calls.update(kwargs)
            return {"text": "ok"}

        monkeypatch.setattr(AudioService, "transcript_asr", fake_transcript_asr)
        api = ChatMessageAudioApi()
        handler = unwrap(api.post)
        app_model = _app()

        with app.test_request_context(
            "/console/api/apps/app/audio-to-text", method="POST", data={"file": _file_data()}
        ):
            response = handler(api, sqlite_session, app_model=app_model)

        assert response == {"text": "ok"}
        assert calls["session"] is sqlite_session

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


def _unwrap_to_controller_session(handler: Callable[..., object]) -> Callable[..., object]:
    """Unwrap auth decorators down to `@with_session` and verify `@get_app_model` sits directly below it."""

    def is_controller_session_layer(candidate: Callable[..., object]) -> bool:
        return os.path.normpath(candidate.__code__.co_filename).endswith(
            os.path.join("controllers", "common", "session.py")
        )

    method: Callable[..., object] = unwrap(handler, stop=is_controller_session_layer)
    assert is_controller_session_layer(method)
    wrapped_view = vars(method)["__wrapped__"]
    assert callable(wrapped_view)
    assert os.path.normpath(wrapped_view.__code__.co_filename).endswith(
        os.path.join("controllers", "console", "app", "wraps.py")
    )
    return method


def _forbid_scoped_app_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    def _fail(_app_id: str) -> None:
        raise AssertionError("scoped db.session app lookup must not run for @with_session handlers")

    monkeypatch.setattr(app_wraps_module, "_load_app_model_from_scoped_session", _fail)


def _seed_chat_app(
    sqlite_session: Session,
    *,
    app_id: str,
    tenant_id: str = "tenant-1",
    speech_to_text_enabled: bool = True,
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
    sqlite_session.commit()
    return model


class TestConsoleAudioSessionBoundary:
    @staticmethod
    def test_audio_to_text_shares_request_session_across_app_lookup_and_service(
        app: Flask,
        sqlite_session: Session,
        sqlite_engine: Engine,
        audio_runtime: AudioRuntimeObservations,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        app_id = str(uuid4())
        user = _account()
        _seed_chat_app(sqlite_session, app_id=app_id, speech_to_text_enabled=True)
        _forbid_scoped_app_lookup(monkeypatch)
        monkeypatch.setattr(app_wraps_module, "current_account_with_tenant", lambda: (user, "tenant-1"))
        audio_runtime.speech_to_text_result = "hello from sqlite"

        observed_same_session: list[bool] = []
        original_asr = AudioService.transcript_asr

        def spy_asr(
            app_model: _audio_App,
            file: FileStorage | None,
            *,
            session: Session,
            end_user: str | None = None,
        ) -> dict[str, str]:
            observed_same_session.append(object_session(app_model) is session)
            return original_asr(app_model, file, session=session, end_user=end_user)

        monkeypatch.setattr(AudioService, "transcript_asr", spy_asr)

        writes: list[str] = []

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
                writes.append(operation)

        def record_commit(_session: Session) -> None:
            writes.append("COMMIT")

        event.listen(sqlite_engine, "before_cursor_execute", record_statement)
        event.listen(Session, "before_commit", record_commit)
        try:
            method = _unwrap_to_controller_session(ChatMessageAudioApi.post)
            app.config["RESTX_MASK_HEADER"] = "X-Fields"
            with app.test_request_context(
                f"/console/api/apps/{app_id}/audio-to-text",
                method="POST",
                data={"file": (io.BytesIO(b"uploaded audio"), "test.mp3", "audio/mp3")},
            ):
                result = method(ChatMessageAudioApi(), app_id=app_id)
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", record_statement)
            event.remove(Session, "before_commit", record_commit)

        assert result == {"text": "hello from sqlite"}
        assert observed_same_session == [True]
        assert audio_runtime.speech_to_text_calls == [b"uploaded audio"]
        assert writes == []

    @staticmethod
    def test_audio_to_text_rejects_disabled_stt_through_request_session(
        app: Flask,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        app_id = str(uuid4())
        user = _account()
        _seed_chat_app(sqlite_session, app_id=app_id, speech_to_text_enabled=False)
        _forbid_scoped_app_lookup(monkeypatch)
        monkeypatch.setattr(app_wraps_module, "current_account_with_tenant", lambda: (user, "tenant-1"))

        method = _unwrap_to_controller_session(ChatMessageAudioApi.post)
        with app.test_request_context(
            f"/console/api/apps/{app_id}/audio-to-text",
            method="POST",
            data={"file": (io.BytesIO(b"uploaded audio"), "test.mp3", "audio/mp3")},
        ):
            with pytest.raises(SpeechToTextDisabledError):
                method(ChatMessageAudioApi(), app_id=app_id)

        assert audio_runtime.resolutions == []
        assert audio_runtime.daemon_calls == []

    @staticmethod
    @pytest.mark.parametrize("owner", ["current", "other-app", "other-account"])
    def test_text_to_audio_shares_request_session_and_scopes_owned_message(
        owner: str,
        app: Flask,
        sqlite_session: Session,
        sqlite_engine: Engine,
        audio_runtime: AudioRuntimeObservations,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        app_id = str(uuid4())
        other_app_id = str(uuid4())
        message_id = str(uuid4())
        user = _account(account_id="account-1")
        _seed_chat_app(sqlite_session, app_id=app_id)
        conversation = make_conversation(
            conversation_id=None,
            app_id=other_app_id if owner == "other-app" else app_id,
            mode=_audio_AppMode.CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id="account-2" if owner == "other-account" else user.id,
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

        _forbid_scoped_app_lookup(monkeypatch)
        monkeypatch.setattr(app_wraps_module, "current_account_with_tenant", lambda: (user, "tenant-1"))
        audio_runtime.tts_result = b"ID3audio"

        observed_same_session: list[bool] = []
        original_tts = AudioService.transcript_tts

        def spy_tts(
            app_model: _audio_App,
            *,
            session: Session,
            text: str | None = None,
            voice: str | None = None,
            end_user: str | None = None,
            message_ref: MessageRef | None = None,
            is_draft: bool = False,
        ) -> Response | None:
            observed_same_session.append(object_session(app_model) is session)
            return original_tts(
                app_model,
                session=session,
                text=text,
                voice=voice,
                end_user=end_user,
                message_ref=message_ref,
                is_draft=is_draft,
            )

        monkeypatch.setattr(AudioService, "transcript_tts", spy_tts)

        writes: list[str] = []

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
                writes.append(operation)

        def record_commit(_session: Session) -> None:
            writes.append("COMMIT")

        event.listen(sqlite_engine, "before_cursor_execute", record_statement)
        event.listen(Session, "before_commit", record_commit)
        try:
            method = _unwrap_to_controller_session(ChatMessageTextApi.post)
            with (
                app.test_request_context(
                    f"/console/api/apps/{app_id}/text-to-audio",
                    method="POST",
                    json={"text": "fallback", "voice": "echo", "message_id": message_id},
                ),
                patch("controllers.console.app.audio.current_user", user),
            ):
                result = method(ChatMessageTextApi(), app_id=app_id)
                if owner == "current":
                    assert isinstance(result, Response)
                    try:
                        assert result.get_data() == b"ID3audio"
                        assert result.content_type == "audio/mpeg"
                    finally:
                        result.close()
                else:
                    assert result is None
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", record_statement)
            event.remove(Session, "before_commit", record_commit)

        assert observed_same_session == [True]
        assert writes == []
        if owner == "current":
            assert audio_runtime.tts_calls == [{"content_text": "persisted console answer", "voice": "echo"}]
        else:
            assert audio_runtime.tts_calls == []
            assert audio_runtime.resolutions == []
