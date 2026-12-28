from __future__ import annotations

import io
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import StrEnum
from functools import cache
from http import HTTPStatus
from uuid import UUID, uuid4

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from redis import Redis
from sqlalchemy import Engine, event, select, text
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker
from werkzeug.test import TestResponse

from constants import HEADER_NAME_CSRF_TOKEN
from controllers.common.rbac import RBACPermission
from controllers.console.app.audio import (
    ChatMessageAudioApi,
    ChatMessageTextApi,
    TextModesApi,
    WorkflowDictationApi,
)
from controllers.console.app.error import SpeechToTextDisabledError
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from enums import DeploymentEdition
from enums.agent import AgentConfigDraftType
from extensions.ext_application_services import build_application_services
from extensions.ext_login import DifyLoginManager, load_user_from_request, unauthorized_handler
from extensions.ext_redis import RedisClientWrapper
from graphon.model_runtime.errors.invoke import InvokeError
from libs.datetime_utils import naive_utc_now
from libs.external_api import ExternalApi
from libs.passport import PassportService
from libs.token import _real_cookie_name, generate_csrf_token
from models import Account, App, AppMode, AppModelConfig, Message, Tenant, TenantAccountJoin
from models.account import AccountStatus, TenantAccountRole, TenantStatus
from models.agent import Agent, AgentConfigDraft, AgentConfigSnapshot, AgentKind, AgentScope, AgentSource, AgentStatus
from models.agent_config_entities import AgentSoulConfig
from models.enums import ConversationFromSource
from models.workflow import Workflow, WorkflowType
from services.app.audio import provider_gateway as audio_provider_gateway
from services.enterprise.rbac_service import RBACService
from tests.helpers.unit.audio_runtime_fixtures import AudioRuntimeObservations, change_during_audio_parse
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_app, make_conversation, make_message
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


class _RunPermission(StrEnum):
    GRANTED = "granted"
    DENIED = "denied"
    REVOKED = "revoked"


def _record_access(
    monkeypatch: pytest.MonkeyPatch, client: FlaskClient, endpoint: str, permission: _RunPermission
) -> list[tuple[str, str]]:
    """Record each decision and optionally revoke the grant during request parsing."""
    calls: list[tuple[str, str]] = []
    allowed = permission != _RunPermission.DENIED

    def revoke() -> None:
        nonlocal allowed
        allowed = False

    if permission == _RunPermission.REVOKED:
        change_during_audio_parse(client.application, monkeypatch, endpoint, revoke)

    def check(tenant_id: str, account_id: str, *, scene: str, resource_id: str, resource_type: str) -> bool:
        assert tenant_id
        assert account_id
        assert resource_type
        calls.append((scene, resource_id))
        return allowed

    monkeypatch.setattr(RBACService.CheckAccess, "check", staticmethod(check))
    return calls


@pytest.mark.parametrize(
    ("scope", "exists", "endpoint"),
    [
        (scope, exists, endpoint)
        for scope, exists in (
            (AgentScope.ROSTER, True),
            (AgentScope.WORKFLOW_ONLY, True),
            (AgentScope.WORKFLOW_ONLY, False),
        )
        for endpoint in ("audio-to-text", "text-to-audio")
    ],
)
@pytest.mark.parametrize("permission", list(_RunPermission))
# spec: agent-v2-authoring/ee-agent-speech-input-rejects-unauthorized-callers-without-provisioning
# spec: agent-v2-authoring/ee-revoked-run-permission-blocks-agent-audio
def test_agent_audio_checks_agent_before_runtime_lookup(
    endpoint: str,
    harness: Harness,
    sqlite_session: Session,
    scope: AgentScope,
    exists: bool,
    permission: _RunPermission,
    monkeypatch: pytest.MonkeyPatch,
    persistence_events: list[str],
    audio_runtime: AudioRuntimeObservations,
) -> None:
    agent = _agent(harness, scope)
    if exists:
        sqlite_session.add(make_app(tenant_id=harness.tenant_id, app_id="runtime-app-1", mode=AppMode.AGENT))
    else:
        agent.backing_app_id = None
    sqlite_session.add_all(
        [
            agent,
            AgentConfigDraft(
                tenant_id=harness.tenant_id,
                agent_id=str(AGENT_ID),
                draft_type=AgentConfigDraftType.DRAFT,
                draft_owner_key="",
                config_snapshot=AgentSoulConfig.model_validate({"app_features": {"speech_to_text": {"enabled": True}}}),
            ),
        ]
    )
    sqlite_session.commit()
    persistence_events.clear()
    calls = _record_access(monkeypatch, harness.client, endpoint, permission)
    with config_overrides_context(RBAC_ENABLED=True):
        path = f"/console/api/agent/{AGENT_ID}/{endpoint}"
        if endpoint == "audio-to-text":
            response = harness.client.post(
                path, headers=harness.headers, data={"file": (io.BytesIO(b"audio"), "test.mp3", "audio/mp3")}
            )
        else:
            response = harness.client.post(
                path, headers=harness.headers, json={"text": "test", "voice": "echo"}, buffered=True
            )
    assert set(calls) == {(RBACPermission.AGENT_TEST_AND_RUN, str(AGENT_ID))}
    allowed = permission == _RunPermission.GRANTED
    assert response.status_code == (403 if not allowed else 200 if exists else 404), response.data
    assert persistence_events == []
    assert bool(audio_runtime.resolutions) == (allowed and exists)
    if allowed and exists:
        if endpoint == "audio-to-text":
            assert audio_runtime.speech_to_text_calls == [b"audio"]
        else:
            assert audio_runtime.tts_calls == [{"content_text": "test", "voice": "echo"}]


# spec: agent-v2-authoring/invalid-agent-speech-data-stays-private
@pytest.mark.parametrize("bad_input", [True, False])
def test_agent_asr_never_exposes_invalid_input_or_snapshot(
    harness: Harness, sqlite_session: Session, audio_runtime: AudioRuntimeObservations, bad_input: bool
) -> None:
    agent = _agent(harness, AgentScope.ROSTER)
    snapshot = AgentConfigSnapshot(
        tenant_id=harness.tenant_id, agent_id=agent.id, version=1, config_snapshot=AgentSoulConfig()
    )
    agent.active_config_snapshot_id = snapshot.id
    sqlite_session.add_all(
        [agent, snapshot, make_app(tenant_id=harness.tenant_id, app_id="runtime-app-1", mode=AppMode.AGENT)]
    )
    sqlite_session.flush()
    if not bad_input:
        sqlite_session.execute(
            text("UPDATE agent_config_snapshots SET config_snapshot = :config WHERE agent_id = :agent_id"),
            {"config": '{"retired_field":"internal_snapshot_marker"}', "agent_id": agent.id},
        )
    sqlite_session.commit()
    response = harness.client.post(
        f"/console/api/agent/{AGENT_ID}/audio-to-text",
        headers=harness.headers,
        data={
            "draft_type": "internal_form_marker" if bad_input else "draft",
            "file": (io.BytesIO(b"voice"), "a.mp3", "audio/mp3"),
        },
    )
    assert response.status_code == (422 if bad_input else 400), response.data
    if bad_input:
        assert "draft_type" in response.get_json()["message"]
    else:
        assert response.get_json()["code"] == "app_unavailable"
    assert b"internal_" not in response.data
    assert b"pydantic" not in response.data
    assert not audio_runtime.resolutions


def test_agent_tts_keeps_same_account_messages_within_their_app(
    harness: Harness, audio_runtime: AudioRuntimeObservations
) -> None:
    """Return JSON null without resolving a provider for an owned message from a different App."""
    target_agent_id, _ = harness.create_agent()
    source_app = make_app(tenant_id=harness.tenant_id, app_id=str(uuid4()), mode=AppMode.AGENT)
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
        mode=AppMode.AGENT,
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


class TestAgentAudioReadonlyCases:
    @staticmethod
    @pytest.fixture(params=["voices", "preview"])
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
        runtime_app = make_app(tenant_id=harness.tenant_id, app_id="runtime-app-1", mode=AppMode.AGENT)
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
        parent_app = make_app(tenant_id=harness.tenant_id, app_id="parent-app-1", mode=AppMode.WORKFLOW)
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
        assert sqlite_session.get(App, "runtime-app-1") is None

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
        runtime_app = make_app(tenant_id=harness.tenant_id, app_id="runtime-app-1", mode=AppMode.AGENT)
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
            (ValueError("Unknown voice"), HTTPStatus.INTERNAL_SERVER_ERROR),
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
                make_app(tenant_id=harness.tenant_id, app_id="runtime-app-1", mode=AppMode.AGENT),
            ]
        )
        sqlite_session.commit()
        persistence_events.clear()
        invoke, provider = request_audio
        provider.lookup_error = provider_error

        response = invoke()
        assert response.status_code == expected_status
        if expected_status == 500:
            assert response.get_json()["code"] == "internal_server_error"
            assert b"Unexpected provider failure" not in response.data

        assert len(provider.resolutions) == 1
        assert persistence_events == []


def _seed_chat_app(
    sqlite_session: Session,
    *,
    app_id: str,
    tenant_id: str,
    speech_to_text_enabled: bool = True,
) -> App:
    config = AppModelConfig(
        app_id=app_id,
        speech_to_text=json.dumps({"enabled": speech_to_text_enabled}),
        text_to_speech=json.dumps({"enabled": True, "voice": "alloy"}),
    )
    sqlite_session.add(config)
    sqlite_session.flush()
    model = make_app(app_id=app_id, tenant_id=tenant_id, mode=AppMode.CHAT)
    model.app_model_config_id = config.id
    sqlite_session.add(model)
    sqlite_session.commit()
    return model


@dataclass(frozen=True)
class _ConsoleAudioHarness:
    client: FlaskClient
    account_id: str
    tenant_id: str
    headers: dict[str, str]


@cache
def _console_audio_app() -> Flask:
    flask_app = Flask(__name__)
    flask_app.config.update(
        TESTING=True,
        RESTX_MASK_HEADER="X-Fields",
    )
    manager = DifyLoginManager()
    manager.request_loader(load_user_from_request)
    manager.unauthorized_handler(unauthorized_handler)
    manager.init_app(flask_app)
    blueprint = Blueprint("console", __name__, url_prefix="/console/api")
    api = ExternalApi(blueprint)
    api.add_resource(ChatMessageAudioApi, "/apps/<uuid:app_id>/audio-to-text")
    api.add_resource(WorkflowDictationApi, "/apps/<uuid:app_id>/workflow-dictation")
    api.add_resource(TextModesApi, "/apps/<uuid:app_id>/text-to-audio/voices")
    api.add_resource(ChatMessageTextApi, "/apps/<uuid:app_id>/text-to-audio")
    flask_app.register_blueprint(blueprint)
    return flask_app


class TestConsoleAudioSessionBoundary:
    @staticmethod
    @pytest.fixture
    def console_audio_harness(
        sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
    ) -> Iterator[_ConsoleAudioHarness]:
        with (
            Redis() as redis_client,
            config_overrides_context(
                DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
                RBAC_ENABLED=False,
                LOGIN_DISABLED=False,
                INIT_PASSWORD="",
                SECRET_KEY="console-audio-test-secret-at-least-32-bytes",
                CONSOLE_API_URL="https://console.example.test",
                SERVICE_API_URL="https://api.example.test/v1",
            ),
        ):
            flask_app = _console_audio_app()
            redis = RedisClientWrapper()
            redis.initialize(redis_client)
            services = build_application_services(
                database_client=sqlite_session_factory,
                deployment_edition=DeploymentEdition.CLOUD,
                initialization_password="",
                redis=redis,
            )
            monkeypatch.setitem(flask_app.extensions, "application_services", services)
            monkeypatch.setitem(flask_app.extensions, "account_identity_loader", services.accounts.identity.load_user)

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
                session.add_all([account, tenant])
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

            client = flask_app.test_client()
            csrf = generate_csrf_token(account_id)
            client.set_cookie(_real_cookie_name("csrf_token"), csrf)
            headers = {
                "Authorization": f"Bearer {PassportService().issue({'user_id': account_id})}",
                HEADER_NAME_CSRF_TOKEN: csrf,
            }
            yield _ConsoleAudioHarness(client, account_id, tenant_id, headers)

    @staticmethod
    @pytest.fixture
    def orm_query_sessions(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[type[object], Session]]]:
        observed: list[tuple[type[object], Session]] = []
        tracked_models = (App, AppModelConfig, Message, Workflow)

        def record_orm_execute(execute_state: ORMExecuteState) -> None:
            mapper = execute_state.bind_mapper
            if mapper is not None and mapper.class_ in tracked_models:
                observed.append((mapper.class_, execute_state.session))

        def checked[**P, R](invoke: Callable[P, R]) -> Callable[P, R]:
            def call(*args: P.args, **kwargs: P.kwargs) -> R:
                assert observed
                assert all(not session.in_transaction() and not session.identity_map for _, session in observed)
                return invoke(*args, **kwargs)

            return call

        monkeypatch.setattr(audio_provider_gateway, "speech_to_text", checked(audio_provider_gateway.speech_to_text))
        monkeypatch.setattr(audio_provider_gateway, "text_to_speech", checked(audio_provider_gateway.text_to_speech))
        monkeypatch.setattr(audio_provider_gateway, "get_voices", checked(audio_provider_gateway.get_voices))
        event.listen(Session, "do_orm_execute", record_orm_execute)
        try:
            yield observed
        finally:
            event.remove(Session, "do_orm_execute", record_orm_execute)

    # spec: workflow-point-and-talk/open-voice-input-in-either-editor
    @staticmethod
    @pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT, AppMode.CHAT])
    def test_editor_dictation_before_publication(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        mode: AppMode,
    ) -> None:
        harness = console_audio_harness
        app_id = str(uuid4())
        sqlite_session.add(make_app(app_id=app_id, tenant_id=harness.tenant_id, mode=mode))
        sqlite_session.commit()
        audio_runtime.speech_to_text_result = "move the search node here"
        response = harness.client.post(
            f"/console/api/apps/{app_id}/workflow-dictation",
            headers=harness.headers,
            data={"file": (io.BytesIO(b"instruction"), "test.mp3", "audio/mp3")},
        )
        if mode == AppMode.CHAT:
            assert response.status_code == HTTPStatus.NOT_FOUND
            assert not audio_runtime.speech_to_text_calls
        else:
            assert response.status_code == HTTPStatus.OK
            assert response.get_json() == {"text": "move the search node here"}

    @staticmethod
    @pytest.mark.parametrize("mode", [AppMode.WORKFLOW, AppMode.ADVANCED_CHAT])
    # spec: workflow-point-and-talk/disable-point-and-talk-for-a-deployment
    def test_editor_dictation_rejects_when_point_and_talk_disabled(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        mode: AppMode,
    ) -> None:
        harness = console_audio_harness
        app_id = str(uuid4())
        sqlite_session.add(make_app(app_id=app_id, tenant_id=harness.tenant_id, mode=mode))
        sqlite_session.commit()
        with config_overrides_context(WORKFLOW_POINT_AND_TALK_ENABLED=False):
            response = harness.client.post(
                f"/console/api/apps/{app_id}/workflow-dictation",
                headers=harness.headers,
                data={"file": (io.BytesIO(b"instruction"), "test.mp3", "audio/mp3")},
            )
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert not audio_runtime.speech_to_text_calls

    @staticmethod
    def test_audio_to_text_releases_app_and_configuration_reads_before_upload(
        console_audio_harness: _ConsoleAudioHarness,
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
        assert {App, AppModelConfig} <= queried_models

    @staticmethod
    def test_audio_to_text_rejects_disabled_stt_before_upload(
        console_audio_harness: _ConsoleAudioHarness,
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

    @staticmethod
    @pytest.mark.parametrize("owner", ["current", "other-app", "other-account"])
    def test_text_to_audio_releases_reads_and_scopes_owned_message(
        owner: str,
        console_audio_harness: _ConsoleAudioHarness,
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
            mode=AppMode.CHAT,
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
        assert {App, Message} <= queried_models
        assert all(not session.in_transaction() for _, session in orm_query_sessions)
        assert persistence_events == []
        if owner == "current":
            assert audio_runtime.tts_calls == [{"content_text": "persisted console answer", "voice": "echo"}]
        else:
            assert audio_runtime.tts_calls == []
            assert audio_runtime.resolutions == []

    @staticmethod
    def test_voice_list_uses_the_admitted_workspace_after_releasing_reads(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        orm_query_sessions: list[tuple[type[object], Session]],
    ) -> None:
        harness = console_audio_harness
        app_id = str(uuid4())
        _seed_chat_app(sqlite_session, app_id=app_id, tenant_id=harness.tenant_id)
        audio_runtime.voices = [{"name": "Echo", "value": "echo"}]
        orm_query_sessions.clear()
        response = harness.client.get(
            f"/console/api/apps/{app_id}/text-to-audio/voices?language=zh-CN", headers=harness.headers
        )
        assert response.status_code == HTTPStatus.OK
        assert response.get_json() == audio_runtime.voices
        assert audio_runtime.voice_calls == [("zh-CN",)]
        assert [tenant_id for tenant_id, _ in audio_runtime.resolutions] == [harness.tenant_id]

    @staticmethod
    @pytest.mark.parametrize("operation", ["audio-to-text", "text-to-audio", "text-to-audio/voices"])
    @pytest.mark.parametrize("hidden", [False, True], ids=["foreign", "workflow-backing"])
    def test_app_audio_rejects_invisible_apps_before_provider_lookup(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        operation: str,
        hidden: bool,
    ) -> None:
        harness = console_audio_harness
        app_id = str(uuid4())
        app = make_app(app_id=app_id, tenant_id=harness.tenant_id if hidden else str(uuid4()), mode=AppMode.AGENT)
        sqlite_session.add(app)
        if hidden:
            sqlite_session.add(
                Agent(
                    tenant_id=harness.tenant_id,
                    name="Hidden audio",
                    scope=AgentScope.WORKFLOW_ONLY,
                    source=AgentSource.WORKFLOW,
                    app_id=str(uuid4()),
                    backing_app_id=app_id,
                    workflow_id=str(uuid4()),
                    workflow_node_id="node",
                    created_by=harness.account_id,
                )
            )
        sqlite_session.commit()
        path = f"/console/api/apps/{app_id}/{operation}"
        if operation.endswith("voices"):
            response = harness.client.get(path, headers=harness.headers)
        else:
            response = harness.client.post(path, headers=harness.headers, json={})
        assert response.status_code == HTTPStatus.NOT_FOUND
        assert response.get_json()["code"] == "app_not_found"
        assert audio_runtime.resolutions == []

    @staticmethod
    @pytest.mark.parametrize(
        ("mime", "status", "code"),
        [
            (None, 400, "no_audio_uploaded"),
            ("text/plain", 415, "unsupported_audio_type"),
            ("audio/mp3", 400, "provider_quota_exceeded"),
            ("audio/mp3", 500, "internal_server_error"),
        ],
    )
    def test_app_asr_error_contract(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        mime: str | None,
        status: int,
        code: str,
    ) -> None:
        harness = console_audio_harness
        app_id = str(uuid4())
        _seed_chat_app(sqlite_session, app_id=app_id, tenant_id=harness.tenant_id)
        audio_runtime.lookup_error = RuntimeError("private") if status == 500 else QuotaExceededError()
        response = harness.client.post(
            f"/console/api/apps/{app_id}/audio-to-text",
            headers=harness.headers,
            data={"file": (io.BytesIO(b"input"), "input.mp3", mime)} if mime else {},
        )
        assert response.status_code == status
        assert response.get_json()["code"] == code
        assert bool(audio_runtime.resolutions) == (mime == "audio/mp3")

    @staticmethod
    @pytest.mark.parametrize(("enabled", "voice"), [(True, None), (False, None), (False, "explicit"), (False, "")])
    def test_workflow_preview_uses_draft_unless_voice_is_explicit(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        orm_query_sessions: list[tuple[type[object], Session]],
        enabled: bool,
        voice: str | None,
    ) -> None:
        harness = console_audio_harness
        app_id = str(uuid4())
        app = make_app(app_id=app_id, tenant_id=harness.tenant_id, mode=AppMode.ADVANCED_CHAT)
        for version in (Workflow.VERSION_DRAFT, "published"):
            workflow = Workflow(
                tenant_id=harness.tenant_id,
                app_id=app_id,
                type=WorkflowType.CHAT,
                version=version,
                graph='{"nodes":[],"edges":[]}',
                created_by=harness.account_id,
                _features=json.dumps(
                    {"text_to_speech": {"enabled": enabled or version == "published", "voice": version}}
                ),
            )
            sqlite_session.add(workflow)
            sqlite_session.flush()
            if version == "published":
                app.workflow_id = workflow.id
        sqlite_session.add(app)
        sqlite_session.commit()
        audio_runtime.tts_result = b"ID3audio"
        orm_query_sessions.clear()
        response = harness.client.post(
            f"/console/api/apps/{app_id}/text-to-audio",
            headers=harness.headers,
            json={"text": " Preview ", "voice": voice},
            buffered=True,
        )
        if enabled or voice:
            assert response.status_code == HTTPStatus.OK
            assert response.data == b"ID3audio"
            assert audio_runtime.tts_calls == [{"content_text": "Preview", "voice": voice or Workflow.VERSION_DRAFT}]
        else:
            assert response.status_code == HTTPStatus.BAD_REQUEST
            assert response.get_json()["message"] == "TTS is not enabled"
            assert audio_runtime.resolutions == []
        response.close()

    @staticmethod
    @pytest.mark.parametrize(
        ("mode", "backed", "expected_code"),
        [
            (AppMode.COMPLETION, False, "app_not_found"),
            (AppMode.AGENT, True, "agent_version_not_found_error"),
            (AppMode.AGENT, False, None),
        ],
    )
    def test_app_asr_requires_supported_mode_and_published_agent_version(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        audio_runtime: AudioRuntimeObservations,
        mode: AppMode,
        backed: bool,
        expected_code: str | None,
    ) -> None:
        """Only an Agent App without a backing roster Agent may fall back to App configuration."""
        harness = console_audio_harness
        app_id = str(uuid4())
        app = _seed_chat_app(sqlite_session, app_id=app_id, tenant_id=harness.tenant_id)
        app.mode = mode
        if backed:
            sqlite_session.add(
                Agent(
                    tenant_id=harness.tenant_id,
                    name="Missing snapshot",
                    app_id=app_id,
                    scope=AgentScope.ROSTER,
                    source=AgentSource.AGENT_APP,
                    status=AgentStatus.ACTIVE,
                    created_by=harness.account_id,
                )
            )
        sqlite_session.commit()
        response = harness.client.post(
            f"/console/api/apps/{app_id}/audio-to-text",
            headers=harness.headers,
            data={"file": (io.BytesIO(b"audio"), "input.mp3", "audio/mp3")},
        )
        if expected_code is None:
            assert response.status_code == HTTPStatus.OK
            assert response.get_json() == {"text": audio_runtime.speech_to_text_result}
        else:
            assert response.status_code == HTTPStatus.NOT_FOUND
            assert response.get_json()["code"] == expected_code
            assert audio_runtime.resolutions == []

    @staticmethod
    @pytest.mark.parametrize(
        ("endpoint", "bound"),
        [(endpoint, bound) for endpoint in ("audio-to-text", "text-to-audio") for bound in (False, True)],
    )
    @pytest.mark.parametrize("permission", list(_RunPermission))
    def test_run_permission_for_non_maintainer(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        persistence_events: list[str],
        audio_runtime: AudioRuntimeObservations,
        endpoint: str,
        bound: bool,
        permission: _RunPermission,
    ) -> None:
        harness = console_audio_harness
        app_id = str(uuid4())
        model = _seed_chat_app(sqlite_session, app_id=app_id, tenant_id=harness.tenant_id)
        if bound:
            model.mode = AppMode.AGENT
            agent = Agent(
                id=str(AGENT_ID),
                tenant_id=harness.tenant_id,
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                name="Bound",
                app_id=app_id,
                created_by=str(uuid4()),
            )
            snapshot = AgentConfigSnapshot(
                id=str(uuid4()),
                tenant_id=harness.tenant_id,
                agent_id=agent.id,
                version=1,
                config_snapshot=AgentSoulConfig(),
            )
            agent.active_config_snapshot_id = snapshot.id
            sqlite_session.add_all([agent, snapshot])
            sqlite_session.commit()
        calls = _record_access(monkeypatch, harness.client, endpoint, permission)
        persistence_events.clear()
        with config_overrides_context(RBAC_ENABLED=True):
            path = f"/console/api/apps/{app_id}/{endpoint}"
            if endpoint == "audio-to-text":
                response = harness.client.post(
                    path, headers=harness.headers, data={"file": (io.BytesIO(b"audio"), "test.mp3", "audio/mp3")}
                )
            else:
                response = harness.client.post(
                    path, headers=harness.headers, json={"text": "test", "voice": "echo"}, buffered=True
                )
        assert set(calls) == (
            {(RBACPermission.AGENT_TEST_AND_RUN, str(AGENT_ID))}
            if bound
            else {(RBACPermission.APP_TEST_AND_RUN, app_id)}
        )
        allowed = permission == _RunPermission.GRANTED
        assert response.status_code == (200 if allowed else 403), response.data
        assert bool(audio_runtime.resolutions) == allowed
        assert persistence_events == []

    @staticmethod
    @pytest.mark.parametrize(("case", "expected"), [("missing", 404), ("disabled", 400), ("enabled", 413)])
    def test_app_admission_before_multipart(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        monkeypatch: pytest.MonkeyPatch,
        case: str,
        expected: int,
        audio_runtime: AudioRuntimeObservations,
    ) -> None:
        harness = console_audio_harness
        app_id = str(uuid4())
        if case != "missing":
            _seed_chat_app(
                sqlite_session, app_id=app_id, tenant_id=harness.tenant_id, speech_to_text_enabled=case == "enabled"
            )
        monkeypatch.setitem(harness.client.application.config, "MAX_CONTENT_LENGTH", 1)
        response = harness.client.post(
            f"/console/api/apps/{app_id}/audio-to-text",
            headers=harness.headers,
            data={"file": (io.BytesIO(b"audio"), "test.mp3", "audio/mp3")},
        )
        assert response.status_code == expected, response.data
        assert not audio_runtime.resolutions

    @staticmethod
    @pytest.mark.parametrize(
        ("endpoint", "voice"), [("audio-to-text", None), ("text-to-audio", None), ("text-to-audio", "echo")]
    )
    @pytest.mark.parametrize(
        ("change", "status"), [("delete", 404), ("banned", 401), ("removed", 401), ("archived", 401), ("demoted", 403)]
    )
    def test_lost_studio_access_during_parse_prevents_model_call(
        console_audio_harness: _ConsoleAudioHarness,
        sqlite_session: Session,
        sqlite_session_factory: sessionmaker[Session],
        audio_runtime: AudioRuntimeObservations,
        monkeypatch: pytest.MonkeyPatch,
        endpoint: str,
        voice: str | None,
        change: str,
        status: int,
    ) -> None:
        harness = console_audio_harness
        app_id = str(uuid4())
        _seed_chat_app(sqlite_session, app_id=app_id, tenant_id=harness.tenant_id)

        def remove() -> None:
            with sqlite_session_factory.begin() as session:
                if change == "delete":
                    session.delete(session.get_one(App, app_id))
                elif change == "banned":
                    session.get_one(Account, harness.account_id).status = AccountStatus.BANNED
                elif change == "archived":
                    session.get_one(Tenant, harness.tenant_id).status = TenantStatus.ARCHIVE
                else:
                    membership = session.scalars(
                        select(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account_id)
                    ).one()
                    if change == "removed":
                        session.delete(membership)
                    else:
                        membership.role = TenantAccountRole.NORMAL

        change_during_audio_parse(harness.client.application, monkeypatch, endpoint, remove)
        path = f"/console/api/apps/{app_id}/{endpoint}"
        if endpoint == "audio-to-text":
            response = harness.client.post(
                path, headers=harness.headers, data={"file": (io.BytesIO(b"audio"), "test.mp3", "audio/mp3")}
            )
        else:
            response = harness.client.post(path, headers=harness.headers, json={"text": "hello", "voice": voice})
        assert response.status_code == status, response.data
        assert not audio_runtime.resolutions
