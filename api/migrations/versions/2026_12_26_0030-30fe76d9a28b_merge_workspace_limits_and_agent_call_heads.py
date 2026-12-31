"""Merge the workspace request limit and agent call migration heads.

Revision ID: 30fe76d9a28b
Revises: 4493df00bf6d, 2c85aed4013a
"""

revision = "30fe76d9a28b"
down_revision = ("4493df00bf6d", "2c85aed4013a")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record a single head after both parent upgrades without changing the schema."""


def downgrade() -> None:
    """Restore both parent heads without changing the schema."""
