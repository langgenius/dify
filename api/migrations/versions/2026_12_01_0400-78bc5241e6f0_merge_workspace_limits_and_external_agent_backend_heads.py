"""Merge workspace request limits and external-agent backend heads.

Revision ID: 78bc5241e6f0
Revises: 34bc96ef71a2, c3025byoa1124
Create Date: 2026-12-01 04:00:00.000000
"""

revision = "78bc5241e6f0"
down_revision = ("34bc96ef71a2", "c3025byoa1124")
branch_labels = None
depends_on = None


def upgrade():
    """Join the applied parent revisions without changing their schema."""
    pass


def downgrade():
    """Restore both parent heads without changing their schema."""
    pass
