"""SQLAlchemy persistence repository for durable per-application log-deletion tasks."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import override

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from domain.log_deletion import (
    InvalidLogDeletionStateTransitionError,
    LogDeletionActorType,
    LogDeletionKind,
    LogDeletionStatus,
    LogDeletionTaskAgg,
    LogDeletionTaskNotCancelableError,
    deserialize_log_deletion_filters,
    ensure_naive_utc_datetime,
)
from models.log_deletion import AppLogDeletionTask
from models.model import App
from services.log_deletion.errors import (
    LogDeletionTaskInProgressError,
    LogDeletionTaskNotCancelableAppError,
    LogDeletionTaskNotFoundError,
)
from services.log_deletion.ports import LogDeletionTaskStore

_ACTIVE_STATUSES = (LogDeletionStatus.PENDING.value, LogDeletionStatus.PROCESSING.value)


def _row_to_agg(row: AppLogDeletionTask) -> LogDeletionTaskAgg:
    log_kind = LogDeletionKind(row.log_kind)
    return LogDeletionTaskAgg(
        id=row.id,
        tenant_id=row.tenant_id,
        app_id=row.app_id,
        log_kind=log_kind,
        actor_type=LogDeletionActorType(row.actor_type),
        requested_by=row.requested_by,
        filters=deserialize_log_deletion_filters(log_kind, row.filters_snapshot),
        cutoff_at=ensure_naive_utc_datetime(row.cutoff_at),
        estimated_count=row.estimated_count,
        status=LogDeletionStatus(row.status),
        cancel_requested=bool(row.cancel_requested),
        deleted_log_count=row.deleted_log_count,
        deleted_row_count=row.deleted_row_count,
        skipped_count=row.skipped_count,
        last_cursor=row.last_cursor,
        attempt=row.attempt,
        claim_token=row.claim_token,
        lease_expires_at=ensure_naive_utc_datetime(row.lease_expires_at) if row.lease_expires_at is not None else None,
        error_code=row.error_code,
        error_message=row.error_message,
        created_at=ensure_naive_utc_datetime(row.created_at),
        started_at=ensure_naive_utc_datetime(row.started_at) if row.started_at is not None else None,
        completed_at=ensure_naive_utc_datetime(row.completed_at) if row.completed_at is not None else None,
        updated_at=ensure_naive_utc_datetime(row.updated_at),
    )


def _apply_agg_to_row(row: AppLogDeletionTask, agg: LogDeletionTaskAgg) -> None:
    row.status = agg.status.value
    row.cancel_requested = agg.cancel_requested
    row.deleted_log_count = agg.deleted_log_count
    row.deleted_row_count = agg.deleted_row_count
    row.skipped_count = agg.skipped_count
    row.last_cursor = agg.last_cursor
    row.attempt = agg.attempt
    row.claim_token = agg.claim_token
    row.lease_expires_at = agg.lease_expires_at
    row.error_code = agg.error_code
    row.error_message = agg.error_message
    row.started_at = agg.started_at
    row.completed_at = agg.completed_at
    row.updated_at = agg.updated_at


def _lock_task_row(
    session: Session,
    *,
    task_id: str,
    tenant_id: str | None = None,
    app_id: str | None = None,
) -> AppLogDeletionTask | None:
    """Lock the target task row and force-refresh the session identity map from the DB."""
    stmt = select(AppLogDeletionTask).where(AppLogDeletionTask.id == task_id)
    if tenant_id is not None:
        stmt = stmt.where(AppLogDeletionTask.tenant_id == tenant_id)
    if app_id is not None:
        stmt = stmt.where(AppLogDeletionTask.app_id == app_id)
    return session.scalar(stmt.with_for_update().execution_options(populate_existing=True))


def lock_active_log_deletion_task_in_session(
    session: Session,
    *,
    task_id: str,
    claim_token: str,
) -> AppLogDeletionTask | None:
    """Lock the task row with ``populate_existing=True`` and return it only if ``claim_token`` still owns it."""
    row = _lock_task_row(session, task_id=task_id)
    if row is None:
        return None
    if row.status != LogDeletionStatus.PROCESSING.value or row.claim_token != claim_token:
        return None
    return row


def is_active_log_deletion_task_owner(
    session: Session,
    *,
    task_id: str,
    claim_token: str,
) -> bool:
    """Fast non-locking check used before pre-DB storage cleanup to bail out early if lease was lost."""
    row = session.execute(
        select(AppLogDeletionTask.status, AppLogDeletionTask.claim_token)
        .where(AppLogDeletionTask.id == task_id)
        .limit(1)
    ).one_or_none()
    if row is None:
        return False
    status, current_token = row
    return bool(status == LogDeletionStatus.PROCESSING.value and current_token == claim_token)


def record_log_deletion_batch_progress_in_session(
    session: Session,
    *,
    task_id: str,
    claim_token: str,
    deleted_logs: int,
    deleted_rows: int,
    skipped: int,
    now: datetime,
    lease_duration: timedelta,
    next_cursor: str | None = None,
) -> LogDeletionTaskAgg | None:
    """Lock the active task row and persist counters, cursor, and lease renewal in the caller's transaction.

    Deleter repositories call this helper inside the same DB transaction as their
    batch ``DELETE`` statements so row deletions, audit counters, and pagination
    checkpoints commit or roll back atomically. Returning ``None`` indicates the
    caller lost its active lease and must roll back the transaction.
    """
    row = _lock_task_row(session, task_id=task_id)
    if row is None:
        return None
    agg = _row_to_agg(row)
    try:
        agg.record_batch(
            claim_token=claim_token,
            deleted_logs=deleted_logs,
            deleted_rows=deleted_rows,
            skipped=skipped,
            now=now,
            lease_duration=lease_duration,
            next_cursor=next_cursor,
        )
    except InvalidLogDeletionStateTransitionError:
        return None
    _apply_agg_to_row(row, agg)
    return agg


class SQLAlchemyLogDeletionTaskRepository(LogDeletionTaskStore):
    """Durable SQLAlchemy implementation of ``LogDeletionTaskStore``."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def create(self, task: LogDeletionTaskAgg) -> LogDeletionTaskAgg:
        try:
            with self._session_factory.begin() as session:
                bind = session.get_bind()
                # MySQL omits the partial unique index, so serialize concurrent creates via the owning App row lock.
                if bind.dialect.name not in {"postgresql", "sqlite"}:
                    session.execute(
                        select(App.id).where(App.id == task.app_id, App.tenant_id == task.tenant_id).with_for_update()
                    )
                    if self._has_active_task_in_session(session, tenant_id=task.tenant_id, app_id=task.app_id):
                        raise LogDeletionTaskInProgressError(
                            "An active log deletion task already exists for this application."
                        )

                row = AppLogDeletionTask(
                    id=task.id,
                    tenant_id=task.tenant_id,
                    app_id=task.app_id,
                    log_kind=task.log_kind.value,
                    actor_type=task.actor_type.value,
                    requested_by=task.requested_by,
                    filters_snapshot=task.filters.to_snapshot(),
                    cutoff_at=task.cutoff_at,
                    estimated_count=task.estimated_count,
                    status=task.status.value,
                    cancel_requested=task.cancel_requested,
                    deleted_log_count=task.deleted_log_count,
                    deleted_row_count=task.deleted_row_count,
                    skipped_count=task.skipped_count,
                    last_cursor=task.last_cursor,
                    attempt=task.attempt,
                    claim_token=task.claim_token,
                    lease_expires_at=task.lease_expires_at,
                    error_code=task.error_code,
                    error_message=task.error_message,
                    started_at=task.started_at,
                    completed_at=task.completed_at,
                )
                row.created_at = task.created_at
                row.updated_at = task.updated_at
                session.add(row)
                session.flush()
                return _row_to_agg(row)
        except IntegrityError as exc:
            if self._has_active_task(tenant_id=task.tenant_id, app_id=task.app_id):
                raise LogDeletionTaskInProgressError(
                    "An active log deletion task already exists for this application."
                ) from exc
            raise

    @override
    def get(self, *, tenant_id: str, app_id: str, task_id: str) -> LogDeletionTaskAgg | None:
        with self._session_factory() as session:
            row = session.scalar(
                select(AppLogDeletionTask)
                .where(
                    AppLogDeletionTask.id == task_id,
                    AppLogDeletionTask.tenant_id == tenant_id,
                    AppLogDeletionTask.app_id == app_id,
                )
                .limit(1)
            )
            return _row_to_agg(row) if row is not None else None

    @override
    def get_latest(
        self, *, tenant_id: str, app_id: str, log_kind: LogDeletionKind | None = None
    ) -> LogDeletionTaskAgg | None:
        with self._session_factory() as session:
            stmt = select(AppLogDeletionTask).where(
                AppLogDeletionTask.tenant_id == tenant_id,
                AppLogDeletionTask.app_id == app_id,
            )
            if log_kind is not None:
                stmt = stmt.where(AppLogDeletionTask.log_kind == log_kind.value)
            row = session.scalar(
                stmt.order_by(AppLogDeletionTask.created_at.desc(), AppLogDeletionTask.id.desc()).limit(1)
            )
            return _row_to_agg(row) if row is not None else None

    @override
    def list_for_app(
        self,
        *,
        tenant_id: str,
        app_id: str,
        log_kind: LogDeletionKind | None = None,
        page: int,
        limit: int,
    ) -> tuple[tuple[LogDeletionTaskAgg, ...], int]:
        with self._session_factory() as session:
            filters = [
                AppLogDeletionTask.tenant_id == tenant_id,
                AppLogDeletionTask.app_id == app_id,
            ]
            if log_kind is not None:
                filters.append(AppLogDeletionTask.log_kind == log_kind.value)

            total = int(session.scalar(select(func.count(AppLogDeletionTask.id)).where(*filters)) or 0)
            offset = (page - 1) * limit
            rows = session.scalars(
                select(AppLogDeletionTask)
                .where(*filters)
                .order_by(AppLogDeletionTask.created_at.desc(), AppLogDeletionTask.id.desc())
                .offset(offset)
                .limit(limit)
            ).all()
            return tuple(_row_to_agg(row) for row in rows), total

    @override
    def request_cancel(self, *, tenant_id: str, app_id: str, task_id: str, now: datetime) -> LogDeletionTaskAgg:
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id, tenant_id=tenant_id, app_id=app_id)
            if row is None:
                raise LogDeletionTaskNotFoundError("Log deletion task not found.")
            agg = _row_to_agg(row)
            try:
                agg.request_cancel(now=now)
            except LogDeletionTaskNotCancelableError as exc:
                raise LogDeletionTaskNotCancelableAppError(str(exc)) from exc
            _apply_agg_to_row(row, agg)
            return agg

    @override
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
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id, tenant_id=tenant_id, app_id=app_id)
            if row is None:
                return None
            agg = _row_to_agg(row)
            if agg.status.is_terminal or not agg.can_claim(now=now):
                return None
            if agg.attempt >= max_attempts:
                agg.finalize_after_failure(
                    claim_token=None,
                    error_code="max_attempts_exceeded",
                    error_message="Log deletion exceeded the maximum number of retry attempts.",
                    now=now,
                )
                _apply_agg_to_row(row, agg)
                return None
            agg.claim(
                claim_token=claim_token,
                now=now,
                lease_duration=lease_duration,
                max_attempts=max_attempts,
            )
            _apply_agg_to_row(row, agg)
            return agg

    @override
    def prepare_next_batch(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None:
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id)
            if row is None:
                return None
            agg = _row_to_agg(row)
            if agg.status is not LogDeletionStatus.PROCESSING or agg.claim_token != claim_token:
                return None
            if agg.cancel_requested:
                agg.finish_canceled(claim_token=claim_token, now=now)
                _apply_agg_to_row(row, agg)
            return agg

    @override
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
        next_cursor: str | None = None,
    ) -> LogDeletionTaskAgg | None:
        with self._session_factory.begin() as session:
            return record_log_deletion_batch_progress_in_session(
                session,
                task_id=task_id,
                claim_token=claim_token,
                deleted_logs=deleted_logs,
                deleted_rows=deleted_rows,
                skipped=skipped,
                now=now,
                lease_duration=lease_duration,
                next_cursor=next_cursor,
            )

    @override
    def complete(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None:
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id)
            if row is None:
                return None
            agg = _row_to_agg(row)
            try:
                agg.complete(claim_token=claim_token, now=now)
            except InvalidLogDeletionStateTransitionError:
                return None
            _apply_agg_to_row(row, agg)
            return agg

    @override
    def finalize_after_batches(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None:
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id)
            if row is None:
                return None
            agg = _row_to_agg(row)
            try:
                agg.finalize_after_batches(claim_token=claim_token, now=now)
            except InvalidLogDeletionStateTransitionError:
                return None
            _apply_agg_to_row(row, agg)
            return agg

    @override
    def finish_canceled(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None:
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id)
            if row is None:
                return None
            agg = _row_to_agg(row)
            try:
                agg.finish_canceled(claim_token=claim_token, now=now)
            except InvalidLogDeletionStateTransitionError:
                return None
            _apply_agg_to_row(row, agg)
            return agg

    @override
    def release_for_retry(self, *, task_id: str, claim_token: str, now: datetime) -> LogDeletionTaskAgg | None:
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id)
            if row is None:
                return None
            agg = _row_to_agg(row)
            try:
                agg.release_for_retry(claim_token=claim_token, now=now)
            except InvalidLogDeletionStateTransitionError:
                return None
            _apply_agg_to_row(row, agg)
            return agg

    @override
    def fail(
        self,
        *,
        task_id: str,
        claim_token: str | None,
        error_code: str,
        error_message: str,
        now: datetime,
    ) -> LogDeletionTaskAgg | None:
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id)
            if row is None:
                return None
            agg = _row_to_agg(row)
            try:
                agg.fail(
                    claim_token=claim_token,
                    error_code=error_code,
                    error_message=error_message,
                    now=now,
                )
            except InvalidLogDeletionStateTransitionError:
                return None
            _apply_agg_to_row(row, agg)
            return agg

    @override
    def finalize_after_failure(
        self,
        *,
        task_id: str,
        claim_token: str | None,
        error_code: str,
        error_message: str,
        now: datetime,
    ) -> LogDeletionTaskAgg | None:
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id)
            if row is None:
                return None
            agg = _row_to_agg(row)
            try:
                agg.finalize_after_failure(
                    claim_token=claim_token,
                    error_code=error_code,
                    error_message=error_message,
                    now=now,
                )
            except InvalidLogDeletionStateTransitionError:
                return None
            _apply_agg_to_row(row, agg)
            return agg

    @override
    def fail_if_expired_and_exhausted(
        self,
        *,
        task_id: str,
        now: datetime,
        max_attempts: int,
        error_code: str,
        error_message: str,
    ) -> LogDeletionTaskAgg | None:
        with self._session_factory.begin() as session:
            row = _lock_task_row(session, task_id=task_id)
            if row is None:
                return None
            agg = _row_to_agg(row)
            if (
                agg.status is not LogDeletionStatus.PROCESSING
                or not agg.can_claim(now=now)
                or agg.attempt < max_attempts
            ):
                return None
            agg.finalize_after_failure(
                claim_token=None,
                error_code=error_code,
                error_message=error_message,
                now=now,
            )
            _apply_agg_to_row(row, agg)
            return agg

    @override
    def list_recoverable_tasks(
        self,
        *,
        now: datetime,
        pending_grace: timedelta,
        limit: int,
    ) -> tuple[LogDeletionTaskAgg, ...]:
        current = ensure_naive_utc_datetime(now)
        pending_before = current - pending_grace
        with self._session_factory() as session:
            rows = session.scalars(
                select(AppLogDeletionTask)
                .where(
                    or_(
                        and_(
                            AppLogDeletionTask.status == LogDeletionStatus.PENDING.value,
                            AppLogDeletionTask.created_at <= pending_before,
                        ),
                        and_(
                            AppLogDeletionTask.status == LogDeletionStatus.PROCESSING.value,
                            or_(
                                AppLogDeletionTask.lease_expires_at.is_(None),
                                AppLogDeletionTask.lease_expires_at <= current,
                            ),
                        ),
                    )
                )
                .order_by(AppLogDeletionTask.created_at.asc(), AppLogDeletionTask.id.asc())
                .limit(limit)
            ).all()
            return tuple(_row_to_agg(row) for row in rows)

    def _has_active_task(self, *, tenant_id: str, app_id: str) -> bool:
        with self._session_factory() as session:
            return self._has_active_task_in_session(session, tenant_id=tenant_id, app_id=app_id)

    @staticmethod
    def _has_active_task_in_session(session: Session, *, tenant_id: str, app_id: str) -> bool:
        existing_id = session.scalar(
            select(AppLogDeletionTask.id)
            .where(
                AppLogDeletionTask.tenant_id == tenant_id,
                AppLogDeletionTask.app_id == app_id,
                AppLogDeletionTask.status.in_(_ACTIVE_STATUSES),
            )
            .limit(1)
        )
        return existing_id is not None
