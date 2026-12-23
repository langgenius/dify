"""One app as a tool for other agents: its own MCP server, on or off, and how it describes itself.

The server's address is as good as a password, so no answer holds it. A person copies it from the app's page in Dify.
"""

from __future__ import annotations

import json
from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus

from flask_restx import Resource
from werkzeug.exceptions import Conflict, NotFound

from constants.oauth_bearer import Scope
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.rbac import RBACPermission
from controllers.openapi import openapi_ns
from controllers.openapi._app_settings import REGULAR_MODES
from controllers.openapi._contract import Example, Kind, endpoint
from controllers.openapi._models import AppMcpServerPatch, AppMcpServerResponse
from controllers.openapi.auth.requirements import EDITOR_ROLES, account_app_guards
from extensions.ext_application_services import application_services
from machinery.context import RequestContext
from services.app.mcp_server_service import (
    AppMCPServerAlreadyExistsError,
    AppMCPServerAppNotFoundError,
    AppMCPServerNotFoundError,
    AppMCPServerRecord,
    AppMCPServerStatus,
)


@contextmanager
def _server_errors() -> Generator[None]:
    try:
        yield
    except (AppMCPServerAppNotFoundError, AppMCPServerNotFoundError) as error:
        raise NotFound(str(error)) from error
    except AppMCPServerAlreadyExistsError as error:
        raise Conflict(str(error)) from error


def _response(server: AppMCPServerRecord) -> AppMcpServerResponse:
    return AppMcpServerResponse(
        enabled=server.status is AppMCPServerStatus.ACTIVE,
        description=server.description,
        parameters=json.loads(server.parameters),
    )


@openapi_ns.route("/apps/<string:app_id>/mcp-server")
class AppMcpServerApi(Resource):
    @endpoint(
        context="workspace",
        op="describe.console_app.mcp_server",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Whether an app is also an MCP server, and how it describes itself. Its address is only shown in Dify",
        examples=(Example(title="Look at it", input={"app_id": "<app_id>"}),),
        requirements=account_app_guards(
            RBACPermission.APP_VIEW_LAYOUT, scope=Scope.APPS_READ, roles=None, modes=REGULAR_MODES
        ),
        returns=(HTTPStatus.OK, AppMcpServerResponse, "MCP server"),
    )
    def get(self, ctx: RequestContext, app_id: str):
        with _server_errors():
            server = application_services().app_mcp_servers.get(ctx, app_id)
        return AppMcpServerResponse(enabled=False) if server is None else _response(server)

    @endpoint(
        context="workspace",
        op="set.console_app.mcp_server",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Turn an app's own MCP server on or off and describe it and its inputs; only the fields passed change",
        examples=(
            Example(
                title="Turn it on",
                input={
                    "app_id": "<app_id>",
                    "enabled": True,
                    "description": "Answers questions about our travel policy",
                    "parameters": {"<input>": "What to put in this input"},
                },
            ),
        ),
        requirements=account_app_guards(
            RBACPermission.APP_EDIT, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES, modes=REGULAR_MODES
        ),
        body=AppMcpServerPatch,
        returns=(HTTPStatus.OK, AppMcpServerResponse, "MCP server"),
    )
    def patch(self, ctx: RequestContext, app_id: str, *, body: AppMcpServerPatch):
        servers = application_services().app_mcp_servers
        with _server_errors():
            saved = servers.get(ctx, app_id) or servers.create(
                ctx, app_id, description=body.description, parameters=body.parameters or {}
            )
            server = servers.update(
                ctx,
                app_id,
                server_id=saved.id,
                description=saved.description if body.description is None else body.description,
                parameters=json.loads(saved.parameters) if body.parameters is None else body.parameters,
                status=AppMCPServerStatus.ACTIVE if body.enabled else AppMCPServerStatus.INACTIVE,
            )
        return _response(server)
