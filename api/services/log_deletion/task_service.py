"""Application orchestration for durable per-application log-deletion tasks."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from uuid import uuid4

from domain.log_deletion import (
    InvalidLogDeletionFilterError,
    LogDeletionFilters,
    LogDeletionKind,
    LogDeletionStatus,
    LogDeletionTaskAgg,
    LogDeletionUnsupportedAppModeError,
    ensure_app_mode_matches_log_kind,
)

from .contracts import (
    CreateLogDeletionTaskCommand,
    LogDeletionPreviewResult,
    LogDeletionTaskPage,
    LogDeletionTaskRecord,
    task_record_from_agg,
)
from .errors import (
    LogDeletionExecutorNotConfiguredError,
    LogDeletionInvalidFilterAppError,
    LogDeletionRetryableError,
    LogDeletionTaskNotFoundError,
    LogDeletionUnsupportedAppModeAppError,
)
from .file_cleanup import LogDeletionFileCleanup
from .ports import (
    LogDeletionBatchDeleter,
    LogDeletionDispatcher,
    LogDeletionFileReclaimer,
    LogDeletionPreviewer,
    LogDeletionTaskStore,
    LogDeletionWorkspaceQueue,
)

logger = logging.getLogger(__name__)

DEFAULT_LEASE_DURATION = timedelta(seconds=120)
DEFAULT_PENDING_RECOVERY_GRACE = timedelta(seconds=60)
DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_LIST_LIMIT = 20
MAX_LIST_LIMIT = 100


class LogDeletionTaskService:
    """Coordinate durable creation, queueing, cancellation, chunked execution, and stale-lease recovery."""

    def __init__(
        self,
        *,
        store: LogDeletionTaskStore,
        queue: LogDeletionWorkspaceQueue,
        dispatcher: LogDeletionDispatcher,
        deleters: Mapping[LogDeletionKind, LogDeletionBatchDeleter],
        clock: Callable[[], datetime],
        reclaim_files: LogDeletionFileReclaimer | None = None,
        previewers: Mapping[LogDeletionKind, LogDeletionPreviewer] | None = None,
        id_generator: Callable[[], str] | None = None,
        pace_between_batches: Callable[[], None] | None = None,
        lease_duration: timedelta = DEFAULT_LEASE_DURATION,
        pending_recovery_grace: timedelta = DEFAULT_PENDING_RECOVERY_GRACE,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> None:
        self._store = store
        self._queue = queue
        self._dispatcher = dispatcher
        self._deleters = dict(deleters)
        self._previewers = dict(previewers) if previewers is not None else {}
        self._clock = clock
        self._reclaim_files = reclaim_files
        self._id_generator = id_generator or (lambda: str(uuid4()))
        self._pace_between_batches = pace_between_batches
        self._lease_duration = lease_duration
        self._pending_recovery_grace = pending_recovery_grace
        self._max_attempts = max_attempts

    def preview_logs(
        self,
        *,
        tenant_id: str,
        app_id: str,
        app_mode: str,
        log_kind: LogDeletionKind,
        filters: LogDeletionFilters,
    ) -> LogDeletionPreviewResult:
        """Return bounded unpaginated count of eligible live logs matching validated filters."""
        try:
            ensure_app_mode_matches_log_kind(app_mode, log_kind)
            if filters.log_kind is not log_kind:
                raise InvalidLogDeletionFilterError(
                    f"Filter kind '{filters.log_kind.value}' does not match '{log_kind.value}'."
                )
        except LogDeletionUnsupportedAppModeError as exc:
            raise LogDeletionUnsupportedAppModeAppError(str(exc)) from exc
        except InvalidLogDeletionFilterError as exc:
            raise LogDeletionInvalidFilterAppError(str(exc)) from exc

        previewer = self._previewers.get(log_kind)
        if previewer is None:
            raise LogDeletionExecutorNotConfiguredError(
                f"No log deletion previewer is configured for '{log_kind.value}'."
            )
        return previewer.preview(tenant_id=tenant_id, app_id=app_id, filters=filters, now=self._clock())

    def create_task(self, command: CreateLogDeletionTaskCommand) -> LogDeletionTaskRecord:
        """Persist a pending deletion task, enqueue it in the workspace FIFO, and wake the head."""
        try:
            ensure_app_mode_matches_log_kind(command.app_mode, command.log_kind)
            if command.filters.log_kind is not command.log_kind:
                raise InvalidLogDeletionFilterError(
                    f"Filter kind '{command.filters.log_kind.value}' does not match '{command.log_kind.value}'."
                )
            agg = LogDeletionTaskAgg.create(
                task_id=self._id_generator(),
                tenant_id=command.tenant_id,
                app_id=command.app_id,
                requested_by=command.requested_by,
                filters=command.filters,
                now=self._clock(),
                estimated_count=command.estimated_count,
            )
        except LogDeletionUnsupportedAppModeError as exc:
            raise LogDeletionUnsupportedAppModeAppError(str(exc)) from exc
        except InvalidLogDeletionFilterError as exc:
            raise LogDeletionInvalidFilterAppError(str(exc)) from exc

        created = self._store.create(agg)
        self._enqueue_and_dispatch_head(
            tenant_id=created.tenant_id,
            app_id=created.app_id,
            task_id=created.id,
        )
        return task_record_from_agg(created)

    def get_task(self, *, tenant_id: str, app_id: str, task_id: str) -> LogDeletionTaskRecord:
        """Load one task scoped to ``(tenant_id, app_id)`` or raise ``LogDeletionTaskNotFoundError``."""
        task = self._store.get(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
        if task is None:
            raise LogDeletionTaskNotFoundError("Log deletion task not found.")
        return task_record_from_agg(task)

    def get_latest_task(
        self,
        *,
        tenant_id: str,
        app_id: str,
        log_kind: LogDeletionKind | None = None,
    ) -> LogDeletionTaskRecord | None:
        """Return the application's most recently submitted deletion task, or ``None``."""
        task = self._store.get_latest(tenant_id=tenant_id, app_id=app_id, log_kind=log_kind)
        return task_record_from_agg(task) if task is not None else None

    def list_tasks(
        self,
        *,
        tenant_id: str,
        app_id: str,
        log_kind: LogDeletionKind | None = None,
        page: int = 1,
        limit: int = DEFAULT_LIST_LIMIT,
    ) -> LogDeletionTaskPage:
        """List durable deletion task history for an application in reverse chronological order."""
        normalized_page = max(1, page)
        normalized_limit = max(1, min(limit, MAX_LIST_LIMIT))
        tasks, total = self._store.list_for_app(
            tenant_id=tenant_id,
            app_id=app_id,
            log_kind=log_kind,
            page=normalized_page,
            limit=normalized_limit,
        )
        records = tuple(task_record_from_agg(task) for task in tasks)
        has_more = (normalized_page * normalized_limit) < total
        return LogDeletionTaskPage(
            items=records,
            total=total,
            page=normalized_page,
            limit=normalized_limit,
            has_more=has_more,
        )

    def cancel_task(self, *, tenant_id: str, app_id: str, task_id: str) -> LogDeletionTaskRecord:
        """Cancel a pending task immediately or signal a processing task to stop before the next batch."""
        canceled = self._store.request_cancel(
            tenant_id=tenant_id,
            app_id=app_id,
            task_id=task_id,
            now=self._clock(),
        )
        if canceled.status is LogDeletionStatus.CANCELED:
            self._release_and_wake_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
        return task_record_from_agg(canceled)

    def execute_task(self, *, tenant_id: str, app_id: str, task_id: str) -> LogDeletionTaskRecord | None:
        """Execute an eligible task until completion, cancellation, failure or lease loss.

        Only committed batches contribute file IDs. Each claim owns its buffer
        and timeout state. File reclamation failures leave log progress intact.
        """
        claim_token = self._id_generator()
        claimed = self._store.claim_next_for_task(
            tenant_id=tenant_id,
            app_id=app_id,
            task_id=task_id,
            claim_token=claim_token,
            now=self._clock(),
            lease_duration=self._lease_duration,
            max_attempts=self._max_attempts,
        )
        if claimed is None:
            existing = self._store.get(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
            if existing is None or existing.status.is_terminal:
                self._release_and_wake_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
            elif existing.status is LogDeletionStatus.PENDING:
                self._defer_pending(existing)
            return None

        deleter = self._deleters.get(claimed.log_kind)
        if deleter is None:
            terminal = self._store.fail(
                task_id=claimed.id,
                claim_token=claim_token,
                error_code="executor_not_configured",
                error_message=f"No log deletion executor is configured for '{claimed.log_kind.value}'.",
                now=self._clock(),
            )
            if terminal is not None:
                self._release_and_wake_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
                return task_record_from_agg(terminal)
            return None

        current = claimed
        cleanup = (
            LogDeletionFileCleanup(claimed.tenant_id, claimed.id, claimed.attempt, self._reclaim_files)
            if self._reclaim_files is not None
            else None
        )
        try:
            while True:
                active = self._store.prepare_next_batch(
                    task_id=current.id,
                    claim_token=claim_token,
                    now=self._clock(),
                )
                if active is None:
                    logger.warning(
                        "Lost worker lease before starting log-deletion batch: tenant=%s app=%s task=%s",
                        tenant_id,
                        app_id,
                        task_id,
                    )
                    return None
                if active.status is LogDeletionStatus.CANCELED:
                    self._release_and_wake_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
                    return task_record_from_agg(active)

                current = active
                batch = deleter.delete_next_batch(
                    task_id=current.id,
                    claim_token=claim_token,
                    tenant_id=current.tenant_id,
                    app_id=current.app_id,
                    filters=current.filters,
                    cutoff_at=current.cutoff_at,
                    submitted_at=current.created_at,
                    after_cursor=current.last_cursor,
                    clock=self._clock,
                    lease_duration=self._lease_duration,
                )
                if batch.task is None:
                    logger.warning(
                        "Lost worker lease while committing log-deletion batch: tenant=%s app=%s task=%s",
                        tenant_id,
                        app_id,
                        task_id,
                    )
                    return None

                current = batch.task
                if cleanup is not None and not current.cancel_requested:
                    cleanup.add_batch(batch, now=self._clock())
                if not batch.has_more:
                    break
                if current.cancel_requested:
                    canceled = self._store.finish_canceled(
                        task_id=current.id,
                        claim_token=claim_token,
                        now=self._clock(),
                    )
                    if canceled is not None:
                        self._release_and_wake_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
                        return task_record_from_agg(canceled)
                    return None
                if self._pace_between_batches is not None:
                    self._pace_between_batches()

            terminal = self._store.complete(
                task_id=current.id,
                claim_token=claim_token,
                now=self._clock(),
            )
            if terminal is not None:
                self._release_and_wake_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
                return task_record_from_agg(terminal)
            return None
        except LogDeletionRetryableError as exc:
            logger.warning(
                "Retryable failure during log deletion (attempt %s/%s): tenant=%s app=%s task=%s error=%s",
                current.attempt,
                self._max_attempts,
                tenant_id,
                app_id,
                task_id,
                exc,
            )
            if current.attempt < self._max_attempts:
                released = self._store.release_for_retry(
                    task_id=current.id,
                    claim_token=claim_token,
                    now=self._clock(),
                )
                if released is not None:
                    if released.status is LogDeletionStatus.CANCELED:
                        self._release_and_wake_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
                        return task_record_from_agg(released)
                    self._redrive_processing(released, countdown=released.retry_delay_seconds)
                return None
            terminal = self._store.fail(
                task_id=current.id,
                claim_token=claim_token,
                error_code=exc.error_code,
                error_message=str(exc) or "Log deletion failed after maximum retry attempts.",
                now=self._clock(),
            )
            if terminal is not None:
                self._release_and_wake_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
                return task_record_from_agg(terminal)
            return None
        except Exception:
            logger.exception(
                "Unexpected failure during log deletion: tenant=%s app=%s task=%s",
                tenant_id,
                app_id,
                task_id,
            )
            terminal = self._store.fail(
                task_id=current.id,
                claim_token=claim_token,
                error_code="log_deletion_execution_failed",
                error_message="Log deletion failed due to an internal error.",
                now=self._clock(),
            )
            if terminal is not None:
                self._release_and_wake_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
                return task_record_from_agg(terminal)
            return None
        finally:
            if cleanup is not None:
                cleanup.report_pending()

    def recover_stalled_tasks(self, *, limit: int = 100) -> int:
        """Scan DB for stalled pending or expired-lease tasks and redrive or fail exhausted ones."""
        now = self._clock()
        tasks = self._store.list_recoverable_tasks(
            now=now,
            pending_grace=self._pending_recovery_grace,
            limit=limit,
        )
        recovered = 0
        for task in tasks:
            if task.status is LogDeletionStatus.PROCESSING and task.attempt >= self._max_attempts:
                failed = self._store.fail_if_expired_and_exhausted(
                    task_id=task.id,
                    now=self._clock(),
                    max_attempts=self._max_attempts,
                    error_code="max_attempts_exceeded",
                    error_message="Log deletion exceeded the maximum number of retry attempts.",
                )
                if failed is not None:
                    self._release_and_wake_next(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.id)
                    recovered += 1
                continue
            if task.status is LogDeletionStatus.PROCESSING:
                self._redrive_processing(task, countdown=0)
            else:
                self._enqueue_and_dispatch_head(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.id)
            recovered += 1
        return recovered

    def _redrive_processing(self, task: LogDeletionTaskAgg, *, countdown: int) -> None:
        """Redispatch the workspace owner directly, even if Redis lost its position.

        The DB lease gates early or duplicate deliveries. Failed publishes remain
        recoverable by the next sweep after the lease expires.
        """
        try:
            self._dispatcher.dispatch(
                tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.id, countdown=countdown
            )
        except Exception:
            logger.exception("Could not redispatch processing log deletion: tenant=%s task=%s", task.tenant_id, task.id)

    def _defer_pending(self, task: LogDeletionTaskAgg) -> None:
        """Keep a blocked head queued but release its reservation so the owner can wake it.

        Recheck after release in case the owner already tried to wake this head.
        A queue outage leaves the pending task available to periodic recovery.
        """
        try:
            self._queue.release_dispatch_lease(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.id)
            if not self._store.has_processing_task(tenant_id=task.tenant_id):
                self._dispatch_head(task.tenant_id)
        except Exception:
            logger.exception("Could not defer pending log deletion: tenant=%s task=%s", task.tenant_id, task.id)

    def _dispatch_head(self, tenant_id: str) -> None:
        """Dispatch only a newly reserved head. The caller handles queue or broker failures."""
        head = self._queue.reserve_head(tenant_id=tenant_id)
        if head is not None:
            app_id, task_id = head
            self._dispatcher.dispatch(tenant_id=tenant_id, app_id=app_id, task_id=task_id)

    def _enqueue_and_dispatch_head(self, *, tenant_id: str, app_id: str, task_id: str) -> None:
        try:
            self._queue.enqueue(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
            self._dispatch_head(tenant_id)
        except Exception:
            # DB remains source of truth; the periodic recovery sweep will pick up undispatched tasks.
            logger.exception(
                "Could not enqueue/dispatch log deletion task immediately; recovery sweep will retry: "
                "tenant=%s app=%s task=%s",
                tenant_id,
                app_id,
                task_id,
            )

    def _release_and_wake_next(self, *, tenant_id: str, app_id: str, task_id: str) -> None:
        try:
            next_head = self._queue.release_and_peek_next(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
            if next_head is not None:
                self._dispatch_head(tenant_id)
        except Exception:
            logger.exception(
                "Could not release workspace queue or wake next log deletion task: tenant=%s app=%s task=%s",
                tenant_id,
                app_id,
                task_id,
            )
