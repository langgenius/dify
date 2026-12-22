"""What a save of an edited Agent folder replaces, read in the caller's transaction."""

import json

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from libs.helper import generate_text_hash
from models.agent import Agent, AgentConfigDraft, AgentConfigDraftType
from models.model import App
from repositories.agent.agent_drafts import find_agent_snapshot
from repositories.agent.agent_roster_queries import find_roster_package_draft
from repositories.agent.agent_skill_bindings import read_workspace_skill_sources
from services.agent.config_assets_store import WorkspaceSkillSelection


def agent_editing_token(session: Session, *, agent: Agent, app: App) -> str:
    """Changes when anything a save of the Agent's folder writes over or keeps changes: the draft with its hidden
    values, the versions it stands on, the name, description and icon, and the shared skills."""
    draft = find_roster_package_draft(session, tenant_id=agent.tenant_id, agent_id=agent.id)
    configuration = draft or find_agent_snapshot(
        session=session, tenant_id=agent.tenant_id, agent_id=agent.id, version_id=agent.active_config_snapshot_id
    )
    shared_skills = read_workspace_skill_sources(
        session,
        WorkspaceSkillSelection(
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            include_draft=draft is not None,
            config_snapshot_id=agent.active_config_snapshot_id,
        ),
    )
    state = [
        [draft.id, draft.base_snapshot_id] if draft is not None else None,
        agent.active_config_snapshot_id,
        [configuration.home_snapshot_id, configuration.config_snapshot_dict] if configuration is not None else None,
        [[owner.name, owner.description, owner.icon_type, owner.icon, owner.icon_background] for owner in (agent, app)],
        app.use_icon_as_answer_icon,
        [[skill.skill_id, skill.version_id, skill.priority] for skill in shared_skills],
    ]
    return generate_text_hash(json.dumps(state, sort_keys=True, default=str))


def has_build_copy(session: Session, *, agent: Agent) -> bool:
    """Whether anyone has a private Build copy of the Agent, which replaces the draft when it is applied."""
    copies = exists().where(
        AgentConfigDraft.tenant_id == agent.tenant_id,
        AgentConfigDraft.agent_id == agent.id,
        AgentConfigDraft.draft_type == AgentConfigDraftType.DEBUG_BUILD,
    )
    return bool(session.scalar(select(copies)))


def is_roster_name_taken(session: Session, *, agent: Agent, name: str) -> bool:
    """Whether another active standalone Agent of the workspace has ``name``, as the unique constraint sees it."""
    others = exists().where(Agent.tenant_id == agent.tenant_id, Agent.id != agent.id, Agent.roster_unique_name == name)
    return bool(session.scalar(select(others)))
