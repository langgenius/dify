"""GET /openapi/v1/apps, per-app reads, and app deletion."""

from __future__ import annotations

from collections.abc import Callable
from http import HTTPStatus
from typing import Any, Final
from uuid import UUID

from flask_restx import Resource
from werkzeug.exceptions import NotFound, ServiceUnavailable

from constants.oauth_bearer import Scope, SubjectType
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.errors import ForbiddenError
from controllers.common.fields import SimpleResultResponse
from controllers.common.rbac import AgentBehindApp, PlainApp, RBACCheck, RBACPermission
from controllers.openapi import openapi_ns
from controllers.openapi._app_response import app_list_row, build_app_describe_response
from controllers.openapi._contract import Effect, Example, Kind, endpoint, op_of
from controllers.openapi._errors import AppDeployUnavailable, AppInUse
from controllers.openapi._models import AppDescribeQuery, AppDescribeResponse, AppListQuery, AppListResponse, Hint
from controllers.openapi.app_info import (
    AdvancedChatAppInfoApi,
    AgentAppInfoApi,
    AgentChatAppInfoApi,
    AgentServiceApiApi,
    ChatAppInfoApi,
    CompletionAppInfoApi,
    ServiceApiApi,
    WorkflowAppInfoApi,
)
from controllers.openapi.app_webapp import (
    AdvancedChatWebAppApi,
    AgentChatWebAppApi,
    AgentWebAppAccessApi,
    AgentWebAppApi,
    ChatWebAppApi,
    CompletionWebAppApi,
    WebAppAccessApi,
    WorkflowWebAppApi,
)
from controllers.openapi.auth.context import Context
from controllers.openapi.auth.data import get_auth_ctx
from controllers.openapi.auth.loaders import route_has_workspace
from controllers.openapi.auth.requirements import (
    EDITOR_ROLES,
    CheckAppApiEnabled,
    CheckAppDescribeAccess,
    CheckRBACPermission,
    CheckScope,
    CheckSubject,
    CheckWebAppAuthEnterprise,
    CheckWorkspaceMember,
    CheckWorkspaceRole,
)
from controllers.openapi.auth.subjects import AccountSubject, ExternalSsoSubject, ResourceAccessSubject
from extensions.ext_application_services import application_services
from machinery.context import AppRequestContext, RequestContext
from models.model import AppMode
from services.app.console_service import ConsoleAppNotFoundError
from services.app.query_service import AppDiscoveryQuery, AppListLogin
from services.errors.app import (
    AppDeploymentCheckError,
    AppDiscoveryNotFoundError,
    AppStillDeployedError,
    PermittedAppsUnavailableError,
)
from services.errors.base import NoPermissionError

_SETTINGS_VIEWS: Final[dict[AppMode, tuple[Callable[..., object], ...]]] = {
    AppMode.WORKFLOW: (WorkflowAppInfoApi.get, WorkflowWebAppApi.get, ServiceApiApi.get, WebAppAccessApi.get),
    AppMode.ADVANCED_CHAT: (
        AdvancedChatAppInfoApi.get,
        AdvancedChatWebAppApi.get,
        ServiceApiApi.get,
        WebAppAccessApi.get,
    ),
    AppMode.CHAT: (ChatAppInfoApi.get, ChatWebAppApi.get, ServiceApiApi.get, WebAppAccessApi.get),
    AppMode.AGENT_CHAT: (AgentChatAppInfoApi.get, AgentChatWebAppApi.get, ServiceApiApi.get, WebAppAccessApi.get),
    AppMode.COMPLETION: (CompletionAppInfoApi.get, CompletionWebAppApi.get, ServiceApiApi.get, WebAppAccessApi.get),
    AppMode.AGENT: (AgentAppInfoApi.get, AgentWebAppApi.get, AgentServiceApiApi.get, AgentWebAppAccessApi.get),
}


def _webapp_auth_gated(view: Any) -> bool:
    return any(isinstance(r, CheckWebAppAuthEnterprise) for r in view.__spec__.requirements)


def settings_hints(app_id: str, mode: str) -> list[Hint]:
    """A stored mode this build doesn't know gets no hints, and the web-app access setting only where it exists."""
    try:
        app_mode = AppMode(mode)
    except ValueError:
        return []
    webapp_auth = CheckWebAppAuthEnterprise.available()
    return [
        Hint(summary="Read this setting", op=op_of(view), input={"app_id": app_id})
        for view in _SETTINGS_VIEWS.get(app_mode, ())
        if webapp_auth or not _webapp_auth_gated(view)
    ]


@openapi_ns.route("/apps/<string:app_id>")
class AppDescribeApi(Resource):
    @endpoint(
        context="app",
        op="describe.console_app",
        pat_policy=PersonalAccessTokenPolicy.RESOURCE_CALLS,
        kind=Kind.OBJECT,
        summary="App detail, parameters and runtime input_schema",
        examples=(
            Example(title="Describe an app: info, parameters and input_schema", input={"app_id": "<app_id>"}),
            Example(
                title="Only the runtime input_schema of an app",
                input={"app_id": "<app_id>", "fields": "input_schema"},
            ),
        ),
        requirements=(
            CheckSubject(allowed=(AccountSubject, ExternalSsoSubject, ResourceAccessSubject)),
            CheckAppApiEnabled(),
            CheckWorkspaceMember(),
            CheckScope(Scope.APPS_READ),
            CheckAppDescribeAccess(),
        ),
        query=AppDescribeQuery,
        returns=(200, AppDescribeResponse, "App description"),
    )
    def get(self, ctx: AppRequestContext, app_id: str, *, query: AppDescribeQuery):
        try:
            result = application_services().apps.discovery.describe(ctx, query.fields)
        except AppDiscoveryNotFoundError as exc:
            raise NotFound(str(exc)) from exc
        response = build_app_describe_response(result, query.fields)
        if get_auth_ctx().subject_type is SubjectType.ACCOUNT:
            response.hints = settings_hints(result.app.id, result.app.mode)
        return response

    @endpoint(
        context="workspace",
        op="delete.console_app",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        effect=Effect.DESTRUCTIVE,
        summary="Delete an app",
        examples=(Example(title="Delete an app", input={"app_id": "<app_id>"}),),
        requirements=(
            CheckSubject(allowed=(AccountSubject,)),
            CheckWorkspaceMember(),
            CheckScope(Scope.WORKSPACE_WRITE),
            CheckRBACPermission(
                RBACCheck(RBACPermission.APP_DELETE, PlainApp()),
                RBACCheck(RBACPermission.AGENT_DELETE, AgentBehindApp()),
            ),
            CheckWorkspaceRole(EDITOR_ROLES),
        ),
        returns=(HTTPStatus.OK, SimpleResultResponse, "App deleted"),
    )
    def delete(self, ctx: RequestContext, app_id: str):
        """Delete the app.

        Answers 404 when the app does not exist in the workspace, 403 when the
        caller is not allowed to delete it, and 409 while it is deployed to an
        environment (Enterprise).
        """
        try:
            application_services().apps.console.delete(ctx, str(UUID(app_id)))
        except ConsoleAppNotFoundError as exc:
            raise NotFound(str(exc)) from exc
        except NoPermissionError as exc:
            raise ForbiddenError(str(exc)) from exc
        except AppStillDeployedError as exc:
            raise AppInUse from exc
        except AppDeploymentCheckError as exc:
            raise AppDeployUnavailable from exc
        return SimpleResultResponse(result="success")


@openapi_ns.route("/apps")
class AppListApi(Resource):
    @endpoint(
        context="orm",
        op="get.console_app",
        pat_policy=PersonalAccessTokenPolicy.RESOURCE_DISCOVERY,
        kind=Kind.LIST,
        summary="List the apps this login may use, in one workspace or in all of them",
        examples=(
            Example(
                title="List the apps this login may use in every workspace, first page", input={"page": 1, "limit": 20}
            ),
            Example(
                title="List the apps of one workspace, first page",
                input={"workspace_id": "<workspace_id>", "page": 1, "limit": 20},
            ),
            Example(
                title="Find workflow apps whose name contains a word",
                input={"mode": "workflow", "name": "summary"},
            ),
        ),
        requirements=(
            CheckSubject(allowed=(AccountSubject, ResourceAccessSubject, ExternalSsoSubject)),
            CheckScope(Scope.APPS_READ),
            CheckWorkspaceMember(),
        ),
        query=AppListQuery,
        returns=(HTTPStatus.OK, AppListResponse, "App list"),
    )
    def get(self, ctx: Context, *, query: AppListQuery):
        try:
            result = application_services().apps.discovery.list_apps_for(
                _app_list_login(ctx),
                AppDiscoveryQuery(query.page, query.limit, query.mode.value if query.mode else None, query.name),
            )
        except PermittedAppsUnavailableError as exc:
            raise ServiceUnavailable(str(exc)) from exc
        return AppListResponse.build(
            page=result.page,
            limit=result.per_page,
            total=result.total,
            items=[app_list_row(entry) for entry in result.items],
        )


def _app_list_login(ctx: Context) -> AppListLogin:
    """The caller's identity, with the workspace the request addressed or the one the login is bound to."""
    workspace_id = str(ctx.workspace.id) if route_has_workspace(ctx) else ctx.subject.bound_workspace_id(ctx)
    return AppListLogin(kind=ctx.subject.subject_type, caller=ctx.caller_identity, workspace_id=workspace_id)
