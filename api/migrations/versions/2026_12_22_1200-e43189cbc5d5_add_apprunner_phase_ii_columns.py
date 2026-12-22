"""add AppRunner Phase II columns

Revision ID: e43189cbc5d5
Revises: 0e655babba65
Create Date: 2026-12-22 12:00:00.000000

AppDeploy needs three schema additions: a reference to the deployment credential key on
`dify_setups`, execution ownership on shared HITL forms, and system-managed resource access
tokens that have no creator.
"""

import sqlalchemy as sa
from alembic import op

import models.types

revision = "e43189cbc5d5"
down_revision = "0e655babba65"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Nullable reference; existing installations require explicit provisioning.
    with op.batch_alter_table("dify_setups", schema=None) as batch_op:
        batch_op.add_column(sa.Column("credential_encryption_key_ref", sa.Text(), nullable=True))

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

    # External keys remain available for recovery.
    with op.batch_alter_table("dify_setups", schema=None) as batch_op:
        batch_op.drop_column("credential_encryption_key_ref")
