"""Join the main and subscription downgrade migration histories.

Revision ID: a5cd80f39ed1
Revises: f4073687493a, 013d7cb2d511
"""

revision = "a5cd80f39ed1"
down_revision = ("f4073687493a", "013d7cb2d511")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record a single head after both parent upgrades without changing the schema."""


def downgrade() -> None:
    """Restore both parent heads without changing the schema."""
