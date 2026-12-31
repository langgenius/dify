"""Merge workspace request limits and knowledge-agent access heads.

Revision ID: 3c7d01b49ed2
Revises: d73abf812e90, 6b1d2f4e8a90
Create Date: 2026-11-30 03:00:00.000000
"""

revision = "3c7d01b49ed2"
down_revision = ("d73abf812e90", "6b1d2f4e8a90")
branch_labels = None
depends_on = None


def upgrade():
    """Join the applied parent revisions without changing their schema."""
    pass


def downgrade():
    """Restore both parent heads without changing their schema."""
    pass
