"""Add position to provider_models for workspace-defined custom model order.

Revision ID: 5c2e8d41a7b3
Revises: 3cf8b601ae72
Create Date: 2026-12-08 12:00:00

"""

import sqlalchemy as sa
from alembic import op

revision = "5c2e8d41a7b3"
down_revision = "3cf8b601ae72"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("provider_models") as batch_op:
        batch_op.add_column(
            sa.Column(
                "position",
                sa.Integer(),
                nullable=True,
                comment="Workspace-defined display rank among custom models of one type; NULL means unordered.",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("provider_models") as batch_op:
        batch_op.drop_column("position")
