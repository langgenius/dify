"""Join Agent Call and upgrade cleanup migrations.

Revision ID: cacd427afd32
Revises: 2c85aed4013a, d957df548a16
"""

revision = "cacd427afd32"
down_revision = ("2c85aed4013a", "d957df548a16")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record one head after both independent schema changes have been applied."""


def downgrade() -> None:
    """Restore both parent heads without changing either schema."""
