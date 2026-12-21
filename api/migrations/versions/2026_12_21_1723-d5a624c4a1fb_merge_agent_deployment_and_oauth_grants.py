"""Merge Agent deployment and OAuth grant migration heads.

Revision ID: d5a624c4a1fb
Revises: f23ab517dc90, 0e655babba65
"""

revision = "d5a624c4a1fb"
down_revision = ("f23ab517dc90", "0e655babba65")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join both applied histories without changing schema or data."""


def downgrade() -> None:
    """Restore the two parent heads without changing schema or data."""
