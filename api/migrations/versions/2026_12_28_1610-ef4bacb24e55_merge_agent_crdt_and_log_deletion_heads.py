"""Join the shared Agent draft and app log deletion migration histories on SaaS Dev.

Revision ID: ef4bacb24e55
Revises: 7c1e5b0d94fa, 9f4e2c1a7b38
"""

revision = "ef4bacb24e55"
down_revision = ("7c1e5b0d94fa", "9f4e2c1a7b38")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Record one head after both parent upgrades without changing the schema."""


def downgrade() -> None:
    """Restore both parent heads without changing the schema."""
