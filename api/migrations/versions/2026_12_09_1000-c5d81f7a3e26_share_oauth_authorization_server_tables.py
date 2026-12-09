"""share the OAuth authorization server tables between protected resources

Revision ID: c5d81f7a3e26
Revises: 3cf8b601ae72
Create Date: 2026-12-09 10:00:00.000000

The client, grant and refresh-token tables of the knowledge MCP endpoint get neutral names, and a
grant records the path of the resource it is for. Existing grants are all for ``/mcp/knowledge``.
PostgreSQL and MySQL both carry foreign keys over a table rename, so the constraints, which keep
their old names, are not rebuilt.
"""

import sqlalchemy as sa
from alembic import op

import models

revision = "c5d81f7a3e26"
down_revision = "3cf8b601ae72"
branch_labels = None
depends_on = None


def upgrade():
    op.rename_table("knowledge_agent_clients", "oauth_clients")
    op.rename_table("knowledge_agent_grants", "oauth_grants")
    op.rename_table("knowledge_agent_refresh_tokens", "oauth_refresh_tokens")

    # The default only fills the existing rows; every writer names the resource itself.
    with op.batch_alter_table("oauth_grants") as batch_op:
        batch_op.add_column(
            sa.Column("resource", sa.String(length=255), server_default="/mcp/knowledge", nullable=False)
        )
    with op.batch_alter_table("oauth_grants") as batch_op:
        batch_op.alter_column(
            "resource", existing_type=sa.String(length=255), existing_nullable=False, server_default=None
        )

    with op.batch_alter_table("oauth_access_tokens") as batch_op:
        batch_op.drop_index("idx_oauth_knowledge_agent_grant")
        batch_op.alter_column(
            "knowledge_agent_grant_id",
            new_column_name="grant_id",
            existing_type=models.types.StringUUID(),
            existing_nullable=True,
        )
        batch_op.create_index("idx_oauth_access_tokens_grant", ["grant_id"])


def downgrade():
    with op.batch_alter_table("oauth_access_tokens") as batch_op:
        batch_op.drop_index("idx_oauth_access_tokens_grant")
        batch_op.alter_column(
            "grant_id",
            new_column_name="knowledge_agent_grant_id",
            existing_type=models.types.StringUUID(),
            existing_nullable=True,
        )
        batch_op.create_index("idx_oauth_knowledge_agent_grant", ["knowledge_agent_grant_id"])

    with op.batch_alter_table("oauth_grants") as batch_op:
        batch_op.drop_column("resource")

    op.rename_table("oauth_refresh_tokens", "knowledge_agent_refresh_tokens")
    op.rename_table("oauth_grants", "knowledge_agent_grants")
    op.rename_table("oauth_clients", "knowledge_agent_clients")
