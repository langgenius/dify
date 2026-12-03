"""Shared SQL projection for workspace Cloud Apps quota consumption."""

from enum import StrEnum

import sqlalchemy as sa
from sqlalchemy import event

from .base import TypeBase
from .types import StringUUID

APP_QUOTA_RESOURCES_VIEW_NAME = "app_quota_resources"


class AppQuotaResourceKind(StrEnum):
    """Logical resource kinds projected into the shared Cloud Apps quota pool."""

    APP = "app"
    ROSTER_AGENT = "roster_agent"


APP_QUOTA_RESOURCES_VIEW_SELECT_SQL = """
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

CREATE_APP_QUOTA_RESOURCES_VIEW_SQL = (
    f"CREATE VIEW {APP_QUOTA_RESOURCES_VIEW_NAME} AS\n{APP_QUOTA_RESOURCES_VIEW_SELECT_SQL}"
)
DROP_APP_QUOTA_RESOURCES_VIEW_SQL = f"DROP VIEW IF EXISTS {APP_QUOTA_RESOURCES_VIEW_NAME}"

# Keep the view on a private MetaData so TypeBase.metadata.create_all and
# Alembic autogenerate never treat it as a physical table.
_view_metadata = sa.MetaData()
app_quota_resources = sa.Table(
    APP_QUOTA_RESOURCES_VIEW_NAME,
    _view_metadata,
    sa.Column("tenant_id", StringUUID),
    sa.Column("resource_kind", sa.String(32)),
    sa.Column("logical_id", StringUUID),
    sa.Column("quota_status", sa.String(255)),
)


def _create_app_quota_resources_view_if_ready(_target: sa.MetaData, connection: sa.Connection, **_kw: object) -> None:
    inspector = sa.inspect(connection)
    if not (inspector.has_table("apps") and inspector.has_table("agents")):
        return
    if APP_QUOTA_RESOURCES_VIEW_NAME in inspector.get_view_names():
        return
    connection.execute(sa.text(CREATE_APP_QUOTA_RESOURCES_VIEW_SQL))


def _drop_app_quota_resources_view_if_present(_target: sa.MetaData, connection: sa.Connection, **_kw: object) -> None:
    inspector = sa.inspect(connection)
    if APP_QUOTA_RESOURCES_VIEW_NAME not in inspector.get_view_names():
        return
    connection.execute(sa.text(DROP_APP_QUOTA_RESOURCES_VIEW_SQL))


event.listen(TypeBase.metadata, "after_create", _create_app_quota_resources_view_if_ready)
event.listen(TypeBase.metadata, "before_drop", _drop_app_quota_resources_view_if_present)
