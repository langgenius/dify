from __future__ import annotations

import uuid
from enum import StrEnum

from flask import request
from werkzeug.exceptions import Forbidden, NotFound

from controllers.openapi._errors import WorkspaceMemberDisabled
from controllers.openapi.auth.context import Caller, Context, RouteContractError
from enums.account import TenantAccountJoinStatus
from extensions.ext_application_services import application_services
from models.account import Account, Tenant, TenantAccountRole, TenantStatus
from models.model import App, EndUser
from repositories.app.availability import app_allows_use
from services.app_service import AppService


class PathParam(StrEnum):
    """The route path parameters the auth layer reads."""

    APP_ID = "app_id"
    WORKSPACE_ID = "workspace_id"
    FORM_TOKEN = "form_token"
    KNOWLEDGE_SPACE_ID = "knowledge_space_id"


def route_has_app(ctx: Context) -> bool:
    """Whether the route carries an app at all, read off the path params the
    router stored. The store holds what the request resolved; the shape of the
    request is a question its readers answer for themselves.
    """
    return PathParam.APP_ID in ctx.view_args


def route_has_workspace(ctx: Context) -> bool:
    """Whether the request addresses a workspace: an app-scoped route through its app, any other by naming one in
    its path or query (an empty value still names one, and then answers 404). `get.console_app` is the one route
    whose workspace is optional.
    """
    if route_has_app(ctx):
        return True
    if PathParam.WORKSPACE_ID in ctx.view_args:
        return True
    return PathParam.WORKSPACE_ID in request.args


def load_app(ctx: Context) -> App:
    """The boundary where an unset field becomes a value: fetched once per
    request, and non-optional from here on, so nothing downstream re-checks.
    """
    if ctx._app is None:
        ctx._app = _fetch_app(ctx)
    return ctx._app


def load_workspace(ctx: Context) -> Tenant:
    if ctx._workspace is None:
        ctx._workspace = _fetch_workspace(ctx)
    return ctx._workspace


def load_caller(ctx: Context) -> Caller:
    if ctx._caller is None:
        ctx._caller = ctx.subject.resolve_caller(ctx, ctx.session)
    return ctx._caller


def load_account(ctx: Context) -> Account:
    return _load_caller_as(ctx, Account)


def load_end_user(ctx: Context) -> EndUser:
    return _load_caller_as(ctx, EndUser)


def _load_caller_as[C: Caller](ctx: Context, expected: type[C]) -> C:
    caller = load_caller(ctx)
    if not isinstance(caller, expected):
        raise Forbidden("unsupported_token_type")
    return caller


def load_workspace_role(ctx: Context) -> TenantAccountRole:
    if ctx._workspace_role is None:
        ctx._workspace_role = _fetch_workspace_role(ctx)
    return ctx._workspace_role


def load_path_param(ctx: Context, name: PathParam) -> str:
    try:
        return ctx.view_args[name]
    except KeyError as caught_error:
        raise RouteContractError(
            f"{name} is not a path parameter of this route: the requirement asking for it does not belong here"
        ) from caught_error


def _fetch_app(ctx: Context) -> App:
    raw = load_path_param(ctx, PathParam.APP_ID)
    try:
        # Canonical dashed form, so a bare-hex path parameter names the same app.
        app_id = str(uuid.UUID(raw))
    except ValueError as caught_error:
        raise NotFound("app not found") from caught_error
    app = AppService.get_app_by_id(app_id, ctx.session)
    if not app or not app_allows_use(ctx.session, app):
        raise NotFound("app not found")
    return app


def _fetch_workspace(ctx: Context) -> Tenant:
    """Not a check that can be skipped, a source that follows the route: an
    app-scoped route takes its workspace from the app, every other one from the
    request. Both raise when their own source is absent.
    """
    if route_has_app(ctx):
        return _workspace_from_app(ctx)
    return _workspace_from_request(ctx)


def _workspace_from_app(ctx: Context) -> Tenant:
    app = load_app(ctx)
    tenant = application_services().workspaces.identity.get_workspace(str(app.tenant_id))
    if tenant is None or tenant.status == TenantStatus.ARCHIVE:
        raise Forbidden("workspace unavailable")
    return tenant


def _workspace_from_request(ctx: Context) -> Tenant:
    workspace_id = ctx.view_args.get(PathParam.WORKSPACE_ID) or request.args.get(PathParam.WORKSPACE_ID)
    if not workspace_id:
        raise NotFound("workspace not found")
    try:
        uuid.UUID(workspace_id)
    except ValueError as caught_error:
        raise NotFound("workspace not found") from caught_error
    tenant = application_services().workspaces.identity.get_workspace(workspace_id)
    if tenant is None or tenant.status == TenantStatus.ARCHIVE:
        raise NotFound("workspace not found")
    return tenant


def _fetch_workspace_role(ctx: Context) -> TenantAccountRole:
    """Resolve the account's role in the target workspace and enforce its seat status.

    Preconditions: the route resolves a target workspace and an ``Account`` caller.
    Postconditions: returns the member's role when the target workspace membership is active;
    raises 404 when unlinked or inactive account, and 403 ``workspace_member_disabled`` when
    ``TenantAccountJoin.status`` is ``disabled``. Does not query Billing or recalculate seats.
    """
    workspace = load_workspace(ctx)
    caller = load_caller(ctx)
    if not isinstance(caller, Account):
        raise NotFound("workspace not found")
    membership = application_services().workspaces.members.get_membership_access(
        str(workspace.id), str(ctx.subject.account_id)
    )
    if membership is None:
        raise NotFound("workspace not found")
    role, status = membership
    if status != TenantAccountJoinStatus.ACTIVE:
        raise WorkspaceMemberDisabled()
    return role
