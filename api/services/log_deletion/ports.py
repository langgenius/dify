"""Consumer-owned ports for durable log-deletion task persistence, queueing, and batch execution."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Protocol

from domain.log_deletion import (
    LogDeletionFilters,
    LogDeletionKind,
    LogDeletionTaskAgg,
)

from .contracts import LogDeletionBatchResult, LogDeletionPreviewResult


class LogDeletionTaskStore(Protocol):
    """Durable source-of-truth persistence port for per-application log-deletion tasks.

    Every method owns its database session and transaction and filters by the full
    owner scope (``tenant_id`` + ``app_id`` where applicable).

    Concurrency rules enforced by adapters:
    - ``create`` guarantees at most one active (``pending`` or ``processing``) task per
      ``(tenant_id, app_id)`` via PostgreSQL/SQLite partial unique index and row locking
      on ``apps`` for MySQL, raising ``LogDeletionTaskInProgressError`` on conflict.
    - ``request_cancel``, ``claim_next_for_task``, ``prepare_next_batch``,
      ``complete``, ``finish_canceled``, ``release_for_retry``, ``fail``, and
      ``fail_if_expired_and_exhausted`` lock the target task row with
      ``populate_existing=True`` inside their transaction and evaluate
      ``LogDeletionTaskAgg`` state transitions atomically so concurrent workers
      or cancelers cannot corrupt state.
    """

    def create(self, task: LogDeletionTaskAgg) -> LogDeletionTaskAgg: ...

    def get(self, *, tenant_id: str, app_id: str, task_id: str) -> LogDeletionTaskAgg | None: ...

    def get_latest(
        self, *, tenant_id: str, app_id: str, log_kind: LogDeletionKind | None = None
    ) -> LogDeletionTaskAgg | None: ...

    def list_for_app(
        self,
        *,
        tenant_id: str,
        app_id: str,
        log_kind: LogDeletionKind | None = None,
        page: int,
        limit: int,
    ) -> tuple[tuple[LogDeletionTaskAgg, ...], int]: ...

    def request_cancel(self, *, tenant_id: str, app_id: str, task_id: str, now: datetime) -> LogDeletionTaskAgg: ...

    def has_processing_task(self, *, tenant_id: str) -> bool:
        """Check whether a task owns this workspace, including during retry or lease recovery."""
        ...

    def claim_next_for_task(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        claim_token: str,
        now: datetime,
        lease_duration: timedelta,
        max_attempts: int,
    ) -> LogDeletionTaskAgg | None:
        """Atomically claim a pending or stale-leased processing task for execution.

        Only one task may enter processing per workspace. An expired lease
        permits takeover of that task, never admission of another pending task.
        Return ``None`` if the workspace is busy, the task is absent, terminal, held by a
        live lease, or reached ``max_attempts`` (in which case the adapter marks it
        ``failed`` with ``max_attempts_exceeded`` before returning ``None``).
        """
        ...

    def prepare_next_batch(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None:
        """Verify active lease ownership before starting a batch, finalizing immediately if cancel was requested.

        Return:
        - ``None`` when the caller no longer owns the active claim lease.
        - A ``CANCELED`` aggregate when ``cancel_requested`` was observed and atomically finalized.
        - The refreshed ``PROCESSING`` aggregate (including latest ``last_cursor``) when execution may proceed.
        """
        ...

    def complete(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None:
        """Atomically transition a finished task to ``canceled`` if cancel was requested, else ``completed``."""
        ...

    def finish_canceled(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None: ...

    def release_for_retry(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None: ...

    def fail(
        self,
        *,
        task_id: str,
        claim_token: str | None,
        error_code: str,
        error_message: str,
        now: datetime,
    ) -> LogDeletionTaskAgg | None:
        """Atomically terminate a task on error as ``canceled`` if cancel was requested, else ``failed``."""
        ...

    def fail_if_expired_and_exhausted(
        self,
        *,
        task_id: str,
        now: datetime,
        max_attempts: int,
        error_code: str,
        error_message: str,
    ) -> LogDeletionTaskAgg | None:
        """Atomically terminate an expired exhausted task as ``canceled`` (if requested) or ``failed``."""
        ...

    def list_recoverable_tasks(
        self,
        *,
        now: datetime,
        pending_grace: timedelta,
        limit: int,
    ) -> tuple[LogDeletionTaskAgg, ...]:
        """Return expired leases first, then overdue pending tasks in workspaces without a live lease."""
        ...


class LogDeletionPreviewer(Protocol):
    """Kind-specific bounded preview count query sharing exact deletion filter and cutoff semantics."""

    def preview(
        self,
        *,
        tenant_id: str,
        app_id: str,
        filters: LogDeletionFilters,
        now: datetime,
    ) -> LogDeletionPreviewResult: ...


class LogDeletionBatchDeleter(Protocol):
    """Kind-specific hard-deletion executor plugged in per LogDeletionKind.

    Implementations execute one bounded deletion chunk and atomically persist the
    matching ``app_log_deletion_tasks`` counter increments, ``last_cursor``
    checkpoint, and lease renewal in the same database transaction while
    verifying active ``claim_token`` ownership. External storage and upload
    reclamation run strictly after the batch transaction commits.
    """

    def delete_next_batch(
        self,
        *,
        task_id: str,
        claim_token: str,
        tenant_id: str,
        app_id: str,
        filters: LogDeletionFilters,
        cutoff_at: datetime,
        submitted_at: datetime,
        after_cursor: str | None,
        clock: Callable[[], datetime],
        lease_duration: timedelta,
    ) -> LogDeletionBatchResult:
        """Renew from the UTC clock at checkpoint time without changing the task's fixed cutoff."""
        ...


class LogDeletionFileReclaimer(Protocol):
    """Check committed candidates under fresh locks and return released IDs.

    Carry the originating task ID through post-commit storage cleanup.
    Use the enclosing batch's absolute monotonic deadline. Raise TimeoutError
    if ownership checks run out of time. A committed release stays committed
    even when later object removal fails.
    """

    def __call__(
        self,
        *,
        tenant_id: str,
        task_id: str,
        upload_file_ids: tuple[str, ...],
        tool_file_ids: tuple[str, ...],
        deadline: float,
    ) -> tuple[str, ...]: ...


class LogDeletionWorkspaceQueue(Protocol):
    """Best-effort workspace FIFO coordinator serializing heavy hard deletions per workspace."""

    def enqueue(self, *, tenant_id: str, app_id: str, task_id: str) -> bool:
        """Push the task to the workspace queue if absent and return whether it is at the queue head."""
        ...

    def reserve_head(self, *, tenant_id: str) -> tuple[str, str] | None:
        """Reserve dispatch of the workspace head ``(app_id, task_id)`` if no recent dispatch lease holds it."""
        ...

    def release_and_peek_next(self, *, tenant_id: str, app_id: str, task_id: str) -> tuple[str, str] | None:
        """Remove a finished or canceled task from the queue, release its dispatch lease, and peek the next head."""
        ...

    def release_dispatch_lease(self, *, tenant_id: str, app_id: str, task_id: str) -> None:
        """Clear the short dispatch lease only if it is currently held by ``(app_id, task_id)``."""
        ...


class LogDeletionDispatcher(Protocol):
    """Async worker dispatch port."""

    def dispatch(self, *, tenant_id: str, app_id: str, task_id: str, countdown: int = 0) -> None:
        """Schedule a delivery after the requested delay in seconds, immediately by default."""
        ...
