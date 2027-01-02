"""Join the App Builder and deployment credential migration histories.

Revision ID: 2cd40543c8bb
Revises: 3cf8b601ae72, a84d72e9c61f
"""

revision = "2cd40543c8bb"
down_revision = ("3cf8b601ae72", "a84d72e9c61f")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record a single head once both parent upgrades have run."""


def downgrade() -> None:
    """Restore both parent revisions without changing the schema."""
