"""SQLite-backed tests for Service API application controllers.

The authentication decorator resolves the app, tenant, and tenant owner before
the controller delegates application queries to the App Definition service.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from unittest.mock import Mock
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy import delete
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from werkzeug.exceptions import Forbidden, Unauthorized

from controllers.service_api.app import app as app_controller
from controllers.service_api.app import site as site_controller
from controllers.service_api.app.app import AppInfoApi, AppMetaApi, AppParameterApi
from controllers.service_api.app.error import AgentNotPublishedError, AppUnavailableError
from controllers.service_api.app.site import AppSiteApi
from core.app.app_config.common.parameters_mapping import get_parameters_from_feature_dict
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole, TenantStatus
from models.enums import ApiTokenType
from models.model import ApiToken, App, AppMode
from services.app_definition_query_service import (
    AppDefinitionNotPublishedError,
    AppDefinitionSummary,
    AppDefinitionUnavailableError,
    AppSiteConfiguration,
)


@dataclass
class _SummaryAppDefinitions:
    summary: AppDefinitionSummary
    requested_app_ids: list[str]

    def get_summary(self, app_id: str) -> AppDefinitionSummary:
        self.requested_app_ids.append(app_id)
        return self.summary


@dataclass(frozen=True)
class _Services:
    app_definitions: Mock | _SummaryAppDefinitions


@dataclass(frozen=True)
class _DatabaseBinding:
    session: scoped_session[Session]


@dataclass(frozen=True)
class AppDatabase:
    """Persisted authentication state used by the decorated controller methods."""

    session_maker: sessionmaker[Session]
    tenant_id: str
    app_id: str

    def update_app(self, **values: object) -> None:
        with self.session_maker.begin() as session:
            app = session.get_one(App, self.app_id)
            for key, value in values.items():
                setattr(app, key, value)

    def update_tenant(self, **values: object) -> None:
        with self.session_maker.begin() as session:
            tenant = session.get_one(Tenant, self.tenant_id)
            for key, value in values.items():
                setattr(tenant, key, value)

    def delete_row(self, model: type[object], object_id: str) -> None:
        table = model.__table__  # type: ignore[attr-defined]
        with self.session_maker.begin() as session:
            session.execute(table.delete().where(table.c.id == object_id))


@pytest.fixture
def flask_app() -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = True
    return app


@pytest.fixture
def app_db(sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> Iterator[AppDatabase]:
    """Bind the service-API database reference to the shared SQLite database."""

    registry = scoped_session(sqlite_session_factory)
    binding = _DatabaseBinding(session=registry)
    monkeypatch.setattr("controllers.service_api.wraps.db", binding)

    tenant_id = str(uuid4())
    app_id = str(uuid4())
    owner_id = str(uuid4())
    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Visible tenant")
        tenant.id = tenant_id
        owner = Account(name="Test Author", email="owner@example.com")
        owner.id = owner_id
        app = App(
            id=app_id,
            tenant_id=tenant_id,
            name="Test App",
            description="A test application",
            mode=AppMode.CHAT,
            icon_type=None,
            icon=None,
            icon_background=None,
            enable_site=True,
            enable_api=True,
            max_active_requests=None,
            created_by=owner_id,
        )
        session.add_all([tenant, owner, app])
        session.add_all(
            [
                TenantAccountJoin(
                    tenant_id=tenant_id,
                    account_id=owner_id,
                    current=True,
                    role=TenantAccountRole.OWNER,
                ),
            ]
        )

    database = AppDatabase(
        session_maker=sqlite_session_factory,
        tenant_id=tenant_id,
        app_id=app_id,
    )
    try:
        yield database
    finally:
        registry.remove()


@pytest.fixture
def authenticated_controller(app_db: AppDatabase, monkeypatch: pytest.MonkeyPatch) -> AppDatabase:
    """Patch only token validation and Flask login signaling around real ORM auth."""

    token = ApiToken(app_id=app_db.app_id, tenant_id=app_db.tenant_id, type=ApiTokenType.APP, token="app-test")
    monkeypatch.setattr("controllers.service_api.wraps.validate_and_get_api_token", lambda _scope: token)
    current_app = Mock()
    current_app.login_manager = Mock()
    current_app._get_current_object.return_value = Mock()
    monkeypatch.setattr("controllers.service_api.wraps.current_app", current_app)
    monkeypatch.setattr("controllers.service_api.wraps.user_logged_in", Mock())
    return app_db


def test_get_parameters_queries_authenticated_app(
    flask_app: Flask, authenticated_controller: AppDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_definitions = Mock()
    app_definitions.get_public_parameters.return_value = get_parameters_from_feature_dict(
        features_dict={"opening_statement": "Hello"},
        user_input_form=[],
    )
    monkeypatch.setattr(
        app_controller,
        "application_services",
        lambda: _Services(app_definitions),
    )

    with flask_app.test_request_context("/parameters", headers={"Authorization": "Bearer token"}):
        response = AppParameterApi().get(app_model=App())

    app_definitions.get_public_parameters.assert_called_once_with(authenticated_controller.app_id)
    assert response["opening_statement"] == "Hello"


@pytest.mark.parametrize(
    ("service_error", "http_error"),
    [
        pytest.param(AppDefinitionNotPublishedError(), AgentNotPublishedError, id="not-published"),
        pytest.param(AppDefinitionUnavailableError(), AppUnavailableError, id="unavailable"),
    ],
)
@pytest.mark.usefixtures("authenticated_controller")
def test_get_parameters_maps_query_errors(
    flask_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    service_error: Exception,
    http_error: type[Exception],
) -> None:
    app_definitions = Mock()
    app_definitions.get_public_parameters.side_effect = service_error
    monkeypatch.setattr(
        app_controller,
        "application_services",
        lambda: _Services(app_definitions),
    )

    with flask_app.test_request_context("/parameters", headers={"Authorization": "Bearer token"}):
        with pytest.raises(http_error):
            AppParameterApi().get(app_model=App())


def test_get_meta_queries_authenticated_app(
    flask_app: Flask, authenticated_controller: AppDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_definitions = Mock()
    app_definitions.get_tool_icons.return_value = dict[str, str]()
    monkeypatch.setattr(
        app_controller,
        "application_services",
        lambda: _Services(app_definitions),
    )

    with flask_app.test_request_context("/meta", headers={"Authorization": "Bearer token"}):
        response = AppMetaApi().get(app_model=App())

    app_definitions.get_tool_icons.assert_called_once_with(authenticated_controller.app_id)
    assert response == {"tool_icons": {}}


@pytest.mark.usefixtures("authenticated_controller")
def test_get_meta_maps_unavailable_definition_to_app_unavailable(
    flask_app: Flask, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_definitions = Mock()
    app_definitions.get_tool_icons.side_effect = AppDefinitionUnavailableError
    monkeypatch.setattr(
        app_controller,
        "application_services",
        lambda: _Services(app_definitions),
    )

    with flask_app.test_request_context("/meta", headers={"Authorization": "Bearer token"}):
        with pytest.raises(AppUnavailableError) as raised:
            AppMetaApi().get(app_model=App())

    assert raised.value.data == {
        "code": "app_unavailable",
        "message": "App unavailable, please check your app configurations.",
        "status": 400,
    }


def test_get_info_queries_authenticated_app(
    flask_app: Flask,
    authenticated_controller: AppDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_definitions = Mock()
    app_definitions.get_summary.return_value = AppDefinitionSummary(
        name="Test App",
        description="A test application",
        tags=("test-tag",),
        mode=AppMode.CHAT.value,
        author_name="Test Author",
        workflow_id=None,
    )
    monkeypatch.setattr(
        app_controller,
        "application_services",
        lambda: _Services(app_definitions),
    )

    with flask_app.test_request_context("/info", headers={"Authorization": "Bearer token"}):
        response = AppInfoApi().get(app_model=App())

    app_definitions.get_summary.assert_called_once_with(authenticated_controller.app_id)
    assert response == {
        "name": "Test App",
        "description": "A test application",
        "tags": ["test-tag"],
        "mode": AppMode.CHAT.value,
        "author_name": "Test Author",
        "workflow_id": None,
    }


def test_get_info_returns_workflow_id_for_workflow_app(
    flask_app: Flask,
    authenticated_controller: AppDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_definitions = _SummaryAppDefinitions(
        summary=AppDefinitionSummary(
            name="Workflow App",
            description="A workflow application",
            tags=("wf",),
            mode=AppMode.WORKFLOW.value,
            author_name="Test Author",
            workflow_id="44444444-4444-4444-4444-444444444444",
        ),
        requested_app_ids=[],
    )
    monkeypatch.setattr(
        app_controller,
        "application_services",
        lambda: _Services(app_definitions),
    )

    with flask_app.test_request_context("/info", headers={"Authorization": "Bearer token"}):
        response = AppInfoApi().get(app_model=App())

    assert app_definitions.requested_app_ids == [authenticated_controller.app_id]
    assert response == {
        "name": "Workflow App",
        "description": "A workflow application",
        "tags": ["wf"],
        "mode": AppMode.WORKFLOW.value,
        "author_name": "Test Author",
        "workflow_id": "44444444-4444-4444-4444-444444444444",
    }


@pytest.mark.usefixtures("authenticated_controller")
def test_get_info_maps_unavailable_app(
    flask_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_definitions = Mock()
    app_definitions.get_summary.side_effect = AppDefinitionUnavailableError()
    monkeypatch.setattr(
        app_controller,
        "application_services",
        lambda: _Services(app_definitions),
    )

    with flask_app.test_request_context("/info", headers={"Authorization": "Bearer token"}):
        with pytest.raises(AppUnavailableError):
            AppInfoApi().get(app_model=App())


def test_get_site_configuration_queries_authenticated_app(
    flask_app: Flask,
    authenticated_controller: AppDatabase,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_definitions = Mock()
    app_definitions.get_site_configuration.return_value = AppSiteConfiguration(
        title="Test Site",
        chat_color_theme="light",
        chat_color_theme_inverted=False,
        icon_type="emoji",
        icon="robot",
        icon_background="#ffffff",
        description="A test site",
        copyright=None,
        privacy_policy=None,
        input_placeholder="Ask anything",
        custom_disclaimer=None,
        default_language="en-US",
        prompt_public=False,
        show_workflow_steps=True,
        use_icon_as_answer_icon=False,
    )
    monkeypatch.setattr(
        site_controller,
        "application_services",
        lambda: _Services(app_definitions),
    )

    with flask_app.test_request_context("/site", headers={"Authorization": "Bearer token"}):
        response = AppSiteApi().get(app_model=App())

    app_definitions.get_site_configuration.assert_called_once_with(authenticated_controller.app_id)
    assert response["title"] == "Test Site"
    assert response["icon"] == "robot"
    assert response["icon_url"] is None


@pytest.mark.usefixtures("authenticated_controller")
def test_get_site_configuration_maps_missing_site_to_forbidden(
    flask_app: Flask,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app_definitions = Mock()
    app_definitions.get_site_configuration.side_effect = AppDefinitionUnavailableError("Site not found")
    monkeypatch.setattr(
        site_controller,
        "application_services",
        lambda: _Services(app_definitions),
    )

    with flask_app.test_request_context("/site", headers={"Authorization": "Bearer token"}):
        with pytest.raises(Forbidden):
            AppSiteApi().get(app_model=App())


@pytest.mark.parametrize("state", ["missing", "disabled", "archived", "ownerless"])
def test_authentication_rejects_empty_or_invisible_database_state(
    flask_app: Flask,
    authenticated_controller: AppDatabase,
    sqlite_session: Session,
    state: str,
) -> None:
    expected_error: type[Exception] = Forbidden
    if state == "missing":
        authenticated_controller.delete_row(App, authenticated_controller.app_id)
    elif state == "disabled":
        authenticated_controller.update_app(enable_api=False)
    elif state == "archived":
        authenticated_controller.update_tenant(status=TenantStatus.ARCHIVE)
    else:
        sqlite_session.execute(delete(TenantAccountJoin))
        sqlite_session.commit()
        expected_error = Unauthorized

    with flask_app.test_request_context("/info", headers={"Authorization": "Bearer token"}):
        with pytest.raises(expected_error):
            AppInfoApi().get(app_model=App())
