"""Join the deployment credential and OAuth grant migration histories.

Revision ID: f4073687493a
Revises: 32c815abdc86, 0e655babba65
"""

revision = "f4073687493a"
down_revision = ("32c815abdc86", "0e655babba65")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record a single head after both parent upgrades without changing the schema."""


def downgrade() -> None:
    """Restore both parent heads from the merged revision without changing the schema."""
