"""Replace the agents roster_unique_name generated column with a partial unique index.

PostgreSQL logical replication cannot publish generated columns, so the
roster_unique_name column added in c6a9f4b12d3e breaks publications that
include the agents table. Enforce the same rule (one active roster agent name
per tenant) with a partial unique index instead.

This is a forward migration rather than an edit to c6a9f4b12d3e: that revision
has already shipped, so existing databases have already run it.

PostgreSQL only. MySQL-compatible backends do not use postgresql_where and keep
the generated column and its unique constraint unchanged.

Revision ID: c2abd6db86fe
Revises: b7e4c9a21f58
Create Date: 2026-12-09 10:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = "c2abd6db86fe"
down_revision = "b7e4c9a21f58"
branch_labels = None
depends_on = None

_INDEX_NAME = "agents_tenant_id_active_roster_name_key"
_ROSTER_PREDICATE = "scope = 'roster' AND status = 'active'"


def _is_pg(conn) -> bool:
    return conn.dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_pg(op.get_bind()):
        return
    # Create the replacement first so the uniqueness rule is never unenforced.
    # The old generated column + unique constraint already guaranteed that
    # (tenant_id, name) is unique among active roster agents, so this cannot fail
    # on existing data.
    op.create_index(
        _INDEX_NAME,
        "agents",
        ["tenant_id", "name"],
        unique=True,
        postgresql_where=sa.text(_ROSTER_PREDICATE),
    )
    op.drop_constraint("agents_tenant_id_key", "agents", type_="unique")
    op.drop_column("agents", "roster_unique_name")


def downgrade() -> None:
    if not _is_pg(op.get_bind()):
        return
    op.add_column(
        "agents",
        sa.Column(
            "roster_unique_name",
            sa.String(length=255),
            sa.Computed("CASE WHEN scope = 'roster' AND status = 'active' THEN name ELSE NULL END"),
            nullable=True,
        ),
    )
    op.create_unique_constraint("agents_tenant_id_key", "agents", ["tenant_id", "roster_unique_name"])
    op.drop_index(_INDEX_NAME, table_name="agents")
