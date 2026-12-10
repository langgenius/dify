"""Consumer-owned ports for durable log-deletion task persistence, queueing, and batch execution."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Protocol

from domain.log_deletion import LogDeletionFilters, LogDeletionKind, LogDeletionTaskAgg

from .contracts import LogDeletionBatchResult


class LogDeletionTaskStore(Protocol):
    """Durable source-of-truth persistence port for per-application log-deletion tasks.

    Every method owns its database session and transaction and filters by the full
    owner scope (``tenant_id`` + ``app_id`` where applicable).

    Concurrency rules enforced by adapters:
    - ``create`` guarantees at most one active (``pending`` or ``processing``) task per
      ``(tenant_id, app_id)`` via PostgreSQL/SQLite partial unique index and row locking
      on ``apps`` for MySQL, raising ``LogDeletionTaskInProgressError`` on conflict.
    - ``request_cancel``, ``claim_next_for_task``, ``record_batch_progress``, ``complete``,
      ``finish_canceled``, ``release_for_retry``, and ``fail`` lock the target task row
      inside their transaction and evaluate ``LogDeletionTaskAgg`` state transitions
      atomically so concurrent workers or cancelers cannot corrupt state.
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

        Return ``None`` if the task does not exist, is already terminal, is held by a
        live lease, or reached ``max_attempts`` (in which case the adapter marks it
        ``failed`` with ``max_attempts_exceeded`` before returning ``None``).
        """
        ...

    def record_batch_progress(
        self,
        *,
        task_id: str,
        claim_token: str,
        deleted_logs: int,
        deleted_rows: int,
        skipped: int,
        now: datetime,
        lease_duration: timedelta,
    ) -> LogDeletionTaskAgg | None:
        """Persist batch progress, renew the lease, and return the refreshed aggregate.

        Return ``None`` when the caller no longer owns the active claim lease.
        """
        ...

    def complete(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None: ...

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
    ) -> LogDeletionTaskAgg | None: ...

    def list_recoverable_tasks(
        self,
        *,
        now: datetime,
        pending_grace: timedelta,
        limit: int,
    ) -> tuple[LogDeletionTaskAgg, ...]:
        """Return pending tasks past the dispatch grace window and processing tasks with expired leases."""
        ...


class LogDeletionBatchDeleter(Protocol):
    """Kind-specific hard-deletion executor plugged in per LogDeletionKind."""

    def delete_next_batch(
        self,
        *,
        tenant_id: str,
        app_id: str,
        filters: LogDeletionFilters,
        cutoff_at: datetime,
        after_cursor: str | None,
    ) -> LogDeletionBatchResult: ...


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

    def release_dispatch_lease(self, *, tenant_id: str) -> None:
        """Clear the short dispatch lease so a retryable head task can be re-dispatched."""
        ...


class LogDeletionDispatcher(Protocol):
    """Async worker dispatch port."""

    def dispatch(self, *, tenant_id: str, app_id: str, task_id: str) -> None: ...
