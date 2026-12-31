"""Merge the workspace request limit and deployment credential migration heads.

Revision ID: 4493df00bf6d
Revises: 62c897db135f, f4073687493a
"""

revision = "4493df00bf6d"
down_revision = ("62c897db135f", "f4073687493a")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record a single head after both parent upgrades without changing the schema."""


def downgrade() -> None:
    """Restore both parent heads without changing the schema."""
