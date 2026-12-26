"""Merge workspace request limits and end-user authentication heads.

Revision ID: 34bc96ef71a2
Revises: 3c7d01b49ed2, 6ef794ace1e2
Create Date: 2026-11-30 03:30:00.000000
"""

revision = "34bc96ef71a2"
down_revision = ("3c7d01b49ed2", "6ef794ace1e2")
branch_labels = None
depends_on = None


def upgrade():
    """Join the applied parent revisions without changing their schema."""
    pass


def downgrade():
    """Restore both parent heads without changing their schema."""
    pass
