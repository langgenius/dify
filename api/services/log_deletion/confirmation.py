"""Bind Console submissions to the Owner's latest successful preview."""

from dataclasses import dataclass
from typing import Protocol

from domain.log_deletion import LogDeletionFilters
from machinery.context import RequestContext
from services.entities.app_reference import AppReference

from .contracts import CreateLogDeletionTaskCommand, LogDeletionTaskRecord
from .errors import LogDeletionError
from .task_service import LogDeletionTaskService


class LogDeletionPreviewRequiredError(LogDeletionError):
    """The preview is missing, expired, superseded or already used."""


class LogDeletionNameMismatchError(LogDeletionError):
    """The typed name does not match the current target."""


@dataclass(frozen=True, slots=True)
class ConsoleLogDeletionPreview:
    target_name: str
    log_count: int | None
    row_count: int | None
    preview_id: str | None


class LogDeletionPreviews(Protocol):
    """A new preview invalidates the preceding one before counting starts."""

    def begin(self, *, tenant_id: str, app_id: str, account_id: str) -> str: ...

    def finish(
        self,
        *,
        tenant_id: str,
        app_id: str,
        account_id: str,
        preview_id: str,
        app_name: str,
        filters: LogDeletionFilters,
        log_count: int,
    ) -> bool: ...

    def consume(
        self,
        *,
        tenant_id: str,
        app_id: str,
        account_id: str,
        preview_id: str,
        app_name: str,
    ) -> tuple[LogDeletionFilters, int] | None: ...


class LogDeletionConfirmationService:
    """Use the admitted target and account for both counting and single-use confirmation."""

    def __init__(self, *, tasks: LogDeletionTaskService, previews: LogDeletionPreviews) -> None:
        self._tasks = tasks
        self._previews = previews

    def preview(
        self, context: RequestContext, target: AppReference, filters: LogDeletionFilters
    ) -> ConsoleLogDeletionPreview:
        tenant_id = context.active_workspace_id
        preview_id = self._previews.begin(tenant_id=tenant_id, app_id=target.id, account_id=context.account_id)
        result = self._tasks.preview_logs(
            tenant_id=tenant_id, app_id=target.id, app_mode=target.mode, log_kind=filters.log_kind, filters=filters
        )
        # A timeout or empty preview must not leave an earlier selection available for submission.
        if result.log_count is None or result.log_count == 0:
            return ConsoleLogDeletionPreview(target.name, result.log_count, result.row_count, None)
        if not self._previews.finish(
            tenant_id=tenant_id,
            app_id=target.id,
            account_id=context.account_id,
            preview_id=preview_id,
            app_name=target.name,
            filters=filters,
            log_count=result.log_count,
        ):
            raise LogDeletionPreviewRequiredError
        return ConsoleLogDeletionPreview(target.name, result.log_count, result.row_count, preview_id)

    def submit(
        self, context: RequestContext, target: AppReference, *, preview_id: str, confirmation_name: str
    ) -> LogDeletionTaskRecord:
        """Create from the saved selection only, without a second count or any client-supplied estimates."""
        if confirmation_name != target.name:
            raise LogDeletionNameMismatchError
        selection = self._previews.consume(
            tenant_id=context.active_workspace_id,
            app_id=target.id,
            account_id=context.account_id,
            preview_id=preview_id,
            app_name=target.name,
        )
        if selection is None:
            raise LogDeletionPreviewRequiredError
        filters, estimated_count = selection
        return self._tasks.create_task(
            CreateLogDeletionTaskCommand(
                tenant_id=context.active_workspace_id,
                app_id=target.id,
                app_mode=target.mode,
                log_kind=filters.log_kind,
                requested_by=context.account_id,
                filters=filters,
                estimated_count=estimated_count,
            )
        )
