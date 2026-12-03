"""Add nullable run recency without backfilling edit timestamps.

Revision ID: bd78540f31e2
Revises: c3025byoa1124
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

from migrations.postgresql_online_v1 import nullable_column_exists

revision = "bd78540f31e2"
down_revision = "c3025byoa1124"
branch_labels = None
depends_on = None


def _change(table: str, *, add: bool) -> None:
    """Change one table at a time so PostgreSQL never holds both DDL locks."""
    column = sa.Column(
        "last_run_at", sa.DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql", "mariadb"), nullable=True
    )
    context = op.get_context()
    if context.dialect.name == "postgresql":
        with context.autocommit_block():
            if context.as_sql or nullable_column_exists(op.get_bind(), table, column.name, column.type) != add:
                if add:
                    op.add_column(table, column)
                else:
                    op.drop_column(table, column.name)
    elif add:
        op.add_column(table, column)
    else:
        op.drop_column(table, column.name)


def upgrade() -> None:
    for table in ("apps", "agents"):
        _change(table, add=True)


def downgrade() -> None:
    for table in ("agents", "apps"):
        _change(table, add=False)
