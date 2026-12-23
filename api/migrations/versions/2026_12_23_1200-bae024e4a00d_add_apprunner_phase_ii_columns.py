"""add AppRunner Phase II columns

Revision ID: bae024e4a00d
Revises: f4073687493a
Create Date: 2026-12-23 12:00:00.000000

AppDeploy needs two schema additions: execution ownership on shared HITL forms,
and system-managed resource access tokens that have no creator.
"""

import sqlalchemy as sa
from alembic import op

import models.types

revision = "bae024e4a00d"
down_revision = "f4073687493a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing forms are backfilled as community v2 without changing their outcome.
    with op.batch_alter_table("hitlv2_forms", schema=None) as batch_op:
        batch_op.add_column(sa.Column("run_gateway", sa.String(20), nullable=False, server_default="dify"))
        batch_op.add_column(sa.Column("form_version", sa.String(1), nullable=False, server_default="2"))
        batch_op.add_column(sa.Column("owner_ref", models.types.AdjustedJSON(), nullable=True))

    # Existing credentials stay user-managed; system-managed credentials may have no creator.
    with op.batch_alter_table("resource_access_tokens", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("managed_by", sa.String(length=16), server_default=sa.text("'user'"), nullable=False)
        )
        batch_op.alter_column("created_by", existing_type=models.types.StringUUID(), nullable=True)


def downgrade() -> None:
    # Phase II Console backstage grants are not understood by the previous model.
    op.execute(
        "DELETE FROM hitlv2_delivery_attempts WHERE delivery_id IN ("
        "SELECT id FROM hitlv2_deliveries WHERE target_type = 'backstage' "
        "OR recipient_id IN (SELECT id FROM hitlv2_recipients WHERE subject_type = 'backstage')"
        ")"
    )
    op.execute(
        "DELETE FROM hitlv2_deliveries WHERE target_type = 'backstage' "
        "OR recipient_id IN (SELECT id FROM hitlv2_recipients WHERE subject_type = 'backstage')"
    )
    op.execute("DELETE FROM hitlv2_recipients WHERE subject_type = 'backstage'")

    # Managed tokens may have no creator and cannot survive the restored NOT NULL constraint,
    # and older code must not interpret them as ordinary tokens.
    op.execute(
        "DELETE FROM resource_access_tokens_relation WHERE token_id IN "
        "(SELECT id FROM resource_access_tokens WHERE managed_by <> 'user' OR created_by IS NULL)"
    )
    op.execute("DELETE FROM resource_access_tokens WHERE managed_by <> 'user' OR created_by IS NULL")
    with op.batch_alter_table("resource_access_tokens", schema=None) as batch_op:
        batch_op.alter_column("created_by", existing_type=models.types.StringUUID(), nullable=False)
        batch_op.drop_column("managed_by")

    # Callers must drain AppDeploy pauses first.
    with op.batch_alter_table("hitlv2_forms", schema=None) as batch_op:
        batch_op.drop_column("owner_ref")
        batch_op.drop_column("form_version")
        batch_op.drop_column("run_gateway")
