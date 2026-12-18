"""Authoritative Cloud Apps quota usage, locking, status updates, and entity creation."""

from collections.abc import Sequence
from uuid import uuid4

from sqlalchemy import ColumnElement, and_, func, literal, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.orm.exc import StaleDataError

from domain.app_quota import AppQuotaAllowance, ResourceKind
from libs.uuid_utils import uuidv7
from models.account import Account, Tenant
from models.agent import (
    Agent,
    AgentIconType,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
)
from models.enums import AppStatus, TagType
from models.model import App, AppMode, IconType
from repositories.tag_repository import TagRepository
from services.app_retention_adjustment_service import AppRetentionCandidateMetadata, AppRetentionCandidateTag
from services.errors.base import NoPermissionError

APP_QUOTA_EXCEEDED_MESSAGE = "The number of apps has reached the limit of your subscription."


def count_app_quota_resources(session: Session, *, tenant_id: str) -> int:
    """Add ordinary App and non-archived Roster Agent counts in one consistent query."""
    app_count = (
        select(func.count())
        .select_from(App)
        .where(
            App.tenant_id == tenant_id,
            App.is_universal.is_(False),
            App.mode != AppMode.AGENT,
            App.status.in_((AppStatus.NORMAL, AppStatus.DISABLED)),
        )
        .scalar_subquery()
    )
    roster_agent_count = (
        select(func.count())
        .select_from(Agent)
        .where(
            Agent.tenant_id == tenant_id,
            Agent.scope == AgentScope.ROSTER,
            Agent.agent_kind == AgentKind.DIFY_AGENT,
            Agent.status.in_((AgentStatus.ACTIVE, AgentStatus.DISABLED)),
        )
        .scalar_subquery()
    )
    count = session.scalar(select(app_count + roster_agent_count))
    return int(count or 0)


def lock_tenant_app_quota(session: Session, *, tenant_id: str) -> None:
    """Lock before reading the target or usage. Admission, deletion and plan changes serialize until commit."""
    bind = session.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLite ignores SELECT ... FOR UPDATE; a no-op write acquires its write lock
        # before reading the additive counts so concurrent writers serialize instead of deadlocking.
        session.execute(update(Tenant).where(Tenant.id == tenant_id).values(id=Tenant.id, updated_at=Tenant.updated_at))
        return
    session.scalar(select(Tenant.id).where(Tenant.id == tenant_id).with_for_update())


def _ordinary_app(tenant_id: str) -> ColumnElement[bool]:
    """Scope a quota query to ordinary Apps, including legacy agent-chat but never runtime Apps."""
    return and_(App.tenant_id == tenant_id, App.is_universal.is_(False), App.mode != AppMode.AGENT)


def releases_available_slot(app: App, backing_agent: Agent | None) -> bool:
    """Before deletion, check the current slot owner. A runtime App never releases a second slot."""
    if app.mode != AppMode.AGENT:
        return not app.is_universal and app.status == AppStatus.NORMAL
    return (
        backing_agent is not None
        and backing_agent.scope == AgentScope.ROSTER
        and backing_agent.agent_kind == AgentKind.DIFY_AGENT
        and backing_agent.status == AgentStatus.ACTIVE
    )


def backfill_deleted_app_slot(session: Session, *, tenant_id: str) -> None:
    """After staging one available deletion under the tenant lock, restore at most one disabled resource.

    Transferring an existing slot cannot increase availability. Plan reconciliation
    owns limit changes; a lost status transition must roll back the deletion too.
    """
    session.flush()
    apps = select(
        literal(ResourceKind.APP.value).label("kind"), App.id, App.last_run_at, App.updated_at, App.created_at
    ).where(_ordinary_app(tenant_id), App.status == AppStatus.DISABLED)
    agents = select(
        literal(ResourceKind.ROSTER_AGENT.value), Agent.id, Agent.last_run_at, Agent.updated_at, Agent.created_at
    ).where(
        Agent.tenant_id == tenant_id,
        Agent.scope == AgentScope.ROSTER,
        Agent.agent_kind == AgentKind.DIFY_AGENT,
        Agent.status == AgentStatus.DISABLED,
    )
    pool = apps.union_all(agents).subquery()
    candidate = session.execute(
        select(pool.c.kind, pool.c.id)
        .order_by(
            pool.c.last_run_at.is_(None),
            pool.c.last_run_at.desc(),
            pool.c.updated_at.desc(),
            pool.c.created_at.desc(),
            pool.c.id,
            pool.c.kind,
        )
        .limit(1)
    ).first()
    if candidate is None:
        return

    kind, resource_id = candidate
    if kind == ResourceKind.APP:
        restored = set_app_quota_status(session, tenant_id=tenant_id, app_id=resource_id, status=AppStatus.NORMAL)
    else:
        restored = set_agent_quota_status(session, tenant_id=tenant_id, agent_id=resource_id, status=AgentStatus.ACTIVE)
    if not restored:
        raise StaleDataError("The disabled resource changed during App quota backfill")


def admit_app_quota_growth(
    session: Session,
    *,
    tenant_id: str,
    quota: AppQuotaAllowance,
    added_slots: int = 1,
) -> None:
    """Lock the tenant and reject positive growth that would exceed ``quota.limit``.

    Zero-growth operations, non-Cloud deployments, and unlimited plans (``quota.limit is None``)
    pass without acquiring the tenant lock.
    """
    if added_slots <= 0 or quota.limit is None:
        return
    lock_tenant_app_quota(session, tenant_id=tenant_id)
    current_usage = count_app_quota_resources(session, tenant_id=tenant_id)
    if current_usage + added_slots > quota.limit:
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
    if agent_kind != AgentKind.EXTERNAL_A2A:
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
    """Change only an ordinary App's quota status. A missing row or stale source status returns False."""
    source = AppStatus.DISABLED if status == AppStatus.NORMAL else AppStatus.NORMAL
    result = session.execute(
        update(App)
        .where(_ordinary_app(tenant_id), App.id == app_id, App.status == source)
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
    """Toggle quota state only on a non-archived native Roster Agent. Return True only on transition."""
    if status not in (AgentStatus.ACTIVE, AgentStatus.DISABLED):
        raise ValueError("Quota transitions cannot archive an Agent")
    source = AgentStatus.ACTIVE if status == AgentStatus.DISABLED else AgentStatus.DISABLED
    result = session.execute(
        update(Agent)
        .where(
            Agent.tenant_id == tenant_id,
            Agent.id == agent_id,
            Agent.scope == AgentScope.ROSTER,
            Agent.agent_kind == AgentKind.DIFY_AGENT,
            Agent.status == source,
        )
        .values(status=status, updated_at=Agent.updated_at)
    )
    return isinstance(result, CursorResult) and bool(result.rowcount)


def load_app_retention_candidate_metadata(
    session_factory: sessionmaker[Session],
    *,
    tenant_id: str,
    app_ids: Sequence[str],
    agent_ids: Sequence[str],
) -> dict[tuple[str, str], AppRetentionCandidateMetadata]:
    """Batch-load Dify display and filter metadata for Billing-ordered App and Roster Agent candidate IDs."""
    if not app_ids and not agent_ids:
        return {}

    metadata: dict[tuple[str, str], AppRetentionCandidateMetadata] = {}
    with session_factory() as session:
        apps = (
            list(session.scalars(select(App).where(_ordinary_app(tenant_id), App.id.in_(tuple(app_ids)))).all())
            if app_ids
            else []
        )
        agents = (
            list(
                session.scalars(
                    select(Agent).where(
                        Agent.tenant_id == tenant_id,
                        Agent.scope == AgentScope.ROSTER,
                        Agent.agent_kind == AgentKind.DIFY_AGENT,
                        Agent.id.in_(tuple(agent_ids)),
                    )
                ).all()
            )
            if agent_ids
            else []
        )

        loaded_app_ids = [str(app.id) for app in apps]
        loaded_agent_ids = [str(agent.id) for agent in agents]
        app_tags_by_id = TagRepository.load_tags_for_targets(
            session,
            tenant_id=tenant_id,
            tag_type=TagType.APP.value,
            target_ids=loaded_app_ids,
        )
        agent_tags_by_id = TagRepository.load_tags_for_targets(
            session,
            tenant_id=tenant_id,
            tag_type=TagType.AGENT.value,
            target_ids=loaded_agent_ids,
        )

        creator_ids = tuple(
            {
                str(created_by)
                for created_by in (*(app.created_by for app in apps), *(agent.created_by for agent in agents))
                if created_by is not None
            }
        )
        author_names_by_id: dict[str, str | None] = (
            {
                str(account_id): name
                for account_id, name in session.execute(
                    select(Account.id, Account.name).where(Account.id.in_(creator_ids))
                ).all()
            }
            if creator_ids
            else {}
        )

        for app in apps:
            app_id = str(app.id)
            created_by = str(app.created_by) if app.created_by is not None else None
            metadata[(ResourceKind.APP.value, app_id)] = AppRetentionCandidateMetadata(
                name=app.name,
                mode=str(app.mode),
                icon_type=str(app.icon_type) if app.icon_type is not None else None,
                icon=app.icon,
                icon_background=app.icon_background,
                last_run_at=app.last_run_at,
                updated_at=app.updated_at,
                created_at=app.created_at,
                created_by=created_by,
                author_name=author_names_by_id.get(created_by) if created_by is not None else None,
                tags=tuple(
                    AppRetentionCandidateTag(id=tag["id"], name=tag["name"], type=tag["type"])
                    for tag in app_tags_by_id.get(app_id, ())
                ),
            )
        for agent in agents:
            agent_id = str(agent.id)
            created_by = str(agent.created_by) if agent.created_by is not None else None
            metadata[(ResourceKind.ROSTER_AGENT.value, agent_id)] = AppRetentionCandidateMetadata(
                name=agent.name,
                mode="agent",
                icon_type=str(agent.icon_type) if agent.icon_type is not None else None,
                icon=agent.icon,
                icon_background=agent.icon_background,
                last_run_at=agent.last_run_at,
                updated_at=agent.updated_at,
                created_at=agent.created_at,
                created_by=created_by,
                author_name=author_names_by_id.get(created_by) if created_by is not None else None,
                tags=tuple(
                    AppRetentionCandidateTag(id=tag["id"], name=tag["name"], type=tag["type"])
                    for tag in agent_tags_by_id.get(agent_id, ())
                ),
            )
    return metadata
