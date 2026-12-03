"""Store the DSL dependency check with the pipeline revision that supplied it.

Revision ID: 7d9a412fe637
Revises: 1f83bcd9774a
"""

import sqlalchemy as sa
from alembic import op

revision = "7d9a412fe637"
down_revision = "1f83bcd9774a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pipelines", sa.Column("dsl_dependency_check", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("pipelines", "dsl_dependency_check")
