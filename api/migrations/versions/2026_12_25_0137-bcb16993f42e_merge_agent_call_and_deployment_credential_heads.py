"""Join the Agent Call and deployment credential migration histories.

Revision ID: bcb16993f42e
Revises: f4073687493a, d3151c1216
"""

revision = "bcb16993f42e"
down_revision = ("f4073687493a", "d3151c1216")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record one head after both histories have been applied without additional DDL."""


def downgrade() -> None:
    """Restore both parent heads without changing existing data or schema."""
