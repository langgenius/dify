"""Console endpoints for managing per-application Service API log-deletion settings."""

from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field

from controllers.common.errors import ForbiddenError, PaidPlanRequiredError, ServiceUnavailableError
from controllers.common.rbac import AgentBehindApp, PlainApp, RBACCheck
from controllers.common.schema import register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import AppNotFoundError, LogDeletionUnsupportedAppModeHTTPError
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission, model_validate
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import dump_response
from machinery.context import RequestContext
from services.log_deletion.errors import (
    LogDeletionAppNotFoundError,
    LogDeletionEntitlementUnavailableError,
    LogDeletionForbiddenError,
    LogDeletionPaidPlanRequiredAppError,
    LogDeletionUnsupportedAppModeAppError,
)


class AppApiLogDeletionStatusPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enable_api_log_deletion: bool = Field(
        ..., description="Enable or disable Service API log deletion for this application"
    )


class AppApiLogDeletionStatusResponse(ResponseModel):
    enable_api_log_deletion: bool = Field(
        description="Whether Service API log deletion is enabled for this application"
    )


register_schema_models(console_ns, AppApiLogDeletionStatusPayload)
register_response_schema_models(console_ns, AppApiLogDeletionStatusResponse)


@console_ns.route("/apps/<uuid:app_id>/api-log-deletion-enable")
class AppApiLogDeletionStatusApi(Resource):
    @error_responses(AppNotFoundError, ForbiddenError, LogDeletionUnsupportedAppModeHTTPError)
    @console_ns.doc("get_app_api_log_deletion_status")
    @console_ns.doc(description="Only the workspace owner can read the application's Service API log deletion setting.")
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.response(
        HTTPStatus.OK,
        "API log deletion status retrieved successfully",
        console_ns.models[AppApiLogDeletionStatusResponse.__name__],
    )
    @console_account_admission(
        rbac_checks=[
            RBACCheck(RBACPermission.APP_LOG_AND_ANNOTATION, PlainApp()),
            RBACCheck(RBACPermission.AGENT_LOG_MANAGE, AgentBehindApp()),
        ]
    )
    def get(self, request_context: RequestContext, app_id: UUID) -> dict[str, object]:
        """Return whether Service API log deletion is enabled for the admitted application."""
        try:
            settings = application_services().log_deletion_settings.get_settings(request_context, str(app_id))
        except LogDeletionAppNotFoundError as exc:
            raise AppNotFoundError(str(exc)) from exc
        except LogDeletionForbiddenError as exc:
            raise ForbiddenError(str(exc)) from exc
        except LogDeletionUnsupportedAppModeAppError as exc:
            raise LogDeletionUnsupportedAppModeHTTPError(str(exc)) from exc
        return dump_response(AppApiLogDeletionStatusResponse, settings)

    @error_responses(
        AppNotFoundError,
        ForbiddenError,
        PaidPlanRequiredError,
        LogDeletionUnsupportedAppModeHTTPError,
        ServiceUnavailableError,
    )
    @console_ns.doc("update_app_api_log_deletion_status")
    @console_ns.doc(
        description="Only the workspace owner can enable or disable Service API log deletion for an application."
    )
    @console_ns.doc(params={"app_id": "Application ID"})
    @console_ns.expect(console_ns.models[AppApiLogDeletionStatusPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "API log deletion status updated successfully",
        console_ns.models[AppApiLogDeletionStatusResponse.__name__],
    )
    @console_account_admission(
        rbac_checks=[
            RBACCheck(RBACPermission.APP_LOG_AND_ANNOTATION, PlainApp()),
            RBACCheck(RBACPermission.AGENT_LOG_MANAGE, AgentBehindApp()),
        ]
    )
    @model_validate(AppApiLogDeletionStatusPayload)
    def post(
        self,
        req_data: AppApiLogDeletionStatusPayload,
        request_context: RequestContext,
        app_id: UUID,
    ) -> dict[str, object]:
        """Update whether Service API log deletion is allowed for the admitted application."""
        try:
            settings = application_services().log_deletion_settings.set_enabled(
                request_context,
                str(app_id),
                enabled=req_data.enable_api_log_deletion,
            )
        except LogDeletionAppNotFoundError as exc:
            raise AppNotFoundError(str(exc)) from exc
        except LogDeletionForbiddenError as exc:
            raise ForbiddenError(str(exc)) from exc
        except LogDeletionPaidPlanRequiredAppError as exc:
            raise PaidPlanRequiredError(str(exc)) from exc
        except LogDeletionUnsupportedAppModeAppError as exc:
            raise LogDeletionUnsupportedAppModeHTTPError(str(exc)) from exc
        except LogDeletionEntitlementUnavailableError as exc:
            raise ServiceUnavailableError(str(exc)) from exc
        return dump_response(AppApiLogDeletionStatusResponse, settings)
