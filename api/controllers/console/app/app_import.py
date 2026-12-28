from http import HTTPStatus
from typing import BinaryIO, cast, get_args

from flask import request
from flask_restx import Resource
from werkzeug.exceptions import Forbidden

from controllers.common.rbac import AgentBehindApp, PlainApp, RBACCheck, Workspace
from controllers.common.schema import register_enum_models, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import (
    AppImportListModeMismatchHttpError,
    AppNotFoundError,
    DraftWorkflowNotSync,
)
from controllers.console.explore.error import RecommendedAppNotFoundError as RecommendedAppNotFoundHttpError
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission, validate_request
from extensions.ext_application_services import application_services
from libs.external_api import error_responses
from machinery.context import RequestContext
from models.account import TenantAccountRole
from services.agent.errors import (
    AgentNameConflictError,
    InvalidRosterAgentPackageError,
    RosterAgentPackageImportFailedError,
    RosterAgentPackageResourceUnavailableError,
    RosterAgentPackageTooLargeError,
)
from services.app.console_service import ConsoleAppNotFoundError
from services.entities.app_list_entities import AppListMode
from services.entities.dsl_entities import (
    AppImportParams,
    CheckDependenciesResult,
    Import,
    ImportStatus,
)
from services.errors.app import AppImportListModeMismatchError, DraftChangedError
from services.errors.base import NoPermissionError
from services.recommended_app_query_service import RecommendedAppNotFoundError


class AppImportPayload(AppImportParams):
    pass


register_enum_models(console_ns, ImportStatus)
register_schema_models(console_ns, AppImportPayload, CheckDependenciesResult)
register_response_schema_models(console_ns, Import)


_EDIT_ROLES = frozenset({TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR})


@console_ns.route("/apps/imports")
class AppImportApi(Resource):
    @error_responses(
        AgentNameConflictError,
        AppImportListModeMismatchHttpError,
        InvalidRosterAgentPackageError,
        RecommendedAppNotFoundHttpError,
        RosterAgentPackageImportFailedError,
        RosterAgentPackageResourceUnavailableError,
        RosterAgentPackageTooLargeError,
    )
    @console_ns.doc(
        params={
            "payload": {
                "required": True,
                "content": {
                    "application/json": {"schema": {"$ref": "#/definitions/AppImportPayload"}},
                    "multipart/form-data": {
                        "schema": {
                            "type": "object",
                            "properties": {
                                "file": {
                                    "type": "string",
                                    "format": "binary",
                                    "description": "App .ifpkg archive",
                                },
                                "app_id": {"type": "string", "description": "App to overwrite"},
                                "list_mode": {
                                    "type": "string",
                                    "enum": list(get_args(AppListMode)),
                                    "description": "Import only an app the app list filtered by this mode shows",
                                },
                                "name": {"type": "string"},
                                "description": {"type": "string"},
                                "icon_type": {"type": "string"},
                                "icon": {"type": "string"},
                                "icon_background": {"type": "string"},
                            },
                            "required": ["file"],
                        }
                    },
                },
            }
        },
    )
    @console_ns.response(HTTPStatus.OK, "Import completed", console_ns.models[Import.__name__])
    @console_ns.response(HTTPStatus.ACCEPTED, "Import pending confirmation", console_ns.models[Import.__name__])
    @console_ns.response(HTTPStatus.BAD_REQUEST, "Import failed", console_ns.models[Import.__name__])
    @console_ns.response(HTTPStatus.FORBIDDEN, "Insufficient import permissions")
    @console_ns.response(HTTPStatus.CONFLICT, "Agent name conflict")
    @console_ns.response(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Roster Agent package exceeds the size limit")
    @console_account_admission(allowed_roles=_EDIT_ROLES)
    def post(self, context: RequestContext):
        source: BinaryIO | None = None
        if request.mimetype == "multipart/form-data":
            uploaded = request.files.get("file")
            if uploaded is None or not uploaded.filename:
                raise InvalidRosterAgentPackageError("App package file is required")
            if not uploaded.filename.lower().endswith(".ifpkg"):
                raise InvalidRosterAgentPackageError("App package file must use the .ifpkg extension")
            source = cast(BinaryIO, uploaded.stream)
            payload = AppImportPayload.model_validate({**request.form.to_dict(), "mode": "yaml-content"})
        else:
            payload = validate_request(AppImportPayload)
        try:
            result = application_services().apps.console.import_app(context, payload, source=source)
        except NoPermissionError as exc:
            raise Forbidden(str(exc)) from exc
        except RecommendedAppNotFoundError:
            raise RecommendedAppNotFoundHttpError() from None
        except AppImportListModeMismatchError as exc:
            raise AppImportListModeMismatchHttpError(exc) from exc
        status_code = {ImportStatus.FAILED: HTTPStatus.BAD_REQUEST, ImportStatus.PENDING: HTTPStatus.ACCEPTED}.get(
            result.status, HTTPStatus.OK
        )
        return result.model_dump(mode="json"), status_code


@console_ns.route("/apps/imports/<string:import_id>/confirm")
class AppImportConfirmApi(Resource):
    @console_ns.response(HTTPStatus.OK, "Import confirmed", console_ns.models[Import.__name__])
    @console_ns.response(HTTPStatus.BAD_REQUEST, "Import failed", console_ns.models[Import.__name__])
    @console_ns.response(HTTPStatus.CONFLICT, "The draft changed after the export the import is based on")
    @console_account_admission(
        allowed_roles=_EDIT_ROLES,
        rbac_checks=[RBACCheck(RBACPermission.APP_IMPORT_EXPORT_DSL, Workspace())],
    )
    def post(self, context: RequestContext, import_id: str):
        try:
            result = application_services().apps.console.confirm_import(context, import_id)
        except NoPermissionError as exc:
            raise Forbidden(str(exc)) from exc
        except DraftChangedError as exc:
            raise DraftWorkflowNotSync() from exc
        status_code = HTTPStatus.BAD_REQUEST if result.status == ImportStatus.FAILED else HTTPStatus.OK
        return result.model_dump(mode="json"), status_code


@console_ns.route("/apps/imports/<string:app_id>/check-dependencies")
class AppImportCheckDependenciesApi(Resource):
    @error_responses(AppNotFoundError)
    @console_ns.response(
        HTTPStatus.OK,
        "Dependencies checked",
        console_ns.models[CheckDependenciesResult.__name__],
    )
    @console_account_admission(
        allowed_roles=_EDIT_ROLES,
        rbac_checks=[
            RBACCheck(RBACPermission.APP_VIEW_LAYOUT, PlainApp()),
            RBACCheck(RBACPermission.AGENT_PREVIEW, AgentBehindApp()),
        ],
    )
    def get(self, context: RequestContext, app_id: str):
        """Return missing plugin dependencies for an admitted plain App or Roster Agent App.

        Preconditions: ``context`` identifies an authenticated workspace member admitted for
        ``app_id`` (as a plain App or a Roster Agent's backing App).
        Postconditions: returns serialized ``CheckDependenciesResult`` with HTTP 200, or raises
        ``AppNotFoundError`` when the App is not visible in the active workspace.
        """
        try:
            result = application_services().apps.console.check_import_dependencies(context, app_id)
        except ConsoleAppNotFoundError as exc:
            raise AppNotFoundError() from exc
        return result.model_dump(mode="json"), HTTPStatus.OK
