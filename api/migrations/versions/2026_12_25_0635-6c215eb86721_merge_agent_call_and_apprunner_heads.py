"""Join the Agent Call and AppRunner Phase II migration histories.

Revision ID: 6c215eb86721
Revises: 2c85aed4013a, bae024e4a00d
"""

revision = "6c215eb86721"
down_revision = ("2c85aed4013a", "bae024e4a00d")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record a single head after both parent upgrades without changing the schema."""


def downgrade() -> None:
    """Restore both parent heads without changing the schema."""
