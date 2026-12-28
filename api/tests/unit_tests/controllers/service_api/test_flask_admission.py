"""Exercise Service API personal-auth admission with persisted apps and real services."""

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from io import BytesIO
from uuid import uuid4

import pytest
from flask import Flask, request_finished
from flask_login import LoginManager, user_logged_in
from flask_restx import Namespace, Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.trace import SpanKind
from sqlalchemy import Engine, delete, event, select, text
from sqlalchemy.orm import Session, scoped_session, sessionmaker

from controllers.service_api import bp as service_api_blueprint
from controllers.service_api import wraps
from controllers.service_api.flask_admission import (
    service_api_account_admission,
    service_api_app_admission,
    service_api_end_user_admission,
)
from controllers.service_api.wraps import FetchUserArg, WhereisUserArg, validate_app_token
from core.logging.context import LoggingContext, get_logging_context
from extensions import ext_request_logging
from extensions.ext_application_services import ApplicationServices
from libs.external_api import ExternalApi
from machinery.context import AppRequestContext, ServiceApiAccountRequestContext, ServiceApiEndUserContext
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole, TenantStatus
from models.enums import ApiTokenType, EndUserType
from models.model import ApiToken, App, AppMode, EndUser
from models.resource_access_token import (
    ResourceAccessToken,
    ResourceAccessTokenRelation,
    ResourceAccessTokenResourceType,
)
from models.workflow import Workflow, WorkflowRun, WorkflowType
from services.app.audio import upload as audio_upload
from tests.helpers.unit.audio_runtime_fixtures import AudioRuntimeObservations, change_during_audio_parse


@dataclass(frozen=True)
class AdmissionApp:
    flask: Flask
    app_id: str
    tenant_id: str
    account_id: str
    token: str
    logins: list[str]
    fetch_from: WhereisUserArg


@pytest.fixture
def admission_app(
    app: Flask,
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    account_application_services: ApplicationServices,
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
) -> Iterator[AdmissionApp]:
    mode, token_kind, fetch_from = request.param
    tenant = Tenant(name="API workspace")
    account = Account(name="Owner", email="owner@example.com")
    app_model = App(tenant_id=tenant.id, name="API app", mode=mode, enable_api=True, enable_site=True)
    token = (
        ResourceAccessToken(
            tenant_id=tenant.id,
            name="API integration",
            token=f"sk-{uuid4()}",
            track_id=uuid4().hex,
            created_by=account.id,
        )
        if token_kind == "resource"
        else ApiToken(tenant_id=tenant.id, app_id=app_model.id, token=f"app-{uuid4()}", type=ApiTokenType.APP)
    )
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                tenant,
                account,
                app_model,
                token,
                TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER),
            ]
        )
        session.flush()
        if isinstance(token, ResourceAccessToken):
            session.add(
                ResourceAccessTokenRelation(
                    token_id=token.id, resource_type=ResourceAccessTokenResourceType.APP, app_id=app_model.id
                )
            )

    monkeypatch.setitem(app.extensions, "application_services", account_application_services)
    monkeypatch.setitem(wraps.db._app_engines, app, {None: sqlite_engine})
    session_proxy = scoped_session(sqlite_session_factory)
    monkeypatch.setattr(wraps.db, "session", session_proxy)
    LoginManager(app)
    ext_request_logging.init_app(app)
    logins: list[str] = []

    def record_login(sender: Flask, *, user: Account | EndUser) -> None:
        assert sender is app
        logins.append(user.id)

    user_logged_in.connect(record_login, sender=app)
    fetch_user_arg = FetchUserArg(fetch_from=fetch_from, required=False)
    namespace = Namespace("admission", path="/")

    @namespace.route("/scalar")
    class ScalarUser(Resource):
        @service_api_end_user_admission(fetch_user_arg=fetch_user_arg)
        def post(self, context: ServiceApiEndUserContext) -> dict[str, str]:
            return {"end_user_id": context.end_user_id}

    @namespace.route("/legacy")
    class LegacyUser(Resource):
        @validate_app_token(fetch_user_arg=fetch_user_arg)
        def post(self, app_model: App, end_user: EndUser) -> dict[str, str]:
            assert end_user.app_id == app_model.id
            return {"end_user_id": end_user.id}

    @namespace.route("/app-only")
    class AppOnly(Resource):
        @service_api_app_admission
        def post(self, context: AppRequestContext) -> dict[str, str]:
            return {"app_id": context.app_id}

    @namespace.route("/account-only")
    class AccountOnly(Resource):
        @service_api_account_admission
        def post(self, context: ServiceApiAccountRequestContext) -> dict[str, str]:
            return {"account_id": context.account_id}

    @namespace.route("/legacy-account-only")
    class LegacyAccountOnly(Resource):
        @validate_app_token
        def post(self, app_model: App) -> dict[str, str]:
            return {"app_id": app_model.id}

    api = ExternalApi(app)
    api.add_namespace(namespace)
    try:
        yield AdmissionApp(app, app_model.id, tenant.id, account.id, token.token, logins, fetch_from)
    finally:
        user_logged_in.disconnect(record_login, sender=app)
        session_proxy.remove()


@pytest.mark.parametrize("admission_app", [(AppMode.WORKFLOW, "app", WhereisUserArg.JSON)], indirect=True)
def test_service_admission_correlates_only_resolved_identities(
    admission_app: AdmissionApp, sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    config_overrides(ENABLE_OTEL=True, REQUEST_ID_TRUSTED_PROXY_CIDRS="192.0.2.1/32")
    _publish(admission_app, sqlite_session_factory, credential_source="workspace")
    tracer = TracerProvider().get_tracer(__name__)
    snapshots: list[LoggingContext] = []

    def capture(_sender: Flask, **_extra: object) -> None:
        snapshots.append(get_logging_context())

    client = admission_app.flask.test_client()
    with request_finished.connected_to(capture, admission_app.flask):
        for route, user_type in (
            ("account-only", "account"),
            ("legacy-account-only", "account"),
            ("scalar", "enduser"),
            ("legacy", "enduser"),
            ("app-only", "service"),
        ):
            headers = {"Authorization": f"Bearer {admission_app.token}", "X-Request-ID": route}
            with tracer.start_as_current_span(route, kind=SpanKind.SERVER) as span:
                response = client.post(
                    f"/{route}",
                    headers=headers,
                    json={"user": "external-user"},
                    environ_overrides={"REMOTE_ADDR": "192.0.2.1"},
                )
            assert response.status_code == 200
            assert get_logging_context() == LoggingContext()
            context = snapshots.pop()
            assert context.attributes() == {"request_id": route, "app_id": admission_app.app_id}
            assert isinstance(span, ReadableSpan)
            assert span.attributes is not None
            assert span.attributes["dify.request_id"] == route
            assert span.attributes["dify.app_id"] == admission_app.app_id
            assert span.attributes["dify.tenant_id"] == context.identity.tenant_id == admission_app.tenant_id
            assert span.attributes["dify.user_type"] == context.identity.user_type == user_type
            if user_type == "service":
                assert not context.identity.user_id
                assert "dify.user_id" not in span.attributes
            else:
                expected = admission_app.account_id if user_type == "account" else response.get_json()["end_user_id"]
                assert span.attributes["dify.user_id"] == context.identity.user_id == expected
            assert admission_app.token not in str(span.attributes)


def _publish(
    application: AdmissionApp,
    factory: sessionmaker[Session],
    *,
    credential_source: str,
    version: str = "published",
    features: str = "{}",
    during_publish: Callable[[Session, App], None] | None = None,
) -> str:
    with factory.begin() as session:
        app = session.get_one(App, application.app_id)
        workflow = Workflow.new(
            tenant_id=application.tenant_id,
            app_id=application.app_id,
            type=WorkflowType.CHAT if app.mode == AppMode.ADVANCED_CHAT else WorkflowType.WORKFLOW,
            version=version,
            graph=json.dumps(
                {"nodes": [{"id": "tool", "data": {"type": "tool", "credential_source": credential_source}}]}
            ),
            features=features,
            created_by=application.account_id,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )
        session.add(workflow)
        if version != Workflow.VERSION_DRAFT:
            app.workflow_id = workflow.id
        if during_publish:
            during_publish(session, app)
        return workflow.id


@pytest.mark.parametrize(
    "admission_app",
    [
        (mode, token_kind, fetch_from)
        for mode in (AppMode.WORKFLOW, AppMode.ADVANCED_CHAT)
        for token_kind in ("app", "resource")
        for fetch_from in WhereisUserArg
    ],
    indirect=True,
)
@pytest.mark.parametrize("route", ["scalar", "legacy"])
def test_end_user_auth_is_forbidden_before_identity_or_payload_resolution(
    admission_app: AdmissionApp, sqlite_session_factory: sessionmaker[Session], route: str
) -> None:
    _publish(admission_app, sqlite_session_factory, credential_source="end_user")
    existing_user = EndUser(
        tenant_id=admission_app.tenant_id,
        app_id=admission_app.app_id,
        type=EndUserType.APP_DEPLOY,
        session_id="existing-user",
    )
    with sqlite_session_factory.begin() as session:
        session.add(existing_user)

    client = admission_app.flask.test_client()
    headers = {"Authorization": f"Bearer {admission_app.token}"}
    payloads: tuple[dict[str, str], ...] = ({"user": "existing-user"}, {"user": "new-user"}, {})
    for payload in payloads:
        response = (
            client.post(f"/{route}", headers=headers, data=payload)
            if admission_app.fetch_from == WhereisUserArg.FORM
            else client.post(f"/{route}", headers=headers, query_string=payload, json=payload)
        )
        assert response.status_code == 403
        assert response.json == {
            "code": "forbidden",
            "message": "Service API end-user access is unavailable for apps that require EndUser authentication.",
            "status": 403,
        }

    response = client.post(f"/{route}", headers=headers, data="invalid json", content_type="application/json")
    assert response.status_code == 403
    assert admission_app.logins == []
    with sqlite_session_factory() as session:
        users = session.scalars(select(EndUser)).all()
        assert len(users) == 1
        assert users[0].id == existing_user.id
        assert users[0].type == EndUserType.APP_DEPLOY


@pytest.mark.parametrize(
    "admission_app",
    [(AppMode.WORKFLOW, "app", WhereisUserArg.JSON), (AppMode.ADVANCED_CHAT, "resource", WhereisUserArg.JSON)],
    indirect=True,
)
@pytest.mark.parametrize("route", ["scalar", "legacy"])
def test_draft_auth_does_not_block_workspace_publication_and_republication_takes_effect(
    admission_app: AdmissionApp, sqlite_session_factory: sessionmaker[Session], route: str
) -> None:
    _publish(admission_app, sqlite_session_factory, credential_source="workspace")
    _publish(admission_app, sqlite_session_factory, credential_source="end_user", version=Workflow.VERSION_DRAFT)
    client = admission_app.flask.test_client()
    headers = {"Authorization": f"Bearer {admission_app.token}"}

    response = client.post(f"/{route}", headers=headers, json={"user": "api-user"})
    assert response.status_code == 200
    assert response.json is not None
    end_user_id = response.json["end_user_id"]
    assert len(admission_app.logins) == 1
    with sqlite_session_factory() as session:
        user = session.get_one(EndUser, end_user_id)
        assert user.type == EndUserType.SERVICE_API
        assert user.session_id == "api-user"

    _publish(admission_app, sqlite_session_factory, credential_source="end_user", version="next")
    response = client.post(f"/{route}", headers=headers, json={"user": "api-user"})
    assert response.status_code == 403
    assert len(admission_app.logins) == 1

    _publish(admission_app, sqlite_session_factory, credential_source="workspace", version="restored")
    response = client.post(f"/{route}", headers=headers, json={"user": "api-user"})
    assert response.status_code == 200
    assert response.json is not None
    assert response.json["end_user_id"] == end_user_id


@pytest.mark.parametrize(
    "admission_app",
    [(AppMode.WORKFLOW, "app", WhereisUserArg.JSON), (AppMode.ADVANCED_CHAT, "resource", WhereisUserArg.JSON)],
    indirect=True,
)
def test_end_user_auth_preserves_app_and_account_only_access(
    admission_app: AdmissionApp, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _publish(admission_app, sqlite_session_factory, credential_source="end_user")
    client = admission_app.flask.test_client()
    headers = {"Authorization": f"Bearer {admission_app.token}"}

    assert client.post("/app-only", headers=headers).json == {"app_id": admission_app.app_id}
    assert client.post("/account-only", headers=headers).json == {"account_id": admission_app.account_id}
    assert admission_app.logins == []
    assert client.post("/legacy-account-only", headers=headers).json == {"app_id": admission_app.app_id}
    assert len(admission_app.logins) == 1
    assert admission_app.logins[0] == admission_app.account_id
    with sqlite_session_factory() as session:
        assert session.scalar(select(EndUser.id)) is None


@pytest.mark.parametrize(
    "admission_app",
    [
        (mode, token_kind, WhereisUserArg.JSON)
        for mode in (AppMode.WORKFLOW, AppMode.ADVANCED_CHAT)
        for token_kind in ("app", "resource")
    ],
    indirect=True,
)
@pytest.mark.parametrize("response_mode", ["blocking", "streaming"])
def test_actual_execution_route_rejects_personal_auth_in_historical_version(
    admission_app: AdmissionApp,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    response_mode: str,
) -> None:
    config_overrides(APP_DEFAULT_ACTIVE_REQUESTS=0, APP_MAX_ACTIVE_REQUESTS=0)
    protected_id = _publish(admission_app, sqlite_session_factory, credential_source="end_user", version="old")
    _publish(admission_app, sqlite_session_factory, credential_source="workspace", version="current")
    admission_app.flask.register_blueprint(service_api_blueprint)
    with sqlite_session_factory() as session:
        app_model = session.get_one(App, admission_app.app_id)
        mode = app_model.mode
    payload: dict[str, object] = {"inputs": {}, "user": "api-user", "response_mode": response_mode}
    if mode == AppMode.ADVANCED_CHAT:
        route = "/v1/chat-messages"
        payload.update(query="Hello", workflow_id=protected_id)
    else:
        route = f"/v1/workflows/{protected_id}/run"

    response = admission_app.flask.test_client().post(
        route, headers={"Authorization": f"Bearer {admission_app.token}"}, json=payload
    )

    assert response.status_code == 403
    assert response.json == {
        "code": "forbidden",
        "message": "Service API end-user access is unavailable for apps that require EndUser authentication.",
        "status": 403,
    }
    with sqlite_session_factory() as session:
        assert session.scalar(select(WorkflowRun.id)) is None


@pytest.mark.parametrize("admission_app", [(AppMode.CHAT, "app", WhereisUserArg.JSON)], indirect=True)
@pytest.mark.parametrize(
    ("body", "status"),
    [
        ("[]", 400),
        ("null", 400),
        ('{"user":"n1"}', 422),
        ('{"user":"n1","text":"   "}', 422),
        ('{"user":"n1","text":{}}', 422),
        ('{"user":"n1","message_id":"not-a-uuid","text":"valid"}', 422),
        ('{"user":"n1","message_id":""}', 422),
        ('{"message_id":"","text":"valid"}', 422),
        ('{"user":null,"text":"valid"}', 400),
        ('{"user":{},"text":"ok"}', 400),
    ],
)
def test_audio_rejects_invalid_json_before_creating_user(
    admission_app: AdmissionApp, sqlite_session_factory: sessionmaker[Session], body: str, status: int
) -> None:
    admission_app.flask.register_blueprint(service_api_blueprint)
    client = admission_app.flask.test_client()
    path = "/v1/text-to-audio"
    assert client.post(path, data=body, content_type="application/json").status_code == 401
    response = client.post(
        path, data=body, content_type="application/json", headers={"Authorization": f"Bearer {admission_app.token}"}
    )
    assert response.status_code == status, response.data
    assert not admission_app.logins
    with sqlite_session_factory() as session:
        assert session.scalar(select(EndUser.id).where(EndUser.app_id == admission_app.app_id)) is None


@pytest.mark.parametrize("admission_app", [(AppMode.ADVANCED_CHAT, "app", WhereisUserArg.JSON)], indirect=True)
def test_audio_personal_auth_precedes_json_validation(
    admission_app: AdmissionApp, sqlite_session_factory: sessionmaker[Session]
) -> None:
    _publish(admission_app, sqlite_session_factory, credential_source="end_user")
    admission_app.flask.register_blueprint(service_api_blueprint)
    response = admission_app.flask.test_client().post(
        "/v1/text-to-audio", json=[], headers={"Authorization": f"Bearer {admission_app.token}"}
    )
    assert response.status_code == 403
    assert not admission_app.logins


@pytest.mark.parametrize("admission_app", [(AppMode.ADVANCED_CHAT, "app", WhereisUserArg.FORM)], indirect=True)
@pytest.mark.parametrize("filename", ["recording.mp3", "recording.wav", "recording.m4a"])
def test_asr_accepts_client_detected_media_type(
    admission_app: AdmissionApp,
    sqlite_session_factory: sessionmaker[Session],
    audio_runtime: AudioRuntimeObservations,
    filename: str,
) -> None:
    _publish(
        admission_app,
        sqlite_session_factory,
        credential_source="workspace",
        features='{"speech_to_text":{"enabled":true}}',
    )
    admission_app.flask.register_blueprint(service_api_blueprint)
    response = admission_app.flask.test_client().post(
        "/v1/audio-to-text",
        data={"file": (BytesIO(b"recording"), filename), "user": "caller"},
        headers={"Authorization": f"Bearer {admission_app.token}"},
    )
    assert response.status_code == 200, response.data
    assert response.get_json() == {"text": audio_runtime.speech_to_text_result}
    assert audio_runtime.speech_to_text_calls == [b"recording"]


@pytest.mark.parametrize("admission_app", [(AppMode.CHAT, "app", WhereisUserArg.FORM)], indirect=True)
@pytest.mark.parametrize(
    ("data", "mime", "status", "code"),
    [
        (None, "audio/mp3", 400, "no_audio_uploaded"),
        (b"", "audio/mp3", 400, "no_audio_uploaded"),
        (b"a", "video/mp4", 415, "unsupported_audio_type"),
        (b"12345", "audio/mp3", 413, "audio_too_large"),
    ],
)
def test_asr_rejects_invalid_upload_before_identity_and_feature_check(
    admission_app: AdmissionApp,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    audio_runtime: AudioRuntimeObservations,
    data: bytes | None,
    mime: str,
    status: int,
    code: str,
) -> None:
    monkeypatch.setattr(audio_upload, "FILE_SIZE_LIMIT", 4)
    admission_app.flask.register_blueprint(service_api_blueprint)
    fields: dict[str, object] = {"user": "trial"}
    if data is not None:
        fields["file"] = (BytesIO(data), "recording.mp3", mime)
    response = admission_app.flask.test_client().post(
        "/v1/audio-to-text", data=fields, headers={"Authorization": f"Bearer {admission_app.token}"}
    )
    assert response.status_code == status, response.data
    assert response.get_json()["code"] == code
    assert not admission_app.logins
    assert not audio_runtime.resolutions
    with sqlite_session_factory() as session:
        assert session.scalar(select(EndUser.id).where(EndUser.app_id == admission_app.app_id)) is None


@pytest.mark.parametrize(
    "admission_app", [(AppMode.ADVANCED_CHAT, kind, WhereisUserArg.JSON) for kind in ("app", "resource")], indirect=True
)
@pytest.mark.parametrize("path", ["audio-to-text", "text-to-audio"])
@pytest.mark.parametrize(
    "stage",
    [
        "parse",
        "login",
        "unchanged",
        "app_api_disabled",
        "app_abnormal_status",
        "workspace_archived",
        "disable_on_login",
        "revoke_on_login",
        "revoke_token",
    ],
)
def test_service_audio_uses_only_an_authorized_publication(
    admission_app: AdmissionApp,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    audio_runtime: AudioRuntimeObservations,
    path: str,
    stage: str,
) -> None:
    def disable(session: Session, app: App) -> None:
        if stage in {"revoke_token", "revoke_on_login"}:
            if admission_app.token.startswith("sk-"):
                session.execute(delete(ResourceAccessTokenRelation).where(ResourceAccessTokenRelation.app_id == app.id))
            else:
                session.execute(delete(ApiToken).where(ApiToken.token == admission_app.token))
        elif stage == "workspace_archived":
            session.get_one(Tenant, app.tenant_id).status = TenantStatus.ARCHIVE
        elif stage == "app_abnormal_status":
            session.execute(text("UPDATE apps SET status = 'abnormal' WHERE id = :id"), {"id": app.id})
        else:
            app.enable_api = False

    def publish(source: str, *, revoke: bool = False, enabled: bool = True) -> None:
        _publish(
            admission_app,
            sqlite_session_factory,
            credential_source=source,
            features=json.dumps(
                {"text_to_speech": {"enabled": enabled, "voice": source}, "speech_to_text": {"enabled": enabled}}
            ),
            during_publish=disable if revoke else None,
        )

    revoke = stage in {"app_api_disabled", "app_abnormal_status", "workspace_archived", "revoke_token"}
    publish("workspace", enabled=not revoke)
    flask = admission_app.flask
    flask.register_blueprint(service_api_blueprint)
    if stage == "parse" or revoke:
        change_during_audio_parse(
            flask, monkeypatch, path, lambda: publish("workspace" if revoke else "end_user", revoke=revoke)
        )

    def on_login(sender: Flask, *, user: EndUser) -> None:
        assert sender is flask
        assert user.app_id == admission_app.app_id
        if stage == "login":
            publish("end_user")
        if stage in {"disable_on_login", "revoke_on_login"}:
            with sqlite_session_factory.begin() as session:
                disable(session, session.get_one(App, user.app_id))

    with user_logged_in.connected_to(on_login, sender=flask):
        client = flask.test_client()
        headers = {"Authorization": f"Bearer {admission_app.token}"}
        if path == "text-to-audio":
            response = client.post("/v1/text-to-audio", json={"text": "hello", "user": "caller"}, headers=headers)
        else:
            response = client.post(
                "/v1/audio-to-text",
                data={"file": (BytesIO(b"abc"), "a.mp3", "audio/mp3"), "user": "caller"},
                headers=headers,
            )
    if stage == "unchanged":
        assert response.status_code == 200, response.data
        assert response.data
        assert audio_runtime.resolutions
    else:
        assert response.status_code == (403 if stage == "parse" or revoke else 400), response.data
        if revoke:
            assert response.get_json()["code"] == ("app_not_found" if stage == "revoke_token" else stage)
        assert not audio_runtime.resolutions
        if stage == "parse" or revoke:
            assert not admission_app.logins
            with sqlite_session_factory() as session:
                assert session.scalar(select(EndUser.id).where(EndUser.app_id == admission_app.app_id)) is None


@pytest.mark.parametrize("admission_app", [(AppMode.ADVANCED_CHAT, "app", WhereisUserArg.JSON)], indirect=True)
def test_valid_missing_message_is_null_without_model(
    admission_app: AdmissionApp, sqlite_session_factory: sessionmaker[Session], audio_runtime: AudioRuntimeObservations
) -> None:
    workflow_id = _publish(admission_app, sqlite_session_factory, credential_source="workspace")
    with sqlite_session_factory.begin() as session:
        session.get_one(Workflow, workflow_id)._features = '{"text_to_speech":{"enabled":true}}'
    admission_app.flask.register_blueprint(service_api_blueprint)
    response = admission_app.flask.test_client().post(
        "/v1/text-to-audio",
        json={"message_id": str(uuid4()), "user": "caller"},
        headers={"Authorization": f"Bearer {admission_app.token}"},
    )
    assert response.status_code == 200, response.data
    assert response.is_json
    assert response.get_json() is None
    assert not audio_runtime.resolutions


@pytest.mark.parametrize("admission_app", [(AppMode.ADVANCED_CHAT, "app", WhereisUserArg.JSON)], indirect=True)
@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("graph", ["", "internal_graph_marker"])
def test_service_audio_lifecycle_precedes_graph_decoding(
    admission_app: AdmissionApp,
    sqlite_session_factory: sessionmaker[Session],
    audio_runtime: AudioRuntimeObservations,
    enabled: bool,
    graph: str,
) -> None:
    workflow_id = _publish(admission_app, sqlite_session_factory, credential_source="workspace")
    with sqlite_session_factory.begin() as session:
        session.get_one(Workflow, workflow_id).graph = graph
        session.get_one(App, admission_app.app_id).enable_api = enabled
    admission_app.flask.register_blueprint(service_api_blueprint)
    response = admission_app.flask.test_client().post(
        "/v1/text-to-audio",
        json={"user": "caller", "text": "hello"},
        headers={"Authorization": f"Bearer {admission_app.token}"},
    )
    assert response.status_code == (400 if enabled else 403)
    assert response.get_json()["code"] == ("app_unavailable" if enabled else "app_api_disabled")
    assert b"internal_graph_marker" not in response.data
    assert not audio_runtime.resolutions
    assert not admission_app.logins
    with sqlite_session_factory() as session:
        assert session.scalar(select(EndUser.id).where(EndUser.app_id == admission_app.app_id)) is None


@pytest.mark.parametrize("admission_app", [(AppMode.ADVANCED_CHAT, "resource", WhereisUserArg.JSON)], indirect=True)
def test_audio_binding_rechecks_do_not_repeat_resource_token_usage(
    admission_app: AdmissionApp, sqlite_session_factory: sessionmaker[Session], audio_runtime: AudioRuntimeObservations
) -> None:
    _publish(
        admission_app,
        sqlite_session_factory,
        credential_source="workspace",
        features='{"text_to_speech":{"enabled":true,"voice":"echo"}}',
    )
    admission_app.flask.register_blueprint(service_api_blueprint)
    updates: list[str] = []

    def track_usage(_mapper, _connection, token: ResourceAccessToken) -> None:
        if token.last_used_at is not None:
            updates.append(token.id)

    event.listen(ResourceAccessToken, "after_update", track_usage)
    try:
        response = admission_app.flask.test_client().post(
            "/v1/text-to-audio", json={"text": "hello"}, headers={"Authorization": f"Bearer {admission_app.token}"}
        )
        assert response.status_code == 200, response.data
        assert response.data
    finally:
        event.remove(ResourceAccessToken, "after_update", track_usage)
    assert audio_runtime.tts_calls == [{"content_text": "hello", "voice": "echo"}]
    assert len(updates) == 1


@pytest.mark.parametrize(
    "admission_app", [(AppMode.ADVANCED_CHAT, kind, WhereisUserArg.JSON) for kind in ("app", "resource")], indirect=True
)
@pytest.mark.parametrize(
    ("method", "path"), [("POST", "audio-to-text"), ("POST", "text-to-audio"), ("GET", "parameters")]
)
def test_abnormal_app_status_is_private_before_token_admission(
    admission_app: AdmissionApp,
    sqlite_session_factory: sessionmaker[Session],
    audio_runtime: AudioRuntimeObservations,
    caplog: pytest.LogCaptureFixture,
    method: str,
    path: str,
) -> None:
    with sqlite_session_factory.begin() as session:
        session.execute(
            text("UPDATE apps SET status = 'retired_status_marker' WHERE id = :id"), {"id": admission_app.app_id}
        )
    admission_app.flask.register_blueprint(service_api_blueprint)
    response = admission_app.flask.test_client().open(
        f"/v1/{path}", method=method, headers={"Authorization": f"Bearer {admission_app.token}"}
    )
    assert response.status_code == 403, response.data
    assert response.get_json()["code"] == ("forbidden" if path == "parameters" else "app_abnormal_status")
    assert b"retired_status_marker" not in response.data
    assert "retired_status_marker" not in caplog.text
    assert not admission_app.logins
    assert not audio_runtime.resolutions
