"""Framework-neutral DTOs and commands for per-application log-deletion use cases."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from domain.log_deletion import (
    LogDeletionActorType,
    LogDeletionFilters,
    LogDeletionKind,
    LogDeletionStatus,
    LogDeletionTaskAgg,
)


@dataclass(frozen=True, slots=True)
class CreateLogDeletionTaskCommand:
    """Validated input required to admit a durable per-application deletion task."""

    tenant_id: str
    app_id: str
    app_mode: str
    log_kind: LogDeletionKind
    actor_type: LogDeletionActorType
    requested_by: str
    filters: LogDeletionFilters
    estimated_count: int | None = None


@dataclass(frozen=True, slots=True)
class LogDeletionPreviewResult:
    """Unpaginated preview count result; null counts indicate the read budget timed out."""

    log_count: int | None
    row_count: int | None = None


@dataclass(frozen=True, slots=True)
class LogDeletionBatchResult:
    """Outcome of one atomically committed hard-deletion batch and task progress checkpoint.

    ``task`` is ``None`` when the worker lost its active claim lease before commit,
    indicating that the batch database transaction was rolled back. File IDs
    are candidates from committed logs only and still require owner checks.
    """

    task: LogDeletionTaskAgg | None
    has_more: bool
    upload_file_ids: tuple[str, ...] = ()
    tool_file_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class LogDeletionTaskRecord:
    """Detached, immutable snapshot of one durable log-deletion task for callers and audits."""

    task_id: str
    tenant_id: str
    app_id: str
    log_kind: LogDeletionKind
    actor_type: LogDeletionActorType
    requested_by: str
    status: LogDeletionStatus
    cancel_requested: bool
    filters: LogDeletionFilters
    cutoff_at: datetime
    estimated_count: int | None
    deleted_log_count: int
    deleted_row_count: int
    skipped_count: int
    attempt: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class LogDeletionTaskPage:
    """Paginated durable audit history of deletion tasks for one application."""

    items: tuple[LogDeletionTaskRecord, ...]
    total: int
    page: int
    limit: int
    has_more: bool


def task_record_from_agg(task: LogDeletionTaskAgg) -> LogDeletionTaskRecord:
    """Project an aggregate root into an immutable transport-safe record."""
    return LogDeletionTaskRecord(
        task_id=task.id,
        tenant_id=task.tenant_id,
        app_id=task.app_id,
        log_kind=task.log_kind,
        actor_type=task.actor_type,
        requested_by=task.requested_by,
        status=task.status,
        cancel_requested=task.cancel_requested,
        filters=task.filters,
        cutoff_at=task.cutoff_at,
        estimated_count=task.estimated_count,
        deleted_log_count=task.deleted_log_count,
        deleted_row_count=task.deleted_row_count,
        skipped_count=task.skipped_count,
        attempt=task.attempt,
        error_code=task.error_code,
        error_message=task.error_message,
        created_at=task.created_at,
        started_at=task.started_at,
        completed_at=task.completed_at,
        updated_at=task.updated_at,
    )
