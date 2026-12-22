"""Join the Builder and End User Auth migration histories.

Revision ID: 7a813c6b9df0
Revises: 998595ace7d2, 6ef794ace1e2
"""

revision = "7a813c6b9df0"
down_revision = ("998595ace7d2", "6ef794ace1e2")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join the two histories once both parent upgrades have run."""


def downgrade() -> None:
    """Restore both parent revisions without changing the schema."""
