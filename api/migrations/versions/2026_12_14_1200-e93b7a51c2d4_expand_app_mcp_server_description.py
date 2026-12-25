"""Expand app MCP server descriptions to text."""

import sqlalchemy as sa
from alembic import op

revision = "e93b7a51c2d4"
down_revision = "b7e4c9a21f58"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Widen existing descriptions without changing their content or nullability."""
    with op.batch_alter_table("app_mcp_servers") as batch_op:
        batch_op.alter_column("description", existing_type=sa.String(255), type_=sa.Text(), existing_nullable=False)


def downgrade() -> None:
    """Restore the previous type; descriptions must fit within 255 characters."""
    with op.batch_alter_table("app_mcp_servers") as batch_op:
        batch_op.alter_column("description", existing_type=sa.Text(), type_=sa.String(255), existing_nullable=False)
