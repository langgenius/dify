"""end each OAuth sign-in when its refresh token does

Revision ID: 0e655babba65
Revises: e83cd0fb4f5c
Create Date: 2026-12-11 12:00:00.000000

An OAuth grant now expires with its newest refresh token, and each refresh moves both forward.
Grants signed in before this had no expiry, so a sign-in whose refresh token lapsed still counted as
live. Upgrade gives each such grant the expiry of its newest refresh token, or, with none left, of its
access token. Downgrade clears them again, as the older code never set one.
"""

import sqlalchemy as sa
from alembic import op

revision = "0e655babba65"
down_revision = "e83cd0fb4f5c"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        sa.text(
            "UPDATE oauth_grants SET expires_at = COALESCE("
            "(SELECT MAX(r.expires_at) FROM oauth_refresh_tokens r WHERE r.grant_id = oauth_grants.id), "
            "(SELECT MAX(a.expires_at) FROM oauth_access_tokens a WHERE a.grant_id = oauth_grants.id), "
            "CURRENT_TIMESTAMP) "
            "WHERE kind = 'oauth' AND expires_at IS NULL AND revoked_at IS NULL"
        )
    )


def downgrade():
    op.execute(sa.text("UPDATE oauth_grants SET expires_at = NULL WHERE kind = 'oauth'"))
