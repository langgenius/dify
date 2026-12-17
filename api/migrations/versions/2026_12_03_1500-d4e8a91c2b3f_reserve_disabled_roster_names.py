"""Reserve Roster names until archival, including while quota-disabled.

Revision ID: d4e8a91c2b3f
Revises: bd78540f31e2
Create Date: 2026-12-03 15:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "d4e8a91c2b3f"
down_revision = "bd78540f31e2"
branch_labels = None
depends_on = None


def _replace_name_rule(predicate: str) -> None:
    expression = f"CASE WHEN scope = 'roster' AND {predicate} THEN name ELSE NULL END"
    if op.get_context().dialect.name == "mysql":
        # Keep the existing unique index in place across MySQL's implicit DDL commit.
        op.execute(f"""ALTER TABLE agents MODIFY COLUMN roster_unique_name VARCHAR(255)
                       GENERATED ALWAYS AS ({expression}) VIRTUAL""")
    else:
        # PostgreSQL replaces the column and constraint in one transaction. SQLite
        # reflects and copies the table, recomputing (not copying) the generated column.
        with op.batch_alter_table("agents") as batch:
            constraint = op.f("agents_tenant_id_key")
            batch.drop_constraint(constraint, type_="unique")
            batch.drop_column("roster_unique_name")
            batch.add_column(sa.Column("roster_unique_name", sa.String(255), sa.Computed(expression)))
            batch.create_unique_constraint(constraint, ["tenant_id", "roster_unique_name"])


def upgrade() -> None:
    _replace_name_rule("status IN ('active', 'disabled')")


def downgrade() -> None:
    """Requires disabled writes to be stopped and disabled rows reconciled before rollback."""
    _replace_name_rule("status = 'active'")
