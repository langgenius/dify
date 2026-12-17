"""add agent difyctl pat columns

Revision ID: b7e4c9a21f58
Revises: 3cf8b601ae72
Create Date: 2026-12-08 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

import models

# revision identifiers, used by Alembic.
revision = "b7e4c9a21f58"
down_revision = "3cf8b601ae72"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("agents", schema=None) as batch_op:
        batch_op.add_column(sa.Column("difyctl_pat_id", models.types.StringUUID(), nullable=True))
        batch_op.add_column(sa.Column("difyctl_pat_encrypted", models.types.LongText(), nullable=True))


def downgrade():
    with op.batch_alter_table("agents", schema=None) as batch_op:
        batch_op.drop_column("difyctl_pat_encrypted")
        batch_op.drop_column("difyctl_pat_id")
