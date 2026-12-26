"""Merge workspace request limits and file transfer heads.

Revision ID: e16ca0b15f79
Revises: 78bc5241e6f0, 3d9a6f1c2b84
Create Date: 2026-12-04 12:00:00.000000
"""

revision = "e16ca0b15f79"
down_revision = ("78bc5241e6f0", "3d9a6f1c2b84")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join the applied parent revisions without changing their schema."""
    pass


def downgrade() -> None:
    """Restore both parent heads without changing their schema."""
    pass
