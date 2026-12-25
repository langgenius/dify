"""Exercise web audio handlers through AudioService, SQLite and real plugin model runtimes."""

import json
from datetime import UTC, datetime
from decimal import Decimal
from io import BytesIO

import httpx
import pytest
from flask import Flask, Response
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool
from werkzeug.test import TestResponse

from constants import HEADER_NAME_APP_CODE
from controllers.common.errors import InternalServerError
from controllers.web import bp, wraps
from controllers.web.audio import AudioApi, TextApi
from controllers.web.error import (
    AudioTooLargeError,
    CompletionRequestError,
    NoAudioUploadedError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderQuotaExceededError,
    SpeechToTextDisabledError,
    UnsupportedAudioTypeError,
)
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from extensions.ext_application_services import ApplicationServices
from graphon.model_runtime.errors.invoke import InvokeError
from models.enums import AppStatus, ConversationFromSource, CustomizeTokenStrategy
from models.model import App, AppMode, AppModelConfig, EndUser, Site
from services.app.audio import upload as audio_upload
from services.app.audio.contracts import WebAudioAppRef
from services.enterprise.base import EnterpriseRequest
from services.errors.enterprise import EnterpriseServiceError
from tests.helpers.unit.audio_runtime_fixtures import (
    AudioRuntimeObservations,
    change_during_audio_parse,
    checked_audio_stream,
)
from tests.helpers.unit.model_factories import make_app, make_conversation, make_end_user, make_message


@pytest.fixture
def web_app(sqlite_session: Session, app: Flask, application_service_graph: ApplicationServices) -> App:
    app.extensions["application_services"] = application_service_graph
    config = AppModelConfig(
        app_id="app-1",
        speech_to_text=json.dumps({"enabled": True}),
        text_to_speech=json.dumps({"enabled": True, "voice": "alloy"}),
    )
    sqlite_session.add(config)
    sqlite_session.flush()
    model = make_app(app_id="app-1", tenant_id="tenant-1", mode=AppMode.CHAT)
    model.app_model_config_id = config.id
    site = Site(
        app_id=model.id,
        code="web-code",
        title="App",
        default_language="en-US",
        customize_token_strategy=CustomizeTokenStrategy.NOT_ALLOW,
    )
    sqlite_session.add_all([model, site, _end_user()])
    sqlite_session.commit()
    return model


def _end_user() -> EndUser:
    return make_end_user(end_user_id="eu-1", app_id="app-1", external_user_id="ext-1", name="Web User")


def _web_ref(app: App) -> WebAudioAppRef:
    return WebAudioAppRef(app.id, app.tenant_id, app.mode, "web-code", "eu-1", None)


class TestAudioApi:
    # spec: webapp-runtime-and-conversations/speech-recognition-accepts-common-audio-media-types
    @pytest.mark.parametrize("mime", ["audio/mp3", "audio/mpeg", "audio/x-wav", "audio/mp4"])
    def test_provider_receives_web_identity(
        self,
        mime: str,
        app: Flask,
        web_app: App,
        audio_runtime: AudioRuntimeObservations,
    ) -> None:
        audio_runtime.speech_to_text_result = "hello"
        app.config["RESTX_MASK_HEADER"] = "X-Fields"
        data = {"file": (BytesIO(b"uploaded audio"), "recording", mime)}
        with app.test_request_context(
            "/audio-to-text", method="POST", headers={HEADER_NAME_APP_CODE: "web-code"}, data=data
        ):
            result = AudioApi().post(_web_ref(web_app), "ext-1")

        assert result == {"text": "hello"}
        assert audio_runtime.speech_to_text_calls == [b"uploaded audio"]
        assert audio_runtime.manager_requests[0]["user_id"] == "ext-1"

    @pytest.mark.parametrize(
        ("condition", "expected_error"),
        [
            ("missing", NoAudioUploadedError),
            ("large", AudioTooLargeError),
            ("unsupported", UnsupportedAudioTypeError),
            ("disabled", SpeechToTextDisabledError),
        ],
    )
    def test_invalid_upload_or_disabled_feature(
        self,
        condition: str,
        monkeypatch: pytest.MonkeyPatch,
        expected_error: type[Exception],
        app: Flask,
        web_app: App,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
    ) -> None:
        if condition == "disabled":
            config = web_app.app_model_config_with_session(session=sqlite_session)
            assert config is not None
            config.speech_to_text = json.dumps({"enabled": False})
            sqlite_session.commit()
        monkeypatch.setattr(audio_upload, "FILE_SIZE_LIMIT", 8)
        content = b"x" * 9 if condition == "large" else b"audio"
        mime = "video/mp4" if condition == "unsupported" else "audio/mp3"
        data: dict[str, object] = {} if condition == "missing" else {"file": (BytesIO(content), "test.mp3", mime)}
        with app.test_request_context(
            "/audio-to-text", method="POST", headers={HEADER_NAME_APP_CODE: "web-code"}, data=data
        ):
            with pytest.raises(expected_error):
                AudioApi().post(_web_ref(web_app), "ext-1")
        assert audio_runtime.resolutions == []
        assert audio_runtime.daemon_calls == []

    @pytest.mark.parametrize(
        ("provider_error", "expected_error"),
        [
            (ProviderTokenNotInitError(description="no token"), ProviderNotInitializeError),
            (QuotaExceededError(), ProviderQuotaExceededError),
            (ModelCurrentlyNotSupportError(), ProviderModelCurrentlyNotSupportError),
            (RuntimeError("internal provider failure"), InternalServerError),
            (ValueError("private plugin details"), InternalServerError),
        ],
    )
    def test_provider_failure_mapping(
        self,
        provider_error: Exception,
        expected_error: type[Exception],
        app: Flask,
        web_app: App,
        audio_runtime: AudioRuntimeObservations,
    ) -> None:
        audio_runtime.lookup_error = provider_error
        with app.test_request_context(
            "/audio-to-text",
            method="POST",
            headers={HEADER_NAME_APP_CODE: "web-code"},
            data={"file": (BytesIO(b"audio"), "x.mp3", "audio/mp3")},
        ):
            with pytest.raises(expected_error):
                AudioApi().post(_web_ref(web_app), "ext-1")
        assert len(audio_runtime.resolutions) == 1
        assert audio_runtime.daemon_calls == []

    def test_missing_default_model(self, app: Flask, web_app: App, audio_runtime: AudioRuntimeObservations) -> None:
        audio_runtime.default_available = False
        with app.test_request_context(
            "/audio-to-text",
            method="POST",
            headers={HEADER_NAME_APP_CODE: "web-code"},
            data={"file": (BytesIO(b"audio"), "x.mp3", "audio/mp3")},
        ):
            with pytest.raises(ProviderNotInitializeError):
                AudioApi().post(_web_ref(web_app), "ext-1")


class TestTextApi:
    def test_provider_receives_web_identity(
        self,
        app: Flask,
        sqlite_engine: Engine,
        web_app: App,
        audio_runtime: AudioRuntimeObservations,
    ) -> None:
        audio_runtime.tts_result = checked_audio_stream(sqlite_engine)
        with app.test_request_context(
            "/text-to-audio",
            method="POST",
            headers={HEADER_NAME_APP_CODE: "web-code"},
            json={"text": "hello", "voice": "alloy"},
        ):
            result = TextApi().post(_web_ref(web_app), "ext-1")
            assert isinstance(result, Response)
            try:
                assert result.get_data() == b"ID3" + b"x" * 64 + b"tail"
                assert result.content_type == "audio/mpeg"
            finally:
                result.close()

        assert audio_runtime.tts_calls == [{"content_text": "hello", "voice": "alloy"}]
        assert audio_runtime.manager_requests[0]["user_id"] == "ext-1"

    @pytest.mark.parametrize("owner", ["current", "other-app", "other-user"])
    def test_owned_message_ref(
        self,
        owner: str,
        app: Flask,
        sqlite_session: Session,
        web_app: App,
        audio_runtime: AudioRuntimeObservations,
    ) -> None:
        message_id = "550e8400-e29b-41d4-a716-446655440000"
        message = make_message(
            message_id=message_id,
            app_id="other-app" if owner == "other-app" else web_app.id,
            from_end_user_id="other-user" if owner == "other-user" else "eu-1",
            answer="persisted answer",
            inputs={},
            query="Question",
            message={"role": "user", "content": "Question"},
            message_unit_price=Decimal(0),
            answer_unit_price=Decimal(0),
            currency="USD",
            from_source=ConversationFromSource.API,
        )
        conversation = make_conversation(
            app_id=message.app_id,
            from_source=ConversationFromSource.API,
            from_end_user_id=message.from_end_user_id,
            inputs={},
        )
        conversation.messages.append(message)
        sqlite_session.add(conversation)
        sqlite_session.commit()
        with app.test_request_context(
            "/text-to-audio",
            method="POST",
            headers={HEADER_NAME_APP_CODE: "web-code"},
            json={"text": "ignored input", "message_id": message_id},
        ):
            result = TextApi().post(_web_ref(web_app), "ext-1")
            if owner == "current":
                assert isinstance(result, Response)
                try:
                    assert result.get_data() == b"audio data"
                finally:
                    result.close()
            else:
                assert result is None

        assert audio_runtime.tts_calls == (
            [{"content_text": "persisted answer", "voice": "alloy"}] if owner == "current" else []
        )
        if owner != "current":
            assert audio_runtime.resolutions == []

    @pytest.mark.parametrize(
        ("provider_error", "expected_error"),
        [
            (InvokeError(description="invoke failed"), CompletionRequestError),
            (RuntimeError("internal provider failure"), InternalServerError),
            (ValueError("private plugin details"), InternalServerError),
        ],
    )
    def test_provider_failure_mapping(
        self,
        provider_error: Exception,
        expected_error: type[Exception],
        app: Flask,
        web_app: App,
        audio_runtime: AudioRuntimeObservations,
    ) -> None:
        audio_runtime.lookup_error = provider_error
        with app.test_request_context(
            "/text-to-audio", method="POST", headers={HEADER_NAME_APP_CODE: "web-code"}, json={"text": "hello"}
        ):
            with pytest.raises(expected_error):
                TextApi().post(_web_ref(web_app), "ext-1")

    # spec: webapp-runtime-and-conversations/a-voice-cannot-enable-disabled-web-app-speech
    @pytest.mark.parametrize("voice", [None, "", "echo"])
    def test_disabled_published_voice(
        self,
        app: Flask,
        sqlite_session: Session,
        web_app: App,
        audio_runtime: AudioRuntimeObservations,
        voice: str | None,
    ) -> None:
        config = sqlite_session.get_one(AppModelConfig, web_app.app_model_config_id)
        config.text_to_speech = '{"enabled":false}'
        sqlite_session.commit()
        with app.test_request_context(
            "/text-to-audio",
            method="POST",
            headers={HEADER_NAME_APP_CODE: "web-code"},
            json={"text": "hello", "voice": voice},
        ):
            with pytest.raises(ValueError, match="TTS is not enabled"):
                TextApi().post(_web_ref(web_app), "ext-1")
        assert not audio_runtime.resolutions


_MODE_PATH = "/webapp/access-mode/id"
_PERMISSION_PATH = "/webapp/permission"
_SSO_PATH = "/sso/workspace/last-update-time"


_AUDIO_APP: Flask | None = None


def _get_audio_app() -> Flask:
    global _AUDIO_APP
    if _AUDIO_APP is None:
        flask = Flask(__name__)
        flask.register_blueprint(bp)
        _AUDIO_APP = flask
    return _AUDIO_APP


def _audio_app(
    web_app: App, application_service_graph: ApplicationServices, monkeypatch: pytest.MonkeyPatch, *, enterprise: bool
) -> Flask:
    flask = _get_audio_app()
    monkeypatch.setitem(flask.extensions, "application_services", application_service_graph)
    monkeypatch.setattr(application_service_graph.webapp_access, "_webapp_auth_enabled", enterprise)
    monkeypatch.setattr(wraps, "extract_webapp_passport", lambda _code, _request: "passport")
    monkeypatch.setattr(
        application_service_graph.web_passport._tokens,
        "verify",
        lambda _token: {
            "sub": "Web API Passport",
            "app_code": "web-code",
            "app_id": web_app.id,
            "end_user_id": "eu-1",
            **(
                {"token_source": "webapp", "user_id": "enterprise-user", "auth_type": "internal", "granted_at": 100}
                if enterprise
                else {}
            ),
        },
    )
    return flask


def _request_audio(flask: Flask, operation: str) -> TestResponse:
    client = flask.test_client()
    headers = {HEADER_NAME_APP_CODE: "web-code"}
    if operation == "audio-to-text":
        return client.post(
            "/api/audio-to-text", data={"file": (BytesIO(b"audio"), "a.mp3", "audio/mp3")}, headers=headers
        )
    return client.post("/api/text-to-audio", json={"text": "hello"}, headers=headers)


# spec: webapp-runtime-and-conversations/web-audio-rechecks-passport-access-after-input-parsing
# spec: webapp-runtime-and-conversations/ee-web-app-speech-requires-current-user-permission
@pytest.mark.parametrize("operation", ["audio-to-text", "text-to-audio"])
@pytest.mark.parametrize("change", ["disable", "quota", "code", "user", "denied", "allowed", "sso", "mode"])
def test_web_audio_rechecks_passport_during_publication(
    web_app: App,
    application_service_graph: ApplicationServices,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    audio_runtime: AudioRuntimeObservations,
    operation: str,
    change: str,
) -> None:
    enterprise = change in {"denied", "allowed", "sso", "mode"}
    flask = _audio_app(web_app, application_service_graph, monkeypatch, enterprise=enterprise)
    changed = False
    pool = sqlite_session_factory.kw["bind"].pool
    assert isinstance(pool, QueuePool)

    def enterprise_request(method: str, path: str, *, params: dict[str, str] | None = None) -> object:
        assert enterprise
        assert method == "GET"
        assert pool.checkedout() == 0
        if path == _MODE_PATH:
            assert params == {"appId": web_app.id}
            return {"accessMode": "sso_verified" if changed and change == "mode" else "private"}
        if path == _PERMISSION_PATH:
            assert params == {"userId": "enterprise-user", "appId": web_app.id}
            return {"result": not (changed and change == "denied")}
        assert path == _SSO_PATH
        return datetime.fromtimestamp(150 if changed and change == "sso" else 50, tz=UTC).isoformat()

    monkeypatch.setattr(EnterpriseRequest, "send_request", staticmethod(enterprise_request))
    with sqlite_session_factory.begin() as session:
        config = session.get_one(AppModelConfig, web_app.app_model_config_id)
        config.speech_to_text = config.text_to_speech = '{"enabled":false}'

    def revoke() -> None:
        nonlocal changed
        with sqlite_session_factory.begin() as session:
            target = session.get_one(App, web_app.id)
            if change == "disable":
                target.enable_site = False
            elif change == "quota":
                target.status = AppStatus.DISABLED
            elif change == "code":
                session.scalars(select(Site).where(Site.app_id == target.id)).one().code = "changed"
            elif change == "user":
                session.get_one(EndUser, "eu-1").app_id = "other"
            config = AppModelConfig(
                app_id=target.id, speech_to_text='{"enabled":true}', text_to_speech='{"enabled":true,"voice":"new"}'
            )
            session.add(config)
            session.flush()
            target.app_model_config_id = config.id
        changed = True

    change_during_audio_parse(flask, monkeypatch, operation, revoke)
    response = _request_audio(flask, operation)
    assert changed, response.data
    if change == "allowed":
        assert response.status_code == 200, response.data
        assert response.data
        assert audio_runtime.resolutions
        return
    if change == "quota":
        assert response.status_code == 403, response.data
        assert response.get_json() == {"code": "webapp_disabled", "message": "App unavailable", "status": 403}
        assert response.headers["Cache-Control"] == "no-store"
    else:
        assert response.status_code == (401 if enterprise else 404), response.data
        assert response.get_json()["code"] == ("web_app_access_denied" if enterprise else "app_not_found")
    assert not audio_runtime.resolutions


_MODE_FAILURES = [
    (_MODE_PATH, {"accessMode": "internal_policy_marker"}),
    (_MODE_PATH, {"accessMode": ["internal_policy_marker"]}),
    (_MODE_PATH, {"unexpected": "internal_policy_marker"}),
    (_MODE_PATH, httpx.ReadTimeout("internal_policy_marker")),
    (_MODE_PATH, EnterpriseServiceError("internal_policy_marker")),
]
_USER_FAILURES: list[tuple[str, dict[str, object] | str]] = [
    (_PERMISSION_PATH, {"result": "false"}),
    (_PERMISSION_PATH, {"result": {"allowed": False}}),
    (_PERMISSION_PATH, {"result": None}),
    (_PERMISSION_PATH, {}),
    (_SSO_PATH, "2023-01-01T00:00:00"),
    (_SSO_PATH, {"time": "internal_policy_marker"}),
]


@pytest.mark.parametrize("operation", ["audio-to-text", "text-to-audio"])
@pytest.mark.parametrize(
    ("stage", "endpoint", "payload"),
    [
        (stage, endpoint, payload)
        for stage in ("admission", "recheck", "challenge")
        for endpoint, payload in (_MODE_FAILURES if stage == "challenge" else _MODE_FAILURES + _USER_FAILURES)
    ],
)
# spec: webapp-auth-and-passport/ee-invalid-access-policy-responses-cannot-grant-access
def test_web_audio_rejects_invalid_enterprise_policy(
    web_app: App,
    application_service_graph: ApplicationServices,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    audio_runtime: AudioRuntimeObservations,
    operation: str,
    stage: str,
    endpoint: str,
    payload: object,
) -> None:
    flask = _audio_app(web_app, application_service_graph, monkeypatch, enterprise=True)
    if stage == "challenge":
        monkeypatch.setattr(wraps, "extract_webapp_passport", lambda *_: None)
    parsed = False

    def parsed_input() -> None:
        nonlocal parsed
        parsed = True

    def enterprise_request(_method: str, path: str, **_kwargs: object) -> object:
        if path == endpoint and (stage != "recheck" or parsed):
            if isinstance(payload, Exception):
                raise payload
            return payload
        return {
            _MODE_PATH: {"accessMode": "private"},
            _PERMISSION_PATH: {"result": True},
            _SSO_PATH: "1970-01-01T00:00:01Z",
        }[path]

    monkeypatch.setattr(EnterpriseRequest, "send_request", staticmethod(enterprise_request))
    change_during_audio_parse(flask, monkeypatch, operation, parsed_input)
    response = _request_audio(flask, operation)
    assert response.status_code == 503, response.data
    assert response.get_json()["code"] == "web_app_access_unavailable"
    assert parsed == (stage == "recheck")
    assert "internal_policy_marker" not in response.text + caplog.text
    assert not audio_runtime.resolutions
