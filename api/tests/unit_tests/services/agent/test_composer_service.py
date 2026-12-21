"""Real Composer saves keep binding and frozen graph session policies aligned."""

from uuid import UUID

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from typing_extensions import TypedDict

from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    AgentDebugConversation,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig, WorkflowNodeJobConfig
from models.enums import AppStatus
from models.model import App, AppMode, Conversation
from models.workflow import Workflow
from repositories.workflow_agent_composer_queries import WorkflowComposerRepository, read_workflow_composer_state
from services.agent.app_composer_store import AgentComposerAgentMissingError
from services.agent.composer_service import AgentComposerService
from services.agent.workflow_composer_store import WorkflowComposerTarget, WorkflowComposerTargetKind
from services.entities.agent_entities import ComposerSavePayload
from tests.helpers.unit.model_factories import make_account, make_app, make_workflow


class _ComposerGraph(TypedDict):
    nodes: list[dict[str, object]]
    edges: list[dict[str, object]]


def _create_composer_target(session: Session) -> tuple[Workflow, WorkflowAgentNodeBinding]:
    graph: _ComposerGraph = {
        "nodes": [{"id": "node-1", "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"}}],
        "edges": [],
    }
    workflow = make_workflow(workflow_id="workflow-1", graph=graph)
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Company research",
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        active_config_snapshot_id="snapshot-1",
    )
    snapshot = AgentConfigSnapshot(
        id="snapshot-1", tenant_id="tenant-1", agent_id=agent.id, version=1, config_snapshot=AgentSoulConfig()
    )
    binding = WorkflowAgentNodeBinding(
        id="binding-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id=workflow.id,
        workflow_version="draft",
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id=agent.id,
        current_snapshot_id=snapshot.id,
        node_job_config=WorkflowNodeJobConfig(),
    )
    session.add_all([make_account(), make_app(mode=AppMode.ADVANCED_CHAT), workflow, agent, snapshot, binding])
    session.commit()
    return workflow, binding


def _save_job(repository: WorkflowComposerRepository, node_job: dict[str, object]) -> WorkflowNodeJobConfig:
    """Commit the target's node job and return the persisted session policy."""
    state = repository.save_node_job(
        tenant_id="tenant-1",
        target=WorkflowComposerTarget(WorkflowComposerTargetKind.WORKFLOW, "app-1"),
        node_id="node-1",
        account_id="account-1",
        payload=ComposerSavePayload.model_validate(
            {"variant": "workflow", "save_strategy": "node_job_only", "node_job": node_job}
        ),
    )
    return WorkflowNodeJobConfig.model_validate(state.node_job)


def test_composer_mode_changes_are_persisted_and_never_restore_an_old_generation(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Only changes to the stored mode rotate the generation in both the binding and graph."""
    workflow, binding = _create_composer_target(sqlite_session)
    repository = WorkflowComposerRepository(session_factory=sqlite_session_factory)
    original_graph = workflow.graph_dict
    disabled = _save_job(repository, {"continue_agent_session": False})
    disabled_generation = disabled.session_generation
    sqlite_session.refresh(binding)
    sqlite_session.refresh(workflow)
    assert str(UUID(disabled_generation)) == disabled_generation
    assert binding.node_job_config.continue_agent_session is False
    assert workflow.graph_dict["nodes"][0]["data"]["continue_agent_session"] is False
    assert workflow.graph_dict["nodes"][0]["data"]["agent_session_generation"] == disabled_generation
    assert "continue_agent_session" not in original_graph["nodes"][0]["data"]

    omitted = _save_job(repository, {"workflow_prompt": "Research a different company"})
    assert omitted.continue_agent_session is False
    assert omitted.session_generation == disabled_generation

    enabled = _save_job(repository, {"continue_agent_session": True, "session_generation": disabled_generation})
    assert enabled.continue_agent_session is True
    assert enabled.session_generation not in {"", disabled_generation}
    reloaded = repository.get(
        tenant_id="tenant-1",
        target=WorkflowComposerTarget(WorkflowComposerTargetKind.WORKFLOW, "app-1"),
        node_id="node-1",
        account_id="account-1",
        snapshot_id=None,
    )
    assert WorkflowNodeJobConfig.model_validate(reloaded.node_job) == enabled
    sqlite_session.refresh(workflow)
    assert workflow.graph_dict["nodes"][0]["data"]["agent_session_generation"] == enabled.session_generation


@pytest.mark.parametrize("snapshot_id", [None, "snapshot-1"])
def test_composer_allows_readonly_view_of_disabled_roster_agent_and_blocks_mutations(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], snapshot_id: str | None
) -> None:
    _, binding = _create_composer_target(sqlite_session)
    agent = sqlite_session.get_one(Agent, "agent-1")
    agent.status = AgentStatus.DISABLED
    sqlite_session.commit()

    state = read_workflow_composer_state(
        session=sqlite_session,
        tenant_id="tenant-1",
        app_id="app-1",
        node_id="node-1",
        snapshot_id=snapshot_id,
        account_id="account-1",
    )
    assert state.agent is not None
    assert state.agent.id == agent.id
    assert state.agent.status == AgentStatus.DISABLED.value
    assert state.locked is True
    assert state.debug_conversation_id is None
    assert binding.agent_id == agent.id
    assert binding.current_snapshot_id == "snapshot-1"
    assert sqlite_session.scalar(select(AgentDebugConversation.id)) is None

    repository = WorkflowComposerRepository(session_factory=sqlite_session_factory)
    with pytest.raises(AgentComposerAgentMissingError):
        _save_job(repository, {"workflow_prompt": "Cannot edit disabled roster binding"})
    with pytest.raises(AgentComposerAgentMissingError):
        repository.copy_from_roster(
            tenant_id="tenant-1",
            target=WorkflowComposerTarget(WorkflowComposerTargetKind.WORKFLOW, "app-1"),
            node_id="node-1",
            account_id="account-1",
            source_agent_id=agent.id,
            source_snapshot_id="snapshot-1",
            idempotency_key=None,
        )
    sqlite_session.expire_all()
    refreshed_binding = sqlite_session.get_one(WorkflowAgentNodeBinding, binding.id)
    assert refreshed_binding.agent_id == agent.id
    assert refreshed_binding.current_snapshot_id == "snapshot-1"
    assert sqlite_session.scalar(select(AgentDebugConversation.id)) is None


@pytest.mark.parametrize("snapshot_id", [None, "snapshot-1"])
def test_composer_rejects_disabled_inline_owner_without_replacing_binding(
    sqlite_session: Session, snapshot_id: str | None
) -> None:
    workflow, binding = _create_composer_target(sqlite_session)
    app = sqlite_session.get_one(App, "app-1")
    app.status = AppStatus.DISABLED
    agent = sqlite_session.get_one(Agent, "agent-1")
    agent.scope = AgentScope.WORKFLOW_ONLY
    agent.source = AgentSource.WORKFLOW
    agent.app_id = workflow.app_id
    agent.workflow_id = workflow.id
    agent.workflow_node_id = binding.node_id
    binding.binding_type = WorkflowAgentBindingType.INLINE_AGENT
    sqlite_session.commit()
    with pytest.raises(AgentComposerAgentMissingError):
        read_workflow_composer_state(
            session=sqlite_session,
            tenant_id="tenant-1",
            app_id="app-1",
            node_id="node-1",
            snapshot_id=snapshot_id,
            account_id="account-1",
        )
    assert binding.agent_id == agent.id
    assert binding.current_snapshot_id == "snapshot-1"
    assert sqlite_session.scalar(select(AgentDebugConversation.id)) is None


def test_composer_save_preserves_existing_chat_session_identity(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """A job update with no mode change keeps the legacy default generation."""
    workflow, binding = _create_composer_target(sqlite_session)
    repository = WorkflowComposerRepository(session_factory=sqlite_session_factory)
    state = _save_job(repository, {"workflow_prompt": "Updated task"})
    sqlite_session.refresh(binding)
    sqlite_session.refresh(workflow)
    assert state.continue_agent_session is True
    assert state.session_generation == ""
    assert binding.node_job_config.session_generation == ""
    assert workflow.graph_dict["nodes"][0]["data"]["agent_session_generation"] == ""


def test_inline_build_conversation_is_staged_in_the_composer_transaction(sqlite_session: Session) -> None:
    """Stage the hidden App and account mapping for an editor and let the caller roll back both."""
    workflow, binding = _create_composer_target(sqlite_session)
    agent = sqlite_session.get_one(Agent, "agent-1")
    agent.scope = AgentScope.WORKFLOW_ONLY
    agent.source = AgentSource.WORKFLOW
    agent.app_id = workflow.app_id
    agent.workflow_id = workflow.id
    agent.workflow_node_id = binding.node_id
    binding.binding_type = WorkflowAgentBindingType.INLINE_AGENT
    sqlite_session.commit()

    state = read_workflow_composer_state(session=sqlite_session, tenant_id="tenant-1", app_id="app-1", node_id="node-1")
    assert state.debug_conversation_id is None
    assert agent.backing_app_id is None

    state = read_workflow_composer_state(
        session=sqlite_session, tenant_id="tenant-1", app_id="app-1", node_id="node-1", account_id="account-1"
    )
    backing_app_id = agent.backing_app_id
    assert backing_app_id is not None
    backing_app = sqlite_session.get_one(App, backing_app_id)
    assert backing_app.tenant_id == "tenant-1"
    assert not backing_app.enable_api
    assert not backing_app.enable_site
    mapping = sqlite_session.scalars(select(AgentDebugConversation)).one()
    assert mapping.account_id == "account-1"
    assert mapping.draft_type == AgentConfigDraftType.DEBUG_BUILD
    assert mapping.app_id == backing_app_id
    conversation_id = mapping.conversation_id
    assert conversation_id == state.debug_conversation_id
    assert sqlite_session.get_one(Conversation, conversation_id).from_account_id == "account-1"

    sqlite_session.rollback()
    assert sqlite_session.get(App, backing_app_id) is None
    assert sqlite_session.get(Conversation, conversation_id) is None
    assert sqlite_session.scalar(select(AgentDebugConversation.id)) is None
    assert agent.backing_app_id is None


def test_roster_bound_node_does_not_create_an_inline_build_conversation(sqlite_session: Session) -> None:
    """An editor viewing a roster-bound node gets no inline conversation and creates no mapping."""
    _create_composer_target(sqlite_session)
    state = read_workflow_composer_state(
        session=sqlite_session, tenant_id="tenant-1", app_id="app-1", node_id="node-1", account_id="account-1"
    )
    assert state.debug_conversation_id is None
    assert sqlite_session.scalar(select(AgentDebugConversation.id)) is None


def test_get_or_create_normal_agent_draft_rebases_stale_workflow_only_draft(sqlite_session: Session) -> None:
    session = sqlite_session
    agent = Agent(
        id="inline-agent-1",
        tenant_id="tenant-1",
        name="Inline",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="inline-version-2",
        created_by="account-1",
        updated_by="account-2",
    )
    draft = AgentConfigDraft(
        id="draft-1",
        tenant_id="tenant-1",
        agent_id=agent.id,
        draft_type=AgentConfigDraftType.DRAFT,
        account_id=None,
        draft_owner_key="",
        base_snapshot_id="inline-version-1",
        home_snapshot_id="home-inline-1",
        config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "old"}}),
    )
    active_snapshot = AgentConfigSnapshot(
        id="inline-version-2",
        tenant_id="tenant-1",
        agent_id=agent.id,
        version=2,
        home_snapshot_id="home-inline-2",
        config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "new"}}),
    )
    session.add_all([agent, draft, active_snapshot])
    session.commit()

    resolved = AgentComposerService.get_or_create_normal_agent_draft(
        session=session,
        tenant_id="tenant-1",
        agent=agent,
        created_by="account-2",
    )

    assert resolved is draft
    assert resolved.id == "draft-1"
    assert resolved.base_snapshot_id == "inline-version-2"
    assert resolved.home_snapshot_id == "home-inline-2"
    assert resolved.config_snapshot_dict == active_snapshot.config_snapshot_dict
    assert resolved.updated_by == "account-2"


def test_get_or_create_normal_agent_draft_keeps_roster_draft_edits(sqlite_session: Session) -> None:
    session = sqlite_session
    agent = Agent(
        id="roster-agent-1",
        tenant_id="tenant-1",
        name="Roster",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="version-2",
    )
    draft = AgentConfigDraft(
        id="draft-1",
        tenant_id="tenant-1",
        agent_id=agent.id,
        draft_type=AgentConfigDraftType.DRAFT,
        account_id=None,
        draft_owner_key="",
        base_snapshot_id="version-1",
        config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "local edit"}}),
    )
    session.add_all([agent, draft])
    session.commit()

    resolved = AgentComposerService.get_or_create_normal_agent_draft(
        session=session,
        tenant_id="tenant-1",
        agent=agent,
        created_by="account-1",
    )

    assert resolved is draft
    assert resolved.base_snapshot_id == "version-1"
    assert resolved.config_snapshot_dict["prompt"]["system_prompt"] == "local edit"
