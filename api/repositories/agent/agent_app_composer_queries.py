"""Read and project Agent Composer configuration in an existing transaction."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from libs.helper import to_timestamp
from libs.uuid_utils import canonical_uuid_strings
from models.agent import (
    APP_BACKED_AGENT_SOURCES,
    Agent,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
)
from models.dataset import Dataset
from repositories.agent.agent_drafts import find_agent_snapshot
from repositories.agent.agent_roster_queries import find_agent_draft, project_agent_draft_summary
from repositories.agent.composer_candidate_repository import agent_composer_scope, read_composer_revision
from repositories.agent.console_visibility import find_console_agent
from repositories.app.availability import agent_quota_disabled
from services.agent.app_composer_store import (
    AgentComposerAgentMissingError,
    AgentComposerDatasetLabel,
    AgentComposerIdentity,
    AgentComposerSnapshot,
    AgentComposerSnapshotMissingError,
    AgentComposerState,
    AgentPublicationSource,
)
from services.entities.agent_entities import ComposerSaveStrategy


def read_composer_dataset_labels(
    session: Session, *, tenant_id: str, dataset_ids: list[str]
) -> dict[str, AgentComposerDatasetLabel]:
    """Read labels for valid dataset IDs in the admitted tenant without loading ORM entities."""
    ids = canonical_uuid_strings(dataset_ids)
    if not ids:
        return {}
    rows = session.execute(
        select(Dataset.id, Dataset.name, Dataset.description).where(Dataset.tenant_id == tenant_id, Dataset.id.in_(ids))
    )
    return {dataset_id: AgentComposerDatasetLabel(name, description) for dataset_id, name, description in rows}


def require_composer_agent(session: Session, *, tenant_id: str, agent_id: str) -> Agent:
    """Find the requested tenant's Agent, including workflow-only and archived Agents."""
    agent = find_console_agent(session, tenant_id=tenant_id, agent_id=agent_id, include_archived=True)
    if agent is None:
        raise AgentComposerAgentMissingError
    return agent


def find_composer_agent(
    session: Session,
    *,
    tenant_id: str,
    agent_id: str | None,
    agent_kind: AgentKind | None = None,
    for_update: bool = False,
    allow_disabled: bool = False,
) -> Agent | None:
    """Return None only for an absent binding. A disabled owner must not be replaced.

    Native Composer mutations pass a kind to exclude external Agents.
    Read-only inspection of an existing Workflow Roster Agent binding may pass
    ``allow_disabled=True`` so editors can display its disabled state and pinned
    snapshot without permitting mutations.
    Before a write the caller may lock and refresh the Agent without flushing
    pending changes. The caller owns the session and its transaction.
    """
    if not agent_id:
        return None
    stmt = select(Agent, agent_quota_disabled()).where(Agent.tenant_id == tenant_id, Agent.id == agent_id)
    if agent_kind is not None:
        stmt = stmt.where(Agent.agent_kind == agent_kind)
    if for_update:
        stmt = stmt.with_for_update().execution_options(populate_existing=True, autoflush=False)
    row = session.execute(stmt.limit(1)).one_or_none()
    if row is None:
        return None
    agent, disabled = row
    if disabled and not allow_disabled:
        raise AgentComposerAgentMissingError
    return agent


def require_native_composer_agent(
    *, session: Session, tenant_id: str, agent_id: str | None, for_update: bool = False
) -> Agent:
    """Require the bound Dify Agent in the same tenant and lock it when staging a Soul change."""
    agent = find_composer_agent(
        session,
        tenant_id=tenant_id,
        agent_id=agent_id,
        agent_kind=AgentKind.DIFY_AGENT,
        for_update=for_update,
    )
    if agent is None:
        raise AgentComposerAgentMissingError
    return agent


def composer_identity(agent: Agent) -> AgentComposerIdentity:
    """Detach identity fields shared by Agent and workflow Composer responses."""
    return AgentComposerIdentity(
        id=agent.id,
        name=agent.name,
        description=agent.description,
        role=agent.role,
        icon_type=agent.icon_type,
        icon=agent.icon,
        icon_background=agent.icon_background,
        scope=agent.scope.value,
        source=agent.source.value,
        status=agent.status.value,
        app_id=agent.app_id,
        backing_app_id=agent.backing_app_id or agent.app_id,
        hidden_app_backed=bool(agent.scope == AgentScope.WORKFLOW_ONLY and agent.backing_app_id),
        active_config_snapshot_id=agent.active_config_snapshot_id,
    )


def composer_snapshot(version: AgentConfigSnapshot | None) -> AgentComposerSnapshot | None:
    """Detach snapshot audit metadata using the Composer's historical version numbering."""
    if version is None:
        return None
    return AgentComposerSnapshot(
        id=version.id,
        version=version.version,
        version_note=version.version_note,
        created_by=version.created_by,
        created_at=to_timestamp(version.created_at),
    )


def read_composer_state(session: Session, *, agent: Agent, published_only: bool = False) -> AgentComposerState:
    """Read the effective Soul while preserving metadata of a stale workflow-only draft."""
    draft = (
        None
        if published_only
        else find_agent_draft(
            session,
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            draft_type=AgentConfigDraftType.DRAFT,
            account_id=None,
        )
    )
    version = find_agent_snapshot(
        session=session, tenant_id=agent.tenant_id, agent_id=agent.id, version_id=agent.active_config_snapshot_id
    )
    if draft is None or (
        agent.scope == AgentScope.WORKFLOW_ONLY
        and agent.active_config_snapshot_id
        and draft.base_snapshot_id != agent.active_config_snapshot_id
    ):
        if version is None:
            raise AgentComposerSnapshotMissingError
        soul = version.config_snapshot_dict
    else:
        soul = draft.config_snapshot_dict
    identity = composer_identity(agent)
    return AgentComposerState(
        agent=identity,
        active_config_snapshot=composer_snapshot(version),
        active_config_is_published=published_only
        or bool(agent.active_config_snapshot_id and agent.active_config_is_published),
        draft=project_agent_draft_summary(draft) if draft else None,
        agent_soul=soul,
        save_options=() if published_only else (ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION,),
        app_id=identity.app_id,
        backing_app_id=identity.backing_app_id,
        hidden_app_backed=identity.hidden_app_backed,
        chat_endpoint=f"/console/api/agent/{agent.id}/chat-messages",
        config_revision=read_composer_revision(
            session, tenant_id=agent.tenant_id, scope=agent_composer_scope(agent.id)
        ),
    )


def publication_source(session: Session, *, agent: Agent, for_update: bool) -> AgentPublicationSource:
    """Capture the shared draft, active snapshot and Home identity used for publication."""
    if agent.scope != AgentScope.ROSTER or agent.source not in APP_BACKED_AGENT_SOURCES:
        raise AgentComposerAgentMissingError
    app_id = agent.backing_app_id or agent.app_id
    draft = find_agent_draft(
        session,
        tenant_id=agent.tenant_id,
        agent_id=agent.id,
        draft_type=AgentConfigDraftType.DRAFT,
        account_id=None,
        for_update=for_update,
    )
    if draft is not None:
        return AgentPublicationSource(
            app_id, draft.id, agent.active_config_snapshot_id, draft.home_snapshot_id, draft.config_snapshot_dict
        )
    version = find_agent_snapshot(
        session=session, tenant_id=agent.tenant_id, agent_id=agent.id, version_id=agent.active_config_snapshot_id
    )
    if version is None:
        raise AgentComposerSnapshotMissingError
    return AgentPublicationSource(app_id, None, version.id, version.home_snapshot_id, version.config_snapshot_dict)
