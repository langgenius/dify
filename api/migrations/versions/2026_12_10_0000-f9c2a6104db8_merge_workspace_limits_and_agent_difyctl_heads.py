"""Merge the workspace request limit and agent difyctl migration heads.

Revision ID: f9c2a6104db8
Revises: 492caf561b66, b7e4c9a21f58
"""

revision = "f9c2a6104db8"
down_revision = ("492caf561b66", "b7e4c9a21f58")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join both applied parent revisions without changing their schema."""
    pass


def downgrade() -> None:
    """Restore both parent heads without changing their schema."""
    pass
