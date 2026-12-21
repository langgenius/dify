"""Explore audio HTTP contracts with real SQLite admission and an external runtime fake."""

import json
import logging
from collections.abc import Generator, Iterator
from dataclasses import dataclass, field
from io import BytesIO
from typing import Literal, Never, override
from uuid import uuid4

import pytest
from flask import has_request_context, request
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.exceptions import Forbidden
from werkzeug.test import TestResponse

import controllers.console.explore.audio as module
from controllers.common.errors import UnauthorizedError
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from core.plugin.entities.plugin_daemon import PluginDaemonInnerError
from core.plugin.impl.model import PluginModelClient
from enums.account import TenantAccountJoinStatus
from extensions.application_services.agent import build_agent_app_repository
from graphon.model_runtime.errors.invoke import InvokeError
from models import AccountTrialAppRecord, App, AppMode, AppModelConfig, InstalledApp
from models.account import Account, AccountStatus, TenantAccountJoin, TenantAccountRole
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.agent_config_entities import AgentSoulConfig
from repositories.app.console_repository import ConsoleAppRepository
from repositories.app_definition_query_repository import AppDefinitionQueryRepository
from services.app.audio import provider_gateway as audio_provider_gateway
from services.app.audio.contracts import AudioAppRef, AudioOutput, AudioUpload, SpeechRequest
from services.app.audio.service import AppAudioService
from services.app_definition_query_service import AppDefinitionUnavailableError
from services.enterprise.base import EnterpriseRequest
from services.enterprise.enterprise_service import EnterpriseService
from services.entities.message_entities import MessageAccount
from services.entities.passport_entities import WebAppGrant
from services.errors.app_model_config import AppModelConfigBrokenError
from services.errors.audio import (
    AudioTextRequiredError,
    AudioTooLargeServiceError,
    NoAudioUploadedServiceError,
    SpeechToTextDisabledServiceError,
    UnsupportedAudioTypeServiceError,
)
from services.webapp_access_adapters import EnterpriseWebAppAccessPolicyGateway
from services.webapp_access_query_service import WebAppAccessUnavailableError
from tests.helpers.unit.audio_runtime_fixtures import AudioRuntimeObservations, change_during_audio_parse
from tests.unit_tests.controllers.console.explore.test_installed_app_admission import (
    _assert_json_response,
    _Harness,
    harness,
)

__all__ = ["harness"]

type _Operation = Literal["audio-to-text", "text-to-audio"]
_OPERATIONS: tuple[_Operation, ...] = ("audio-to-text", "text-to-audio")
_WAV = b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00audio-data"


@dataclass
class _Stream(Iterator[bytes]):
    chunks: Iterator[bytes] = field(default_factory=lambda: iter([b"a" * 32, b"remaining-audio"]))
    reads: int = 0
    close_calls: int = 0

    @override
    def __next__(self) -> bytes:
        chunk = next(self.chunks)
        self.reads += 1
        return chunk

    def close(self) -> None:
        self.close_calls += 1


@dataclass
class _Runtime:
    harness: _Harness
    factory: sessionmaker[Session]
    error: Exception | None = None
    transcript: dict[str, str] = field(default_factory=lambda: {"text": "识别完成"})
    output: AudioOutput | None = field(default_factory=lambda: AudioOutput(data=_WAV, mime_type=None))
    asr_calls: list[tuple[AudioAppRef, bytes | None, str | None]] = field(default_factory=list)
    tts_calls: list[tuple[AudioAppRef, str, str | None, str | None, str | None]] = field(default_factory=list)

    def transcript_asr(self, *, app: AudioAppRef, audio: AudioUpload | None) -> dict[str, str]:
        self._assert_reference(app)
        self.asr_calls.append(
            (app, audio.stream.read() if audio is not None else None, audio.mime_type if audio else None)
        )
        if self.error is not None:
            raise self.error
        return self.transcript

    def transcript_tts(
        self,
        *,
        app: AudioAppRef,
        actor: MessageAccount,
        request: SpeechRequest,
    ) -> AudioOutput | None:
        self._assert_reference(app)
        self.tts_calls.append((app, actor.account_id, request.text, request.voice, request.message_id))
        if self.error is not None:
            raise self.error
        return self.output

    def is_user_allowed(self, *, user_id: str, app_id: str) -> bool:
        assert self.factory.kw["bind"].pool.checkedout() == 0
        return self.harness.is_user_allowed(user_id=user_id, app_id=app_id)

    def require_passport_access(self, *, app_id: str, grant: WebAppGrant) -> None:
        pytest.fail(f"Installed App should not use a Web passport: {app_id}, {grant.access_mode}")

    def _assert_reference(self, app: AudioAppRef) -> None:
        assert inspect(app, raiseerr=False) is None
        assert app.app_id == self.harness.target_app.id
        assert app.tenant_id == self.harness.target_app.tenant_id
        assert app.tenant_id != self.harness.installed_app.tenant_id
        with self.factory() as session:
            installation = session.get(InstalledApp, self.harness.installed_app.id)
            assert installation is not None
            assert installation.last_used_at is None

    def request(
        self,
        operation: _Operation,
        *,
        body: dict[str, object] | None = None,
        installed_app_id: str | None = None,
        upload: bool = True,
    ) -> TestResponse:
        url = f"/installed-apps/{installed_app_id or self.harness.installed_app.id}/{operation}"
        if operation == "audio-to-text":
            return self.harness.app.test_client().post(
                url,
                data={"file": (BytesIO(_WAV), "recording.wav", "audio/wav")} if upload else {},
                content_type="multipart/form-data",
            )
        return self.harness.app.test_client().post(url, json=body if body is not None else {"text": "你好"})


@dataclass(frozen=True)
class _AudioApps:
    audio: AppAudioService | _Runtime


@dataclass(frozen=True)
class _Services:
    apps: _AudioApps


def _audio_services(runtime: _Runtime) -> _Services:
    return _Services(
        _AudioApps(
            AppAudioService(
                access=runtime,
                published=AppDefinitionQueryRepository(session_factory=runtime.factory),
                apps=ConsoleAppRepository(session_factory=runtime.factory),
                agents=build_agent_app_repository(database_client=runtime.factory),
                provider=audio_provider_gateway,
            )
        )
    )


@pytest.fixture
def runtime(
    harness: _Harness, monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]
) -> _Runtime:
    tenant = harness.account.current_tenant
    assert tenant is not None
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                harness.account,
                tenant,
                TenantAccountJoin(
                    tenant_id=tenant.id,
                    account_id=harness.account.id,
                    role=TenantAccountRole.NORMAL,
                    current=True,
                ),
            ]
        )
    state = _Runtime(harness=harness, factory=sqlite_session_factory)
    services = _Services(_AudioApps(state))
    monkeypatch.setattr(module, "application_services", lambda: services)
    harness.api.add_resource(module.ChatAudioApi, "/installed-apps/<uuid:installed_app_id>/audio-to-text")
    harness.api.add_resource(module.ChatTextApi, "/installed-apps/<uuid:installed_app_id>/text-to-audio")
    return state


def _error(response: TestResponse, *, status: int, code: str, message: str | None = None) -> None:
    assert response.status_code == status
    body = response.get_json()
    assert body["code"] == code
    assert body["status"] == status
    assert isinstance(body["message"], str)
    assert body["message"]
    if message is not None:
        assert body["message"] == message
    assert response.headers["Content-Type"] == "application/json"
    assert int(response.headers["Content-Length"]) == len(response.data)


@pytest.mark.parametrize("text", ["识别完成", ""])
def test_asr_preserves_transcript_and_upload_stream_and_mime(runtime: _Runtime, text: str) -> None:
    runtime.transcript = {"text": text}
    _assert_json_response(runtime.request("audio-to-text"), status=200, body={"text": text})
    assert len(runtime.asr_calls) == 1
    app, data, mime_type = runtime.asr_calls[0]
    assert app.app_mode == "completion"
    assert data == _WAV
    assert mime_type == "audio/wav"
    assert runtime.tts_calls == []


def test_missing_upload_reaches_runtime_and_returns_specific_error(runtime: _Runtime) -> None:
    runtime.error = NoAudioUploadedServiceError()
    _error(runtime.request("audio-to-text", upload=False), status=400, code="no_audio_uploaded")
    assert len(runtime.asr_calls) == 1
    assert runtime.asr_calls[0][1:] == (None, None)


def test_asr_request_size_limit_preserves_413(runtime: _Runtime) -> None:
    runtime.harness.app.config["MAX_CONTENT_LENGTH"] = 1

    _error(runtime.request("audio-to-text"), status=413, code="request_entity_too_large")

    assert runtime.asr_calls == []


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ({"text": "你好", "voice": "voice-1"}, ("你好", "voice-1", None)),
        (
            {"text": "ignored text", "voice": "", "message_id": "11111111-1111-4111-8111-111111111111"},
            ("ignored text", None, "11111111-1111-4111-8111-111111111111"),
        ),
        ({}, (None, None, None)),
        ({"text": "", "voice": None, "message_id": "malformed", "streaming": False}, ("", None, "malformed")),
        ({"text": None, "streaming": True}, (None, None, None)),
    ],
)
def test_tts_keeps_payload_values_and_authenticated_account(
    runtime: _Runtime, body: dict[str, object], expected: tuple[str | None, str | None, str | None]
) -> None:
    response = runtime.request("text-to-audio", body=body)
    assert response.status_code == 200
    assert response.data == _WAV
    assert response.headers["Content-Type"] == "audio/wav"
    assert len(runtime.tts_calls) == 1
    app, account_id, text, voice, message_id = runtime.tts_calls[0]
    assert app.app_mode == "completion"
    assert account_id == runtime.harness.account.id
    assert (text, voice, message_id) == expected
    assert runtime.asr_calls == []


@pytest.mark.parametrize("data", [_WAV, bytearray(_WAV), memoryview(_WAV)])
def test_tts_binary_carriers_preserve_bytes_and_audio_headers(
    runtime: _Runtime, data: bytes | bytearray | memoryview
) -> None:
    runtime.output = AudioOutput(data=data, mime_type="audio/x-wav")
    response = runtime.request("text-to-audio")
    assert response.status_code == 200
    assert response.data == _WAV
    assert dict(response.headers) == {"Content-Type": "audio/wav", "Content-Length": str(len(_WAV))}


def test_tts_stream_preserves_split_signature_and_all_chunks(runtime: _Runtime) -> None:
    def chunks() -> Generator[bytes]:
        yield _WAV[:2]
        yield b""
        yield _WAV[2:11]
        yield _WAV[11:] + b"00"
        # This tail is consumed after MIME probing and the controller return.
        assert has_request_context()
        assert request.path.endswith("/text-to-audio")
        yield b"tail"

    runtime.output = AudioOutput(data=chunks(), mime_type=None)
    response = runtime.request("text-to-audio")
    assert response.status_code == 200
    assert response.data == _WAV + b"00tail"
    assert dict(response.headers) == {"Content-Type": "audio/wav"}


@pytest.mark.parametrize("consume", [False, True])
def test_closing_http_response_releases_provider_without_reading_remaining_audio(
    runtime: _Runtime, consume: bool
) -> None:
    stream = _Stream()
    runtime.output = AudioOutput(data=stream, mime_type="audio/mpeg")
    url = f"/installed-apps/{runtime.harness.installed_app.id}/text-to-audio"
    # Dispatch before the WSGI client reads a chunk to cover an unstarted response.
    with runtime.harness.app.test_request_context(url, method="POST", json={"text": "hello"}):
        response = runtime.harness.app.full_dispatch_request()
        assert response.status_code == 200
        assert response.headers["Content-Type"] == "audio/mpeg"
        assert "Content-Length" not in response.headers
        if consume:
            assert next(iter(response.response)) == b"a" * 32
        assert stream.reads == 1
        assert stream.close_calls == 0
        response.close()
    assert stream.close_calls == 1
    assert stream.reads == 1


def test_tts_rejects_provider_mime_mismatch_with_specific_completion_error(runtime: _Runtime) -> None:
    runtime.output = AudioOutput(data=_WAV, mime_type="audio/mpeg")
    _error(
        runtime.request("text-to-audio"),
        status=400,
        code="completion_request_error",
        message="Completion request failed.",
    )


def test_tts_no_result_remains_json_null(runtime: _Runtime) -> None:
    runtime.output = None
    response = runtime.request("text-to-audio", body={"message_id": "not-a-uuid"})
    assert response.status_code == 200
    assert response.get_json() is None
    assert response.data == b"null\n"
    assert response.headers["Content-Type"] == "application/json"
    assert int(response.headers["Content-Length"]) == len(response.data)
    assert runtime.tts_calls[0][-1] == "not-a-uuid"


@pytest.mark.parametrize("body", [{"text": 123}, {"voice": []}, {"message_id": 123}, {"streaming": "invalid"}])
def test_invalid_tts_body_uses_shared_422_before_runtime(runtime: _Runtime, body: dict[str, object]) -> None:
    _error(runtime.request("text-to-audio", body=body), status=422, code="unprocessable_entity")
    assert runtime.tts_calls == []


@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize("mode", list(AppMode))
def test_audio_endpoints_have_no_app_mode_gate(runtime: _Runtime, operation: _Operation, mode: AppMode) -> None:
    with runtime.factory.begin() as session:
        app = session.get(App, runtime.harness.target_app.id)
        assert app is not None
        app.mode = mode
    assert runtime.request(operation).status_code == 200
    calls = runtime.asr_calls if operation == "audio-to-text" else runtime.tts_calls
    assert len(calls) == 1
    assert calls[0][0].app_mode == mode.value


@pytest.mark.parametrize("operation", _OPERATIONS)
def test_installed_audio_does_not_record_trial_usage(runtime: _Runtime, operation: _Operation) -> None:
    assert runtime.request(operation).status_code == 200

    with runtime.factory() as session:
        assert session.scalar(select(AccountTrialAppRecord)) is None
        installation = session.get(InstalledApp, runtime.harness.installed_app.id)
        assert installation is not None
        assert installation.last_used_at is None


@pytest.mark.parametrize("operation", _OPERATIONS)
def test_shared_runtime_routes_audio_to_actual_owner_despite_stale_installation_metadata(
    runtime: _Runtime, monkeypatch: pytest.MonkeyPatch, operation: _Operation
) -> None:
    with runtime.factory.begin() as session:
        app = session.get(App, runtime.harness.target_app.id)
        installation = session.get(InstalledApp, runtime.harness.installed_app.id)
        assert app is not None
        assert installation is not None
        assert app.tenant_id != installation.tenant_id
        installation.app_owner_tenant_id = installation.tenant_id
        config = AppModelConfig(
            app_id=app.id,
            speech_to_text='{"enabled":true}',
            text_to_speech='{"enabled":true,"voice":"configured"}',
        )
        session.add(config)
        session.flush()
        app.app_model_config_id = config.id

    calls: list[tuple[AudioAppRef, str | None]] = []

    def transcribe(*, app: AudioAppRef, content: bytes, end_user: str | None) -> str:
        calls.append((app, end_user))
        assert content == _WAV
        return "识别完成"

    def synthesize(*, app: AudioAppRef, text: str, voice: str | None, end_user: str | None) -> AudioOutput:
        calls.append((app, end_user))
        assert (text, voice) == ("你好", "configured")
        return AudioOutput(data=_WAV, mime_type="audio/wav")

    monkeypatch.setattr(audio_provider_gateway, "speech_to_text", transcribe)
    monkeypatch.setattr(audio_provider_gateway, "text_to_speech", synthesize)
    services = _audio_services(runtime)
    monkeypatch.setattr(module, "application_services", lambda: services)

    response = runtime.request(operation)

    if operation == "audio-to-text":
        _assert_json_response(response, status=200, body={"text": "识别完成"})
    else:
        assert response.status_code == 200
        assert response.data == _WAV
        assert response.headers["Content-Type"] == "audio/wav"
    assert calls == [(AudioAppRef(app.id, app.tenant_id, app.mode), None)]


@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize("change", ["removed", "owner", "mode"])
def test_shared_runtime_rejects_app_changes_after_admission(
    runtime: _Runtime, monkeypatch: pytest.MonkeyPatch, operation: _Operation, change: str
) -> None:
    def change_app() -> None:
        with runtime.factory.begin() as session:
            app = session.get(App, runtime.harness.target_app.id)
            assert app is not None
            if change == "removed":
                session.delete(app)
            elif change == "owner":
                app.tenant_id = str(uuid4())
            else:
                app.mode = AppMode.CHAT

    runtime.harness.state.permission_action = change_app
    services = _audio_services(runtime)
    monkeypatch.setattr(module, "application_services", lambda: services)

    _error(runtime.request(operation), status=400, code="app_unavailable")
    assert runtime.harness.state.permission_calls == [(runtime.harness.account.id, runtime.harness.target_app.id)]


@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize("admission", ["missing", "denied", "orphan"])
def test_audio_endpoints_apply_admission_before_reading_or_generating_audio(
    runtime: _Runtime, operation: _Operation, admission: str
) -> None:
    if admission == "denied":
        runtime.harness.state.allowed = False
    elif admission == "orphan":
        with runtime.factory.begin() as session:
            app = session.get(App, runtime.harness.target_app.id)
            assert app is not None
            session.delete(app)
    _error(
        runtime.request(operation, installed_app_id=str(uuid4()) if admission == "missing" else None),
        status=403 if admission == "denied" else 404,
        code="access_denied" if admission == "denied" else "installed_app_not_found",
    )
    assert runtime.asr_calls == runtime.tts_calls == []
    if admission == "orphan":
        assert runtime.harness.state.permission_calls == []
        with runtime.factory() as session:
            assert session.get(InstalledApp, runtime.harness.installed_app.id) is None


@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize(
    ("failure", "status", "code", "description"),
    [
        (AppDefinitionUnavailableError("app removed"), 400, "app_unavailable", None),
        (AppModelConfigBrokenError(), 400, "app_unavailable", None),
        (ProviderTokenNotInitError("private_marker"), 400, "provider_not_initialize", None),
        (QuotaExceededError(), 400, "provider_quota_exceeded", None),
        (ModelCurrentlyNotSupportError(), 400, "model_currently_not_support", None),
        (InvokeError("private_marker"), 400, "completion_request_error", "Completion request failed."),
        (ValueError("private_marker"), 500, "internal_server_error", None),
        (AudioTextRequiredError(), 400, "invalid_param", "Text is required"),
        (UnauthorizedError("Session expired"), 401, "unauthorized", "Session expired"),
        (
            Forbidden("Private provider details"),
            500,
            "internal_server_error",
            "The server encountered an internal error and was unable to complete your request. "
            "Either the server is overloaded or there is an error in the application.",
        ),
        (RuntimeError("Unexpected provider failure"), 500, "internal_server_error", None),
    ],
)
def test_audio_and_provider_failures_keep_precise_http_contract(
    runtime: _Runtime, operation: _Operation, failure: Exception, status: int, code: str, description: str | None
) -> None:
    runtime.error = failure
    response = runtime.request(operation)
    _error(response, status=status, code=code, message=description)
    assert b"private_marker" not in response.data
    if status == 401:
        assert response.headers["WWW-Authenticate"] == 'Bearer realm="api"'
    assert len(runtime.asr_calls) + len(runtime.tts_calls) == 1


@pytest.mark.parametrize(
    ("failure", "status", "code", "description"),
    [
        (NoAudioUploadedServiceError(), 400, "no_audio_uploaded", None),
        (AudioTooLargeServiceError("30 MB limit exceeded"), 413, "audio_too_large", "30 MB limit exceeded"),
        (UnsupportedAudioTypeServiceError(), 415, "unsupported_audio_type", None),
        (SpeechToTextDisabledServiceError(), 400, "speech_to_text_disabled", None),
    ],
)
def test_transcription_failures_keep_precise_http_contract(
    runtime: _Runtime, failure: Exception, status: int, code: str, description: str | None
) -> None:
    # Only transcription validates the upload and needs a speech-to-text model; synthesis documents none of these.
    runtime.error = failure
    _error(runtime.request("audio-to-text"), status=status, code=code, message=description)
    assert len(runtime.asr_calls) == 1


@pytest.mark.parametrize("enabled", [False, "false", "off", "true", 0, 1, None, [], {}])
@pytest.mark.parametrize("operation", _OPERATIONS)
# spec: explore-installed-apps/speech-requires-an-explicit-boolean-switch
def test_installed_audio_requires_boolean_true(
    runtime: _Runtime,
    monkeypatch: pytest.MonkeyPatch,
    enabled: object,
    operation: _Operation,
    audio_runtime: AudioRuntimeObservations,
) -> None:
    """An invalid stored value cannot authorize an invocation, including an explicit voice."""
    with runtime.factory.begin() as session:
        app = session.get_one(App, runtime.harness.target_app.id)
        setting = json.dumps({"enabled": enabled})
        config = AppModelConfig(app_id=app.id, speech_to_text=setting, text_to_speech=setting)
        session.add(config)
        session.flush()
        app.app_model_config_id = config.id
    services = _audio_services(runtime)
    monkeypatch.setattr(module, "application_services", lambda: services)
    response = runtime.request(operation)
    assert response.status_code == 400, response.data
    assert not audio_runtime.resolutions


@pytest.mark.parametrize("voice", [None, "", "echo"])
# spec: explore-installed-apps/an-installed-app-rejects-disabled-speech-with-an-explicit-voice
def test_disabled_installed_speech_cannot_spend_owner_quota(
    runtime: _Runtime, monkeypatch: pytest.MonkeyPatch, voice: str | None
) -> None:
    with runtime.factory.begin() as session:
        app = session.get_one(App, runtime.harness.target_app.id)
        config = AppModelConfig(app_id=app.id, text_to_speech='{"enabled":false}')
        session.add(config)
        session.flush()
        app.app_model_config_id = config.id
    services = _audio_services(runtime)
    monkeypatch.setattr(module, "application_services", lambda: services)

    def fail_provider(**_kwargs: object) -> AudioOutput:
        pytest.fail("Disabled TTS reached the provider")

    monkeypatch.setattr(audio_provider_gateway, "text_to_speech", fail_provider)
    response = runtime.request("text-to-audio", body={"text": "hello", "voice": voice})
    assert response.status_code == 400
    assert response.get_json()["message"] == "TTS is not enabled"


@pytest.mark.parametrize("state", ["seed", "archived", "published-with-draft", "unbound"])
@pytest.mark.parametrize("operation", _OPERATIONS)
# spec: explore-installed-apps/installed-agent-audio-requires-a-live-publication
def test_installed_agent_publication(
    runtime: _Runtime,
    monkeypatch: pytest.MonkeyPatch,
    audio_runtime: AudioRuntimeObservations,
    state: str,
    operation: _Operation,
) -> None:
    with runtime.factory.begin() as session:
        app = session.get_one(App, runtime.harness.target_app.id)
        app.mode = AppMode.AGENT
        config = AppModelConfig(
            app_id=app.id, speech_to_text='{"enabled":true}', text_to_speech='{"enabled":true,"voice":"old"}'
        )
        session.add(config)
        session.flush()
        app.app_model_config_id = config.id
        if state != "unbound":
            agent = Agent(
                tenant_id=app.tenant_id,
                app_id=app.id,
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                name="Speaker",
                status=AgentStatus.ARCHIVED if state == "archived" else AgentStatus.ACTIVE,
            )
            session.add(agent)
            session.flush()
            snapshot = AgentConfigSnapshot(
                tenant_id=app.tenant_id,
                agent_id=agent.id,
                version=1,
                config_snapshot=AgentSoulConfig.model_validate(
                    {
                        "app_features": {
                            "text_to_speech": {"enabled": True, "voice": "published"},
                            "speech_to_text": {"enabled": True},
                        }
                    }
                ),
            )
            session.add(snapshot)
            session.flush()
            agent.active_config_snapshot_id = snapshot.id
            if state != "seed":
                session.add(
                    AgentConfigRevision(
                        tenant_id=app.tenant_id,
                        agent_id=agent.id,
                        current_snapshot_id=snapshot.id,
                        revision=1,
                        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
                    )
                )
                session.add(
                    AgentConfigDraft(
                        tenant_id=app.tenant_id,
                        agent_id=agent.id,
                        draft_owner_key="",
                        draft_type=AgentConfigDraftType.DRAFT,
                        config_snapshot=AgentSoulConfig.model_validate(
                            {
                                "app_features": {
                                    "speech_to_text": {"enabled": False},
                                    "text_to_speech": {"enabled": False},
                                }
                            }
                        ),
                    )
                )
    services = _audio_services(runtime)
    monkeypatch.setattr(module, "application_services", lambda: services)
    response = runtime.request(operation)
    if state in {"seed", "archived"}:
        _error(response, status=400, code="app_unavailable")
        assert audio_runtime.resolutions == []
    else:
        assert response.status_code == 200, response.data
        if operation == "text-to-audio":
            assert response.data
            assert audio_runtime.tts_calls[0]["voice"] == ("old" if state == "unbound" else "published")
        else:
            assert audio_runtime.speech_to_text_calls == [_WAV]


# spec: explore-installed-apps/plugin-failures-keep-internal-details-private
def test_plugin_failure_during_first_chunk_is_private(
    runtime: _Runtime,
    monkeypatch: pytest.MonkeyPatch,
    audio_runtime: AudioRuntimeObservations,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with runtime.factory.begin() as session:
        app = session.get_one(App, runtime.harness.target_app.id)
        config = AppModelConfig(app_id=app.id, text_to_speech='{"enabled":true,"voice":"echo"}')
        session.add(config)
        session.flush()
        app.app_model_config_id = config.id
    services = _audio_services(runtime)
    monkeypatch.setattr(module, "application_services", lambda: services)

    def fail() -> Iterator[bytes]:
        raise PluginDaemonInnerError(code=852, message="private_marker")
        yield b""

    audio_runtime.tts_result = fail()
    response = runtime.request("text-to-audio")
    _error(response, status=500, code="internal_server_error")
    assert audio_runtime.tts_calls
    assert b"private_marker" not in response.data
    assert "private_marker" not in caplog.text


# spec: explore-installed-apps/installed-audio-rechecks-the-original-installation
# spec: explore-installed-apps/ee-installed-speech-requires-current-user-permission
# spec: explore-installed-apps/execution-requires-active-workspace-membership
@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize("change", ["uninstall", "retarget", "move", "denied", "unavailable", "banned", "seat"])
def test_installed_audio_rechecks_installation_when_reading_new_publication(
    runtime: _Runtime,
    monkeypatch: pytest.MonkeyPatch,
    operation: _Operation,
    change: str,
    audio_runtime: AudioRuntimeObservations,
) -> None:
    services = _audio_services(runtime)
    monkeypatch.setattr(module, "application_services", lambda: services)

    def replace_grant() -> None:
        with runtime.factory.begin() as session:
            installation = session.get_one(InstalledApp, runtime.harness.installed_app.id)
            app = session.get_one(App, installation.app_id)
            if change == "banned":
                session.get_one(Account, runtime.harness.account.id).status = AccountStatus.BANNED
            elif change == "seat":
                membership = session.scalars(
                    select(TenantAccountJoin).where(
                        TenantAccountJoin.account_id == runtime.harness.account.id,
                        TenantAccountJoin.tenant_id == installation.tenant_id,
                    )
                ).one()
                membership.status = TenantAccountJoinStatus.DISABLED
            elif change == "denied":
                runtime.harness.state.allowed = False
            elif change == "unavailable":
                runtime.harness.state.permission_error = WebAppAccessUnavailableError()
            elif change == "uninstall":
                session.delete(installation)
            elif change == "move":
                installation.tenant_id = str(uuid4())
            else:
                installation.app_id = str(uuid4())
            config = AppModelConfig(
                app_id=app.id, speech_to_text='{"enabled":true}', text_to_speech='{"enabled":true,"voice":"new"}'
            )
            session.add(config)
            session.flush()
            app.app_model_config_id = config.id

    change_during_audio_parse(runtime.harness.app, monkeypatch, operation, replace_grant)
    status, code = {
        "banned": (401, "unauthorized"),
        "seat": (401, "unauthorized"),
        "denied": (403, "access_denied"),
        "unavailable": (503, "web_app_access_unavailable"),
    }.get(change, (404, "installed_app_not_found"))
    _error(runtime.request(operation), status=status, code=code)
    assert not audio_runtime.resolutions


def test_schema_failure_falls_back_without_logging_provider_details(
    runtime: _Runtime,
    monkeypatch: pytest.MonkeyPatch,
    audio_runtime: AudioRuntimeObservations,
    caplog: pytest.LogCaptureFixture,
) -> None:
    with runtime.factory.begin() as session:
        app = session.get_one(App, runtime.harness.target_app.id)
        config = AppModelConfig(app_id=app.id, text_to_speech='{"enabled":true,"voice":"echo"}')
        session.add(config)
        session.flush()
        app.app_model_config_id = config.id
    services = _audio_services(runtime)
    monkeypatch.setattr(module, "application_services", lambda: services)

    def fail_schema(_self: PluginModelClient, **_kwargs: object) -> Never:
        raise ValueError("internal_schema_marker")

    monkeypatch.setattr(PluginModelClient, "get_model_schema", fail_schema)
    audio_runtime.tts_result = _WAV
    with caplog.at_level(logging.DEBUG):
        response = runtime.request("text-to-audio")
        assert response.status_code == 200
        assert response.mimetype == "audio/wav"
        assert response.data == _WAV
    assert "TTS model schema unavailable" in caplog.text
    assert "internal_schema_marker" not in caplog.text


# spec: explore-installed-apps/ee-installed-speech-requires-current-user-permission
@pytest.mark.parametrize("operation", _OPERATIONS)
@pytest.mark.parametrize("stage", ["admission", "recheck"])
@pytest.mark.parametrize("result", ["false", {"allowed": False}, None, 1, "internal_policy_marker"])
def test_installed_audio_requires_boolean_permission(
    runtime: _Runtime,
    monkeypatch: pytest.MonkeyPatch,
    audio_runtime: AudioRuntimeObservations,
    caplog: pytest.LogCaptureFixture,
    stage: str,
    operation: _Operation,
    result: object,
) -> None:
    services = _audio_services(runtime)
    monkeypatch.setattr(module, "application_services", lambda: services)
    runtime.harness.state.policy = EnterpriseWebAppAccessPolicyGateway(
        webapp_auth=EnterpriseService.WebAppAuth
    ).is_user_allowed
    parsed = False

    def parsed_input() -> None:
        nonlocal parsed
        parsed = True

    def enterprise_request(_method: str, endpoint: str, **_kwargs: object) -> object:
        assert endpoint == "/webapp/permission"
        return {"result": result if stage == "admission" or parsed else True}

    monkeypatch.setattr(EnterpriseRequest, "send_request", staticmethod(enterprise_request))
    change_during_audio_parse(runtime.harness.app, monkeypatch, operation, parsed_input)
    response = runtime.request(operation)
    _error(response, status=503, code="web_app_access_unavailable")
    assert parsed == (stage == "recheck")
    assert "internal_policy_marker" not in response.text + caplog.text
    assert not audio_runtime.resolutions
