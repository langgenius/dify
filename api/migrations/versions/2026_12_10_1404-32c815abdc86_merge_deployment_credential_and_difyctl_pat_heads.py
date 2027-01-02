"""Join the deployment credential and difyctl PAT migration histories.

Revision ID: 32c815abdc86
Revises: 2cd40543c8bb, b7e4c9a21f58
"""

revision = "32c815abdc86"
down_revision = ("2cd40543c8bb", "b7e4c9a21f58")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record a single head once both parent upgrades have run."""


def downgrade() -> None:
    """Restore both parent revisions without changing the schema."""
