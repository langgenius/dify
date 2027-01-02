"""Build the PostgreSQL tool file lookup outside the column transaction.

Revision ID: 2c85aed4013a
Revises: bcb16993f42e

The preceding revision already owns this index on other dialects. Older
PostgreSQL previews may also have it. Only reuse a matching, healthy index.
"""

from alembic import op

from migrations.postgresql_online_v1 import IndexSpec, create_indexes, drop_indexes

revision = "2c85aed4013a"
down_revision = "bcb16993f42e"
branch_labels = None
depends_on = None

_INDEX = IndexSpec("tool_files", "tool_file_agent_run_idx", ("tenant_id", "agent_run_id"))


def upgrade() -> None:
    """Commit the schema revision before scanning tool_files. A failed build can be retried separately."""
    if op.get_bind().dialect.name == "postgresql":
        create_indexes(op, _INDEX)


def downgrade() -> None:
    """Remove the PostgreSQL index concurrently before a further downgrade drops its column."""
    if op.get_bind().dialect.name == "postgresql":
        drop_indexes(op, _INDEX)
