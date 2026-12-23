"""Recover and consume the current account's log-export results across Console pages."""

from dataclasses import asdict
from datetime import datetime
from enum import StrEnum
from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource
from pydantic import BaseModel, Field, ValidationError
from werkzeug.exceptions import Forbidden, NotFound, ServiceUnavailable

from controllers.common.errors import ForbiddenError, InvalidArgumentError, PaidPlanRequiredError, UnauthorizedError
from controllers.common.rbac import AgentId, PlainApp, RBACCheck, enforce_rbac_checks
from controllers.common.schema import (
    query_params_from_model,
    query_params_from_request,
    register_response_schema_models,
)
from controllers.console import console_ns
from controllers.console.agent.log_export import get_agent_log_export_name
from controllers.console.app.conversation_log_export import get_conversation_log_export_scope
from controllers.console.app.error import AppNotFoundError, LogExportLimitReachedHTTPError
from controllers.console.app.workflow_app_log import get_workflow_log_scope
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import RBACPermission, is_cloud_edition_billing_paid_plan
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from fields.log_export_fields import LogExportProgressResponse, LogExportTaskResponse
from libs.exception import BaseHTTPException
from libs.external_api import error_responses
from libs.helper import dump_response
from libs.login import current_account_with_tenant
from machinery.context import RequestContext
from services.agent.errors import AgentNotFoundError
from services.app.console_service import ConsoleResourceQuotaDisabledError
from services.feature_service import FeatureService
from services.retention.log_export_task import (
    LogExportKind,
    LogExportLeaseBusyError,
    LogExportLimitReachedError,
    LogExportStatus,
    LogExportTaskNotFoundError,
)


class LogExportResultScopeQuery(BaseModel):
    """Bind a browser query to the identity it was issued for, even during workspace changes."""

    workspace_id: UUID
    account_id: UUID


class LogExportResultsQuery(LogExportResultScopeQuery):
    offset: int = Field(default=0, ge=0, le=2_147_483_647)


class LogExportResultStatus(StrEnum):
    """Only ready and failed task states are exposed as result notifications."""

    READY = LogExportStatus.READY.value
    FAILED = LogExportStatus.FAILED.value


class LogExportResultResponse(ResponseModel):
    kind: LogExportKind
    app_id: str
    app_name: str
    task_id: str
    status: LogExportResultStatus
    expires_at: datetime
    start: datetime | None
    end: datetime | None


class LogExportResultsResponse(ResponseModel):
    results: list[LogExportResultResponse]
    has_active: bool
    next_offset: int | None = Field(description="Offset of the next candidate page, or null at the end.")


class LogExportRetryResponse(LogExportTaskResponse):
    status: LogExportStatus
    progress: LogExportProgressResponse | None = None


class LogExportResultNotFoundHTTPError(BaseHTTPException):
    error_code = "log_export_result_not_found"
    description = "The failed log export is no longer available."
    code = HTTPStatus.NOT_FOUND


register_response_schema_models(console_ns, LogExportResultsResponse, LogExportRetryResponse)


def _verify_scope[QueryT: LogExportResultScopeQuery](context: RequestContext, query_type: type[QueryT]) -> QueryT:
    try:
        query = query_params_from_request(query_type)
    except ValidationError as exc:
        raise InvalidArgumentError("Invalid log export result scope.") from exc
    if (str(query.workspace_id), str(query.account_id)) != (context.active_workspace_id, context.account_id):
        raise ForbiddenError()
    return query


def _is_privileged() -> bool:
    return TenantAccountRole.is_privileged_role(current_account_with_tenant().account.role)


def _has_paid_access(context: RequestContext) -> bool:
    return not FeatureService.requires_paid_plan_for_log_export() or is_cloud_edition_billing_paid_plan(
        context.active_workspace_id
    )


def _target_name(context: RequestContext, kind: LogExportKind, app_id: UUID) -> str:
    """Apply the same resource admission as the export status and download endpoints."""
    if kind is LogExportKind.AGENT:
        enforce_rbac_checks(
            tenant_id=context.active_workspace_id,
            account_id=context.account_id,
            checks=(RBACCheck(RBACPermission.AGENT_LOG_MANAGE, AgentId()),),
            path_args={"agent_id": app_id},
        )
        return get_agent_log_export_name(context, app_id)
    enforce_rbac_checks(
        tenant_id=context.active_workspace_id,
        account_id=context.account_id,
        checks=(RBACCheck(RBACPermission.APP_LOG_AND_ANNOTATION, PlainApp()),),
        path_args={"app_id": app_id},
    )
    name = (
        get_conversation_log_export_scope(context, app_id).app_name
        if kind is LogExportKind.CONVERSATION
        else get_workflow_log_scope(context, app_id).app_name
    )
    assert name is not None
    return name


def _admit_result(context: RequestContext, export_kind: str, target_id: UUID) -> LogExportKind:
    _verify_scope(context, LogExportResultScopeQuery)
    if not _is_privileged():
        raise ForbiddenError()
    if not _has_paid_access(context):
        raise PaidPlanRequiredError()
    try:
        kind = LogExportKind(export_kind)
    except ValueError as exc:
        raise InvalidArgumentError("Invalid log export kind.") from exc
    _target_name(context, kind, target_id)
    return kind


@console_ns.route("/workspaces/current/log-exports/results")
class LogExportResultsApi(Resource):
    @error_responses(ForbiddenError, InvalidArgumentError)
    @console_ns.doc(
        "list_log_export_results",
        description="Recover the current account's active exports and undismissed results in its active workspace",
        params=query_params_from_model(LogExportResultsQuery),
    )
    @console_ns.response(HTTPStatus.OK, "Export results", console_ns.models[LogExportResultsResponse.__name__])
    @console_account_admission()
    def get(self, context: RequestContext) -> tuple[dict[str, object], HTTPStatus, dict[str, str]]:
        query = _verify_scope(context, LogExportResultsQuery)
        response: dict[str, object] = {"results": [], "has_active": False, "next_offset": None}
        if _is_privileged():
            try:
                page = application_services().log_export_results.list_page(
                    tenant_id=context.active_workspace_id, requested_by=context.account_id, offset=query.offset
                )
            except LogExportLeaseBusyError as exc:
                raise ServiceUnavailable("Log exports are temporarily unavailable.") from exc
            # Don't make a billing request for users who have no exports to recover.
            if (page.has_active or page.results or page.next_offset is not None) and _has_paid_access(context):
                results: list[dict[str, object]] = []
                names: dict[tuple[LogExportKind, str], str | None] = {}
                for result in page.results:
                    target = (result.kind, result.app_id)
                    if target not in names:
                        try:
                            names[target] = _target_name(context, result.kind, UUID(result.app_id))
                        except (
                            AppNotFoundError,
                            AgentNotFoundError,
                            ConsoleResourceQuotaDisabledError,
                            ForbiddenError,
                            UnauthorizedError,
                            Forbidden,
                            NotFound,
                        ):
                            names[target] = None
                    if (name := names[target]) is not None:
                        results.append(dict[str, object](asdict(result), app_name=name))
                # The boolean describes only this requester's work; no active app IDs are disclosed.
                response = {"results": results, "has_active": page.has_active, "next_offset": page.next_offset}
        return dump_response(LogExportResultsResponse, response), HTTPStatus.OK, {"Cache-Control": "no-store"}


@console_ns.route("/workspaces/current/log-exports/results/<string:export_kind>/<uuid:target_id>/<uuid:task_id>")
class LogExportResultApi(Resource):
    @error_responses(AppNotFoundError, AgentNotFoundError, ForbiddenError, PaidPlanRequiredError, InvalidArgumentError)
    @console_ns.doc("dismiss_log_export_result", params=query_params_from_model(LogExportResultScopeQuery))
    @console_ns.response(HTTPStatus.NO_CONTENT, "Export result dismissed")
    @console_account_admission()
    def delete(
        self, context: RequestContext, export_kind: str, target_id: UUID, task_id: UUID
    ) -> tuple[str, HTTPStatus]:
        """Consume the caller's terminal result, without deleting the export."""
        kind = _admit_result(context, export_kind, target_id)
        try:
            application_services().log_export_results.dismiss(
                tenant_id=context.active_workspace_id,
                requested_by=context.account_id,
                kind=kind,
                app_id=str(target_id),
                task_id=str(task_id),
            )
        except LogExportLeaseBusyError as exc:
            raise ServiceUnavailable("Log exports are temporarily unavailable.") from exc
        return "", HTTPStatus.NO_CONTENT

    @error_responses(
        AppNotFoundError,
        AgentNotFoundError,
        ForbiddenError,
        PaidPlanRequiredError,
        InvalidArgumentError,
        LogExportResultNotFoundHTTPError,
        LogExportLimitReachedHTTPError,
    )
    @console_ns.doc("retry_log_export_result", params=query_params_from_model(LogExportResultScopeQuery))
    @console_ns.response(
        HTTPStatus.ACCEPTED, "Export retry accepted", console_ns.models[LogExportRetryResponse.__name__]
    )
    @console_account_admission()
    def post(
        self, context: RequestContext, export_kind: str, target_id: UUID, task_id: UUID
    ) -> tuple[dict[str, object], HTTPStatus, dict[str, str]]:
        """Start a new attempt for the exact failed task, retaining its normalized filters."""
        kind = _admit_result(context, export_kind, target_id)
        services = application_services()
        match kind:
            case LogExportKind.CONVERSATION:
                exports = services.conversation_log_exports
            case LogExportKind.WORKFLOW:
                exports = services.workflow_log_exports
            case LogExportKind.AGENT:
                exports = services.agent_log_exports
        try:
            task = exports.retry_task(
                tenant_id=context.active_workspace_id,
                app_id=str(target_id),
                requested_by=context.account_id,
                task_id=str(task_id),
            )
        except LogExportTaskNotFoundError as exc:
            raise LogExportResultNotFoundHTTPError() from exc
        except LogExportLimitReachedError as exc:
            raise LogExportLimitReachedHTTPError() from exc
        except LogExportLeaseBusyError as exc:
            raise ServiceUnavailable("Log exports are temporarily unavailable.") from exc
        return dump_response(LogExportRetryResponse, task), HTTPStatus.ACCEPTED, {"Cache-Control": "no-store"}
