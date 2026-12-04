"""Schedule Agent Calls with durable leases and independent stop facts.

Revision ID: d7089be81204
Revises: c7086temp1204
Create Date: 2026-12-04 06:00:00
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

from models.types import StringUUID

revision = "d7089be81204"
down_revision = "c7086temp1204"
branch_labels = None
depends_on = None

_CALLS = "agent_calls"
_PARENTS = "agent_call_parent_runs"
_APP_TASK_INDEX = "agent_call_parent_app_task_idx"
_DATETIME = sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")
_CALL_INDEXES = (
    ("agent_call_queue_order_idx", ("tenant_id", "status", "created_at", "id")),
    ("agent_call_borrower_idx", ("tenant_id", "capacity_parent_call_id", "dispatch_lease_until")),
    ("agent_call_poll_due_idx", ("target_kind", "status", "next_poll_at", "id")),
    ("agent_call_dispatch_due_idx", ("target_kind", "status", "dispatch_lease_until", "id")),
)
_CALL_COLUMNS = (
    ("deadline_at", _DATETIME),
    ("wait_ended_at", _DATETIME),
    ("wait_ended_reason", sa.String(96)),
    ("stop_requested_reason", sa.String(96)),
    ("stop_confirmed_source", sa.String(96)),
    ("last_execution_state", sa.String(96)),
    ("terminal_message_sequence", sa.Integer()),
    ("dispatch_lease_until", _DATETIME),
    ("capacity_parent_call_id", StringUUID()),
    ("next_poll_at", _DATETIME),
    ("poll_token", StringUUID()),
    ("event_cursor", sa.String(255)),
    ("cancel_dispatched_at", _DATETIME),
)


def upgrade() -> None:
    """Add nullable work state without treating any historical Call as a new submission."""
    op.add_column("workflow_runs", sa.Column("agent_calls_closed_at", sa.DateTime(), nullable=True))
    op.add_column(_PARENTS, sa.Column("app_task_id", StringUUID(), nullable=True))
    op.create_index(_APP_TASK_INDEX, _PARENTS, ["tenant_id", "app_id", "app_task_id"])
    for name, column_type in _CALL_COLUMNS:
        op.add_column(_CALLS, sa.Column(name, column_type, nullable=True))
    for index, columns in _CALL_INDEXES:
        op.create_index(index, _CALLS, list(columns))


def downgrade() -> None:
    """Remove scheduler state while retaining Call history and authority."""
    for index, _columns in reversed(_CALL_INDEXES):
        op.drop_index(index, table_name=_CALLS)
    for name, _column_type in reversed(_CALL_COLUMNS):
        op.drop_column(_CALLS, name)
    op.drop_index(_APP_TASK_INDEX, table_name=_PARENTS)
    op.drop_column(_PARENTS, "app_task_id")
    op.drop_column("workflow_runs", "agent_calls_closed_at")
