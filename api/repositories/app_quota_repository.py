"""Authoritative workspace Cloud Apps quota usage, locking, and status-only persistence."""

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from models.account import Tenant
from models.agent import Agent, AgentQuotaStatus, AgentScope, AgentStatus
from models.app_quota import app_quota_resources
from models.enums import AppStatus
from models.model import App, AppMode
from services.errors.base import NoPermissionError

APP_QUOTA_EXCEEDED_MESSAGE = "The number of apps has reached the limit of your subscription."


def count_app_quota_resources(session: Session, *, tenant_id: str) -> int:
    """Count logical ordinary Apps and non-archived Roster Agents consuming Cloud Apps slots."""
    count = session.scalar(
        select(func.count()).select_from(app_quota_resources).where(app_quota_resources.c.tenant_id == tenant_id)
    )
    return int(count or 0)


def lock_tenant_app_quota(session: Session, *, tenant_id: str) -> None:
    """Serialize concurrent positive-growth quota admissions on the workspace tenant row."""
    bind = session.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLite ignores SELECT ... FOR UPDATE; a no-op write acquires its write lock
        # before reading the projection so concurrent writers serialize instead of deadlocking.
        session.execute(update(Tenant).where(Tenant.id == tenant_id).values(id=Tenant.id, updated_at=Tenant.updated_at))
        return
    session.scalar(select(Tenant.id).where(Tenant.id == tenant_id).with_for_update())


def admit_app_quota_growth(
    session: Session,
    *,
    tenant_id: str,
    quota_limit: int | None,
    added_slots: int = 1,
) -> None:
    """Lock the tenant and reject positive growth that would exceed ``quota_limit``.

    Zero-growth operations, non-Cloud deployments, and unlimited plans (``quota_limit is None``
    or ``quota_limit <= 0``) pass without acquiring the tenant lock.
    """
    if added_slots <= 0 or quota_limit is None or quota_limit <= 0:
        return
    lock_tenant_app_quota(session, tenant_id=tenant_id)
    current_usage = count_app_quota_resources(session, tenant_id=tenant_id)
    if current_usage + added_slots > quota_limit:
        raise NoPermissionError(APP_QUOTA_EXCEEDED_MESSAGE)


def set_app_quota_status(
    session: Session,
    *,
    tenant_id: str,
    app_id: str,
    status: AppStatus,
) -> bool:
    """Update only ``apps.status`` while preserving ``updated_at`` and all other App/Trigger settings."""
    result = session.execute(
        update(App)
        .where(
            App.tenant_id == tenant_id,
            App.id == app_id,
            App.is_universal.is_(False),
            App.mode != AppMode.AGENT,
        )
        .values(status=status, updated_at=App.updated_at)
    )
    return isinstance(result, CursorResult) and bool(result.rowcount)


def set_agent_quota_status(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str,
    quota_status: AgentQuotaStatus,
) -> bool:
    """Update only ``agents.quota_status`` while preserving ``updated_at``, lifecycle, and publication."""
    result = session.execute(
        update(Agent)
        .where(
            Agent.tenant_id == tenant_id,
            Agent.id == agent_id,
            Agent.scope == AgentScope.ROSTER,
            Agent.status != AgentStatus.ARCHIVED,
        )
        .values(quota_status=quota_status, updated_at=Agent.updated_at)
    )
    return isinstance(result, CursorResult) and bool(result.rowcount)
