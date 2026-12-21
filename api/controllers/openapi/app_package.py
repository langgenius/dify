"""A workflow or chatflow as a folder: export it, edit the files, check them before saving."""

from __future__ import annotations

from http import HTTPStatus
from io import BytesIO
from typing import Final

from flask import send_file
from flask_restx import Resource
from werkzeug.exceptions import NotFound

from configs import dify_config
from constants.oauth_bearer import Scope
from constants.personal_access_token import PersonalAccessTokenPolicy
from controllers.common.errors import ForbiddenError
from controllers.common.fields import BinaryFileResponse
from controllers.common.rbac import RBACPermission
from controllers.openapi import openapi_ns
from controllers.openapi._archive import FolderUpload
from controllers.openapi._contract import Effect, Example, Kind, endpoint
from controllers.openapi._errors import (
    AppFolderInvalid,
    AppFolderNotExportable,
    AppFolderTooLarge,
    DraftChanged,
    DraftNotFound,
    ErrorDetail,
    OpenApiErrorCode,
)
from controllers.openapi._models import AppFolderPayload, AppPackageCheckResponse, AppPackageImportResponse
from controllers.openapi.auth.requirements import EDITOR_ROLES, account_app_guards
from controllers.openapi.plugins import missing_plugin_hints
from extensions.ext_application_services import application_services
from machinery.context import RequestContext
from services.app.console_service import ConsoleAppNotFoundError
from services.app.package_folder_service import FolderNotExportableError
from services.errors.app import DraftChangedError, WorkflowNotFoundError
from services.errors.base import NoPermissionError
from services.workflow.graph_check import GRAPH_MODES

_FOLDER_MEDIA_TYPE: Final = "application/zip"

_READ_GUARDS: Final = account_app_guards(
    RBACPermission.APP_IMPORT_EXPORT_DSL, scope=Scope.APPS_READ, roles=EDITOR_ROLES, modes=GRAPH_MODES
)

_WRITE_GUARDS: Final = account_app_guards(
    RBACPermission.APP_IMPORT_EXPORT_DSL, scope=Scope.WORKSPACE_WRITE, roles=EDITOR_ROLES, modes=GRAPH_MODES
)

_FOLDER: Final = FolderUpload(
    payload=AppFolderPayload,
    noun="app folder",
    max_entries=lambda: dify_config.AGENT_PACKAGE_MAX_ENTRIES,
    max_bytes=lambda: dify_config.AGENT_PACKAGE_MAX_BYTES,
    invalid=AppFolderInvalid,
    too_large=AppFolderTooLarge,
)


@openapi_ns.route("/apps/<string:app_id>/package")
class AppPackageExportApi(Resource):
    """The app's draft as a folder, zipped: ``app.yaml``, and each Agent's skills and files as plain files.

    Values the server makes (resource ids, checksums, tool accounts, webhook URLs) and the web page's settings
    are left out. Steps bound to a roster Agent stay links, and workflows called as tools stay references.
    """

    @endpoint(
        context="workspace",
        op="export.console_app.package",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.FILE,
        summary="Download a workflow or chatflow as an editable folder, zipped",
        examples=(Example(title="Export the draft as a folder", input={"app_id": "<app_id>"}),),
        requirements=_READ_GUARDS,
        returns=(HTTPStatus.OK, BinaryFileResponse, "The folder as a zip"),
    )
    def get(self, ctx: RequestContext, app_id: str):
        try:
            exported = application_services().apps.package_folders.export_folder(ctx, app_id)
        except ConsoleAppNotFoundError as error:
            raise NotFound(str(error)) from error
        except WorkflowNotFoundError as error:
            raise DraftNotFound() from error
        except FolderNotExportableError as error:
            raise AppFolderNotExportable(
                details=[
                    ErrorDetail(
                        type=OpenApiErrorCode.APP_FOLDER_NOT_EXPORTABLE, loc=[problem.path], msg=problem.message
                    )
                    for problem in error.problems
                ]
            ) from error
        return send_file(
            BytesIO(exported.content),
            mimetype=_FOLDER_MEDIA_TYPE,
            as_attachment=True,
            download_name=exported.filename,
        )


@openapi_ns.route("/apps/<string:app_id>/package:check")
class AppPackageCheckApi(Resource):
    """Check an edited app folder without saving it.

    ``savable`` is false for what saving refuses: folder problems, invalid skills, a graph or step type the app
    cannot hold. Other errors can be saved to the draft, as on the canvas, and the release check refuses them.
    ``changes`` lists what saving would change.
    """

    @endpoint(
        context="workspace",
        op="check.console_app.package",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        effect=Effect.READ,
        summary="Check an edited app folder without saving: every problem, and what saving would change",
        examples=(
            Example(
                title="Check an edited folder", input={"app_id": "<app_id>", "files": {"app.yaml": "./app/app.yaml"}}
            ),
        ),
        requirements=(*_READ_GUARDS, _FOLDER.cap()),
        body=AppFolderPayload,
        returns=(HTTPStatus.OK, AppPackageCheckResponse, "Check result"),
    )
    def post(self, ctx: RequestContext, app_id: str, *, body: AppFolderPayload):
        folder = _FOLDER.files(body.files)
        try:
            result = application_services().apps.package_folders.check_folder(ctx, app_id, folder)
        except ConsoleAppNotFoundError as error:
            raise NotFound(str(error)) from error
        except WorkflowNotFoundError as error:
            raise DraftNotFound() from error
        hints = missing_plugin_hints(ctx.active_workspace_id, result.missing_plugins)
        return AppPackageCheckResponse.of(result, hints=hints), HTTPStatus.OK


@openapi_ns.route("/apps/<string:app_id>/package:import")
class AppPackageImportApi(Resource):
    """Save an edited app folder over the app's draft, in place.

    Runs the same check first and saves only a savable folder that changes something; other errors come back with
    it. Accounts, secrets, schedules and each Agent's history are kept wherever the folder still shows what export
    gave. The last save wins: edits made on the canvas since the folder was exported are overwritten, so export
    again before editing.
    """

    @endpoint(
        context="workspace",
        op="import.console_app.package",
        pat_policy=PersonalAccessTokenPolicy.WORKSPACE_OPERATIONS,
        kind=Kind.OBJECT,
        summary="Save an edited app folder over the draft, keeping accounts, secrets and each Agent's history",
        examples=(
            Example(
                title="Save an edited folder", input={"app_id": "<app_id>", "files": {"app.yaml": "./app/app.yaml"}}
            ),
        ),
        requirements=(*_WRITE_GUARDS, _FOLDER.cap()),
        body=AppFolderPayload,
        returns=(HTTPStatus.OK, AppPackageImportResponse, "The check, and whether the folder was saved"),
    )
    def post(self, ctx: RequestContext, app_id: str, *, body: AppFolderPayload):
        folder = _FOLDER.files(body.files)
        try:
            result = application_services().apps.package_folders.import_folder(ctx, app_id, folder)
        except ConsoleAppNotFoundError as error:
            raise NotFound(str(error)) from error
        except WorkflowNotFoundError as error:
            raise DraftNotFound() from error
        except NoPermissionError as error:
            raise ForbiddenError(str(error)) from error
        except DraftChangedError as error:
            raise DraftChanged() from error
        hints = missing_plugin_hints(ctx.active_workspace_id, result.check.missing_plugins)
        return AppPackageImportResponse.of_import(result, hints=hints), HTTPStatus.OK
