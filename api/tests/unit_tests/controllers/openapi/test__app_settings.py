import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from http import HTTPStatus

import pytest
from flask import Flask
from pydantic import ValidationError
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden, NotFound

from constants.oauth_bearer import TokenType
from controllers.openapi import _app_settings
from controllers.openapi._app_settings import WebAppPath
from controllers.openapi._errors import WebAppAccessUnavailable, WebAppPublicAccessDisabled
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
from services.app.webapp_access_settings import (
    AllowedGroup,
    AllowedMember,
    AllowedSubjects,
    WebAppAccessChange,
    WebAppAccessSettingsService,
)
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
    private_to: AllowedSubjects | None = None

    def get_access_mode(self, app_id: str) -> WebAppAccessMode:
        self.get_allowed_subjects(app_id)
        return WebAppAccessMode.PRIVATE

    def get_allowed_subjects(self, app_id: str) -> AllowedSubjects:
        if self.private_to is None:
            raise WebAppAccessUnavailableError(app_id)
        return self.private_to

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


_ALLOWED = AllowedSubjects(
    groups=[AllowedGroup(id="group-1", name="Sales", size=4)],
    members=[AllowedMember(id="member-1", name="Ann", email="ann@example.com", avatar="")],
)


@pytest.mark.parametrize(
    ("member_ids", "saved"), [(None, ["member-1"]), (["member-2"], ["member-2"]), ([], [])], ids=["kept", "new", "none"]
)
def test_picking_people_keeps_the_groups_the_app_lets_in(
    sqlite_session: Session,
    use_access_settings: Callable[..., _Store],
    member_ids: list[str] | None,
    saved: list[str],
) -> None:
    store = use_access_settings()
    store.private_to = _ALLOWED

    _app_settings.update_webapp_access(
        _context(sqlite_session), WebAppAccessPayload(access_mode=WebAppAccessMode.PRIVATE, member_ids=member_ids)
    )

    assert store.changes == [
        ("app-1", WebAppAccessChange(mode=WebAppAccessMode.PRIVATE, group_ids=["group-1"], member_ids=saved))
    ]


def test_people_are_not_saved_when_the_groups_cannot_be_read(
    sqlite_session: Session, use_access_settings: Callable[..., _Store]
) -> None:
    store = use_access_settings()

    with pytest.raises(WebAppAccessUnavailable):
        _app_settings.update_webapp_access(
            _context(sqlite_session), WebAppAccessPayload(access_mode=WebAppAccessMode.PRIVATE, member_ids=["member-2"])
        )

    assert store.changes == []


def test_a_private_app_shows_whom_it_lets_in(
    sqlite_session: Session, use_access_settings: Callable[..., _Store]
) -> None:
    use_access_settings().private_to = _ALLOWED

    access = _app_settings.webapp_access(_context(sqlite_session))

    assert access.model_dump() == {
        "access_mode": "private",
        "members": [{"id": "member-1", "name": "Ann", "email": "ann@example.com"}],
        "groups": [{"id": "group-1", "name": "Sales", "size": 4}],
    }


def test_people_go_with_private_only() -> None:
    with pytest.raises(ValidationError, match="private"):
        WebAppAccessPayload(access_mode=WebAppAccessMode.PRIVATE_ALL, member_ids=["member-1"])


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
