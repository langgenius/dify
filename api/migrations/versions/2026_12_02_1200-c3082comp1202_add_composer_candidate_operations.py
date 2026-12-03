"""Add revision-aware Composer candidate operations.

Revision ID: c3082comp1202
Revises: a684d8c71f20
Create Date: 2026-12-02
"""

import sqlalchemy as sa
from alembic import op

from models.types import StringUUID

revision = "c3082comp1202"
down_revision = "a684d8c71f20"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create revision and receipt storage without rewriting existing drafts."""
    op.create_table(
        "composer_draft_revisions",
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("scope", sa.String(48), nullable=False),
        sa.Column("revision", StringUUID(), nullable=False),
        sa.Column("managed", sa.Boolean(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "scope"),
    )
    op.create_table(
        "composer_candidate_operations",
        sa.Column("tenant_id", StringUUID(), nullable=False),
        sa.Column("scope", sa.String(48), nullable=False),
        sa.Column("account_id", StringUUID(), nullable=False),
        sa.Column("operation_digest", sa.String(64), nullable=False),
        sa.Column("candidate_agent_id", StringUUID(), nullable=False),
        sa.Column("candidate_kind", sa.String(32), nullable=False),
        sa.Column("expected_revision", sa.String(36), nullable=False),
        sa.Column("result_revision", StringUUID(), nullable=False),
        sa.Column("applied", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "scope", "account_id", "operation_digest"),
    )


def downgrade() -> None:
    """Remove only the revision and operation record tables."""
    op.drop_table("composer_candidate_operations")
    op.drop_table("composer_draft_revisions")
