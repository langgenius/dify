import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from http import HTTPStatus

import pytest
from flask import Flask
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden, NotFound

from constants.oauth_bearer import TokenType
from controllers.openapi import _app_settings
from controllers.openapi._app_settings import WebAppPath
from controllers.openapi._errors import WebAppAccessModeConsoleOnly, WebAppAccessUnavailable, WebAppPublicAccessDisabled
from controllers.openapi._models import WebAppAccessPayload
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import AuthContext
from controllers.openapi.auth.subjects import AccountSubject
from enums import WebAppAccessMode
from extensions.ext_application_services import ApplicationServices
from models import AppMode
from models.agent import AgentSource
from models.model import App
from services.app.run_access import AppTarget
from services.app.webapp_access_settings import AllowedSubjects, WebAppAccessChange, WebAppAccessSettingsService
from services.errors.app import ConsoleAppNotFoundError
from services.webapp_access_query_service import WebAppAccessUnavailableError
from tests.helpers.unit.agent_model_factories import make_test_agent
from tests.helpers.unit.model_factories import make_app, make_tenant
from tests.unit_tests.controllers.openapi.conftest import AdmittedWorld


@pytest.mark.parametrize(
    ("route", "payload", "code"),
    [
        ("app-info", {"name": "Taken"}, "conflict"),
        ("service-api", {"enabled": True}, "agent_not_published"),
        ("webapp", {"enabled": True}, "agent_not_published"),
    ],
)
def test_agent_settings_keep_openapi_conflict_responses(
    admitted_bearer: AdmittedWorld,
    openapi_app: Flask,
    account_application_services: ApplicationServices,
    sqlite_session: Session,
    route: str,
    payload: dict[str, object],
    code: str,
) -> None:
    openapi_app.extensions["application_services"] = account_application_services
    world = admitted_bearer
    app = sqlite_session.get(App, world.app_id)
    assert app is not None
    app.mode = AppMode.AGENT
    app.enable_api = app.enable_site = False
    sqlite_session.add_all(
        [
            make_test_agent(tenant_id=world.workspace_id, app_id=app.id, source=AgentSource.AGENT_APP),
            make_test_agent(tenant_id=world.workspace_id, agent_id="other-agent", name="Taken"),
        ]
    )
    sqlite_session.commit()

    response = world.client.patch(f"/openapi/v1/apps/{world.app_id}/{route}/agent", headers=world.headers, json=payload)

    assert response.status_code == HTTPStatus.CONFLICT, response.get_json()
    assert response.get_json()["code"] == code
    sqlite_session.refresh(app)
    assert app.name == "caller app"
    assert not app.enable_api
    assert not app.enable_site


# spec: agent-v2-lifecycle/reject-oversized-roster-agent-details
def test_agent_info_patch_rejects_oversized_identity_fields(
    admitted_bearer: AdmittedWorld,
    openapi_app: Flask,
    account_application_services: ApplicationServices,
    sqlite_session: Session,
) -> None:
    """A rejected partial edit leaves both the App and Agent unchanged."""
    openapi_app.extensions["application_services"] = account_application_services
    world = admitted_bearer
    app = sqlite_session.get(App, world.app_id)
    assert app is not None
    app.mode = AppMode.AGENT
    agent = make_test_agent(tenant_id=world.workspace_id, app_id=app.id, source=AgentSource.AGENT_APP)
    sqlite_session.add(agent)
    sqlite_session.commit()
    for field_name in ("name", "role", "icon", "icon_background"):
        response = world.client.patch(
            f"/openapi/v1/apps/{world.app_id}/app-info/agent", headers=world.headers, json={field_name: "a" * 256}
        )
        assert response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY
    sqlite_session.refresh(agent)
    sqlite_session.refresh(app)
    assert app.name == "caller app"
    assert agent.role == "assistant"


def _context(session: Session) -> Context:
    subject = AccountSubject(
        AuthContext(
            subject_email="caller@example.com",
            subject_issuer="dify:account",
            account_id=uuid.uuid4(),
            client_id="difyctl",
            token_id=uuid.uuid4(),
            token_type=TokenType.OAUTH_ACCOUNT,
            expires_at=None,
        )
    )
    ctx = Context(subject, session, {"app_id": "app-1"}, grant_scopes=frozenset())
    ctx._app = make_app(app_id="app-1")
    ctx._workspace = make_tenant(tenant_id="workspace-1")
    return ctx


@dataclass
class _Apps:
    deleted: bool

    def require_app(self, *, workspace_id: str, app_id: str) -> None:
        assert (workspace_id, app_id) == ("workspace-1", "app-1")
        if self.deleted:
            raise ConsoleAppNotFoundError("App not found.")


@dataclass
class _Permissions:
    allowed: bool

    def may_view_access_point(self, account_id: str, app: AppTarget) -> bool:
        assert account_id
        assert app == AppTarget(workspace_id="workspace-1", app_id="app-1")
        return self.allowed

    def may_manage_access_point(self, account_id: str, app: AppTarget) -> bool:
        assert account_id
        assert app == AppTarget(workspace_id="workspace-1", app_id="app-1")
        return self.allowed


@dataclass
class _Store:
    """Saves work; reads fail when the enterprise server is unavailable."""

    changes: list[tuple[str, WebAppAccessChange]] = field(default_factory=list)

    def get_access_mode(self, app_id: str) -> WebAppAccessMode:
        raise WebAppAccessUnavailableError(app_id)

    def get_allowed_subjects(self, app_id: str) -> AllowedSubjects:
        raise WebAppAccessUnavailableError(app_id)

    def update_access(self, app_id: str, change: WebAppAccessChange) -> None:
        self.changes.append((app_id, change))


@pytest.fixture
def use_access_settings(
    monkeypatch: pytest.MonkeyPatch, account_application_services: ApplicationServices
) -> Callable[..., _Store]:
    def use(*, allowed: bool = True, public: bool = True, deleted: bool = False) -> _Store:
        store = _Store()
        settings = WebAppAccessSettingsService(
            apps=_Apps(deleted), permissions=_Permissions(allowed), store=store, public_access_enabled=public
        )
        services = account_application_services
        services = replace(services, apps=replace(services.apps, webapp_access_settings=settings))
        monkeypatch.setattr(_app_settings, "application_services", lambda: services)
        return store

    return use


def test_webapp_access_read_failure_is_unavailable(
    sqlite_session: Session, use_access_settings: Callable[..., _Store]
) -> None:
    use_access_settings()
    with pytest.raises(WebAppAccessUnavailable):
        _app_settings.webapp_access(_context(sqlite_session))


def test_an_app_deleted_during_the_request_is_not_found(
    sqlite_session: Session, use_access_settings: Callable[..., _Store]
) -> None:
    use_access_settings(deleted=True)
    with pytest.raises(NotFound):
        _app_settings.webapp_access(_context(sqlite_session))
    with pytest.raises(NotFound):
        _app_settings.update_webapp_access(
            _context(sqlite_session), WebAppAccessPayload(access_mode=WebAppAccessMode.PRIVATE_ALL)
        )


def test_a_member_the_service_refuses_gets_403(
    sqlite_session: Session, use_access_settings: Callable[..., _Store]
) -> None:
    store = use_access_settings(allowed=False)
    with pytest.raises(Forbidden):
        _app_settings.webapp_access(_context(sqlite_session))
    with pytest.raises(Forbidden):
        _app_settings.update_webapp_access(
            _context(sqlite_session), WebAppAccessPayload(access_mode=WebAppAccessMode.PRIVATE_ALL)
        )
    assert store.changes == []


@pytest.mark.parametrize("mode", [WebAppAccessMode.PUBLIC, WebAppAccessMode.PRIVATE_ALL, WebAppAccessMode.SSO_VERIFIED])
def test_set_webapp_access_returns_the_written_mode_without_reading_back(
    sqlite_session: Session, use_access_settings: Callable[..., _Store], mode: WebAppAccessMode
) -> None:
    """A failing read after a saved write must not report the write as failed."""
    store = use_access_settings()

    result = _app_settings.update_webapp_access(_context(sqlite_session), WebAppAccessPayload(access_mode=mode))

    assert result.access_mode == mode
    assert store.changes == [("app-1", WebAppAccessChange(mode=mode))]


def test_set_webapp_access_public_is_refused_when_the_server_disables_public_access(
    sqlite_session: Session, use_access_settings: Callable[..., _Store]
) -> None:
    store = use_access_settings(public=False)

    with pytest.raises(WebAppPublicAccessDisabled):
        _app_settings.update_webapp_access(
            _context(sqlite_session), WebAppAccessPayload(access_mode=WebAppAccessMode.PUBLIC)
        )

    assert store.changes == []


def test_set_webapp_access_private_is_console_only(
    sqlite_session: Session, use_access_settings: Callable[..., _Store]
) -> None:
    store = use_access_settings()

    with pytest.raises(WebAppAccessModeConsoleOnly):
        _app_settings.update_webapp_access(
            _context(sqlite_session), WebAppAccessPayload(access_mode=WebAppAccessMode.PRIVATE)
        )

    assert store.changes == []


@pytest.mark.parametrize(
    ("mode", "path"),
    [
        (AppMode.WORKFLOW, WebAppPath.WORKFLOW),
        (AppMode.ADVANCED_CHAT, WebAppPath.CHAT),
        (AppMode.CHAT, WebAppPath.CHAT),
        (AppMode.AGENT_CHAT, WebAppPath.CHAT),
        (AppMode.COMPLETION, WebAppPath.COMPLETION),
        (AppMode.AGENT, WebAppPath.AGENT),
    ],
)
def test_web_app_path_follows_the_app_mode(mode: AppMode, path: WebAppPath) -> None:
    assert WebAppPath.of(mode) is path
