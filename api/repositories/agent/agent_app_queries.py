"""Session-scoped queries shared by Agent App persistence and legacy callers."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from models.agent import (
    APP_BACKED_AGENT_SOURCES,
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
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


def get_app_backing_agent(session: Session, *, tenant_id: str, app_id: str) -> Agent | None:
    """Return the tenant's active roster Agent backing an App, or None without writing."""
    return session.scalar(
        select(Agent).where(
            Agent.tenant_id == tenant_id,
            Agent.app_id == app_id,
            Agent.scope == AgentScope.ROSTER,
            Agent.source.in_(APP_BACKED_AGENT_SOURCES),
            Agent.status == AgentStatus.ACTIVE,
        )
    )


def get_roster_agent_app(session: Session, *, tenant_id: str, agent_id: str) -> App | None:
    """Return the normal Agent App for an active app-backed roster Agent, or None.

    Both records must belong to the given tenant. The caller owns the Session
    and its transaction; this query never creates or changes either record.
    """
    agent = session.scalar(
        select(Agent)
        .where(
            Agent.tenant_id == tenant_id,
            Agent.id == agent_id,
            Agent.scope == AgentScope.ROSTER,
            Agent.source.in_(APP_BACKED_AGENT_SOURCES),
            Agent.app_id.is_not(None),
            Agent.status == AgentStatus.ACTIVE,
        )
        .limit(1)
    )
    if agent is None or agent.app_id is None:
        return None
    return session.scalar(
        select(App)
        .where(
            App.tenant_id == tenant_id,
            App.id == agent.app_id,
            App.mode == AppMode.AGENT,
            App.status == AppStatus.NORMAL,
        )
        .limit(1)
    )


class AgentRuntimeSnapshotUnavailableError(Exception):
    """An App's backing Agent has no active snapshot in its owner scope."""


def find_agent_debug_draft_soul(
    session: Session, *, tenant_id: str, app_id: str, conversation_id: str, account_id: str
) -> AgentSoulConfig | None:
    """Return the editor's current Soul, or None if the scoped mapping or draft is absent."""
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

    draft_stmt = select(AgentConfigDraft).where(
        AgentConfigDraft.tenant_id == tenant_id,
        AgentConfigDraft.agent_id == debug_conversation.agent_id,
        AgentConfigDraft.draft_type == debug_conversation.draft_type,
    )
    # Build drafts are personal. A normal debug conversation uses the shared draft.
    if debug_conversation.draft_type == AgentConfigDraftType.DEBUG_BUILD:
        draft_stmt = draft_stmt.where(AgentConfigDraft.account_id == account_id)
    draft = session.scalar(draft_stmt.order_by(AgentConfigDraft.updated_at.desc()).limit(1))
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
