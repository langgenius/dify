"""Join the Agent Call and deployment credential migration histories.

Revision ID: 87cb1f4c6de2
Revises: d3142f1214, f4073687493a
"""

revision = "87cb1f4c6de2"
down_revision = ("d3142f1214", "f4073687493a")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record a single head after both parent upgrades without changing the schema."""


def downgrade() -> None:
    """Restore both parent heads without changing the schema."""
