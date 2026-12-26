"""Console-only log deletion for workspace Owners."""

from dataclasses import dataclass
from http import HTTPStatus
from uuid import UUID

from flask_restx import Resource

from controllers.common.errors import (
    ForbiddenError,
    InvalidArgumentError,
    PaidPlanRequiredError,
    ServiceUnavailableError,
)
from controllers.common.rbac import AgentId, PlainApp, RBACCheck, RBACPermission
from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.app.error import AppNotFoundError
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import validate_request
from domain.log_deletion import (
    InvalidLogDeletionFilterError,
    LogDeletionKind,
    LogDeletionUnsupportedAppModeError,
    log_deletion_kind_for_app_mode,
)
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from fields.log_deletion_fields import (
    AgentLogDeletionPreviewPayload,
    AppLogDeletionPreviewPayload,
    LogDeletionCreatePayload,
    LogDeletionLatestResponse,
    LogDeletionPreviewResponse,
    LogDeletionTaskListQuery,
    LogDeletionTaskListResponse,
    LogDeletionTaskResponse,
)
from libs.exception import BaseHTTPException
from libs.external_api import error_responses
from libs.helper import dump_response
from libs.login import current_account_with_tenant
from machinery.context import RequestContext
from services.agent.errors import AgentNotFoundError
from services.agent.observability_contracts import AgentObservabilityNotFoundError
from services.app.console_service import ConsoleAppNotFoundError
from services.entities.app_reference import AppReference
from services.errors.billing import BillingError
from services.feature_service import FeatureService
from services.log_deletion import (
    LogDeletionInvalidFilterAppError,
    LogDeletionTaskInProgressError,
    LogDeletionTaskNotCancelableAppError,
    LogDeletionTaskNotFoundError,
    LogDeletionUnsupportedAppModeAppError,
)
from services.log_deletion.confirmation import LogDeletionNameMismatchError, LogDeletionPreviewRequiredError


class LogDeletionPreviewRequiredHTTPError(BaseHTTPException):
    error_code = "log_deletion_preview_required"
    description = "Preview this selection again before deleting logs."
    code = HTTPStatus.CONFLICT


class LogDeletionTaskInProgressHTTPError(BaseHTTPException):
    error_code = "log_deletion_task_in_progress"
    description = "This application already has an active deletion task."
    code = HTTPStatus.CONFLICT


class LogDeletionTaskNotFoundHTTPError(BaseHTTPException):
    error_code = "log_deletion_task_not_found"
    description = "Log deletion task not found."
    code = HTTPStatus.NOT_FOUND


class LogDeletionTaskNotCancelableHTTPError(BaseHTTPException):
    error_code = "log_deletion_task_not_cancelable"
    description = "Only pending or processing deletions can be stopped."
    code = HTTPStatus.CONFLICT


register_schema_models(
    console_ns, AppLogDeletionPreviewPayload, AgentLogDeletionPreviewPayload, LogDeletionCreatePayload
)
register_response_schema_models(
    console_ns,
    LogDeletionPreviewResponse,
    LogDeletionTaskResponse,
    LogDeletionLatestResponse,
    LogDeletionTaskListResponse,
)

_APP_LOG = (RBACCheck(RBACPermission.APP_LOG_AND_ANNOTATION, PlainApp()),)
_AGENT_LOG = (RBACCheck(RBACPermission.AGENT_LOG_MANAGE, AgentId()),)
type _TaskReadResponse = tuple[dict[str, object], HTTPStatus, dict[str, str]]


def _require_owner() -> None:
    # RBAC replaces admission's allowed_roles check in EE. Deletion always requires both.
    if current_account_with_tenant().account.role != TenantAccountRole.OWNER:
        raise ForbiddenError()


@dataclass(frozen=True, slots=True)
class _DeletionTarget:
    context: RequestContext
    app: AppReference

    def _require_plan(self) -> None:
        try:
            if not FeatureService.can_delete_app_logs(self.context.active_workspace_id):
                raise PaidPlanRequiredError()
        except BillingError as exc:
            raise ServiceUnavailableError(description="Billing entitlement is temporarily unavailable.") from exc

    def preview(self, payload: AppLogDeletionPreviewPayload | AgentLogDeletionPreviewPayload) -> dict[str, object]:
        self._require_plan()
        try:
            result = application_services().log_deletion_confirmation.preview(
                self.context, self.app, payload.filters.to_filters()
            )
        except (
            InvalidLogDeletionFilterError,
            LogDeletionInvalidFilterAppError,
            LogDeletionUnsupportedAppModeAppError,
        ) as exc:
            raise InvalidArgumentError(str(exc)) from exc
        except LogDeletionPreviewRequiredError as exc:
            raise LogDeletionPreviewRequiredHTTPError() from exc
        return dump_response(LogDeletionPreviewResponse, result)

    def submit(self) -> tuple[dict[str, object], HTTPStatus]:
        self._require_plan()
        payload = validate_request(LogDeletionCreatePayload)
        try:
            task = application_services().log_deletion_confirmation.submit(
                self.context,
                self.app,
                preview_id=str(payload.preview_id),
                confirmation_name=payload.confirmation_name,
            )
        except LogDeletionNameMismatchError as exc:
            raise InvalidArgumentError("The confirmation name does not match the target.") from exc
        except (LogDeletionPreviewRequiredError, LogDeletionUnsupportedAppModeAppError) as exc:
            raise LogDeletionPreviewRequiredHTTPError() from exc
        except LogDeletionTaskInProgressError as exc:
            raise LogDeletionTaskInProgressHTTPError() from exc
        return dump_response(LogDeletionTaskResponse, task), HTTPStatus.ACCEPTED

    def latest(self) -> _TaskReadResponse:
        """Return the admitted target's latest task or null without caching either result."""
        task = application_services().log_deletion_tasks.get_latest_task(
            tenant_id=self.context.active_workspace_id, app_id=self.app.id
        )
        return dump_response(LogDeletionLatestResponse, {"task": task}), HTTPStatus.OK, {"Cache-Control": "no-store"}

    def history(self) -> _TaskReadResponse:
        """Return a non-cacheable page of the admitted target's deletion history."""
        query = validate_request(LogDeletionTaskListQuery)
        page = application_services().log_deletion_tasks.list_tasks(
            tenant_id=self.context.active_workspace_id, app_id=self.app.id, page=query.page, limit=query.limit
        )
        return dump_response(LogDeletionTaskListResponse, page), HTTPStatus.OK, {"Cache-Control": "no-store"}

    def detail(self, task_id: UUID) -> _TaskReadResponse:
        """Return non-cacheable progress or raise a 404 for a task outside the admitted target."""
        try:
            task = application_services().log_deletion_tasks.get_task(
                tenant_id=self.context.active_workspace_id, app_id=self.app.id, task_id=str(task_id)
            )
        except LogDeletionTaskNotFoundError as exc:
            raise LogDeletionTaskNotFoundHTTPError() from exc
        return dump_response(LogDeletionTaskResponse, task), HTTPStatus.OK, {"Cache-Control": "no-store"}

    def cancel(self, task_id: UUID) -> dict[str, object]:
        try:
            task = application_services().log_deletion_tasks.cancel_task(
                tenant_id=self.context.active_workspace_id, app_id=self.app.id, task_id=str(task_id)
            )
        except LogDeletionTaskNotFoundError as exc:
            raise LogDeletionTaskNotFoundHTTPError() from exc
        except LogDeletionTaskNotCancelableAppError as exc:
            raise LogDeletionTaskNotCancelableHTTPError() from exc
        return dump_response(LogDeletionTaskResponse, task)


def _app_target(context: RequestContext, app_id: UUID) -> _DeletionTarget:
    _require_owner()
    try:
        app = application_services().apps.console.get_reference(context, str(app_id))
        kind = log_deletion_kind_for_app_mode(app.mode)
    except (ConsoleAppNotFoundError, LogDeletionUnsupportedAppModeError) as exc:
        raise AppNotFoundError() from exc
    # Never let a backing app ID bypass Agent log admission.
    if kind is LogDeletionKind.AGENT:
        raise AppNotFoundError()
    return _DeletionTarget(context, app)


def _agent_target(context: RequestContext, agent_id: UUID) -> _DeletionTarget:
    _require_owner()
    try:
        app = application_services().agent_observability.get_log_target(context, str(agent_id))
    except AgentObservabilityNotFoundError as exc:
        raise AgentNotFoundError from exc
    return _DeletionTarget(context, app)


@console_ns.route("/apps/<uuid:app_id>/log-deletions/preview")
class AppLogDeletionPreviewApi(Resource):
    @error_responses(
        AppNotFoundError,
        ForbiddenError,
        InvalidArgumentError,
        PaidPlanRequiredError,
        ServiceUnavailableError,
        LogDeletionPreviewRequiredHTTPError,
    )
    @console_ns.doc("preview_app_log_deletion", params={"app_id": "Application ID"})
    @console_ns.expect(console_ns.models[AppLogDeletionPreviewPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Count eligible live logs within the inclusive time range",
        console_ns.models[LogDeletionPreviewResponse.__name__],
    )
    @console_account_admission(rbac_checks=_APP_LOG, require_browser_session=True)
    def post(self, context: RequestContext, app_id: UUID) -> dict[str, object]:
        """Count eligible live logs within the inclusive time range."""
        return _app_target(context, app_id).preview(validate_request(AppLogDeletionPreviewPayload))


@console_ns.route("/apps/<uuid:app_id>/log-deletions")
class AppLogDeletionApi(Resource):
    @error_responses(
        AppNotFoundError,
        ForbiddenError,
        InvalidArgumentError,
        PaidPlanRequiredError,
        ServiceUnavailableError,
        LogDeletionPreviewRequiredHTTPError,
        LogDeletionTaskInProgressHTTPError,
    )
    @console_ns.doc("create_app_log_deletion", params={"app_id": "Application ID"})
    @console_ns.expect(console_ns.models[LogDeletionCreatePayload.__name__])
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Submit the exact selection returned by the latest nonempty preview",
        console_ns.models[LogDeletionTaskResponse.__name__],
    )
    @console_account_admission(rbac_checks=_APP_LOG, require_browser_session=True)
    def post(self, context: RequestContext, app_id: UUID) -> tuple[dict[str, object], HTTPStatus]:
        """Submit the exact selection returned by the latest nonempty preview."""
        return _app_target(context, app_id).submit()

    @error_responses(AppNotFoundError, ForbiddenError)
    @console_ns.doc(
        "list_app_log_deletions",
        params={"app_id": "Application ID", **query_params_from_model(LogDeletionTaskListQuery)},
    )
    @console_ns.response(
        HTTPStatus.OK,
        "List deletion history for this target, newest first",
        console_ns.models[LogDeletionTaskListResponse.__name__],
    )
    @console_account_admission(rbac_checks=_APP_LOG, require_browser_session=True)
    def get(self, context: RequestContext, app_id: UUID) -> _TaskReadResponse:
        """List deletion history for this target, newest first."""
        return _app_target(context, app_id).history()


@console_ns.route("/apps/<uuid:app_id>/log-deletions/latest")
class AppLogDeletionLatestApi(Resource):
    @error_responses(AppNotFoundError, ForbiddenError)
    @console_ns.doc("get_latest_app_log_deletion", params={"app_id": "Application ID"})
    @console_ns.response(
        HTTPStatus.OK, "Find the latest deletion for this target", console_ns.models[LogDeletionLatestResponse.__name__]
    )
    @console_account_admission(rbac_checks=_APP_LOG, require_browser_session=True)
    def get(self, context: RequestContext, app_id: UUID) -> _TaskReadResponse:
        """Find the latest deletion for this target."""
        return _app_target(context, app_id).latest()


@console_ns.route("/apps/<uuid:app_id>/log-deletions/<uuid:task_id>")
class AppLogDeletionTaskApi(Resource):
    @error_responses(AppNotFoundError, ForbiddenError, LogDeletionTaskNotFoundHTTPError)
    @console_ns.doc("get_app_log_deletion", params={"app_id": "Application ID", "task_id": "Deletion task ID"})
    @console_ns.response(
        HTTPStatus.OK,
        "Inspect a deletion and its committed counts",
        console_ns.models[LogDeletionTaskResponse.__name__],
    )
    @console_account_admission(rbac_checks=_APP_LOG, require_browser_session=True)
    def get(self, context: RequestContext, app_id: UUID, task_id: UUID) -> _TaskReadResponse:
        """Inspect a deletion and its committed counts."""
        return _app_target(context, app_id).detail(task_id)


@console_ns.route("/apps/<uuid:app_id>/log-deletions/<uuid:task_id>/cancel")
class AppLogDeletionCancelApi(Resource):
    @error_responses(
        AppNotFoundError, ForbiddenError, LogDeletionTaskNotFoundHTTPError, LogDeletionTaskNotCancelableHTTPError
    )
    @console_ns.doc("cancel_app_log_deletion", params={"app_id": "Application ID", "task_id": "Deletion task ID"})
    @console_ns.response(
        HTTPStatus.OK,
        "Cancel a pending deletion or request a stop after the current batch",
        console_ns.models[LogDeletionTaskResponse.__name__],
    )
    @console_account_admission(rbac_checks=_APP_LOG, require_browser_session=True)
    def post(self, context: RequestContext, app_id: UUID, task_id: UUID) -> dict[str, object]:
        """Cancel a pending deletion or request a stop after the current batch."""
        return _app_target(context, app_id).cancel(task_id)


@console_ns.route("/agent/<uuid:agent_id>/log-deletions/preview")
class AgentLogDeletionPreviewApi(Resource):
    @error_responses(
        AgentNotFoundError,
        ForbiddenError,
        InvalidArgumentError,
        PaidPlanRequiredError,
        ServiceUnavailableError,
        LogDeletionPreviewRequiredHTTPError,
    )
    @console_ns.doc("preview_agent_log_deletion", params={"agent_id": "Agent ID"})
    @console_ns.expect(console_ns.models[AgentLogDeletionPreviewPayload.__name__])
    @console_ns.response(
        HTTPStatus.OK,
        "Count eligible live logs within the inclusive time range",
        console_ns.models[LogDeletionPreviewResponse.__name__],
    )
    @console_account_admission(rbac_checks=_AGENT_LOG, require_browser_session=True)
    def post(self, context: RequestContext, agent_id: UUID) -> dict[str, object]:
        """Count eligible live logs within the inclusive time range."""
        return _agent_target(context, agent_id).preview(validate_request(AgentLogDeletionPreviewPayload))


@console_ns.route("/agent/<uuid:agent_id>/log-deletions")
class AgentLogDeletionApi(Resource):
    @error_responses(
        AgentNotFoundError,
        ForbiddenError,
        InvalidArgumentError,
        PaidPlanRequiredError,
        ServiceUnavailableError,
        LogDeletionPreviewRequiredHTTPError,
        LogDeletionTaskInProgressHTTPError,
    )
    @console_ns.doc("create_agent_log_deletion", params={"agent_id": "Agent ID"})
    @console_ns.expect(console_ns.models[LogDeletionCreatePayload.__name__])
    @console_ns.response(
        HTTPStatus.ACCEPTED,
        "Submit the exact selection returned by the latest nonempty preview",
        console_ns.models[LogDeletionTaskResponse.__name__],
    )
    @console_account_admission(rbac_checks=_AGENT_LOG, require_browser_session=True)
    def post(self, context: RequestContext, agent_id: UUID) -> tuple[dict[str, object], HTTPStatus]:
        """Submit the exact selection returned by the latest nonempty preview."""
        return _agent_target(context, agent_id).submit()

    @error_responses(AgentNotFoundError, ForbiddenError)
    @console_ns.doc(
        "list_agent_log_deletions", params={"agent_id": "Agent ID", **query_params_from_model(LogDeletionTaskListQuery)}
    )
    @console_ns.response(
        HTTPStatus.OK,
        "List deletion history for this target, newest first",
        console_ns.models[LogDeletionTaskListResponse.__name__],
    )
    @console_account_admission(rbac_checks=_AGENT_LOG, require_browser_session=True)
    def get(self, context: RequestContext, agent_id: UUID) -> _TaskReadResponse:
        """List deletion history for this target, newest first."""
        return _agent_target(context, agent_id).history()


@console_ns.route("/agent/<uuid:agent_id>/log-deletions/latest")
class AgentLogDeletionLatestApi(Resource):
    @error_responses(AgentNotFoundError, ForbiddenError)
    @console_ns.doc("get_latest_agent_log_deletion", params={"agent_id": "Agent ID"})
    @console_ns.response(
        HTTPStatus.OK, "Find the latest deletion for this target", console_ns.models[LogDeletionLatestResponse.__name__]
    )
    @console_account_admission(rbac_checks=_AGENT_LOG, require_browser_session=True)
    def get(self, context: RequestContext, agent_id: UUID) -> _TaskReadResponse:
        """Find the latest deletion for this target."""
        return _agent_target(context, agent_id).latest()


@console_ns.route("/agent/<uuid:agent_id>/log-deletions/<uuid:task_id>")
class AgentLogDeletionTaskApi(Resource):
    @error_responses(AgentNotFoundError, ForbiddenError, LogDeletionTaskNotFoundHTTPError)
    @console_ns.doc("get_agent_log_deletion", params={"agent_id": "Agent ID", "task_id": "Deletion task ID"})
    @console_ns.response(
        HTTPStatus.OK,
        "Inspect a deletion and its committed counts",
        console_ns.models[LogDeletionTaskResponse.__name__],
    )
    @console_account_admission(rbac_checks=_AGENT_LOG, require_browser_session=True)
    def get(self, context: RequestContext, agent_id: UUID, task_id: UUID) -> _TaskReadResponse:
        """Inspect a deletion and its committed counts."""
        return _agent_target(context, agent_id).detail(task_id)


@console_ns.route("/agent/<uuid:agent_id>/log-deletions/<uuid:task_id>/cancel")
class AgentLogDeletionCancelApi(Resource):
    @error_responses(
        AgentNotFoundError, ForbiddenError, LogDeletionTaskNotFoundHTTPError, LogDeletionTaskNotCancelableHTTPError
    )
    @console_ns.doc("cancel_agent_log_deletion", params={"agent_id": "Agent ID", "task_id": "Deletion task ID"})
    @console_ns.response(
        HTTPStatus.OK,
        "Cancel a pending deletion or request a stop after the current batch",
        console_ns.models[LogDeletionTaskResponse.__name__],
    )
    @console_account_admission(rbac_checks=_AGENT_LOG, require_browser_session=True)
    def post(self, context: RequestContext, agent_id: UUID, task_id: UUID) -> dict[str, object]:
        """Cancel a pending deletion or request a stop after the current batch."""
        return _agent_target(context, agent_id).cancel(task_id)
