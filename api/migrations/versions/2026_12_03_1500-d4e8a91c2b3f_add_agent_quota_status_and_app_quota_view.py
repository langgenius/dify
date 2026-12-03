"""Add agent quota_status and shared app_quota_resources projection view.

Revision ID: d4e8a91c2b3f
Revises: bd78540f31e2
Create Date: 2026-12-03 15:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "d4e8a91c2b3f"
down_revision = "bd78540f31e2"
branch_labels = None
depends_on = None

_CREATE_APP_QUOTA_RESOURCES_VIEW_SQL = """
CREATE VIEW app_quota_resources AS
SELECT
    apps.tenant_id AS tenant_id,
    'app' AS resource_kind,
    apps.id AS logical_id,
    apps.status AS quota_status
FROM apps
WHERE apps.is_universal = FALSE
  AND apps.mode <> 'agent'
  AND apps.status IN ('normal', 'disabled')
UNION ALL
SELECT
    agents.tenant_id AS tenant_id,
    'roster_agent' AS resource_kind,
    agents.id AS logical_id,
    agents.quota_status AS quota_status
FROM agents
WHERE agents.scope = 'roster'
  AND agents.status <> 'archived'
""".strip()

_DROP_APP_QUOTA_RESOURCES_VIEW_SQL = "DROP VIEW IF EXISTS app_quota_resources"


def upgrade() -> None:
    """Add independent Agent quota_status and create the shared app_quota_resources view."""
    op.add_column(
        "agents",
        sa.Column(
            "quota_status",
            sa.String(length=32),
            nullable=False,
            server_default=sa.text("'normal'"),
            comment="Quota availability state, independent of lifecycle archival and publication.",
        ),
    )
    op.execute(sa.text(_CREATE_APP_QUOTA_RESOURCES_VIEW_SQL))


def downgrade() -> None:
    """Drop the shared app_quota_resources view and remove agents.quota_status."""
    op.execute(sa.text(_DROP_APP_QUOTA_RESOURCES_VIEW_SQL))
    op.drop_column("agents", "quota_status")
