"""Join the shared Agent draft and deployment credential migration histories.

Revision ID: 7c1e5b0d94fa
Revises: a14c92d86e51, f4073687493a
"""

revision = "7c1e5b0d94fa"
down_revision = ("a14c92d86e51", "f4073687493a")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record a single head after both parent upgrades without changing the schema."""


def downgrade() -> None:
    """Restore both parent heads from the merged revision without changing the schema."""
