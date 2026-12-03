"""Join deployment credential and external agent backend migrations.

Revision ID: b0d78d6db391
Revises: d4bb926034c7, c3025byoa1124
"""

revision = "b0d78d6db391"
down_revision = ("d4bb926034c7", "c3025byoa1124")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record that both parent schema histories have been applied."""


def downgrade() -> None:
    """Return to the parent histories without changing their schemas."""
