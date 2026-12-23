"""Merge Agent deployment, subscription downgrade and deployment credential histories.

Revision ID: ad0143175b2a
Revises: d5a624c4a1fb, fd21b87e3a94, 87cb1f4c6de2
"""

revision = "ad0143175b2a"
down_revision = ("d5a624c4a1fb", "fd21b87e3a94", "87cb1f4c6de2")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join all three applied histories without changing schema or data."""


def downgrade() -> None:
    """Restore the three parent heads without changing schema or data."""
