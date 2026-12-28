"""Pin published workflow tool dependencies for standalone execution."""

import sqlalchemy as sa
from alembic import op

import models.types

revision = "ec871bc14da2"
down_revision = "2c85aed4013a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the optional pin registry without resolving legacy publications."""
    op.create_table(
        "workflow_tool_pins",
        sa.Column("tenant_id", models.types.StringUUID(), nullable=False),
        sa.Column("root_id", models.types.StringUUID(), nullable=False),
        sa.Column("provider_id", models.types.StringUUID(), nullable=False),
        sa.Column("source_id", models.types.StringUUID(), nullable=False),
        sa.Column("source_app_id", models.types.StringUUID(), nullable=False),
        sa.Column("source_version", sa.String(255), nullable=False),
        sa.Column("graph_sha256", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "root_id", "provider_id", name="workflow_tool_pins_pkey"),
    )


def downgrade() -> None:
    """Remove pin metadata; legacy workflow definitions remain intact."""
    op.drop_table("workflow_tool_pins")
