"""Session-scoped queries shared by Agent App persistence and legacy callers."""

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from core.agent.publish_visibility import agent_has_workflow_callable_active_snapshot
from models.agent import (
    APP_BACKED_AGENT_SOURCES,
    Agent,
    AgentConfigDraft,
    AgentConfigVersionKind,
    AgentDebugConversation,
    AgentScope,
    AgentStatus,
    AgentWorkspaceBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.enums import AppStatus
from models.model import App, AppMode
from repositories.agent.agent_drafts import find_agent_snapshot
from repositories.agent.agent_roster_queries import find_agent_draft
from repositories.agent.console_visibility import read_console_agent_pair, read_console_agent_projection


def app_backed_agent_filter(tenant_id: str) -> ColumnElement[bool]:
    """Restrict a query to non-archived roster Agents from app-backed sources in this workspace."""
    return and_(
        Agent.tenant_id == tenant_id,
        Agent.scope == AgentScope.ROSTER,
        Agent.source.in_(APP_BACKED_AGENT_SOURCES),
        Agent.status != AgentStatus.ARCHIVED,
    )


def roster_agent_app_statement(*, tenant_id: str, agent_id: str) -> Select[tuple[Agent, App]]:
    """Select the requested roster Agent and its normal public App in the same tenant.

    This identity query includes disabled Agents for deletion and export.
    Use the public App id here even when the Agent has a separate runtime App.
    Callers that only need an id can narrow the projection before execution.
    """
    return (
        select(Agent, App)
        .join_from(App, Agent, (App.id == Agent.app_id) & (App.tenant_id == Agent.tenant_id))
        .where(
            app_backed_agent_filter(tenant_id),
            Agent.id == agent_id,
            App.mode == AppMode.AGENT,
            App.status == AppStatus.NORMAL,
        )
    )


def find_roster_agent_app_id(
    session: Session, *, tenant_id: str, agent_id: str, include_disabled: bool = False
) -> str | None:
    """Resolve a public App id without provisioning. Only identity lookups may include disabled owners."""
    stmt = roster_agent_app_statement(tenant_id=tenant_id, agent_id=agent_id).with_only_columns(App.id)
    return read_console_agent_projection(
        session, stmt, tenant_id=tenant_id, agent_id=agent_id, include_disabled=include_disabled
    )


def get_roster_agent_app(
    session: Session, *, tenant_id: str, agent_id: str, include_disabled: bool = False, for_update: bool = False
) -> tuple[Agent, App] | None:
    """Read a tenant's Agent and public App, locking both for updates. Only deletion admits disabled owners."""
    stmt = roster_agent_app_statement(tenant_id=tenant_id, agent_id=agent_id)
    if for_update:
        stmt = stmt.with_for_update()
    if include_disabled:
        row = session.execute(stmt).one_or_none()
        return (row[0], row[1]) if row is not None else None
    return read_console_agent_pair(session, stmt)


def find_roster_package_source(
    session: Session, *, tenant_id: str, agent_id: str, app_id: str | None = None, include_disabled: bool = False
) -> tuple[Agent, App] | None:
    """Require matching public and runtime ownership. Only authorized downloads may include disabled Agents."""
    stmt = roster_agent_app_statement(tenant_id=tenant_id, agent_id=agent_id).where(
        or_(Agent.backing_app_id == Agent.app_id, Agent.backing_app_id.is_(None))
    )
    if app_id is not None:
        stmt = stmt.where(App.id == app_id)
    if not include_disabled:
        stmt = stmt.where(Agent.status == AgentStatus.ACTIVE)
    row = session.execute(stmt).one_or_none()
    return (row[0], row[1]) if row is not None else None


def get_app_backing_agent(session: Session, *, tenant_id: str, app_id: str) -> Agent | None:
    """Read the tenant's non-archived roster Agent backing an App, or return None.

    The caller owns the session and supplies the App id.
    """
    stmt = select(Agent).where(app_backed_agent_filter(tenant_id), Agent.app_id == app_id)
    return session.scalar(stmt.limit(1))


def find_app_roster_agent(session: Session, app: App) -> Agent | None:
    """Read the non-archived roster identity of an admitted Agent App, skipping other App modes."""
    if app.mode != AppMode.AGENT:
        return None
    return get_app_backing_agent(session, tenant_id=app.tenant_id, app_id=app.id)


def is_agent_app_access_ready(session: Session, app: App) -> bool:
    """Require a publish-visible active snapshot only for Agent Apps."""
    if app.mode != AppMode.AGENT:
        return True
    agent = get_app_backing_agent(session, tenant_id=app.tenant_id, app_id=app.id)
    return (
        agent is not None
        and agent.status == AgentStatus.ACTIVE
        and agent_has_workflow_callable_active_snapshot(session=session, agent=agent)
    )


class AgentRuntimeSnapshotUnavailableError(Exception):
    """An App's backing Agent has no active snapshot in its owner scope."""


def find_agent_debug_draft_soul(
    session: Session, *, tenant_id: str, app_id: str, conversation_id: str, account_id: str
) -> AgentSoulConfig | None:
    """Read the shared or personal draft Soul for a matching debug conversation.

    The caller owns the session. Normal debug reads use the shared draft;
    Build reads use the account's draft. A missing mapping or draft returns None.
    """
    debug_conversation = session.scalar(
        select(AgentDebugConversation)
        .where(
            AgentDebugConversation.tenant_id == tenant_id,
            AgentDebugConversation.app_id == app_id,
            AgentDebugConversation.account_id == account_id,
            AgentDebugConversation.conversation_id == conversation_id,
        )
        .limit(1)
    )
    if debug_conversation is None:
        return None

    draft = find_agent_draft(
        session,
        tenant_id=tenant_id,
        agent_id=debug_conversation.agent_id,
        draft_type=debug_conversation.draft_type,
        account_id=account_id,
    )
    return AgentSoulConfig.model_validate(draft.config_snapshot_dict) if draft is not None else None


def find_agent_binding_soul(
    session: Session, *, tenant_id: str, app_id: str, binding_id: str
) -> AgentSoulConfig | None:
    """Return the recorded generation for a scoped binding, including a retired binding."""
    binding = session.scalar(
        select(AgentWorkspaceBinding)
        .where(
            AgentWorkspaceBinding.id == binding_id,
            AgentWorkspaceBinding.tenant_id == tenant_id,
            AgentWorkspaceBinding.app_id == app_id,
        )
        .limit(1)
    )
    if binding is None:
        return None

    if binding.agent_config_version_kind == AgentConfigVersionKind.SNAPSHOT:
        snapshot = find_agent_snapshot(
            session=session,
            tenant_id=tenant_id,
            agent_id=binding.agent_id,
            version_id=binding.agent_config_version_id,
        )
        return AgentSoulConfig.model_validate(snapshot.config_snapshot_dict) if snapshot is not None else None

    draft = session.scalar(
        select(AgentConfigDraft)
        .where(
            AgentConfigDraft.id == binding.agent_config_version_id,
            AgentConfigDraft.tenant_id == tenant_id,
            AgentConfigDraft.agent_id == binding.agent_id,
        )
        .limit(1)
    )
    return AgentSoulConfig.model_validate(draft.config_snapshot_dict) if draft is not None else None


def find_published_agent_soul(session: Session, *, tenant_id: str, app_id: str) -> AgentSoulConfig | None:
    """Return a backing Agent's active Soul, or None if there is no eligible backing Agent.

    Raise AgentRuntimeSnapshotUnavailableError if a backing Agent's active version is missing.
    """
    agent = get_app_backing_agent(session, tenant_id=tenant_id, app_id=app_id)
    if agent is None:
        return None
    snapshot = find_agent_snapshot(
        session=session,
        tenant_id=tenant_id,
        agent_id=agent.id,
        version_id=agent.active_config_snapshot_id,
    )
    if snapshot is None:
        raise AgentRuntimeSnapshotUnavailableError
    return AgentSoulConfig.model_validate(snapshot.config_snapshot_dict)
