"""allow an OAuth grant that reaches every workspace of the account

Revision ID: e83cd0fb4f5c
Revises: b7e4c9a21f58
Create Date: 2026-12-10 12:00:00.000000

A grant with no ``tenant_id`` reaches every workspace the account belongs to.

Downgrade revokes those grants: the older schema cannot hold them. Their access tokens go first,
because ``oauth_access_tokens.grant_id`` has no foreign key to cascade from.
"""

import sqlalchemy as sa
from alembic import op

import models

revision = "e83cd0fb4f5c"
down_revision = "b7e4c9a21f58"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("oauth_grants", schema=None) as batch_op:
        batch_op.alter_column("tenant_id", existing_type=models.types.StringUUID(), nullable=True)


def downgrade():
    op.execute(
        sa.text(
            "DELETE FROM oauth_access_tokens WHERE grant_id IN (SELECT id FROM oauth_grants WHERE tenant_id IS NULL)"
        )
    )
    op.execute(sa.text("DELETE FROM oauth_grants WHERE tenant_id IS NULL"))
    with op.batch_alter_table("oauth_grants", schema=None) as batch_op:
        batch_op.alter_column("tenant_id", existing_type=models.types.StringUUID(), nullable=False)
