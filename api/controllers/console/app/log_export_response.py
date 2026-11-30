"""Shared Console admission and responses for CSV exports."""

from collections.abc import Callable
from functools import wraps
from http import HTTPStatus
from itertools import chain
from typing import Concatenate
from uuid import UUID

from flask import Response
from pydantic import BaseModel, Field, ValidationError

from configs import dify_config
from controllers.common.errors import ForbiddenError, InvalidArgumentError
from controllers.common.rbac import RBAC_CHECKS_ATTR, RBACCheck, enforce_rbac_checks
from controllers.common.schema import query_params_from_request
from controllers.console.flask_admission import console_account_admission
from enums.account import TenantAccountRole
from extensions.ext_application_services import application_services
from extensions.ext_mail import is_enabled as is_mail_enabled
from machinery.context import RequestContext
from models.account import TenantStatus
from services.retention.log_export_task import (
    LogExportDownload,
    LogExportKind,
    LogExportStatus,
    LogExportTask,
    LogExportTaskNotFoundError,
)


class LogExportFileQuery(BaseModel):
    workspace_id: UUID | None = Field(
        default=None, description="Workspace of the export. Defaults to the active workspace."
    )


def log_export_file_admission[T, **P, R](
    *, rbac_checks: tuple[RBACCheck, ...]
) -> Callable[
    [Callable[Concatenate[T, RequestContext, TenantAccountRole | None, P], R]],
    Callable[Concatenate[T, P], R | Response],
]:
    """Admit a signed-in Console account to the export workspace for this request only.

    Supply its verified membership role, or None to use the active workspace role.
    RBAC checks use the same workspace as the export query.
    """

    def decorate(
        view: Callable[Concatenate[T, RequestContext, TenantAccountRole | None, P], R],
    ) -> Callable[Concatenate[T, P], R | Response]:
        @wraps(view)
        def scoped(self: T, context: RequestContext, /, *args: P.args, **kwargs: P.kwargs) -> R:
            try:
                query = query_params_from_request(LogExportFileQuery)
            except ValidationError as exc:
                raise InvalidArgumentError("Invalid workspace ID.") from exc

            role = None
            if query.workspace_id is not None:
                workspace_id = str(query.workspace_id)
                workspace = application_services().workspaces.management.find_membership(
                    context.account_id, workspace_id
                )
                if (
                    workspace is None
                    or workspace.status != TenantStatus.NORMAL
                    or workspace.role is None
                    or not TenantAccountRole.is_valid_role(workspace.role)
                ):
                    raise ForbiddenError()
                role = TenantAccountRole(workspace.role)
                context = context._replace(active_workspace_id=workspace.id)

            enforce_rbac_checks(
                tenant_id=context.active_workspace_id,
                account_id=context.account_id,
                checks=rbac_checks,
                path_args=kwargs,
            )
            return view(self, context, role, *args, **kwargs)

        setattr(scoped, RBAC_CHECKS_ATTR, rbac_checks)
        return console_account_admission()(scoped)

    return decorate


def log_export_file_response(download: LogExportDownload, *, filename: str) -> Response:
    """Redirect to a signed URL or attach the CSV and close its stream with the response."""
    if isinstance(download, str):
        response = Response(status=HTTPStatus.FOUND, headers={"Location": download})
    else:
        first_chunk, stream = download
        response = Response(chain((first_chunk,), stream), mimetype="text/csv")
        response.headers.set("Content-Disposition", "attachment", filename=filename)
        response.call_on_close(stream.close)
    response.cache_control.no_store = True
    return response


def _log_export_email_is_available() -> bool:
    """Check for configured mail and a public Console URL to put in the email."""
    return is_mail_enabled() and bool(dify_config.CONSOLE_API_URL or dify_config.CONSOLE_WEB_URL)


def log_export_status_email_preference[FiltersT](
    task: LogExportTask[FiltersT], *, account_id: str, export_kind: LogExportKind
) -> dict[str, object]:
    """Expose the private preference only to the requester when mail is configured."""
    if (
        task.requested_by != account_id
        or task.status in (LogExportStatus.FAILED, LogExportStatus.CANCELED)
        or not _log_export_email_is_available()
    ):
        return {}
    state = application_services().log_export_email_notifications.get_state(
        tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id, export_kind=export_kind
    )
    return {"email_notification": state.value}


def update_log_export_email_preference[FiltersT](
    task: LogExportTask[FiltersT], *, account_id: str, export_kind: LogExportKind, enabled: bool
) -> tuple[dict[str, object], HTTPStatus, dict[str, str]]:
    """Update the admitted requester's preference and queue mail if the file is ready."""
    if task.requested_by != account_id:
        raise LogExportTaskNotFoundError()
    if not _log_export_email_is_available():
        raise ForbiddenError("Email notifications are not available.")
    state = application_services().log_export_email_notifications.set_enabled(
        tenant_id=task.tenant_id,
        app_id=task.app_id,
        task_id=task.task_id,
        export_kind=export_kind,
        requested_by=account_id,
        enabled=enabled,
    )
    return {"email_notification": state.value}, HTTPStatus.OK, {"Cache-Control": "no-store"}
