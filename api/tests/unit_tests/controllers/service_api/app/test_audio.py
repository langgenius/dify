"""Service API audio through admission, SQLite and the provider boundary."""

import io
import traceback
from collections.abc import Iterator

import pytest
from flask import Flask, Response
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from controllers.common.errors import InternalServerError
from controllers.service_api import flask_admission
from controllers.service_api.app.audio import AudioApi, TextApi
from controllers.service_api.app.error import (
    AppNotFoundError,
    CompletionRequestError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
)
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from core.logging.context import get_request_id
from core.plugin.entities.plugin_daemon import PluginDaemonInnerError, TTSAudioChunk
from extensions.ext_application_services import ApplicationServices
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError, InvokeError
from models.account import Tenant
from models.enums import ApiTokenType, EndUserType
from models.model import ApiToken, App, AppMode, AppModelConfig, EndUser
from services.auth.api_key_contracts import ServiceApiCredential
from services.errors.audio import AudioProviderError
from tests.helpers.unit.audio_runtime_fixtures import AudioRuntimeObservations, checked_audio_stream
from tests.helpers.unit.model_factories import make_app, make_end_user


@pytest.fixture
def admitted(
    app: Flask, sqlite_session: Session, application_service_graph: ApplicationServices, monkeypatch: pytest.MonkeyPatch
) -> AppModelConfig:
    app.extensions["application_services"] = application_service_graph
    config = AppModelConfig(
        app_id="app-1", speech_to_text='{"enabled":true}', text_to_speech='{"enabled":true,"voice":"configured"}'
    )
    sqlite_session.add(config)
    sqlite_session.flush()
    model = make_app(app_id="app-1", tenant_id="owner", mode=AppMode.CHAT)
    model.app_model_config_id = config.id
    tenant = Tenant(name="Owner")
    tenant.id = model.tenant_id
    token = ApiToken(tenant_id=tenant.id, app_id=model.id, type=ApiTokenType.APP, token="app-test")
    sqlite_session.add_all([model, tenant, token])
    sqlite_session.commit()

    def scope(**_kwargs: object) -> tuple[str, str, ServiceApiCredential]:
        return "owner", "app-1", ServiceApiCredential(token_id=token.id, is_resource_token=False)

    def resolve(*, tenant_id: str, app_id: str, user_id: str | None) -> EndUser:
        assert (tenant_id, app_id) == ("owner", "app-1")
        assert user_id is None
        return make_end_user(
            end_user_id="internal", app_id=app_id, external_user_id="external", end_user_type=EndUserType.SERVICE_API
        )

    monkeypatch.setattr(flask_admission, "resolve_service_api_app_token", scope)
    monkeypatch.setattr("controllers.service_api.wraps.provision_service_api_end_user", resolve)
    return config


@pytest.mark.usefixtures("admitted")
def test_asr_provider_identity(app: Flask, audio_runtime: AudioRuntimeObservations) -> None:
    with app.test_request_context(
        "/audio-to-text", method="POST", data={"file": (io.BytesIO(b"audio"), "test.mp3", "audio/mp3")}
    ):
        assert AudioApi().post() == {"text": audio_runtime.speech_to_text_result}
    assert audio_runtime.speech_to_text_calls == [b"audio"]
    assert audio_runtime.manager_requests[0]["user_id"] == "internal"


@pytest.mark.usefixtures("admitted")
@pytest.mark.parametrize("voice", [None, "", "override"])
def test_tts_voice_and_identity(
    app: Flask, audio_runtime: AudioRuntimeObservations, voice: str | None, sqlite_engine: Engine
) -> None:
    audio_runtime.tts_result = checked_audio_stream(sqlite_engine)
    with app.test_request_context("/text-to-audio", method="POST", json={"text": "hello", "voice": voice}):
        result = TextApi().post()
        assert isinstance(result, Response)
        with result:
            assert result.get_data() == b"ID3" + b"x" * 64 + b"tail"
            assert result.mimetype == "audio/mpeg"
    assert audio_runtime.tts_calls == [{"content_text": "hello", "voice": voice or "configured"}]
    assert audio_runtime.manager_requests[0]["user_id"] == "external"


@pytest.mark.parametrize("voice", [None, "", "override"])
def test_disabled_tts_rejects_voice_override(
    app: Flask,
    admitted: AppModelConfig,
    sqlite_session: Session,
    audio_runtime: AudioRuntimeObservations,
    voice: str | None,
) -> None:
    admitted.text_to_speech = '{"enabled":false}'
    sqlite_session.commit()
    with app.test_request_context("/text-to-audio", method="POST", json={"text": "hello", "voice": voice}):
        with pytest.raises(ValueError, match="TTS is not enabled"):
            TextApi().post()
    assert not audio_runtime.resolutions


@pytest.mark.usefixtures("admitted")
@pytest.mark.parametrize("speech_input", [True, False])
@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (RuntimeError("private"), InternalServerError),
        (QuotaExceededError(), ProviderQuotaExceededError),
        (ProviderTokenNotInitError("missing"), ProviderNotInitializeError),
        (ModelCurrentlyNotSupportError(), ProviderModelCurrentlyNotSupportError),
        (InvokeError(description="error"), CompletionRequestError),
        (ValueError("private plugin details"), InternalServerError),
    ],
)
def test_audio_failure_mapping(
    app: Flask,
    audio_runtime: AudioRuntimeObservations,
    speech_input: bool,
    failure: Exception,
    expected: type[Exception],
    caplog: pytest.LogCaptureFixture,
) -> None:
    audio_runtime.lookup_error = failure
    if speech_input:
        with (
            app.test_request_context(
                "/audio-to-text", method="POST", data={"file": (io.BytesIO(b"audio"), "test.mp3", "audio/mp3")}
            ),
            pytest.raises(expected),
        ):
            AudioApi().post()
    else:
        with app.test_request_context("/text-to-audio", method="POST", json={"text": "hello"}), pytest.raises(expected):
            TextApi().post()
    if expected in (InternalServerError, ProviderNotInitializeError, CompletionRequestError):
        [record] = [r for r in caplog.records if r.name == "services.app.audio.provider_gateway"]
        assert record.__dict__["attributes"] == {
            "stage": "speech_to_text" if speech_input else "text_to_speech",
            "error_type": type(failure).__name__,
            "tenant_id": "owner",
            "app_id": "app-1",
            "request_id": get_request_id(),
        }
        assert record.exc_info is None
        assert "private" not in caplog.text


@pytest.mark.usefixtures("admitted")
def test_tts_changed_owner_is_unavailable_before_provider(
    app: Flask, sqlite_session: Session, audio_runtime: AudioRuntimeObservations
) -> None:
    sqlite_session.get_one(App, "app-1").tenant_id = "other"
    sqlite_session.commit()
    with (
        app.test_request_context("/text-to-audio", method="POST", json={"text": "hello"}),
        pytest.raises(AppNotFoundError),
    ):
        TextApi().post()
    assert not audio_runtime.resolutions


@pytest.mark.usefixtures("admitted")
@pytest.mark.parametrize("kind", ["authorization", "plugin", "mime"])
def test_tts_late_plugin_failure_does_not_expose_detail(
    app: Flask, audio_runtime: AudioRuntimeObservations, kind: str, caplog: pytest.LogCaptureFixture
) -> None:
    closed = False

    def stream() -> Iterator[bytes]:
        nonlocal closed
        try:
            yield b"ID3" + b"x" * 64
            if kind == "mime":
                yield TTSAudioChunk(b"tail", "private_marker")
                return
            if kind == "authorization":
                raise InvokeAuthorizationError("private_marker")
            raise PluginDaemonInnerError(code=852, message="private_marker")
        finally:
            closed = True

    audio_runtime.tts_result = stream()
    with app.test_request_context("/text-to-audio", method="POST", json={"text": "hello"}):
        result = TextApi().post()
        assert isinstance(result, Response)
        with result, pytest.raises((AudioProviderError, InvokeError)) as failure:
            result.get_data()
        assert "private_marker" not in "".join(traceback.format_exception(failure.value))
        assert closed
    assert "private_marker" not in caplog.text
    if kind != "mime":
        [record] = [r for r in caplog.records if r.name == "services.app.audio.provider_gateway"]
        attributes = record.__dict__["attributes"]
        assert attributes["stage"] == "tts_stream"
        assert attributes["app_id"] == "app-1"
        if kind == "authorization":
            assert attributes["error_type"] == "InvokeAuthorizationError"
        else:
            assert attributes["error_type"] == "ValueError"
            assert attributes["cause_type"] == "PluginDaemonInnerError"
        assert record.exc_info is None
