"""Session-scoped queries shared by Agent App persistence and legacy callers."""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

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
from repositories.agent.console_visibility import resolve_console_agent


def find_roster_package_source(
    session: Session, *, tenant_id: str, agent_id: str, app_id: str | None = None, include_disabled: bool = False
) -> tuple[Agent, App] | None:
    """Load the tenant's non-archived app-backed roster Agent and matching normal App for export.

    A distinct backing App identifies an incompatible package source. Return
    None for an unavailable source. The caller owns the loaded rows and session.
    """
    stmt = (
        select(Agent, App)
        .join(App, (App.id == Agent.app_id) & (App.tenant_id == Agent.tenant_id))
        .where(
            Agent.id == agent_id,
            Agent.tenant_id == tenant_id,
            Agent.scope == AgentScope.ROSTER,
            Agent.source.in_(APP_BACKED_AGENT_SOURCES),
            Agent.status != AgentStatus.ARCHIVED if include_disabled else Agent.status == AgentStatus.ACTIVE,
            or_(Agent.backing_app_id == Agent.app_id, Agent.backing_app_id.is_(None)),
            App.mode == AppMode.AGENT,
            App.status == AppStatus.NORMAL,
        )
        .limit(1)
    )
    if app_id is not None:
        stmt = stmt.where(App.id == app_id)
    row = session.execute(stmt).one_or_none()
    return (row[0], row[1]) if row is not None else None


def get_app_backing_agent(
    session: Session, *, tenant_id: str, app_id: str, prefer_latest: bool = False
) -> Agent | None:
    """Read the tenant's non-archived roster Agent backing an App, or return None.

    The legacy App Composer selects the newest created row when several
    eligible Agents share the App ID. Its callers request that ordering.
    """
    stmt = select(Agent).where(
        Agent.tenant_id == tenant_id,
        Agent.app_id == app_id,
        Agent.scope == AgentScope.ROSTER,
        Agent.source.in_(APP_BACKED_AGENT_SOURCES),
        Agent.status != AgentStatus.ARCHIVED,
    )
    if prefer_latest:
        stmt = stmt.order_by(Agent.created_at.desc()).limit(1)
    return session.scalar(stmt)


def get_roster_agent_app(
    session: Session, *, tenant_id: str, agent_id: str, include_disabled: bool = False
) -> App | None:
    """Return an active app-backed Roster Agent's normal App; deletion may include a disabled owner.

    Both records must belong to the given tenant. The caller owns the Session
    and its transaction; this query never creates or changes either record.
    """
    stmt = (
        select(App)
        .join(Agent, (Agent.app_id == App.id) & (Agent.tenant_id == App.tenant_id))
        .where(
            Agent.tenant_id == tenant_id,
            Agent.id == agent_id,
            Agent.scope == AgentScope.ROSTER,
            Agent.source.in_(APP_BACKED_AGENT_SOURCES),
            Agent.status != AgentStatus.ARCHIVED,
            App.mode == AppMode.AGENT,
            App.status == AppStatus.NORMAL,
        )
        .limit(1)
    )
    return session.scalar(stmt) if include_disabled else resolve_console_agent(session, stmt)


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
