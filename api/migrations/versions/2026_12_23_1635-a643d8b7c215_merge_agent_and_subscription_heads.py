"""Join the Agent deployment and subscription downgrade migration histories.

Revision ID: a643d8b7c215
Revises: ad0143175b2a, a5cd80f39ed1
"""

revision = "a643d8b7c215"
down_revision = ("ad0143175b2a", "a5cd80f39ed1")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Converge both parent revisions without changing the schema."""


def downgrade() -> None:
    """Restore the parent revision heads without changing the schema."""
