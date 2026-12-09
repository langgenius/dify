"""Authoritative Cloud Apps quota usage, locking, status updates, and entity creation."""

from uuid import uuid4

from sqlalchemy import ColumnElement, and_, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from domain.app_quota import AppQuotaAllowance
from libs.uuid_utils import uuidv7
from models.account import Tenant
from models.agent import (
    Agent,
    AgentIconType,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.app_quota import AppQuotaTransition
from models.enums import AppStatus
from models.model import App, AppMode, IconType
from services.errors.base import NoPermissionError

APP_QUOTA_EXCEEDED_MESSAGE = "The number of apps has reached the limit of your subscription."


def ordinary_app_scope(tenant_id: str) -> ColumnElement[bool]:
    """Return the tenant-owned ordinary App pool, independently of availability."""
    return and_(App.tenant_id == tenant_id, App.is_universal.is_(False), App.mode != AppMode.AGENT)


def roster_scope(tenant_id: str) -> ColumnElement[bool]:
    """Return the tenant-owned Roster pool, without requiring a backing App or filtering agent kind."""
    return and_(Agent.tenant_id == tenant_id, Agent.scope == AgentScope.ROSTER)


def count_app_quota_resources(session: Session, *, tenant_id: str, current: bool = False) -> int:
    """Count shared slots in one query. Use a current read only after acquiring the tenant lock."""
    app_count = (
        select(func.count())
        .select_from(App)
        .where(
            ordinary_app_scope(tenant_id),
            App.status.in_((AppStatus.NORMAL, AppStatus.DISABLED)),
        )
    )
    roster_agent_count = (
        select(func.count())
        .select_from(Agent)
        .where(
            roster_scope(tenant_id),
            Agent.status != AgentStatus.ARCHIVED,
        )
    )
    if current and session.get_bind().dialect.name == "mysql":
        # The caller may have established an InnoDB snapshot before waiting for the tenant lock.
        app_count = app_count.with_for_update(read=True)
        roster_agent_count = roster_agent_count.with_for_update(read=True)
    count = session.scalar(select(app_count.scalar_subquery() + roster_agent_count.scalar_subquery()))
    return int(count or 0)


def lock_tenant_app_quota(session: Session, *, tenant_id: str) -> bool:
    """Serialize quota lifecycle and admissions until commit. False means the workspace does not exist."""
    bind = session.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLite ignores SELECT ... FOR UPDATE; a no-op write acquires its write lock
        # before reading the additive counts so concurrent writers serialize instead of deadlocking.
        result = session.execute(
            update(Tenant).where(Tenant.id == tenant_id).values(id=Tenant.id, updated_at=Tenant.updated_at)
        )
        return isinstance(result, CursorResult) and result.rowcount == 1
    return session.scalar(select(Tenant.id).where(Tenant.id == tenant_id).with_for_update()) is not None


def admit_app_quota_growth(
    session: Session,
    *,
    tenant_id: str,
    quota: AppQuotaAllowance,
    added_slots: int = 1,
) -> None:
    """Lock the tenant and reject positive growth that would exceed ``quota.limit``.

    Opted-in Cloud growth, including previously unlimited growth, also observes the latest local
    capacity. A Billing allowance read before the lock cannot undo a committed downgrade.
    """
    limit = quota.limit
    if added_slots <= 0 or (limit is None and not quota.guard_transitions):
        return
    locked = lock_tenant_app_quota(session, tenant_id=tenant_id)
    if quota.guard_transitions:
        if not locked:
            raise NoPermissionError("Workspace no longer exists")
        # A locking read also observes the latest receipt on MySQL REPEATABLE READ after preflight queries.
        committed = session.scalar(
            select(AppQuotaTransition.target_limit)
            .where(AppQuotaTransition.tenant_id == tenant_id)
            .order_by(AppQuotaTransition.revision.desc())
            .limit(1)
            .with_for_update(read=True)
        )
        if committed is not None:
            limit = committed if limit is None else min(committed, limit)
    if (
        limit is not None
        and count_app_quota_resources(session, tenant_id=tenant_id, current=quota.guard_transitions) + added_slots
        > limit
    ):
        raise NoPermissionError(APP_QUOTA_EXCEEDED_MESSAGE)


def create_app_record(
    session: Session,
    *,
    tenant_id: str,
    name: str,
    mode: AppMode,
    enable_site: bool,
    enable_api: bool,
    quota: AppQuotaAllowance,
    app_id: str | None = None,
    description: str = "",
    icon_type: IconType | None = None,
    icon: str | None = None,
    icon_background: str | None = None,
    api_rpm: int = 0,
    api_rph: int = 0,
    is_demo: bool = False,
    is_public: bool = False,
    is_universal: bool = False,
    max_active_requests: int | None = None,
    created_by: str | None = None,
    maintainer: str | None = None,
    updated_by: str | None = None,
    use_icon_as_answer_icon: bool = False,
    status: AppStatus = AppStatus.NORMAL,
) -> App:
    """Persist an App row after enforcing Cloud Apps quota inside the caller's transaction.

    Ordinary Apps and public Agent Apps (whose backing Roster Agent is staged in the same
    transaction) acquire the tenant quota lock before inserting so lock ordering stays
    consistent with file-reference locks and full workspaces fail fast. Universal Apps
    consume zero slots.
    """
    if not is_universal:
        admit_app_quota_growth(
            session,
            tenant_id=tenant_id,
            quota=quota,
            added_slots=1,
        )

    app = App(
        id=app_id or str(uuid4()),
        tenant_id=tenant_id,
        name=name,
        mode=mode,
        enable_site=enable_site,
        enable_api=enable_api,
        description=description,
        icon_type=icon_type,
        icon=icon,
        icon_background=icon_background,
        status=status,
        api_rpm=api_rpm,
        api_rph=api_rph,
        is_demo=is_demo,
        is_public=is_public,
        is_universal=is_universal,
        max_active_requests=max_active_requests,
        created_by=created_by,
        maintainer=maintainer,
        updated_by=updated_by,
        use_icon_as_answer_icon=use_icon_as_answer_icon,
    )
    session.add(app)
    session.flush()
    return app


def create_hidden_agent_runtime_app_record(
    session: Session,
    *,
    tenant_id: str,
    name: str,
    description: str = "",
    icon_type: IconType | None = None,
    icon: str | None = None,
    icon_background: str | None = None,
    created_by: str | None = None,
    maintainer: str | None = None,
    updated_by: str | None = None,
) -> App:
    """Persist an internal hidden ``mode=agent`` runtime App for workflow-only Agents.

    Hidden runtime Apps never consume Cloud Apps slots and cannot create ordinary Apps or Roster Agents.
    """
    app = App(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name=name,
        mode=AppMode.AGENT,
        enable_site=False,
        enable_api=False,
        description=description,
        icon_type=icon_type,
        icon=icon,
        icon_background=icon_background,
        status=AppStatus.NORMAL,
        api_rpm=0,
        api_rph=0,
        is_demo=False,
        is_public=False,
        is_universal=False,
        max_active_requests=None,
        created_by=created_by,
        maintainer=maintainer,
        updated_by=updated_by,
    )
    session.add(app)
    session.flush()
    return app


def create_roster_agent_record(
    session: Session,
    *,
    tenant_id: str,
    name: str,
    source: AgentSource,
    quota: AppQuotaAllowance,
    agent_id: str | None = None,
    description: str = "",
    role: str = "",
    icon_type: AgentIconType | None = None,
    icon: str | None = None,
    icon_background: str | None = None,
    agent_kind: AgentKind = AgentKind.DIFY_AGENT,
    app_id: str | None = None,
    backing_app_id: str | None = None,
    workflow_id: str | None = None,
    workflow_node_id: str | None = None,
    created_by: str | None = None,
    updated_by: str | None = None,
) -> Agent:
    """Persist a Roster Agent after enforcing Cloud Apps quota inside the caller's transaction."""
    admit_app_quota_growth(session, tenant_id=tenant_id, quota=quota)

    agent = Agent(
        id=agent_id or str(uuidv7()),
        tenant_id=tenant_id,
        name=name,
        description=description,
        role=role,
        icon_type=icon_type,
        icon=icon,
        icon_background=icon_background,
        agent_kind=agent_kind,
        scope=AgentScope.ROSTER,
        source=source,
        app_id=app_id,
        backing_app_id=backing_app_id,
        workflow_id=workflow_id,
        workflow_node_id=workflow_node_id,
        created_by=created_by,
        updated_by=updated_by,
    )
    session.add(agent)
    session.flush()
    return agent


def create_workflow_only_agent_record(
    session: Session,
    *,
    tenant_id: str,
    name: str,
    source: AgentSource,
    description: str = "",
    role: str = "",
    icon_type: AgentIconType | None = None,
    icon: str | None = None,
    icon_background: str | None = None,
    agent_kind: AgentKind = AgentKind.DIFY_AGENT,
    app_id: str | None = None,
    backing_app_id: str | None = None,
    workflow_id: str | None = None,
    workflow_node_id: str | None = None,
    created_by: str | None = None,
    updated_by: str | None = None,
) -> Agent:
    """Persist a non-counted ``WORKFLOW_ONLY`` Agent inside the caller's transaction."""
    agent = Agent(
        id=str(uuidv7()),
        tenant_id=tenant_id,
        name=name,
        description=description,
        role=role,
        icon_type=icon_type,
        icon=icon,
        icon_background=icon_background,
        agent_kind=agent_kind,
        scope=AgentScope.WORKFLOW_ONLY,
        source=source,
        app_id=app_id,
        backing_app_id=backing_app_id,
        workflow_id=workflow_id,
        workflow_node_id=workflow_node_id,
        created_by=created_by,
        updated_by=updated_by,
    )
    session.add(agent)
    session.flush()
    return agent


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
            ordinary_app_scope(tenant_id),
            App.id == app_id,
        )
        .values(status=status, updated_at=App.updated_at)
    )
    return isinstance(result, CursorResult) and bool(result.rowcount)


def set_agent_quota_status(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str,
    status: AgentStatus,
) -> bool:
    """Toggle quota state only on a non-archived Roster Agent. Return True only on transition."""
    if status not in (AgentStatus.ACTIVE, AgentStatus.DISABLED):
        raise ValueError("Quota transitions cannot archive an Agent")
    source = AgentStatus.ACTIVE if status == AgentStatus.DISABLED else AgentStatus.DISABLED
    result = session.execute(
        update(Agent)
        .where(
            roster_scope(tenant_id),
            Agent.id == agent_id,
            Agent.status == source,
        )
        .values(status=status, updated_at=Agent.updated_at)
    )
    return isinstance(result, CursorResult) and bool(result.rowcount)
