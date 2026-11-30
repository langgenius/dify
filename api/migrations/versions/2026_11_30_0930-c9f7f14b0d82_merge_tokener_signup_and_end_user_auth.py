"""Join the Tokener signup and End User authentication migration histories.

Revision ID: c9f7f14b0d82
Revises: 1916ebb22474, 6ef794ace1e2
Create Date: 2026-11-30 09:30:00.000000

Both parents retain their original schema changes and revision IDs. This
revision only joins the histories; it does not change schema or data.
"""

revision = "c9f7f14b0d82"
down_revision = ("1916ebb22474", "6ef794ace1e2")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
