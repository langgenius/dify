"""Temporary CSV export tasks and their lifecycle, shared by Console applications."""

import logging
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from threading import Event, Thread
from typing import Protocol, Self, TextIO
from uuid import UUID, uuid4, uuid5

from pydantic import BaseModel, ConfigDict, Field

from libs.datetime_utils import utc_now
from machinery.context import RequestContext
from services.agent.observability_contracts import AgentLogExportFilters
from services.entities.conversation_entities import ConsoleConversationLogFilters
from services.entities.log_identity import ConsoleLogIdentitySource
from services.retention.log_export_csv import CsvRowProgress
from services.workflow_app_log_contracts import WorkflowLogExportFilters

_LOG_EXPORT_LEASE_RENEW_SECONDS = 30
logger = logging.getLogger(__name__)

type StoreLogExportFile = Callable[[str, Callable[[TextIO], int]], int]
type LogExportCsvStream = tuple[bytes, Generator[bytes]]
type OpenLogExportCsvStream = Callable[[str], LogExportCsvStream]


class LogExportKind(StrEnum):
    CONVERSATION = "conversation"
    WORKFLOW = "workflow"
    AGENT = "agent"


class LogExportStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"
    CANCELED = "canceled"


class LogExportStage(StrEnum):
    PREPARING = "preparing"
    WRITING = "writing"
    UPLOADING = "uploading"


class LogExportProgress(BaseModel):
    """The last reported stage and number of CSV data rows for the current attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stage: LogExportStage
    rows_written: int = Field(ge=0)


class LogExportTaskNotFoundError(Exception):
    """The task is unavailable for the admitted app."""


class LogExportTaskNotReadyError(Exception):
    """The admitted task has no completed CSV."""


class LogExportTaskNotCancelableError(Exception):
    """The task has already started or reached a terminal state."""


class LogExportFileNotFoundError(Exception):
    """The completed export's CSV could not be opened."""


class LogExportLimitReachedError(Exception):
    """The requester already has an active export in this app."""


class LogExportLeaseBusyError(Exception):
    """The worker should retry because task state or lease ownership cannot be confirmed."""


class LogExportIdentityLabel(BaseModel):
    """A display label captured by the requester for an identity in the export filters."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID
    source: ConsoleLogIdentitySource
    label: str = Field(max_length=255)


def filter_log_export_identity_labels(
    labels: tuple[LogExportIdentityLabel, ...], *, end_user_ids: tuple[str, ...], account_ids: tuple[str, ...]
) -> tuple[LogExportIdentityLabel, ...]:
    """Keep at most one display label per selected source and ID, using the normalized filters as scope."""
    selected = {
        ConsoleLogIdentitySource.END_USER: set(end_user_ids),
        ConsoleLogIdentitySource.ACCOUNT: set(account_ids),
    }
    return tuple({(item.source, item.id): item for item in labels if str(item.id) in selected[item.source]}.values())


class LogExportTask[FiltersT](BaseModel):
    """Persist an admitted export's state and carry its lease token only in the owning worker."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    task_id: str
    tenant_id: str
    app_id: str
    requested_by: str
    filters: FiltersT
    created_at: datetime
    expires_at: datetime | None  # Active exports stay live until they reach a terminal state.
    identity_labels: tuple[LogExportIdentityLabel, ...] = ()
    estimated_rows: int | None = Field(default=None, ge=0, exclude_if=lambda value: value is None)
    status: LogExportStatus = LogExportStatus.PENDING
    storage_key: str | None = None
    progress: LogExportProgress | None = Field(default=None, exclude_if=lambda value: value is None)
    attempt: int = 0
    claim_token: str | None = Field(default=None, exclude=True, repr=False)

    @classmethod
    def pending(
        cls,
        *,
        tenant_id: str,
        app_id: str,
        requested_by: str,
        filters: FiltersT,
        identity_labels: tuple[LogExportIdentityLabel, ...] = (),
        estimated_rows: int | None = None,
    ) -> Self:
        """Build a pending task that remains available until execution or cancellation."""
        return cls(
            task_id=str(uuid4()),
            tenant_id=tenant_id,
            app_id=app_id,
            requested_by=requested_by,
            filters=filters,
            identity_labels=identity_labels,
            estimated_rows=estimated_rows,
            created_at=utc_now(),
            expires_at=None,
        )


ConversationLogExportStatus = LogExportStatus
ConversationLogExportTask = LogExportTask[ConsoleConversationLogFilters]
WorkflowLogExportTask = LogExportTask[WorkflowLogExportFilters]
AgentLogExportTask = LogExportTask[AgentLogExportFilters]


@dataclass(frozen=True, slots=True)
class LogExportResult:
    """The requester's live, undismissed terminal export, without log data or identity filters."""

    kind: LogExportKind
    app_id: str
    task_id: str
    status: LogExportStatus
    expires_at: datetime
    start: datetime | None
    end: datetime | None


@dataclass(frozen=True, slots=True)
class LogExportResultPage:
    """A bounded page of candidate results and an account-scoped active-task indicator."""

    results: tuple[LogExportResult, ...]
    has_active: bool
    next_offset: int | None


class LogExportResults(Protocol):
    def list_page(self, *, tenant_id: str, requested_by: str, offset: int) -> LogExportResultPage:
        """Read only the requester's tasks; callers must authorize each target before disclosure."""
        ...

    def dismiss(self, *, tenant_id: str, requested_by: str, kind: LogExportKind, app_id: str, task_id: str) -> None:
        """Idempotently consume a terminal result without changing its download or mail state."""
        ...


@dataclass(frozen=True, slots=True)
class LogExportDownloadLink:
    """A short-lived URL and expiry timestamp for downloading a completed CSV export."""

    download_url: str
    expires_at: datetime


class IssueLogExportDownloadUrl(Protocol):
    def __call__(
        self,
        *,
        storage_key: str,
        tenant_id: str,
        export_kind: LogExportKind,
        app_id: str,
        task_id: str,
        remaining_seconds: int,
        filename: str,
    ) -> LogExportDownloadLink: ...


def _require_ready_log_export_task[FiltersT](task: LogExportTask[FiltersT]) -> tuple[str, int]:
    """Ensure the admitted task has a live, ready CSV export and return its key and remaining TTL."""
    if task.status is not LogExportStatus.READY or not task.storage_key or task.expires_at is None:
        raise LogExportTaskNotReadyError()
    remaining_seconds = int((task.expires_at - utc_now()).total_seconds())
    if remaining_seconds < 1:
        raise LogExportTaskNotFoundError()
    return task.storage_key, remaining_seconds


class LogExportTaskStore[FiltersT](Protocol):
    def save(self, task: LogExportTask[FiltersT], *, retry_of: str | None = None) -> bool:
        """Atomically admit a pending task once and return whether it is at the workspace queue head.

        For a retry, require the original failed task to still belong to this requester and
        consume its result in the same write that admits the new task.
        """
        ...

    def cancel(self, task: LogExportTask[FiltersT]) -> LogExportTask[FiltersT]:
        """Cancel and remove a pending task atomically, rejecting a concurrent worker claim."""
        ...

    def get(self, *, tenant_id: str, app_id: str, task_id: str) -> LogExportTask[FiltersT] | None:
        """Load the scoped live task or None if absent or expired. Signal retry on temporary unavailability."""
        ...

    def get_latest(self, *, tenant_id: str, app_id: str, requested_by: str) -> LogExportTask[FiltersT] | None:
        """Return the requester's latest live task for this app, or None if unavailable."""
        ...

    def claim(self, task: LogExportTask[FiltersT]) -> LogExportTask[FiltersT] | None:
        """Return an owned attempt, retry if another claim changed it, or return None for a terminal task."""
        ...

    def renew(self, task: LogExportTask[FiltersT], *, progress: LogExportProgress | None = None) -> bool:
        """Extend an owned lease and optionally advance progress.

        Return False on lease loss or raise LogExportLeaseBusyError if Redis cannot confirm ownership.
        """
        ...

    def finish(
        self, task: LogExportTask[FiltersT], *, status: LogExportStatus, storage_key: str | None = None
    ) -> LogExportTask[FiltersT] | None:
        """Publish and release capacity if owned, extending the lifetime of a ready task.

        Return the published task, return None on lease loss, or raise on a write error.
        """
        ...


class WriteLogExportCsv[FiltersT](Protocol):
    def __call__(
        self, context: RequestContext, app_id: str, /, *, filters: FiltersT, output: TextIO, report_rows: CsvRowProgress
    ) -> int:
        """Write matching log rows in this workspace, reporting the cumulative data row count."""
        ...


class LogExportTaskService[FiltersT: ConsoleConversationLogFilters | WorkflowLogExportFilters | AgentLogExportFilters]:
    """Manage a log type's export tasks after the caller admits the workspace, target, and filters."""

    def __init__(
        self,
        *,
        task_type: type[LogExportTask[FiltersT]],
        export_kind: LogExportKind,
        tasks: LogExportTaskStore[FiltersT],
        dispatch: Callable[[str], None],
        storage_prefix: str,
        store_csv: StoreLogExportFile,
        write_csv: WriteLogExportCsv[FiltersT],
        issue_download_url: IssueLogExportDownloadUrl,
        open_csv: OpenLogExportCsvStream,
    ) -> None:
        """Bind the task model, matching store, dispatch, and CSV writer for one log type."""
        self._task_type = task_type
        self._export_kind = export_kind
        self._tasks = tasks
        self._dispatch = dispatch
        self._storage_prefix = storage_prefix
        self._store_csv = store_csv
        self._write_csv = write_csv
        self._issue_download_url = issue_download_url
        self._open_csv = open_csv

    def create_task(
        self,
        *,
        tenant_id: str,
        app_id: str,
        requested_by: str,
        filters: FiltersT,
        identity_labels: tuple[LogExportIdentityLabel, ...] = (),
        estimated_rows: int | None = None,
    ) -> LogExportTask[FiltersT]:
        """Persist an admitted export and dispatch it if it is first in the workspace queue."""
        task = self._task_type.pending(
            tenant_id=tenant_id,
            app_id=app_id,
            requested_by=requested_by,
            filters=filters,
            identity_labels=filter_log_export_identity_labels(
                identity_labels, end_user_ids=filters.end_user_ids, account_ids=filters.account_ids
            ),
            estimated_rows=estimated_rows,
        )
        save_and_dispatch_log_export_task(task, tasks=self._tasks, dispatch=self._dispatch)
        return task

    def get_task(self, *, tenant_id: str, app_id: str, task_id: str) -> LogExportTask[FiltersT]:
        """Read a live task for the admitted workspace and target, or raise if unavailable."""
        task = self._tasks.get(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
        if task is None:
            raise LogExportTaskNotFoundError()
        return task

    def get_latest_task(self, *, tenant_id: str, app_id: str, requested_by: str) -> LogExportTask[FiltersT] | None:
        """Read the admitted requester's latest live task in the target scope, if available."""
        return self._tasks.get_latest(tenant_id=tenant_id, app_id=app_id, requested_by=requested_by)

    def retry_task(self, *, tenant_id: str, app_id: str, requested_by: str, task_id: str) -> LogExportTask[FiltersT]:
        """Retry the requester's failed task using its original normalized filters.

        The derived ID makes a repeated request (including from another tab) the same
        submission, even if the new task has already reached a terminal state.
        """
        original = self.get_task(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
        if original.requested_by != requested_by or original.status is not LogExportStatus.FAILED:
            raise LogExportTaskNotFoundError()
        task = self._task_type.pending(
            tenant_id=tenant_id,
            app_id=app_id,
            requested_by=requested_by,
            filters=original.filters,
            identity_labels=original.identity_labels,
            estimated_rows=original.estimated_rows,
        ).model_copy(update={"task_id": str(uuid5(UUID(task_id), "log-export-retry"))})
        save_and_dispatch_log_export_task(task, tasks=self._tasks, dispatch=self._dispatch, retry_of=task_id)
        return self.get_task(tenant_id=tenant_id, app_id=app_id, task_id=task.task_id)

    def cancel_task(self, *, tenant_id: str, app_id: str, requested_by: str, task_id: str) -> LogExportTask[FiltersT]:
        """Cancel the requester's pending task in the admitted scope and wake the workspace queue."""
        task = self.get_task(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
        return cancel_pending_log_export_task(
            task, requested_by=requested_by, tasks=self._tasks, dispatch=self._dispatch
        )

    def issue_download_url(self, *, tenant_id: str, app_id: str, task_id: str, filename: str) -> LogExportDownloadLink:
        """Issue a short-lived download URL for a ready export within the admitted target scope."""
        task = self.get_task(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
        storage_key, remaining_seconds = _require_ready_log_export_task(task)
        return self._issue_download_url(
            storage_key=storage_key,
            tenant_id=task.tenant_id,
            export_kind=self._export_kind,
            app_id=task.app_id,
            task_id=task.task_id,
            remaining_seconds=remaining_seconds,
            filename=filename,
        )

    def open_signed_csv(self, *, tenant_id: str, app_id: str, task_id: str) -> LogExportCsvStream:
        """Re-verify the live ready task and open its CSV stream for signed file delivery."""
        task = self.get_task(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
        storage_key, _ = _require_ready_log_export_task(task)
        return self._open_csv(storage_key)

    def prepare_task(self, *, tenant_id: str, app_id: str, task_id: str) -> LogExportTask[FiltersT] | None:
        """Use the persisted workspace and target scope to prepare the task if it is live."""
        return prepare_log_export_task(
            self._tasks.get(tenant_id=tenant_id, app_id=app_id, task_id=task_id),
            tasks=self._tasks,
            storage_prefix=self._storage_prefix,
            store_csv=self._store_csv,
            write_csv=self._write_csv,
        )


def save_and_dispatch_log_export_task[FiltersT](
    task: LogExportTask[FiltersT],
    *,
    tasks: LogExportTaskStore[FiltersT],
    dispatch: Callable[[str], None],
    retry_of: str | None = None,
) -> None:
    """Save the delivery intent; wake the worker immediately when this task is first in line."""
    if tasks.save(task, retry_of=retry_of):
        dispatch(task.tenant_id)


def cancel_pending_log_export_task[FiltersT](
    task: LogExportTask[FiltersT],
    *,
    requested_by: str,
    tasks: LogExportTaskStore[FiltersT],
    dispatch: Callable[[str], None],
) -> LogExportTask[FiltersT]:
    """Cancel the requester's pending export and wake the next eligible workspace job."""
    if task.requested_by != requested_by:
        raise LogExportTaskNotFoundError()
    if task.status not in (LogExportStatus.PENDING, LogExportStatus.CANCELED):
        raise LogExportTaskNotCancelableError()
    canceled = tasks.cancel(task) if task.status is LogExportStatus.PENDING else task
    dispatch(task.tenant_id)
    return canceled


def prepare_log_export_task[FiltersT](
    task: LogExportTask[FiltersT] | None,
    *,
    tasks: LogExportTaskStore[FiltersT],
    storage_prefix: str,
    store_csv: StoreLogExportFile,
    write_csv: WriteLogExportCsv[FiltersT],
) -> LogExportTask[FiltersT] | None:
    """Return the ready task only after this attempt publishes its CSV while owning the lease."""
    if task is None or task.status not in (LogExportStatus.PENDING, LogExportStatus.PROCESSING):
        return None
    processing = tasks.claim(task)
    if processing is None:
        return None

    context = RequestContext(
        request_id=task.task_id, trace_id=None, account_id=task.requested_by, active_workspace_id=task.tenant_id
    )
    # A stale attempt can only upload to its own key.
    storage_key = f"{storage_prefix}/{task.tenant_id}/{task.app_id}/{task.task_id}/{processing.attempt}.csv"
    rows_written = 0
    lease_lost = False

    def mark_lease_lost() -> None:
        """Signal the writer thread that another attempt or expiry ended this lease."""
        nonlocal lease_lost
        lease_lost = True

    def report_rows(count: int) -> None:
        """Keep the writer's cumulative count for the heartbeat and stop if the lease was lost."""
        nonlocal rows_written
        if lease_lost:
            raise LogExportLeaseBusyError("The log export lease expired during export.")
        rows_written = count

    def write_owned_csv(output: TextIO) -> int:
        """Generate the CSV and publish its exact row count before starting the upload."""
        count = write_csv(context, task.app_id, filters=task.filters, output=output, report_rows=report_rows)
        if lease_lost or not tasks.renew(
            processing, progress=LogExportProgress(stage=LogExportStage.UPLOADING, rows_written=count)
        ):
            raise LogExportLeaseBusyError("The log export lease expired before upload.")
        return count

    with _renew_export_lease(processing, tasks, read_rows=lambda: rows_written, on_lease_lost=mark_lease_lost):
        try:
            count = store_csv(storage_key, write_owned_csv)
        except LogExportLeaseBusyError:
            raise
        except Exception as exc:
            try:
                failure_recorded = tasks.finish(processing, status=LogExportStatus.FAILED)
            except LogExportLeaseBusyError:
                raise
            except Exception:
                logger.exception(
                    "Failed to record log export failure: tenant=%s app=%s task=%s",
                    task.tenant_id,
                    task.app_id,
                    task.task_id,
                )
            else:
                if failure_recorded is None:
                    raise LogExportLeaseBusyError("The log export attempt no longer owns its lease.") from exc
            raise
        completed = processing.model_copy(
            update={"progress": LogExportProgress(stage=LogExportStage.UPLOADING, rows_written=count)}
        )
        ready = tasks.finish(completed, status=LogExportStatus.READY, storage_key=storage_key)
        if ready is None:
            raise LogExportLeaseBusyError("The log export lease expired before publication.")
        return ready


@contextmanager
def _renew_export_lease[FiltersT](
    task: LogExportTask[FiltersT],
    tasks: LogExportTaskStore[FiltersT],
    *,
    read_rows: Callable[[], int],
    on_lease_lost: Callable[[], None] | None = None,
) -> Generator[None]:
    """Renew the lease and publish written rows until lease loss, a permanent error, or worker exit."""
    stopped = Event()

    def renew() -> None:
        while not stopped.wait(_LOG_EXPORT_LEASE_RENEW_SECONDS):
            try:
                count = read_rows()
                progress = LogExportProgress(stage=LogExportStage.WRITING, rows_written=count) if count else None
                if not tasks.renew(task, progress=progress):
                    if on_lease_lost is not None:
                        on_lease_lost()
                    return
            except Exception as exc:
                logger.exception("Failed to renew log export lease: task=%s attempt=%s", task.task_id, task.attempt)
                if not isinstance(exc, LogExportLeaseBusyError):
                    return

    heartbeat = Thread(target=renew, name="log-export-lease", daemon=True)
    heartbeat.start()
    try:
        yield
    finally:
        stopped.set()
        heartbeat.join(timeout=5)
