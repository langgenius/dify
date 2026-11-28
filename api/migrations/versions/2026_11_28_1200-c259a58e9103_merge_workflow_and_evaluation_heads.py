"""Merge the workflow execution and evaluation migration histories.

Revision ID: c259a58e9103
Revises: 7ec4d91a6b02, f8b6e2c4a901
Create Date: 2026-11-28 12:00:00
"""

revision = "c259a58e9103"
down_revision = ("7ec4d91a6b02", "f8b6e2c4a901")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Join the applied parent revisions without changing the database schema."""


def downgrade() -> None:
    """Leave both parent revisions applied without changing the database schema."""
