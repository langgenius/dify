"""Merge the workspace request limit and App Builder migration heads.

Revision ID: 492caf561b66
Revises: e16ca0b15f79, 3cf8b601ae72
"""

revision = "492caf561b66"
down_revision = ("e16ca0b15f79", "3cf8b601ae72")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join both applied parent revisions without changing their schema."""
    pass


def downgrade() -> None:
    """Restore both parent heads without changing their schema."""
    pass
