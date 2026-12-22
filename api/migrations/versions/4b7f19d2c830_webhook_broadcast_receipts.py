"""Persist logical webhook publication snapshots and independent delivery plans.

Revision ID: 4b7f19d2c830
Revises: 2e5fca41b079
"""

import sqlalchemy as sa
from alembic import op

from models.types import LongText, StringUUID

revision = "4b7f19d2c830"
down_revision = "2e5fca41b079"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("workflow_webhook_triggers") as batch_op:
        batch_op.add_column(sa.Column("published_node_config", LongText(), nullable=True))
        batch_op.add_column(sa.Column("published_workflow_id", StringUUID(), nullable=True))
    op.create_table(
        "webhook_receipts",
        sa.Column("id", StringUUID(), primary_key=True),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("app_id", StringUUID(), nullable=False),
        sa.Column("node_id", sa.String(255), nullable=False),
        sa.Column("payload", LongText(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.current_timestamp()),
    )
    op.create_index("webhook_receipt_created_idx", "webhook_receipts", ["created_at", "id"])
    op.create_index("webhook_receipt_owner_node_idx", "webhook_receipts", ["tenant_id", "app_id", "node_id", "id"])
    op.create_table(
        "webhook_deliveries",
        sa.Column("id", StringUUID(), primary_key=True),
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("app_id", StringUUID(), nullable=False),
        sa.Column("receipt_id", StringUUID(), nullable=False),
        sa.Column("target_key", sa.String(255), nullable=False),
        sa.Column("target", LongText(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("available_at", sa.DateTime(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("lease_token", StringUUID(), nullable=True),
        sa.Column("error", LongText(), nullable=True),
        sa.UniqueConstraint("receipt_id", "target_key", name="webhook_delivery_receipt_target_key"),
    )
    op.create_index("webhook_delivery_recovery_idx", "webhook_deliveries", ["status", "available_at"])


def downgrade():
    op.drop_table("webhook_deliveries")
    op.drop_table("webhook_receipts")
    with op.batch_alter_table("workflow_webhook_triggers") as batch_op:
        batch_op.drop_column("published_workflow_id")
        batch_op.drop_column("published_node_config")
