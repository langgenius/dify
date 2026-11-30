"""Join BYOA and upstream End User Auth migration histories.

Revision ID: c3013merge1130
Revises: c3051merge1117, 6ef794ace1e2
Create Date: 2026-11-30
"""

revision = "c3013merge1130"
down_revision = ("c3051merge1117", "6ef794ace1e2")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join the applied histories without changing schema or existing data."""
    pass


def downgrade() -> None:
    """Restore both predecessor heads without reverting either branch's data."""
    pass
