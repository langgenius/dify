"""Merge the workspace request limit and OAuth grant migration heads.

Revision ID: 62c897db135f
Revises: f9c2a6104db8, 0e655babba65
"""

revision = "62c897db135f"
down_revision = ("f9c2a6104db8", "0e655babba65")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join both applied parent revisions without changing their schema."""
    pass


def downgrade() -> None:
    """Restore both parent heads without changing their schema."""
    pass
