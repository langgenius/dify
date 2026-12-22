"""A standalone Agent as a folder: export it, edit the files, check them, save them over the draft."""

from __future__ import annotations

from http import HTTPStatus
from typing import Final

from flask_restx import Resource

from constants.oauth_bearer import Scope
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.fields import BinaryFileResponse
from controllers.common.rbac import RBACPermission
from controllers.openapi import openapi_ns
from controllers.openapi._app_folder import APP_FOLDER, app_folder_errors, send_folder
from controllers.openapi._contract import Effect, Example, Kind, endpoint
from controllers.openapi._models import AppFolderPayload, AppPackageCheckResponse, AppPackageImportResponse
from controllers.openapi.auth.requirements import EDITOR_ROLES, roster_agent_guards
from controllers.openapi.plugins import missing_plugin_hints
from extensions.ext_application_services import application_services
from machinery.context import RequestContext

_READ_GUARDS: Final = roster_agent_guards(
    RBACPermission.AGENT_IMPORT_EXPORT_DSL, scope=Scope.APPS_READ, roles=EDITOR_ROLES
)

_WRITE_GUARDS: Final = roster_agent_guards(
    RBACPermission.AGENT_IMPORT_EXPORT_DSL,
    RBACPermission.AGENT_EDIT,
    scope=Scope.WORKSPACE_WRITE,
    roles=EDITOR_ROLES,
)


@openapi_ns.route("/apps/<string:app_id>/agent/package")
class RosterAgentPackageExportApi(Resource):
    """The Agent's draft as a folder, zipped: ``app.yaml`` with its settings, and its skills and files as plain files.

    Accounts, secret values and approvals are left out, and so are the web page's settings. Shared skills are there
    to read.
    """

    @endpoint(
        context="workspace",
        op="export.roster_agent.package",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.FILE,
        summary="Download a standalone Agent as an editable folder, zipped",
        examples=(Example(title="Export the draft as a folder", input={"app_id": "<app_id>"}),),
        requirements=_READ_GUARDS,
        returns=(HTTPStatus.OK, BinaryFileResponse, "The folder as a zip"),
    )
    def get(self, ctx: RequestContext, app_id: str):
        with app_folder_errors():
            return send_folder(application_services().agent_apps.package_folders.export_folder(ctx, app_id))


@openapi_ns.route("/apps/<string:app_id>/agent/package:check")
class RosterAgentPackageCheckApi(Resource):
    """Check an edited Agent folder without saving it.

    ``savable`` is false for what saving refuses. An unfinished Agent, such as one without a model, can be saved to
    the draft and is refused when it is published. ``changes`` lists what saving would change.
    """

    @endpoint(
        context="workspace",
        op="check.roster_agent.package",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        effect=Effect.READ,
        summary="Check an edited Agent folder without saving: every problem, and what saving would change",
        examples=(Example(title="Check an edited folder", input={"app_id": "<app_id>", "files": "./agent"}),),
        requirements=(*_READ_GUARDS, APP_FOLDER.cap()),
        body=AppFolderPayload,
        returns=(HTTPStatus.OK, AppPackageCheckResponse, "Check result"),
    )
    def post(self, ctx: RequestContext, app_id: str, *, body: AppFolderPayload):
        folder = APP_FOLDER.files(body.files)
        with app_folder_errors():
            result = application_services().agent_apps.package_folders.check_folder(ctx, app_id, folder)
        hints = missing_plugin_hints(ctx.active_workspace_id, result.missing_plugins)
        return AppPackageCheckResponse.of(result, hints=hints), HTTPStatus.OK


@openapi_ns.route("/apps/<string:app_id>/agent/package:import")
class RosterAgentPackageImportApi(Resource):
    """Save an edited Agent folder over the Agent's draft, in place.

    Runs the same check first and saves only a savable folder that changes something. Accounts, secrets and approvals
    are kept wherever the folder still shows what export gave. The name, icon and description change at once; the rest
    waits for publishing. The last save wins, so export again before editing.
    """

    @endpoint(
        context="workspace",
        op="import.roster_agent.package",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Save an edited Agent folder over the draft, keeping accounts, secrets and approvals",
        examples=(Example(title="Save an edited folder", input={"app_id": "<app_id>", "files": "./agent"}),),
        requirements=(*_WRITE_GUARDS, APP_FOLDER.cap()),
        body=AppFolderPayload,
        returns=(HTTPStatus.OK, AppPackageImportResponse, "The check, and whether the folder was saved"),
    )
    def post(self, ctx: RequestContext, app_id: str, *, body: AppFolderPayload):
        folder = APP_FOLDER.files(body.files)
        with app_folder_errors():
            result = application_services().agent_apps.package_folders.import_folder(ctx, app_id, folder)
        hints = missing_plugin_hints(ctx.active_workspace_id, result.check.missing_plugins)
        return AppPackageImportResponse.of_import(result, hints=hints), HTTPStatus.OK
