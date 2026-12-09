"""Store workspace Apps entitlement receipts; join the seat and Roster migration heads."""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "92ea17b8c104"
down_revision = ("ac8c9eb20f2d", "d4e8a91c2b3f")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create an empty receipt ledger without touching existing workspaces."""
    op.create_table(
        "app_quota_transitions",
        sa.Column("tenant_id", StringUUID(), primary_key=True),
        sa.Column("transition_id", StringUUID(), primary_key=True),
        sa.Column("revision", sa.BigInteger(), nullable=False),
        sa.Column("effective_at", sa.DateTime(), nullable=False),
        sa.Column("target_limit", sa.BigInteger(), nullable=True),
        sa.Column("disable_excess", sa.Boolean(), nullable=False),
        sa.Column("disabled_apps", sa.Integer(), nullable=False),
        sa.Column("disabled_agents", sa.Integer(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(), nullable=True),
        sa.UniqueConstraint("tenant_id", "revision", name="app_quota_transition_revision_key"),
    )


def downgrade() -> None:
    """Requires stopped deliveries and reconciled resource states; never auto-restore resources."""
    op.drop_table("app_quota_transitions")
