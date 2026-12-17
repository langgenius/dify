"""Resolve shareable WebApp identities before exposing their quota state."""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from core.app.public_runtime import published_app_filter
from models.agent import Agent, AgentStatus
from models.enums import AppStatus
from models.model import App, Site
from repositories.app.availability import agent_quota_disabled, app_quota_disabled
from services.entities.passport_entities import WebAppRecord
from services.webapp_access_query_service import WebAppQuotaDisabledError


def public_web_app_stmt():
    return (
        select(Site.id, App.id, App.tenant_id, Site.code, app_quota_disabled())
        .join_from(App, Site, Site.app_id == App.id)
        .where(
            Site.status == AppStatus.NORMAL,
            App.enable_site.is_(True),
            App.status.in_((AppStatus.NORMAL, AppStatus.DISABLED)),
            published_app_filter(agent_lifecycle=or_(Agent.status == AgentStatus.ACTIVE, agent_quota_disabled())),
        )
    )


def read_public_web_app(session: Session, *criteria: ColumnElement[bool]) -> WebAppRecord | None:
    row = session.execute(public_web_app_stmt().where(*criteria).limit(1)).one_or_none()
    if row is None:
        return None
    site_id, app_id, tenant_id, code, disabled = row
    if disabled:
        raise WebAppQuotaDisabledError
    return WebAppRecord(site_id=site_id, app_id=app_id, tenant_id=tenant_id, app_code=code)
