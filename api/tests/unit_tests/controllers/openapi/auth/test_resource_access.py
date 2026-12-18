from collections.abc import Callable, Generator
from dataclasses import dataclass, field, replace
from unittest.mock import patch
from uuid import uuid4

import pytest
from flask import Flask
from sqlalchemy import delete
from sqlalchemy.orm import Session
from werkzeug.exceptions import Forbidden, Unauthorized

from constants.oauth_bearer import Scope, TokenType
from controllers.openapi._catalog import CATALOG_HEADER, catalog_for
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.requirements import CheckScope, CheckSubject
from controllers.openapi.auth.resource_access import authenticate_resource_token
from controllers.openapi.auth.router import subject_router
from controllers.openapi.auth.spec import CatalogMeta, EndpointSpec, Kind
from controllers.openapi.auth.subjects import AccountSubject, ResourceAccessSubject
from core.db.session_factory import get_session_maker
from enums.creator import CreatorUserRole
from extensions.application_services.app import AppServices
from extensions.application_services.resource_access_token import build_resource_access_token_service
from extensions.ext_application_services import ApplicationServices
from models.account import Tenant, TenantStatus
from models.agent import Agent, AgentScope, AgentSource, AgentStatus
from models.enums import AppStatus, EndUserType
from models.model import App, AppMode, AppStar, EndUser
from models.resource_access_token import (
    ResourceAccessToken,
    ResourceAccessTokenRelation,
    ResourceAccessTokenResourceType,
)
from services.resource_access_token_service import ResourceAccessTokenService

pytestmark = pytest.mark.parametrize(
    "sqlite_session",
    [(Tenant, App, AppStar, ResourceAccessToken, ResourceAccessTokenRelation)],
    indirect=True,
)


class _WorkspaceLookup:
    """The workspace reads admission and the app list make, over the test database."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_workspace(self, workspace_id: str) -> Tenant | None:
        return self._session.get(Tenant, workspace_id)

    def get(self, workspace_id: str) -> Tenant | None:
        return self._session.get(Tenant, workspace_id)


@dataclass(frozen=True)
class _Workspaces:
    identity: _WorkspaceLookup
    management: _WorkspaceLookup


@dataclass(frozen=True)
class _AdmissionServices:
    resource_access_tokens: ResourceAccessTokenService
    workspaces: _Workspaces


@dataclass(frozen=True)
class _AppListServices:
    apps: AppServices
    workspaces: _Workspaces


@dataclass
class _EndUsers:
    """Hands out one machine end user and records what each request asked for."""

    end_user: EndUser
    calls: list[dict[str, object]] = field(default_factory=list)

    def get_or_create_end_user_by_type(self, end_user_type: EndUserType, **kwargs: object) -> EndUser:
        self.calls.append({"type": end_user_type, **kwargs})
        return self.end_user


@dataclass(frozen=True)
class _EndUserCommands:
    commands: _EndUsers


@dataclass(frozen=True)
class _CallerServices:
    app_scoped_end_users: _EndUserCommands


def _skipped(*_args: object, **_kwargs: object) -> None:
    return None


ResourceFixture = tuple[Flask, str, str, str, _EndUsers]


@pytest.fixture
def resource_fixture(
    sqlite_session: Session,
    config_overrides: Callable[..., None],
    app_services: AppServices,
) -> Generator[ResourceFixture]:
    config_overrides(ENABLE_OAUTH_BEARER=True)
    tenant = Tenant(name="Token workspace")
    tenant.id = str(uuid4())
    app = App(
        id=str(uuid4()), tenant_id=tenant.id, name="Bound app", mode=AppMode.CHAT, enable_api=True, enable_site=False
    )
    token = ResourceAccessToken(
        id=str(uuid4()), tenant_id=tenant.id, name="CLI", token="sk-test", track_id="test", created_by=str(uuid4())
    )
    relation = ResourceAccessTokenRelation(
        token_id=token.id, resource_type=ResourceAccessTokenResourceType.APP, app_id=app.id
    )
    sqlite_session.add_all([tenant, app, token, relation])
    sqlite_session.commit()
    flask_app = Flask(__name__)
    lookup = _WorkspaceLookup(sqlite_session)
    workspaces = _Workspaces(identity=lookup, management=lookup)
    end_users = _EndUsers(EndUser(id="machine-user", tenant_id=tenant.id, app_id=app.id, type=EndUserType.OPENAPI))
    admission = _AdmissionServices(
        resource_access_tokens=build_resource_access_token_service(database_client=get_session_maker()),
        workspaces=workspaces,
    )
    with (
        patch("controllers.openapi.auth.resource_access.application_services", lambda: admission),
        patch("controllers.openapi.auth.router.enforce_bearer_rate_limit", _skipped),
        patch(
            "controllers.openapi.auth.subjects.application_services",
            lambda: _CallerServices(app_scoped_end_users=_EndUserCommands(commands=end_users)),
        ),
        patch("controllers.openapi.auth.pipelines._mount_flask_login", _skipped),
        patch("controllers.openapi.auth.requirements.emit_wrong_surface", _skipped),
        patch(
            "controllers.openapi.apps.application_services",
            lambda: _AppListServices(apps=app_services, workspaces=workspaces),
        ),
    ):
        yield flask_app, app.id, token.id, tenant.id, end_users


def call(
    flask_app: Flask,
    app_id: str | None = None,
    workspace_id: str | None = None,
    scope: Scope = Scope.APPS_RUN,
    allowed: frozenset[TokenType] | None = None,
) -> Context:
    path = "/apps" + (f"/{app_id}" if app_id else "")
    if workspace_id:
        path += f"?workspace_id={workspace_id}"
    with flask_app.test_request_context(
        path, headers={"Authorization": "Bearer sk-test", CATALOG_HEADER: catalog_for(flask_app)[1]}
    ):
        from flask import request

        request.view_args = {"app_id": app_id} if app_id else {}

        @subject_router.guard(
            EndpointSpec(
                requirements=(
                    CheckSubject(allowed=(AccountSubject,) if allowed else (ResourceAccessSubject,)),
                    CheckScope(scope),
                ),
                catalog=CatalogMeta(op="test.resource", kind=Kind.OBJECT, summary="Resource token test"),
            )
        )
        def view(*, ctx: Context) -> Context:
            return ctx

        return view()


def test_bound_app_uses_machine_end_user_without_account(resource_fixture: ResourceFixture) -> None:
    flask_app, app_id, token_id, tenant_id, end_users = resource_fixture
    data = call(flask_app, app_id)
    assert data.subject.caller_role == CreatorUserRole.END_USER
    assert data.subject.account_id is None
    assert data.app.id == app_id
    [asked] = end_users.calls
    assert asked["type"] is EndUserType.OPENAPI
    assert asked["user_id"] == f"resource-token:{token_id}"
    assert asked["tenant_id"] == tenant_id


def test_rejects_unbound_app_before_creating_caller(resource_fixture: ResourceFixture) -> None:
    flask_app, _, _, _, end_users = resource_fixture
    with pytest.raises(Forbidden, match="resource_not_authorized"):
        call(flask_app, str(uuid4()))
    assert end_users.calls == []


def test_rejects_other_workspace(resource_fixture: ResourceFixture) -> None:
    flask_app, _, _, _, _ = resource_fixture
    with pytest.raises(Forbidden, match="resource_not_authorized"):
        call(flask_app, workspace_id=str(uuid4()), scope=Scope.APPS_READ)


def test_binding_revocation_is_immediate(resource_fixture: ResourceFixture, sqlite_session: Session) -> None:
    flask_app, app_id, token_id, _, _ = resource_fixture
    call(flask_app, app_id)
    sqlite_session.execute(delete(ResourceAccessTokenRelation).where(ResourceAccessTokenRelation.token_id == token_id))
    sqlite_session.commit()
    with pytest.raises(Forbidden, match="resource_not_authorized"):
        call(flask_app, app_id)


def test_token_revocation_is_immediate(resource_fixture: ResourceFixture, sqlite_session: Session) -> None:
    flask_app, app_id, token_id, _, _ = resource_fixture
    call(flask_app, app_id)
    sqlite_session.execute(delete(ResourceAccessToken).where(ResourceAccessToken.id == token_id))
    sqlite_session.commit()
    with pytest.raises(Unauthorized):
        call(flask_app, app_id)


@pytest.mark.parametrize("restriction", ["api", "app", "roster"])
def test_disabled_app_is_rejected(resource_fixture: ResourceFixture, sqlite_session: Session, restriction: str) -> None:
    flask_app, app_id, _, tenant_id, end_user = resource_fixture
    app = sqlite_session.get_one(App, app_id)
    if restriction == "roster":
        app.mode = AppMode.AGENT
        sqlite_session.add(
            Agent(
                tenant_id=tenant_id,
                name="Agent",
                app_id=app_id,
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
                status=AgentStatus.DISABLED,
            )
        )
    elif restriction == "app":
        app.status = AppStatus.DISABLED
    else:
        app.enable_api = False
    sqlite_session.commit()
    with pytest.raises(Forbidden):
        call(flask_app, app_id)
    end_user.assert_not_called()


def test_app_discovery_rejects_token_with_no_remaining_bindings(
    resource_fixture: ResourceFixture, sqlite_session: Session
) -> None:
    flask_app, _, token_id, tenant_id, _ = resource_fixture
    sqlite_session.execute(delete(ResourceAccessTokenRelation).where(ResourceAccessTokenRelation.token_id == token_id))
    sqlite_session.commit()
    with pytest.raises(Forbidden, match="resource_not_authorized"):
        call(flask_app, workspace_id=tenant_id, scope=Scope.APPS_READ)


def test_account_only_routes_reject_resource_token(resource_fixture: ResourceFixture) -> None:
    flask_app, _, _, _, _ = resource_fixture
    with pytest.raises(Forbidden, match="unsupported_token_type"):
        call(flask_app, scope=Scope.WORKSPACE_WRITE, allowed=frozenset({TokenType.OAUTH_ACCOUNT}))


def test_invalid_token_is_unauthorized(resource_fixture: ResourceFixture) -> None:
    flask_app, _, _, _, _ = resource_fixture
    with flask_app.test_request_context("/"):
        with pytest.raises(Unauthorized):
            authenticate_resource_token("sk-invalid")


def test_archived_workspace_is_rejected(resource_fixture: ResourceFixture, sqlite_session: Session) -> None:
    flask_app, app_id, _, tenant_id, _ = resource_fixture
    tenant = sqlite_session.get(Tenant, tenant_id)
    assert tenant is not None
    tenant.status = TenantStatus.ARCHIVE
    sqlite_session.commit()
    with pytest.raises(Forbidden):
        call(flask_app, app_id)


def test_resource_token_has_workspace_read_scope(resource_fixture: ResourceFixture) -> None:
    flask_app, _, _, tenant_id, _ = resource_fixture
    with flask_app.test_request_context("/"):
        identity = authenticate_resource_token("sk-test")
    assert identity.scopes == frozenset({Scope.WORKSPACE_READ, Scope.APPS_READ, Scope.APPS_RUN})
    assert call(flask_app, scope=Scope.WORKSPACE_READ).workspace.id == tenant_id


def test_workspace_list_returns_only_token_tenant(resource_fixture: ResourceFixture, sqlite_session: Session) -> None:
    from controllers.openapi.workspaces import WorkspacesApi

    flask_app, _, _, tenant_id, _ = resource_fixture
    other_tenant = Tenant(name="Other workspace")
    other_tenant.id = str(uuid4())
    sqlite_session.add(other_tenant)
    sqlite_session.commit()
    with flask_app.test_request_context(
        "/workspaces", headers={"Authorization": "Bearer sk-test", CATALOG_HEADER: catalog_for(flask_app)[1]}
    ):
        result, status = WorkspacesApi().get()
    assert status == 200
    assert len(result["data"]) == 1
    assert result["data"][0] == {
        "id": tenant_id,
        "name": "Token workspace",
        "role": "",
        "status": "normal",
    }


@pytest.mark.parametrize("endpoint", ["detail", "members"])
def test_other_workspace_endpoints_reject_resource_token(resource_fixture: ResourceFixture, endpoint: str) -> None:
    from controllers.openapi.workspaces import WorkspaceByIdApi, WorkspaceMembersApi

    flask_app, _, _, tenant_id, _ = resource_fixture
    methods = {
        "detail": WorkspaceByIdApi().get,
        "members": WorkspaceMembersApi().get,
    }
    with flask_app.test_request_context(
        "/workspaces", headers={"Authorization": "Bearer sk-test", CATALOG_HEADER: catalog_for(flask_app)[1]}
    ):
        with pytest.raises(Forbidden, match="unsupported_token_type"):
            methods[endpoint](workspace_id=tenant_id)


def test_stop_task_rejects_other_token_owner(
    resource_fixture: ResourceFixture, account_application_services: ApplicationServices
) -> None:
    import inspect

    from werkzeug.exceptions import NotFound

    from controllers.openapi.app_run import AppTaskStopApi

    flask_app, app_id, _, _, _ = resource_fixture
    data = call(flask_app, app_id)
    from services.app_task_service import AppTaskControlService
    from tests.unit_tests.services.test_app_task_service import _AppTaskServiceStopredis as _StopRedis

    redis = _StopRedis(values={"generate_task_belong:task": b"end-user-other-user"})
    services = replace(account_application_services, app_tasks=AppTaskControlService(redis_client=redis))
    with patch("controllers.openapi.app_run.application_services", lambda: services):
        with pytest.raises(NotFound):
            inspect.unwrap(AppTaskStopApi.post)(AppTaskStopApi(), data, app_id, "task")
        assert redis.operations == []
        redis.values["generate_task_belong:task"] = b"end-user-machine-user"
        inspect.unwrap(AppTaskStopApi.post)(AppTaskStopApi(), data, app_id, "task")
        assert redis.values["generate_task_stopped:task"] == b"1"


@pytest.mark.parametrize("search", ["list", "bound", "unbound"])
def test_app_list_filters_unbound_apps_before_pagination(
    resource_fixture: ResourceFixture, sqlite_session: Session, search: str
) -> None:
    from controllers.openapi.apps import AppListApi

    flask_app, app_id, _, tenant_id, _ = resource_fixture
    unbound = App(
        id=str(uuid4()), tenant_id=tenant_id, name="Unbound app", mode=AppMode.CHAT, enable_api=True, enable_site=False
    )
    sqlite_session.add(unbound)
    sqlite_session.commit()
    query = {"workspace_id": tenant_id}
    if search != "list":
        query["name"] = app_id if search == "bound" else unbound.id
    with flask_app.test_request_context(
        "/apps",
        query_string=query,
        headers={"Authorization": "Bearer sk-test", CATALOG_HEADER: catalog_for(flask_app)[1]},
    ):
        result, status = AppListApi().get()
    expected_ids: list[str] = [] if search == "unbound" else [app_id]
    assert status == 200
    assert result["total"] == len(expected_ids)
    assert [app["id"] for app in result["data"]] == expected_ids
