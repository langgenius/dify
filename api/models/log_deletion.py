"""Persistence model for durable per-application log-deletion tasks and audit history."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

import sqlalchemy as sa
from sqlalchemy import event, func
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from libs.datetime_utils import naive_utc_now

from .base import TypeBase
from .types import AdjustedJSON, LongText, StringUUID

_PRECISE_DATETIME = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")


class AppLogDeletionTask(TypeBase):
    """Durable record of one application-scoped asynchronous hard-deletion task.

    PostgreSQL and SQLite enforce single active-task exclusivity per app through the
    dialect-gated partial unique index ``uq_gray_app_log_deletion_active_app`` registered
    below. MySQL does not support partial unique indexes, so it intentionally omits
    that index and relies on repository row locking.
    """

    __tablename__ = "gray_app_log_deletion_tasks"
    __table_args__ = (
        sa.PrimaryKeyConstraint("id", name="gray_app_log_deletion_task_pkey"),
        sa.Index(
            "gray_app_log_deletion_task_tenant_app_created_idx",
            "tenant_id",
            "app_id",
            "created_at",
        ),
        sa.Index(
            "gray_app_log_deletion_task_status_lease_idx",
            "status",
            "lease_expires_at",
        ),
    )

    tenant_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    app_id: Mapped[str] = mapped_column(StringUUID, nullable=False)
    log_kind: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    actor_type: Mapped[str] = mapped_column(sa.String(32), nullable=False)
    requested_by: Mapped[str] = mapped_column(StringUUID, nullable=False)
    filters_snapshot: Mapped[dict[str, Any]] = mapped_column(AdjustedJSON(), nullable=False)
    cutoff_at: Mapped[datetime] = mapped_column(_PRECISE_DATETIME, nullable=False)

    id: Mapped[str] = mapped_column(
        StringUUID,
        insert_default=lambda: str(uuid4()),
        default_factory=lambda: str(uuid4()),
    )
    status: Mapped[str] = mapped_column(
        sa.String(32), nullable=False, server_default=sa.text("'pending'"), default="pending"
    )
    cancel_requested: Mapped[bool] = mapped_column(sa.Boolean, nullable=False, server_default=sa.false(), default=False)
    estimated_count: Mapped[int | None] = mapped_column(sa.Integer, nullable=True, default=None)
    deleted_log_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"), default=0)
    deleted_row_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"), default=0)
    skipped_count: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"), default=0)
    last_cursor: Mapped[str | None] = mapped_column(sa.String(255), nullable=True, default=None)
    attempt: Mapped[int] = mapped_column(sa.Integer, nullable=False, server_default=sa.text("0"), default=0)
    claim_token: Mapped[str | None] = mapped_column(sa.String(64), nullable=True, default=None)
    lease_expires_at: Mapped[datetime | None] = mapped_column(_PRECISE_DATETIME, nullable=True, default=None)
    error_code: Mapped[str | None] = mapped_column(sa.String(64), nullable=True, default=None)
    error_message: Mapped[str | None] = mapped_column(LongText, nullable=True, default=None)
    created_at: Mapped[datetime] = mapped_column(
        _PRECISE_DATETIME, nullable=False, default_factory=naive_utc_now, init=False
    )
    started_at: Mapped[datetime | None] = mapped_column(sa.DateTime, nullable=True, default=None)
    completed_at: Mapped[datetime | None] = mapped_column(sa.DateTime, nullable=True, default=None)
    updated_at: Mapped[datetime] = mapped_column(
        sa.DateTime,
        nullable=False,
        server_default=func.current_timestamp(),
        onupdate=func.current_timestamp(),
        init=False,
    )


_ACTIVE_APP_PARTIAL_UNIQUE_INDEX_DDL = sa.DDL(
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_gray_app_log_deletion_active_app "
    "ON gray_app_log_deletion_tasks (tenant_id, app_id) "
    "WHERE status IN ('pending', 'processing')"
)

event.listen(
    AppLogDeletionTask.__table__,
    "after_create",
    _ACTIVE_APP_PARTIAL_UNIQUE_INDEX_DDL.execute_if(dialect="postgresql"),
)
event.listen(
    AppLogDeletionTask.__table__,
    "after_create",
    _ACTIVE_APP_PARTIAL_UNIQUE_INDEX_DDL.execute_if(dialect="sqlite"),
)
