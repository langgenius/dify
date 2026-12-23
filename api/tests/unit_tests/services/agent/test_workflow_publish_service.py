import json
from datetime import datetime
from unittest.mock import ANY, Mock
from uuid import UUID

import pytest
from pytest_mock import MockerFixture
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session

from core.workflow.nodes.agent_v2.validators import WorkflowAgentNodeValidationError
from enums.creator import CreatorUserRole
from extensions.storage.storage_type import StorageType
from models.agent import (
    Agent,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentKind,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import (
    AgentSoulConfig,
    DeclaredArrayItem,
    DeclaredOutputChildConfig,
    DeclaredOutputConfig,
    DeclaredOutputType,
    WorkflowNodeJobConfig,
)
from models.enums import AppStatus
from models.model import App, AppMode, UploadFile
from models.skill import AgentSkillBindingSnapshot, Skill, SkillVersion, SkillVersionManifest
from models.tools import ToolFile
from models.workflow import Workflow
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.errors import InvalidComposerConfigError
from services.agent.workflow_publish_service import WorkflowAgentPublishService
from services.entities.agent_entities import ComposerSavePayload
from tests.helpers.unit.agent_model_factories import make_test_agent_workflow
from tests.helpers.unit.model_factories import make_workflow


def test_graph_session_policy_is_server_owned_and_frozen_on_publish(sqlite_session: Session) -> None:
    import json

    workflow = _workflow()
    agent = _inline_agent(agent_id="session-agent", workflow_id=workflow.id, node_id="session-node")
    snapshot = _snapshot(snapshot_id="session-snapshot", agent_id=agent.id)
    node_data = {
        "type": "agent",
        "version": "2",
        "agent_node_kind": "dify_agent",
        "continue_agent_session": False,
        "agent_session_generation": "client-controlled-generation",
        "agent_binding": {
            "binding_type": "inline_agent",
            "agent_id": agent.id,
            "current_snapshot_id": snapshot.id,
        },
    }
    workflow.graph = json.dumps({"nodes": [{"id": "session-node", "data": node_data}], "edges": []})
    sqlite_session.add_all([agent, snapshot])
    sqlite_session.flush()

    WorkflowAgentPublishService.sync_agent_bindings_for_draft(
        session=sqlite_session, draft_workflow=workflow, account_id="account-1"
    )
    saved = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.workflow_id == workflow.id)
    )
    assert saved is not None
    first_generation = saved.node_job_config.session_generation
    assert str(UUID(first_generation)) == first_generation
    assert WorkflowNodeJobConfig.model_validate(saved.node_job_config_dict).continue_agent_session is False
    assert workflow.graph_dict["nodes"][0]["data"]["agent_session_generation"] == first_generation

    published = _workflow(workflow_id="published-sessions", version="published-sessions")
    WorkflowAgentPublishService.copy_agent_node_bindings_to_published(
        session=sqlite_session, draft_workflow=workflow, published_workflow=published
    )
    sqlite_session.flush()
    frozen = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.workflow_id == published.id)
    )
    assert frozen is not None

    # A task-only graph save from an older client must retain the disabled mode.
    graph = workflow.graph_dict
    graph["nodes"][0]["data"].pop("continue_agent_session")
    graph["nodes"][0]["data"]["agent_session_generation"] = "echoed-stale-value"
    graph["nodes"][0]["data"]["agent_task"] = "Updated task"
    workflow.graph = json.dumps(graph)
    WorkflowAgentPublishService.sync_agent_bindings_for_draft(
        session=sqlite_session, draft_workflow=workflow, account_id="account-1"
    )
    assert WorkflowNodeJobConfig.model_validate(saved.node_job_config_dict).continue_agent_session is False
    assert saved.node_job_config.session_generation == first_generation
    assert workflow.graph_dict["nodes"][0]["data"]["continue_agent_session"] is False

    graph = workflow.graph_dict
    graph["nodes"][0]["data"]["continue_agent_session"] = True
    workflow.graph = json.dumps(graph)
    WorkflowAgentPublishService.sync_agent_bindings_for_draft(
        session=sqlite_session, draft_workflow=workflow, account_id="account-1"
    )
    assert saved.node_job_config.session_generation != first_generation
    assert frozen.node_job_config_dict["continue_agent_session"] is False
    assert frozen.node_job_config.session_generation == first_generation


@pytest.mark.parametrize("invalid_mode", [None, "false", 0, 1])
def test_graph_session_policy_rejects_non_boolean_modes(invalid_mode: object) -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        WorkflowAgentPublishService._node_job_config_from_node_data(
            existing_binding=None, node_data={"continue_agent_session": invalid_mode}
        )


def test_graph_sync_refreshes_cached_binding_policy_before_merging(sqlite_session: Session) -> None:
    import json

    workflow = _workflow()
    agent = _inline_agent(agent_id="fresh-agent", workflow_id=workflow.id, node_id="fresh-node")
    snapshot = _snapshot(snapshot_id="fresh-snapshot", agent_id=agent.id)
    binding = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id=workflow.id,
        workflow_version="draft",
        node_id="fresh-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id=agent.id,
        current_snapshot_id=snapshot.id,
        node_job_config=WorkflowNodeJobConfig(),
    )
    node_data = {
        "type": "agent",
        "version": "2",
        "agent_node_kind": "dify_agent",
        "agent_binding": {"binding_type": "inline_agent", "agent_id": agent.id, "current_snapshot_id": snapshot.id},
    }
    workflow.graph = json.dumps({"nodes": [{"id": "fresh-node", "data": node_data}], "edges": []})
    sqlite_session.add_all([agent, snapshot, binding])
    sqlite_session.commit()
    assert WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict).continue_agent_session is True
    saved_generation = "00000000-0000-4000-8000-000000000003"
    sqlite_session.execute(
        update(WorkflowAgentNodeBinding)
        .where(WorkflowAgentNodeBinding.id == binding.id)
        .values(
            node_job_config=WorkflowNodeJobConfig(continue_agent_session=False, session_generation=saved_generation)
        )
        .execution_options(synchronize_session=False)
    )
    assert WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict).continue_agent_session is True

    WorkflowAgentPublishService.sync_agent_bindings_for_draft(
        session=sqlite_session, draft_workflow=workflow, account_id="account-1"
    )
    assert WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict).continue_agent_session is False
    assert binding.node_job_config.session_generation == saved_generation
    assert workflow.graph_dict["nodes"][0]["data"]["agent_session_generation"] == saved_generation


def _workflow(*, workflow_id: str = "workflow-1", version: str = Workflow.VERSION_DRAFT) -> Workflow:
    return make_workflow(workflow_id=workflow_id, version=version)


def _inline_agent(
    *,
    agent_id: str,
    workflow_id: str,
    node_id: str,
    tenant_id: str = "tenant-1",
) -> Agent:
    return Agent(
        id=agent_id,
        tenant_id=tenant_id,
        name=f"Inline {agent_id}",
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        status=AgentStatus.ACTIVE,
        app_id="app-1",
        workflow_id=workflow_id,
        workflow_node_id=node_id,
    )


def _snapshot(*, snapshot_id: str, agent_id: str, version: int = 1) -> AgentConfigSnapshot:
    return AgentConfigSnapshot(
        id=snapshot_id,
        tenant_id="tenant-1",
        agent_id=agent_id,
        version=version,
        config_snapshot=AgentSoulConfig(),
    )


def test_inline_binding_from_another_node_is_cloned(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    source_agent = _inline_agent(agent_id="source-agent", workflow_id="workflow-1", node_id="source-node")
    source_snapshot = _snapshot(snapshot_id="source-snapshot", agent_id=source_agent.id)
    sqlite_session.add_all([source_agent, source_snapshot])
    sqlite_session.commit()
    target_agent = _inline_agent(agent_id="target-agent", workflow_id="workflow-1", node_id="pasted-node")
    target_snapshot = _snapshot(snapshot_id="target-snapshot", agent_id=target_agent.id)
    clone = Mock(return_value=(target_agent, target_snapshot))
    monkeypatch.setattr("repositories.workflow.agent_package_import.clone_inline_workflow_agent", clone)

    WorkflowAgentPublishService._sync_agent_binding_for_node(
        session=sqlite_session,
        draft_workflow=_workflow(),
        node_id="pasted-node",
        node_data={"agent_task": "Summarize the input"},
        node_binding={
            "binding_type": WorkflowAgentBindingType.INLINE_AGENT.value,
            "agent_id": source_agent.id,
            "current_snapshot_id": source_snapshot.id,
        },
        existing_binding=None,
        account_id="account-1",
    )
    sqlite_session.flush()

    clone.assert_called_once()
    binding = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.node_id == "pasted-node")
    )
    assert binding is not None
    assert binding.agent_id == "target-agent"
    assert binding.current_snapshot_id == "target-snapshot"
    assert binding.node_job_config.workflow_prompt == "Summarize the input"


def test_draft_sync_resolves_roster_agents(sqlite_session: Session) -> None:
    draft_workflow = _workflow()
    draft_workflow.graph = (
        '{"nodes":['
        '{"id":"node-b","data":{"type":"agent","version":"2","agent_node_kind":"dify_agent",'
        '"agent_binding":{"binding_type":"roster_agent","agent_id":"agent-b"}}},'
        '{"id":"node-a","data":{"type":"agent","version":"2","agent_node_kind":"dify_agent",'
        '"agent_binding":{"binding_type":"roster_agent","agent_id":"agent-a"}}}'
        '],"edges":[]}'
    )
    roster_agents: list[Agent] = []
    roster_snapshots: list[AgentConfigSnapshot] = []
    for agent_id in ("agent-a", "agent-b"):
        roster_agents.append(
            Agent(
                id=agent_id,
                tenant_id="tenant-1",
                name=f"Roster {agent_id}",
                scope=AgentScope.ROSTER,
                source=AgentSource.ROSTER,
                status=AgentStatus.ACTIVE,
                active_config_snapshot_id=f"{agent_id}-snapshot",
            )
        )
        roster_snapshots.append(_snapshot(snapshot_id=f"{agent_id}-snapshot", agent_id=agent_id))
    sqlite_session.add_all([*roster_agents, *roster_snapshots])
    sqlite_session.commit()

    retirement_candidates = WorkflowAgentPublishService.sync_agent_bindings_for_draft(
        session=sqlite_session,
        draft_workflow=draft_workflow,
        account_id="account-1",
    )

    assert retirement_candidates == set()
    bindings = {
        binding.node_id: binding
        for binding in sqlite_session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.workflow_id == draft_workflow.id,
                WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
            )
        ).all()
    }
    assert set(bindings) == {"node-a", "node-b"}
    for node_id, agent_id in (("node-a", "agent-a"), ("node-b", "agent-b")):
        assert bindings[node_id].binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        assert bindings[node_id].agent_id == agent_id
        assert bindings[node_id].current_snapshot_id == f"{agent_id}-snapshot"
        assert bindings[node_id].created_by == "account-1"


def test_restore_replaces_bindings_and_returns_only_replaced_inline_agent(sqlite_session: Session) -> None:
    existing_inline = WorkflowAgentNodeBinding(
        id="existing-inline",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="draft-workflow",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="old-inline-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="old-inline-agent",
        current_snapshot_id="old-inline-snapshot",
        node_job_config={},
        created_by="account-1",
    )
    existing_roster = WorkflowAgentNodeBinding(
        id="existing-roster",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="draft-workflow",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="old-roster-node",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id="old-roster-agent",
        current_snapshot_id="old-roster-snapshot",
        node_job_config={},
        created_by="account-1",
    )
    source = WorkflowAgentNodeBinding(
        id="source-roster",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="published-workflow",
        workflow_version="2026-07-13 00:00:00",
        node_id="agent-node",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id="roster-agent",
        current_snapshot_id="published-snapshot",
        node_job_config={"workflow_prompt": "Use the roster agent"},
        created_by="account-1",
    )
    roster_agent = Agent(
        id="roster-agent",
        tenant_id="tenant-1",
        name="Roster Agent",
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ACTIVE,
        app_id="roster-app",
        active_config_snapshot_id="published-snapshot",
    )
    sqlite_session.add_all([existing_inline, existing_roster, source, roster_agent])
    sqlite_session.commit()
    retirement_candidates = WorkflowAgentPublishService.restore_agent_node_bindings_to_draft(
        session=sqlite_session,
        source_workflow=_workflow(workflow_id="published-workflow", version="2026-07-13 00:00:00"),
        draft_workflow=_workflow(workflow_id="draft-workflow"),
        account_id="account-2",
    )

    assert sqlite_session.get(WorkflowAgentNodeBinding, existing_inline.id) is None
    assert sqlite_session.get(WorkflowAgentNodeBinding, existing_roster.id) is None
    restored = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(
            WorkflowAgentNodeBinding.workflow_id == "draft-workflow",
            WorkflowAgentNodeBinding.node_id == "agent-node",
        )
    )
    assert restored is not None
    assert restored.workflow_version == Workflow.VERSION_DRAFT
    assert restored.agent_id == "roster-agent"
    assert restored.current_snapshot_id == "published-snapshot"
    assert restored.node_job_config.workflow_prompt == "Use the roster agent"
    assert retirement_candidates == {"old-inline-agent"}


def test_publish_copy_uses_current_roster_snapshot(sqlite_session: Session) -> None:
    draft_workflow = _workflow()
    draft_workflow.graph = (
        '{"nodes":[{"id":"agent-node","data":{"type":"agent","version":"2",'
        '"agent_node_kind":"dify_agent"}}],"edges":[]}'
    )
    published_workflow = _workflow(workflow_id="published", version="published")
    binding = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="agent-node",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id="roster-agent",
        current_snapshot_id="old-snapshot",
        node_job_config={},
        created_by="account-1",
    )
    roster_agent = Agent(
        id="roster-agent",
        tenant_id="tenant-1",
        name="Roster Agent",
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="active-snapshot",
    )
    sqlite_session.add_all([binding, roster_agent, _snapshot(snapshot_id="active-snapshot", agent_id="roster-agent")])
    sqlite_session.commit()

    WorkflowAgentPublishService.copy_agent_node_bindings_to_published(
        session=sqlite_session,
        draft_workflow=draft_workflow,
        published_workflow=published_workflow,
    )
    sqlite_session.flush()

    copied = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(
            WorkflowAgentNodeBinding.workflow_id == "published",
            WorkflowAgentNodeBinding.workflow_version == "published",
        )
    )
    assert copied is not None
    assert copied.agent_id == "roster-agent"
    assert copied.current_snapshot_id == "active-snapshot"
    assert copied.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
    # Publishing freezes the copied row only; the draft binding keeps its own snapshot.
    draft_binding = sqlite_session.get(WorkflowAgentNodeBinding, binding.id)
    assert draft_binding is not None
    assert draft_binding.current_snapshot_id == "old-snapshot"


@pytest.mark.parametrize(
    "sqlite_session",
    [(App, Agent, WorkflowAgentNodeBinding)],
    indirect=True,
)
def test_publish_binding_copy_keeps_previous_published_owner(
    sqlite_session: Session,
) -> None:
    draft_workflow = _workflow()
    draft_workflow.graph = (
        '{"nodes":[{"id":"agent-node","data":{"type":"agent","version":"2",'
        '"agent_node_kind":"dify_agent"}}],"edges":[]}'
    )
    published_workflow = _workflow(workflow_id="published-new", version="published-new")
    app = App(
        id="app-1",
        tenant_id="tenant-1",
        name="Workflow",
        description="",
        mode=AppMode.WORKFLOW,
        workflow_id="published-previous",
        status=AppStatus.NORMAL,
        enable_site=False,
        enable_api=False,
        api_rpm=0,
        api_rph=0,
    )
    previous_inline_binding = WorkflowAgentNodeBinding(
        id="previous-inline-binding",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="published-previous",
        workflow_version="published-previous",
        node_id="previous-inline-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="previous-inline-agent",
        current_snapshot_id="previous-inline-snapshot",
        node_job_config={},
        created_by="account-1",
    )
    previous_roster_binding = WorkflowAgentNodeBinding(
        id="previous-roster-binding",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="published-previous",
        workflow_version="published-previous",
        node_id="previous-roster-node",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id="previous-roster-agent",
        current_snapshot_id="previous-roster-snapshot",
        node_job_config={},
        created_by="account-1",
    )
    draft_binding = WorkflowAgentNodeBinding(
        id="draft-binding",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="agent-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="draft-inline-agent",
        current_snapshot_id="draft-inline-snapshot",
        node_job_config={"workflow_prompt": "work"},
        created_by="account-1",
    )
    sqlite_session.add_all([app, previous_inline_binding, previous_roster_binding, draft_binding])
    sqlite_session.commit()
    WorkflowAgentPublishService.copy_agent_node_bindings_to_published(
        session=sqlite_session,
        draft_workflow=draft_workflow,
        published_workflow=published_workflow,
    )
    sqlite_session.flush()

    assert sqlite_session.get(WorkflowAgentNodeBinding, previous_inline_binding.id) is previous_inline_binding
    assert sqlite_session.get(WorkflowAgentNodeBinding, previous_roster_binding.id) is previous_roster_binding
    copied = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(
            WorkflowAgentNodeBinding.workflow_id == "published-new",
            WorkflowAgentNodeBinding.workflow_version == "published-new",
        )
    )
    assert copied is not None
    assert copied.agent_id == "draft-inline-agent"
    assert copied.current_snapshot_id == "draft-inline-snapshot"


def test_inline_binding_reuses_existing_node_owned_agent(sqlite_session: Session) -> None:
    existing_agent = _inline_agent(agent_id="existing-agent", workflow_id="workflow-1", node_id="pasted-node")
    existing_snapshot = _snapshot(snapshot_id="existing-snapshot", agent_id=existing_agent.id)
    existing_binding = WorkflowAgentNodeBinding(
        id="existing-binding",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="pasted-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id=existing_agent.id,
        current_snapshot_id=existing_snapshot.id,
        node_job_config={},
        created_by="account-1",
    )
    sqlite_session.add_all([existing_agent, existing_snapshot, existing_binding])
    sqlite_session.commit()

    WorkflowAgentPublishService._sync_agent_binding_for_node(
        session=sqlite_session,
        draft_workflow=_workflow(),
        node_id="pasted-node",
        node_data={"agent_task": "Summarize"},
        node_binding={
            "binding_type": WorkflowAgentBindingType.INLINE_AGENT.value,
            "agent_id": "unavailable-source-agent",
            "current_snapshot_id": "unavailable-source-snapshot",
        },
        existing_binding=existing_binding,
        account_id="account-1",
    )
    sqlite_session.flush()

    stored = sqlite_session.get(WorkflowAgentNodeBinding, existing_binding.id)
    assert stored is not None
    assert stored.agent_id == "existing-agent"
    assert stored.current_snapshot_id == "existing-snapshot"
    assert stored.node_job_config.workflow_prompt == "Summarize"


def test_resolve_existing_inline_binding_agent_returns_valid_agent_or_none(
    monkeypatch: pytest.MonkeyPatch, unbound_session: Session
) -> None:
    binding = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config={},
        created_by="account-1",
    )
    resolved = _inline_agent(agent_id="agent-1", workflow_id="workflow-1", node_id="node-1")
    resolver = Mock(return_value=resolved)
    monkeypatch.setattr(WorkflowAgentPublishService, "_resolve_inline_agent_graph_binding", resolver)

    assert (
        WorkflowAgentPublishService._resolve_existing_inline_binding_agent(
            session=unbound_session,
            draft_workflow=_workflow(),
            node_id="node-1",
            existing_binding=binding,
        )
        is resolved
    )

    resolver.side_effect = ValueError("stale")
    assert (
        WorkflowAgentPublishService._resolve_existing_inline_binding_agent(
            session=unbound_session,
            draft_workflow=_workflow(),
            node_id="node-1",
            existing_binding=binding,
        )
        is None
    )


def test_resolve_roster_binding_rejects_unpublished_agent(sqlite_session: Session) -> None:
    sqlite_session.add(
        Agent(
            id="decoy-agent",
            tenant_id="tenant-1",
            name="Decoy",
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            status=AgentStatus.ACTIVE,
            app_id="decoy-app",
        )
    )
    sqlite_session.commit()
    with pytest.raises(ValueError, match="unavailable or unpublished roster agent"):
        WorkflowAgentPublishService._resolve_roster_agent_graph_binding(
            session=sqlite_session,
            draft_workflow=_workflow(),
            node_id="agent-node",
            agent_id="agent-1",
        )


def test_clone_inline_graph_binding_for_node_clones_source(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    source_agent = _inline_agent(agent_id="source-agent", workflow_id="source-workflow", node_id="source-node")
    source_snapshot = _snapshot(snapshot_id="source-snapshot", agent_id=source_agent.id)
    sqlite_session.add_all([source_agent, source_snapshot])
    sqlite_session.commit()
    target_agent = _inline_agent(agent_id="target-agent", workflow_id="workflow-1", node_id="target-node")
    target_snapshot = _snapshot(snapshot_id="target-snapshot", agent_id=target_agent.id)
    clone = Mock(return_value=(target_agent, target_snapshot))
    monkeypatch.setattr("repositories.workflow.agent_package_import.clone_inline_workflow_agent", clone)

    result = WorkflowAgentPublishService._clone_inline_graph_binding_for_node(
        session=sqlite_session,
        draft_workflow=_workflow(),
        node_id="target-node",
        source_agent_id="source-agent",
        source_snapshot_id="source-snapshot",
        account_id="account-1",
    )

    assert result == (target_agent, "target-snapshot")
    clone.assert_called_once_with(
        sqlite_session,
        workflow=ANY,
        node_id="target-node",
        source_agent=source_agent,
        source_snapshot=source_snapshot,
        account_id="account-1",
    )


@pytest.mark.parametrize("persist_source_agent", [False, True])
def test_clone_inline_graph_binding_for_node_rejects_missing_source(
    sqlite_session: Session, persist_source_agent: bool
) -> None:
    if persist_source_agent:
        sqlite_session.add(_inline_agent(agent_id="source-agent", workflow_id="source-workflow", node_id="source-node"))
        sqlite_session.commit()

    with pytest.raises(ValueError, match="unavailable inline agent|missing inline agent config snapshot"):
        WorkflowAgentPublishService._clone_inline_graph_binding_for_node(
            session=sqlite_session,
            draft_workflow=_workflow(),
            node_id="target-node",
            source_agent_id="source-agent",
            source_snapshot_id="source-snapshot",
            account_id="account-1",
        )


def test_restore_clones_inline_binding_owned_by_published_workflow(
    monkeypatch: pytest.MonkeyPatch, sqlite_session: Session
) -> None:
    source_agent = _inline_agent(agent_id="published-agent", workflow_id="published-workflow", node_id="agent-node")
    source_snapshot = _snapshot(snapshot_id="published-snapshot", agent_id=source_agent.id)
    source = WorkflowAgentNodeBinding(
        id="published-binding",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="published-workflow",
        workflow_version="published",
        node_id="agent-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id=source_agent.id,
        current_snapshot_id=source_snapshot.id,
        node_job_config={"workflow_prompt": "work"},
        created_by="account-1",
    )
    sqlite_session.add_all([source_agent, source_snapshot, source])
    sqlite_session.commit()
    target_agent = _inline_agent(agent_id="draft-agent", workflow_id="draft-workflow", node_id="agent-node")
    target_snapshot = _snapshot(snapshot_id="draft-snapshot", agent_id=target_agent.id)
    clone = Mock(return_value=(target_agent, target_snapshot))
    monkeypatch.setattr("repositories.workflow.agent_package_import.clone_inline_workflow_agent", clone)

    WorkflowAgentPublishService.restore_agent_node_bindings_to_draft(
        session=sqlite_session,
        source_workflow=_workflow(workflow_id="published-workflow", version="published"),
        draft_workflow=_workflow(workflow_id="draft-workflow"),
        account_id="account-2",
    )

    clone.assert_called_once()
    restored = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(
            WorkflowAgentNodeBinding.workflow_id == "draft-workflow",
            WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
        )
    )
    assert restored is not None
    assert restored.agent_id == "draft-agent"
    assert restored.current_snapshot_id == "draft-snapshot"


def test_output_routes_round_trip_through_sync_projection_and_publication(sqlite_session: Session) -> None:
    import json

    agent = _inline_agent(agent_id="route-agent", workflow_id="workflow-1", node_id="route-node")
    snapshot = _snapshot(snapshot_id="route-snapshot", agent_id=agent.id)
    sqlite_session.add_all([agent, snapshot])
    sqlite_session.flush()
    routes = {
        "enabled": True,
        "routes": [
            {"id": "accept", "name": "Accepted", "label": "Continue"},
            {"id": "reject", "name": "Rejected", "label": None},
        ],
    }
    node_data = {
        "type": "agent",
        "version": "2",
        "agent_node_kind": "dify_agent",
        "agent_output_routes": routes,
        "agent_binding": {"binding_type": "inline_agent", "agent_id": agent.id, "current_snapshot_id": snapshot.id},
    }
    workflow = _workflow()
    workflow.graph = json.dumps({"nodes": [{"id": "route-node", "data": node_data}], "edges": []})
    WorkflowAgentPublishService.sync_agent_bindings_for_draft(
        session=sqlite_session, draft_workflow=workflow, account_id="account-1"
    )
    projected = WorkflowAgentPublishService.project_draft_bindings_to_graph(
        session=sqlite_session, draft_workflow=workflow
    )
    assert projected["nodes"][0]["data"]["agent_output_routes"] == routes
    published = _workflow(workflow_id="published-routes", version="published-routes")
    WorkflowAgentPublishService.copy_agent_node_bindings_to_published(
        session=sqlite_session, draft_workflow=workflow, published_workflow=published
    )
    sqlite_session.flush()
    frozen = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.workflow_id == published.id)
    )
    assert frozen is not None
    assert WorkflowNodeJobConfig.model_validate(frozen.node_job_config_dict).output_routes.model_dump() == routes
    node_data["agent_output_routes"] = {"enabled": False, "routes": routes["routes"]}
    workflow.graph = json.dumps({"nodes": [{"id": "route-node", "data": node_data}], "edges": []})
    WorkflowAgentPublishService.sync_agent_bindings_for_draft(
        session=sqlite_session, draft_workflow=workflow, account_id="account-1"
    )
    projected = WorkflowAgentPublishService.project_draft_bindings_to_graph(
        session=sqlite_session, draft_workflow=workflow
    )
    assert projected["nodes"][0]["data"]["agent_output_routes"]["enabled"] is False
    assert WorkflowNodeJobConfig.model_validate(frozen.node_job_config_dict).output_routes.model_dump() == routes


def test_native_uuid_graph_references_reject_invalid_ids_before_connecting() -> None:
    engine = create_engine("postgresql+psycopg2://", creator=lambda: pytest.fail("unexpected database connection"))
    try:
        with Session(engine) as session:
            with pytest.raises(WorkflowAgentNodeValidationError, match="app_id"):
                WorkflowAgentPublishService.prepare_tool_checks(session=session, tenant_id="tenant", app_id="absent")
            for agent_id, field in (
                ("absent", "agent_id"),
                ("015acdf5-fadc-4d43-a222-3dcb60a826a3", "current_snapshot_id"),
            ):
                with pytest.raises(WorkflowAgentNodeValidationError, match=field):
                    WorkflowAgentPublishService._sync_agent_binding_for_node(
                        session=session,
                        draft_workflow=_workflow(),
                        node_id="node",
                        node_data={},
                        node_binding={
                            "binding_type": "inline_agent",
                            "agent_id": agent_id,
                            "current_snapshot_id": "bad",
                        },
                        existing_binding=None,
                        account_id="owner",
                    )
    finally:
        engine.dispose()


class TestWorkflowAgentDraftBindingSync:
    def _agent_workflow(self) -> Workflow:
        workflow = make_test_agent_workflow()
        workflow.graph = json.dumps(
            {
                "nodes": [
                    {
                        "id": "agent-node",
                        "data": {"type": "agent", "version": "2", "agent_node_kind": "dify_agent"},
                    }
                ],
                "edges": [],
            }
        )
        return workflow

    def _agent_binding(self) -> WorkflowAgentNodeBinding:
        return WorkflowAgentNodeBinding(
            id="binding-1",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id="agent-1",
            current_snapshot_id="snapshot-1",
            node_job_config=WorkflowNodeJobConfig(),
        )

    def _publish_agent(self) -> Agent:
        return Agent(
            id="agent-1",
            tenant_id="tenant-1",
            name="Iris",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            source=AgentSource.ROSTER,
            status=AgentStatus.ACTIVE,
            active_config_snapshot_id="snapshot-1",
        )

    def _snapshot(self, agent_soul: AgentSoulConfig) -> AgentConfigSnapshot:
        return AgentConfigSnapshot(
            id="snapshot-1",
            tenant_id="tenant-1",
            agent_id="agent-1",
            version=1,
            config_snapshot=agent_soul,
        )

    def _publish_revision(self, snapshot_id: str = "snapshot-2") -> AgentConfigRevision:
        return AgentConfigRevision(
            id="revision-1",
            tenant_id="tenant-1",
            agent_id="agent-1",
            current_snapshot_id=snapshot_id,
            revision=1,
            operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
            created_by="account-1",
        )

    def _sync_roster_agent_task_refs(
        self,
        *,
        agent_task: str,
        existing_ref_selectors: list[list[str]] | None = None,
        sqlite_session: Session,
    ) -> WorkflowNodeJobConfig:
        workflow = make_test_agent_workflow()
        workflow.graph = json.dumps(
            {
                "nodes": [
                    {
                        "id": "agent-node",
                        "data": {
                            "type": "agent",
                            "version": "2",
                            "agent_node_kind": "dify_agent",
                            "agent_task": agent_task,
                            "agent_binding": {
                                "binding_type": "roster_agent",
                                "agent_id": "agent-1",
                            },
                        },
                    }
                ]
            }
        )
        agent = Agent(
            id="agent-1",
            tenant_id="tenant-1",
            name="Agent",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            status=AgentStatus.ACTIVE,
            active_config_snapshot_id="snapshot-2",
        )
        session = sqlite_session
        existing_binding = None
        if existing_ref_selectors is not None:
            existing_binding = WorkflowAgentNodeBinding(
                id="binding-1",
                tenant_id="tenant-1",
                app_id="app-1",
                workflow_id="workflow-1",
                workflow_version=Workflow.VERSION_DRAFT,
                node_id="agent-node",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                agent_id="agent-1",
                current_snapshot_id="snapshot-1",
                node_job_config=WorkflowNodeJobConfig.model_validate(
                    {
                        "workflow_prompt": "Old prompt",
                        "previous_node_output_refs": [{"selector": selector} for selector in existing_ref_selectors],
                    }
                ),
            )
        session.add_all([agent, self._publish_revision()])
        if existing_binding is not None:
            session.add(existing_binding)
        session.commit()

        WorkflowAgentPublishService.sync_roster_agent_bindings_for_draft(
            session=session,
            draft_workflow=workflow,
            account_id="account-1",
        )

        binding = existing_binding or session.scalar(
            select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.node_id == "agent-node")
        )
        assert binding is not None
        return WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict)

    # spec: agent-v2-workflow-execution/publish-an-agent-node-with-unavailable-tool-settings
    def test_publish_requires_checked_effective_tool_snapshot(self, sqlite_session: Session) -> None:
        workflow = self._agent_workflow()
        soul = AgentSoulConfig.model_validate(
            {
                "model": {"model_provider": "openai", "model": "gpt-4o", "plugin_id": "langgenius/openai"},
                "tools": {"dify_tools": [{"provider_type": "api", "provider_id": "absent", "tool_name": "old_action"}]},
            }
        )
        sqlite_session.add_all([workflow, self._agent_binding(), self._publish_agent(), self._snapshot(soul)])
        sqlite_session.commit()
        checked = WorkflowAgentPublishService.prepare_tool_checks(
            session=sqlite_session,
            tenant_id=workflow.tenant_id,
            app_id=workflow.app_id,
        )
        with pytest.raises(WorkflowAgentNodeValidationError, match="agent_tool_declaration_not_found"):
            WorkflowAgentPublishService.validate_agent_nodes_for_publish(
                session=sqlite_session,
                draft_workflow=workflow,
                tool_checks=checked,
            )
        with pytest.raises(WorkflowAgentNodeValidationError, match="changed during validation"):
            WorkflowAgentPublishService.validate_agent_nodes_for_publish(
                session=sqlite_session,
                draft_workflow=workflow,
                tool_checks={},
            )

    def test_prepare_tool_checks_maps_invalid_app_only_for_the_effective_snapshot(
        self, sqlite_session: Session
    ) -> None:
        workflow = self._agent_workflow()
        binding = self._agent_binding()
        agent = self._publish_agent()
        invalid = self._snapshot(
            AgentSoulConfig.model_validate(
                {
                    "tools": {
                        "dify_tools": [
                            {
                                "provider_type": "api",
                                "provider_id": "provider",
                                "tool_name": "call",
                                "runtime_parameters": {"target": {"app_id": "not-a-uuid"}},
                            }
                        ]
                    },
                }
            )
        )
        valid = AgentConfigSnapshot(
            id="snapshot-2",
            tenant_id=agent.tenant_id,
            agent_id=agent.id,
            version=2,
            config_snapshot=AgentSoulConfig.model_validate(
                {"model": {"model_provider": "openai", "model": "gpt-4o", "plugin_id": "langgenius/openai"}}
            ),
        )
        # A Roster binding follows the active version even when the node still references another one.
        binding.current_snapshot_id = valid.id
        sqlite_session.add_all([workflow, binding, agent, invalid, valid])
        sqlite_session.commit()
        with pytest.raises(WorkflowAgentNodeValidationError, match="Selected tool app") as caught:
            WorkflowAgentPublishService.prepare_tool_checks(
                session=sqlite_session,
                tenant_id=workflow.tenant_id,
                app_id=workflow.app_id,
            )
        assert isinstance(caught.value.__cause__, InvalidComposerConfigError)
        assert str(caught.value) == caught.value.__cause__.description

        agent.active_config_snapshot_id = valid.id
        binding.current_snapshot_id = invalid.id
        sqlite_session.commit()
        checked = WorkflowAgentPublishService.prepare_tool_checks(
            session=sqlite_session,
            tenant_id=workflow.tenant_id,
            app_id=workflow.app_id,
        )
        assert checked == {valid.id: []}
        WorkflowAgentPublishService.validate_agent_nodes_for_publish(
            session=sqlite_session,
            draft_workflow=workflow,
            tool_checks=checked,
        )

    def test_publish_validation_rejects_agent_soul_publish_only_errors(self, sqlite_session: Session) -> None:
        session = sqlite_session
        binding = self._agent_binding()
        agent_soul = AgentSoulConfig.model_validate(
            {
                "model": {
                    "plugin_id": "langgenius/openai/openai",
                    "model_provider": "openai",
                    "model": "gpt-4o",
                },
                "prompt": {"system_prompt": "no human reference yet"},
                "human": {"contacts": [{"id": "human-1", "name": "Reviewer"}]},
            }
        )
        agent = self._publish_agent()
        snapshot = self._snapshot(agent_soul)
        session.add_all([binding, agent, snapshot])
        session.commit()

        with pytest.raises(InvalidComposerConfigError, match="human_involvement_not_referenced"):
            WorkflowAgentPublishService.validate_agent_nodes_for_publish(
                session=session,
                draft_workflow=self._agent_workflow(),
            )

    def test_publish_validation_keeps_workspace_skill_refs_when_config_files_are_present(
        self, sqlite_session: Session
    ) -> None:
        session = sqlite_session
        binding = self._agent_binding()
        agent_soul = AgentSoulConfig.model_validate(
            {
                "model": {
                    "plugin_id": "langgenius/openai/openai",
                    "model_provider": "openai",
                    "model": "gpt-4o",
                },
                "prompt": {"system_prompt": "Use [§skill:research:Research§] and [§file:guide.md:Guide§]."},
                "config_files": [
                    {
                        "name": "guide.md",
                        "file_kind": "upload_file",
                        "file_id": "file-1",
                    }
                ],
            }
        )
        agent = self._publish_agent()
        snapshot = self._snapshot(agent_soul)
        skill = Skill(
            id="skill-1",
            tenant_id="tenant-1",
            name="research",
            display_name="Research",
            latest_published_version_id="skill-version-1",
        )
        skill_version = SkillVersion(
            id="skill-version-1",
            skill_id="skill-1",
            version_number=1,
            manifest=SkillVersionManifest(
                files=[],
                name="research",
                display_name="Research",
                description="",
            ),
            archive_tool_file_id="archive-1",
            hash_code="hash-1",
            archive_size=1,
        )
        skill_binding = AgentSkillBindingSnapshot(
            id="skill-binding-1",
            tenant_id="tenant-1",
            agent_id="agent-1",
            config_snapshot_id="snapshot-1",
            skill_id="skill-1",
            priority=0,
        )
        archive_file = ToolFile(
            user_id="account-1",
            tenant_id="tenant-1",
            conversation_id=None,
            file_key="tools/research.zip",
            mimetype="application/zip",
            name="research.zip",
            size=1,
        )
        archive_file.id = "archive-1"
        config_file = UploadFile(
            tenant_id="tenant-1",
            storage_type=StorageType.LOCAL,
            key="uploads/guide.md",
            name="guide.md",
            size=1,
            extension="md",
            mime_type="text/markdown",
            created_by_role=CreatorUserRole.ACCOUNT,
            created_by="account-1",
            created_at=datetime(2025, 1, 1),
            used=True,
        )
        config_file.id = "file-1"
        session.add(config_file)
        session.commit()
        session.add_all([binding, agent, snapshot, skill, skill_version, skill_binding, archive_file])
        session.commit()

        WorkflowAgentPublishService.validate_agent_nodes_for_publish(
            session=session,
            draft_workflow=self._agent_workflow(),
        )

    def test_publish_validation_rejects_dangling_agent_soul_config_refs(self, sqlite_session: Session) -> None:
        session = sqlite_session
        binding = self._agent_binding()
        agent_soul = AgentSoulConfig.model_validate(
            {
                "model": {
                    "plugin_id": "langgenius/openai/openai",
                    "model_provider": "openai",
                    "model": "gpt-4o",
                },
                "prompt": {"system_prompt": "Use [§skill:research:Research§]."},
            }
        )
        agent = self._publish_agent()
        snapshot = self._snapshot(agent_soul)
        session.add_all([binding, agent, snapshot])
        session.commit()

        with pytest.raises(WorkflowAgentNodeValidationError, match="skill_ref_dangling"):
            WorkflowAgentPublishService.validate_agent_nodes_for_publish(
                session=session,
                draft_workflow=self._agent_workflow(),
            )

    def test_publish_validation_rejects_missing_config_assets(self) -> None:
        payload = ComposerSavePayload.model_validate(
            {
                "variant": "agent_app",
                "save_strategy": "save_as_new_version",
                "agent_soul": {
                    "config_skills": [{"name": "research", "file_id": "", "is_missing": True}],
                    "config_files": [
                        {
                            "name": "guide.txt",
                            "file_kind": "upload_file",
                            "file_id": "",
                            "is_missing": True,
                        }
                    ],
                },
            }
        )

        with pytest.raises(InvalidComposerConfigError, match="config_asset_missing.*skill:research.*file:guide.txt"):
            ComposerConfigValidator.validate_publish_payload(payload)

    def test_projects_binding_declared_outputs_to_draft_graph_response(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "roster_agent",
                                    "agent_id": "agent-1",
                                },
                            },
                        }
                    ],
                    "edges": [],
                }
            ),
        )
        binding = WorkflowAgentNodeBinding(
            id="binding-1",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id="agent-1",
            current_snapshot_id="snapshot-1",
            node_job_config=WorkflowNodeJobConfig(
                workflow_prompt="Summarize the upstream result.",
                declared_outputs=[
                    DeclaredOutputConfig(name="summary", type=DeclaredOutputType.STRING, description="Short summary"),
                    DeclaredOutputConfig(
                        name="profile",
                        type=DeclaredOutputType.OBJECT,
                        children=[
                            DeclaredOutputChildConfig(name="email", type=DeclaredOutputType.STRING),
                            DeclaredOutputChildConfig(
                                name="addresses",
                                type=DeclaredOutputType.ARRAY,
                                array_item=DeclaredArrayItem(
                                    type=DeclaredOutputType.OBJECT,
                                    children=[DeclaredOutputChildConfig(name="city", type=DeclaredOutputType.STRING)],
                                ),
                            ),
                        ],
                    ),
                ],
            ),
        )
        session.add(binding)
        session.commit()

        graph = WorkflowAgentPublishService.project_draft_bindings_to_graph(
            session=session,
            draft_workflow=workflow,
        )

        node_data = graph["nodes"][0]["data"]
        assert node_data["agent_binding"] == {
            "binding_type": "roster_agent",
            "agent_id": "agent-1",
            "current_snapshot_id": "snapshot-1",
            "is_unavailable": True,
        }
        assert node_data["agent_task"] == "Summarize the upstream result."
        assert node_data["agent_declared_outputs"][0]["name"] == "summary"
        assert node_data["agent_declared_outputs"][0]["type"] == "string"
        assert node_data["agent_declared_outputs"][0]["description"] == "Short summary"
        profile_output = node_data["agent_declared_outputs"][1]
        assert profile_output["children"][0]["name"] == "email"
        assert profile_output["children"][1]["array_item"]["children"][0]["name"] == "city"
        assert "agent_declared_outputs" not in workflow.graph_dict["nodes"][0]["data"]

    def test_projects_inline_binding_over_pending_inline_graph_response(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "inline_agent",
                                },
                            },
                        }
                    ],
                    "edges": [],
                }
            ),
        )
        binding = WorkflowAgentNodeBinding(
            id="binding-1",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id="inline-agent-1",
            current_snapshot_id="inline-snapshot-1",
            node_job_config=WorkflowNodeJobConfig(),
        )
        session.add(binding)
        session.commit()

        graph = WorkflowAgentPublishService.project_draft_bindings_to_graph(
            session=session,
            draft_workflow=workflow,
        )

        assert graph["nodes"][0]["data"]["agent_binding"] == {
            "binding_type": "inline_agent",
            "agent_id": "inline-agent-1",
            "current_snapshot_id": "inline-snapshot-1",
        }
        assert workflow.graph_dict["nodes"][0]["data"]["agent_binding"] == {
            "binding_type": "inline_agent",
        }

    def test_keeps_pending_inline_graph_response_over_existing_roster_binding(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "inline_agent",
                                },
                            },
                        }
                    ],
                    "edges": [],
                }
            ),
        )
        binding = WorkflowAgentNodeBinding(
            id="binding-1",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id="agent-1",
            current_snapshot_id="snapshot-1",
            node_job_config=WorkflowNodeJobConfig(),
        )
        session.add(binding)
        session.commit()

        graph = WorkflowAgentPublishService.project_draft_bindings_to_graph(
            session=session,
            draft_workflow=workflow,
        )

        assert graph["nodes"][0]["data"]["agent_binding"] == {
            "binding_type": "inline_agent",
        }

    def test_creates_roster_binding_from_agent_node_graph(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_task": "Summarize the upstream result.",
                                "agent_declared_outputs": [
                                    {
                                        "name": "summary",
                                        "type": "string",
                                        "description": "Short summary",
                                    }
                                ],
                                "agent_binding": {
                                    "binding_type": "roster_agent",
                                    "agent_id": "agent-1",
                                },
                            },
                        }
                    ]
                }
            ),
        )
        agent = Agent(
            id="agent-1",
            tenant_id="tenant-1",
            name="Agent",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            status=AgentStatus.ACTIVE,
            active_config_snapshot_id="snapshot-2",
        )
        session.add_all([agent, self._publish_revision()])
        session.commit()

        WorkflowAgentPublishService.sync_roster_agent_bindings_for_draft(
            session=session,
            draft_workflow=workflow,
            account_id="account-1",
        )

        binding = session.scalar(
            select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.node_id == "agent-node")
        )
        assert binding is not None
        assert binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        assert binding.agent_id == "agent-1"
        assert binding.current_snapshot_id == "snapshot-2"
        generation = WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict).session_generation
        assert str(UUID(generation)) == generation
        assert binding.node_job_config_dict == WorkflowNodeJobConfig(
            workflow_prompt="Summarize the upstream result.",
            session_generation=generation,
            declared_outputs=[
                DeclaredOutputConfig(
                    name="summary",
                    type=DeclaredOutputType.STRING,
                    description="Short summary",
                )
            ],
        ).model_dump(mode="json")

    @pytest.mark.parametrize("reserved_name", ["text", "switch", "_session"])
    def test_rejects_reserved_output_names_from_agent_node_graph(self, reserved_name: str) -> None:
        with pytest.raises(ValueError, match="invalid agent_declared_outputs"):
            WorkflowAgentPublishService._node_job_config_from_node_data(
                existing_binding=None,
                node_data={
                    "agent_declared_outputs": [{"name": reserved_name, "type": "string"}],
                },
            )

    @pytest.mark.parametrize("output_name", ["files", "json"])
    def test_accepts_retired_output_names_as_custom_outputs_from_agent_node_graph(self, output_name: str) -> None:
        node_job = WorkflowAgentPublishService._node_job_config_from_node_data(
            existing_binding=None,
            node_data={
                "agent_declared_outputs": [{"name": output_name, "type": "string"}],
            },
        )

        assert [output.name for output in node_job.declared_outputs] == [output_name]

    def test_creates_roster_binding_deriving_previous_node_refs_from_agent_task(self, sqlite_session: Session) -> None:
        node_job = self._sync_roster_agent_task_refs(
            agent_task="Review {{#previous-node.report#}} for {{#sys.query#}}.",
            sqlite_session=sqlite_session,
        )

        assert node_job.workflow_prompt == "Review {{#previous-node.report#}} for {{#sys.query#}}."
        assert [ref.selector for ref in node_job.previous_node_output_refs] == [["previous-node", "report"]]

    def test_updates_existing_roster_binding_clearing_legacy_only_previous_node_refs(
        self, sqlite_session: Session
    ) -> None:
        node_job = self._sync_roster_agent_task_refs(
            agent_task="Review [§node_output:previous-node.report:PREV/report§].",
            existing_ref_selectors=[["previous-node", "report"]],
            sqlite_session=sqlite_session,
        )

        assert node_job.workflow_prompt == "Review [§node_output:previous-node.report:PREV/report§]."
        assert node_job.previous_node_output_refs == []

    def test_updates_existing_roster_binding_clearing_stale_previous_node_refs(self, sqlite_session: Session) -> None:
        node_job = self._sync_roster_agent_task_refs(
            agent_task="Review the current request without upstream context.",
            existing_ref_selectors=[["previous-node", "report"]],
            sqlite_session=sqlite_session,
        )

        assert node_job.workflow_prompt == "Review the current request without upstream context."
        assert node_job.previous_node_output_refs == []

    def test_creates_inline_binding_from_agent_node_graph(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_task": "Use the current node context.",
                                "agent_binding": {
                                    "binding_type": "inline_agent",
                                    "agent_id": "inline-agent-1",
                                    "current_snapshot_id": "inline-snapshot-1",
                                },
                            },
                        }
                    ]
                }
            ),
        )
        agent = Agent(
            id="inline-agent-1",
            tenant_id="tenant-1",
            name="Workflow Agent agent-node",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_node_id="agent-node",
            status=AgentStatus.ACTIVE,
            active_config_snapshot_id="inline-snapshot-1",
        )
        snapshot = AgentConfigSnapshot(
            id="inline-snapshot-1",
            tenant_id="tenant-1",
            agent_id="inline-agent-1",
            version=1,
            config_snapshot=AgentSoulConfig(),
        )
        session.add_all([agent, snapshot])
        session.commit()

        WorkflowAgentPublishService.sync_agent_bindings_for_draft(
            session=session,
            draft_workflow=workflow,
            account_id="account-1",
        )

        binding = session.scalar(
            select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.node_id == "agent-node")
        )
        assert binding is not None
        assert binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
        assert binding.agent_id == "inline-agent-1"
        assert binding.current_snapshot_id == "inline-snapshot-1"
        generation = WorkflowNodeJobConfig.model_validate(binding.node_job_config_dict).session_generation
        assert str(UUID(generation)) == generation
        assert binding.node_job_config_dict == WorkflowNodeJobConfig(
            workflow_prompt="Use the current node context.",
            session_generation=generation,
        ).model_dump(mode="json")

    def test_keeps_pending_inline_binding_in_draft_graph_without_db_binding(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "inline_agent",
                                },
                            },
                        }
                    ]
                }
            ),
        )
        existing_binding = WorkflowAgentNodeBinding(
            id="binding-1",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id="agent-1",
            current_snapshot_id="snapshot-1",
            node_job_config=WorkflowNodeJobConfig(),
        )
        session.add(existing_binding)
        session.commit()

        WorkflowAgentPublishService.sync_agent_bindings_for_draft(
            session=session,
            draft_workflow=workflow,
            account_id="account-1",
        )

        assert session.get(WorkflowAgentNodeBinding, existing_binding.id) is existing_binding
        assert not session.new

    def test_clones_inline_binding_for_agent_owned_by_another_node(
        self, sqlite_session: Session, mocker: MockerFixture
    ) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "inline_agent",
                                    "agent_id": "inline-agent-1",
                                    "current_snapshot_id": "inline-snapshot-1",
                                },
                            },
                        }
                    ]
                }
            ),
        )
        agent = Agent(
            id="inline-agent-1",
            tenant_id="tenant-1",
            name="Workflow Agent other-node",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_node_id="other-node",
            status=AgentStatus.ACTIVE,
            active_config_snapshot_id="inline-snapshot-1",
        )
        session.add(agent)
        session.commit()
        clone = mocker.patch.object(
            WorkflowAgentPublishService,
            "_clone_inline_graph_binding_for_node",
            return_value=(
                Agent(
                    tenant_id="tenant-1",
                    name="Agent",
                    scope=AgentScope.WORKFLOW_ONLY,
                    source=AgentSource.WORKFLOW,
                    id="cloned-agent",
                ),
                "cloned-snapshot",
            ),
        )

        WorkflowAgentPublishService.sync_agent_bindings_for_draft(
            session=session,
            draft_workflow=workflow,
            account_id="account-1",
        )

        clone.assert_called_once()
        binding = session.scalar(
            select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.node_id == "agent-node")
        )
        assert binding is not None
        assert binding.agent_id == "cloned-agent"
        assert binding.current_snapshot_id == "cloned-snapshot"

    def test_rejects_agent_node_graph_binding_with_unsupported_type(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "unknown",
                                    "agent_id": "agent-1",
                                },
                            },
                        }
                    ]
                }
            ),
        )

        with pytest.raises(ValueError, match="unsupported agent_binding type"):
            WorkflowAgentPublishService.sync_agent_bindings_for_draft(
                session=session,
                draft_workflow=workflow,
                account_id="account-1",
            )

    def test_treats_partial_inline_binding_as_pending_draft_state(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "inline_agent",
                                    "agent_id": "inline-agent-1",
                                },
                            },
                        }
                    ]
                }
            ),
        )

        WorkflowAgentPublishService.sync_agent_bindings_for_draft(
            session=session,
            draft_workflow=workflow,
            account_id="account-1",
        )

        assert session.scalar(select(WorkflowAgentNodeBinding)) is None

    def test_rejects_inline_binding_with_missing_snapshot(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "inline_agent",
                                    "agent_id": "inline-agent-1",
                                    "current_snapshot_id": "missing-snapshot",
                                },
                            },
                        }
                    ]
                }
            ),
        )
        agent = Agent(
            id="inline-agent-1",
            tenant_id="tenant-1",
            name="Workflow Agent agent-node",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_node_id="agent-node",
            status=AgentStatus.ACTIVE,
            active_config_snapshot_id="inline-snapshot-1",
        )
        session.add(agent)
        session.commit()

        with pytest.raises(ValueError, match="missing inline agent config snapshot"):
            WorkflowAgentPublishService.sync_agent_bindings_for_draft(
                session=session,
                draft_workflow=workflow,
                account_id="account-1",
            )

    def test_updates_existing_roster_binding_prompt_from_agent_node_graph(self, sqlite_session: Session) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_task": "Use the latest tender context.",
                                "agent_binding": {
                                    "binding_type": "roster_agent",
                                    "agent_id": "agent-1",
                                },
                            },
                        }
                    ]
                }
            ),
        )
        agent = Agent(
            id="agent-1",
            tenant_id="tenant-1",
            name="Agent",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            status=AgentStatus.ACTIVE,
            active_config_snapshot_id="snapshot-2",
        )
        existing_binding = WorkflowAgentNodeBinding(
            id="binding-1",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id="agent-1",
            current_snapshot_id="snapshot-1",
            node_job_config=WorkflowNodeJobConfig(
                workflow_prompt="Old prompt",
                declared_outputs=[
                    DeclaredOutputConfig(name="summary", type=DeclaredOutputType.STRING, description="Short summary")
                ],
            ),
        )
        session.add_all([agent, self._publish_revision(), existing_binding])
        session.commit()

        WorkflowAgentPublishService.sync_roster_agent_bindings_for_draft(
            session=session,
            draft_workflow=workflow,
            account_id="account-1",
        )

        node_job = WorkflowNodeJobConfig.model_validate(existing_binding.node_job_config_dict)
        assert node_job.workflow_prompt == "Use the latest tender context."
        assert [output.name for output in node_job.declared_outputs] == ["summary"]
        assert existing_binding.current_snapshot_id == "snapshot-2"

    def test_updates_existing_roster_binding_declared_outputs_from_agent_node_graph(
        self, sqlite_session: Session
    ) -> None:
        session = sqlite_session
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "agent-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_task": "Keep the prompt.",
                                "agent_declared_outputs": [],
                                "agent_binding": {
                                    "binding_type": "roster_agent",
                                    "agent_id": "agent-1",
                                },
                            },
                        }
                    ]
                }
            ),
        )
        agent = Agent(
            id="agent-1",
            tenant_id="tenant-1",
            name="Agent",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
            status=AgentStatus.ACTIVE,
            active_config_snapshot_id="snapshot-2",
        )
        existing_binding = WorkflowAgentNodeBinding(
            id="binding-1",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="agent-node",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id="agent-1",
            current_snapshot_id="snapshot-1",
            node_job_config=WorkflowNodeJobConfig(
                workflow_prompt="Old prompt",
                declared_outputs=[
                    DeclaredOutputConfig(
                        name="summary",
                        type=DeclaredOutputType.STRING,
                        description="Short summary",
                    )
                ],
            ),
        )
        session.add_all([agent, self._publish_revision(), existing_binding])
        session.commit()

        WorkflowAgentPublishService.sync_roster_agent_bindings_for_draft(
            session=session,
            draft_workflow=workflow,
            account_id="account-1",
        )

        node_job = WorkflowNodeJobConfig.model_validate(existing_binding.node_job_config_dict)
        assert node_job.workflow_prompt == "Keep the prompt."
        assert node_job.declared_outputs == []
        assert existing_binding.current_snapshot_id == "snapshot-2"

    @pytest.mark.parametrize(
        "sqlite_session",
        [(Agent, AgentConfigRevision, AgentConfigSnapshot, WorkflowAgentNodeBinding)],
        indirect=True,
    )
    def test_deletes_draft_binding_and_returns_only_replaced_inline_agent(
        self,
        sqlite_session: Session,
    ) -> None:
        workflow = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id="app-1",
            version=Workflow.VERSION_DRAFT,
            graph=json.dumps(
                {
                    "nodes": [
                        {
                            "id": "kept-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "inline_agent",
                                    "agent_id": "inline-kept",
                                    "current_snapshot_id": "snapshot-kept",
                                },
                            },
                        },
                        {
                            "id": "roster-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "roster_agent",
                                    "agent_id": "roster-new",
                                },
                            },
                        },
                        {
                            "id": "inline-replaced-node",
                            "data": {
                                "type": "agent",
                                "version": "2",
                                "agent_node_kind": "dify_agent",
                                "agent_binding": {
                                    "binding_type": "inline_agent",
                                    "agent_id": "inline-new",
                                    "current_snapshot_id": "snapshot-inline-new",
                                },
                            },
                        },
                    ]
                }
            ),
        )
        removed_inline = WorkflowAgentNodeBinding(
            id="binding-inline-removed",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="removed-node",
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id="inline-removed",
            current_snapshot_id="snapshot-removed",
            node_job_config=WorkflowNodeJobConfig(),
        )
        kept_inline = WorkflowAgentNodeBinding(
            id="binding-inline-kept",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="kept-node",
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id="inline-kept",
            current_snapshot_id="snapshot-kept",
            node_job_config=WorkflowNodeJobConfig(),
        )
        removed_roster = WorkflowAgentNodeBinding(
            id="binding-roster-removed",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="removed-roster-node",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id="roster-removed",
            current_snapshot_id="snapshot-roster",
            node_job_config=WorkflowNodeJobConfig(),
        )
        old_inline_replaced_by_roster = WorkflowAgentNodeBinding(
            id="binding-inline-to-roster",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="roster-node",
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id="inline-old-roster",
            current_snapshot_id="snapshot-inline-old-roster",
            node_job_config=WorkflowNodeJobConfig(),
        )
        old_inline_replaced_by_inline = WorkflowAgentNodeBinding(
            id="binding-inline-to-inline",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="inline-replaced-node",
            binding_type=WorkflowAgentBindingType.INLINE_AGENT,
            agent_id="inline-old-inline",
            current_snapshot_id="snapshot-inline-old-inline",
            node_job_config=WorkflowNodeJobConfig(),
        )
        kept_agent = Agent(
            id="inline-kept",
            tenant_id="tenant-1",
            name="Kept inline",
            description="",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            status=AgentStatus.ACTIVE,
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_node_id="kept-node",
            active_config_snapshot_id="snapshot-kept",
        )
        replacement_agent = Agent(
            id="inline-new",
            tenant_id="tenant-1",
            name="Replacement inline",
            description="",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            status=AgentStatus.ACTIVE,
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_node_id="inline-replaced-node",
            active_config_snapshot_id="snapshot-inline-new",
        )
        roster_agent = Agent(
            id="roster-new",
            tenant_id="tenant-1",
            name="Roster replacement",
            description="",
            agent_kind=AgentKind.DIFY_AGENT,
            scope=AgentScope.ROSTER,
            source=AgentSource.ROSTER,
            status=AgentStatus.ACTIVE,
            active_config_snapshot_id="snapshot-roster-new",
        )
        kept_snapshot = AgentConfigSnapshot(
            id="snapshot-kept",
            tenant_id="tenant-1",
            agent_id="inline-kept",
            version=1,
            config_snapshot=AgentSoulConfig(),
            home_snapshot_id="home-kept",
        )
        replacement_snapshot = AgentConfigSnapshot(
            id="snapshot-inline-new",
            tenant_id="tenant-1",
            agent_id="inline-new",
            version=1,
            config_snapshot=AgentSoulConfig(),
            home_snapshot_id="home-inline-new",
        )
        sqlite_session.add_all(
            [
                kept_agent,
                replacement_agent,
                roster_agent,
                kept_snapshot,
                replacement_snapshot,
                removed_inline,
                kept_inline,
                removed_roster,
                old_inline_replaced_by_roster,
                old_inline_replaced_by_inline,
            ]
        )
        sqlite_session.commit()
        retirement_candidates = WorkflowAgentPublishService.sync_agent_bindings_for_draft(
            session=sqlite_session,
            draft_workflow=workflow,
            account_id="account-1",
        )

        assert sqlite_session.get(WorkflowAgentNodeBinding, removed_inline.id) is None
        assert sqlite_session.get(WorkflowAgentNodeBinding, removed_roster.id) is None
        assert kept_inline.binding_type == WorkflowAgentBindingType.INLINE_AGENT
        assert kept_inline.agent_id == "inline-kept"
        assert old_inline_replaced_by_roster.binding_type == WorkflowAgentBindingType.ROSTER_AGENT
        assert old_inline_replaced_by_roster.agent_id == "roster-new"
        assert old_inline_replaced_by_roster.current_snapshot_id == "snapshot-roster-new"
        assert old_inline_replaced_by_inline.binding_type == WorkflowAgentBindingType.INLINE_AGENT
        assert old_inline_replaced_by_inline.agent_id == "inline-new"
        assert old_inline_replaced_by_inline.current_snapshot_id == "snapshot-inline-new"
        assert retirement_candidates == {"inline-removed", "inline-old-roster", "inline-old-inline"}


def test_draft_sync_preserves_existing_disabled_roster_binding_and_blocks_new_one(sqlite_session: Session) -> None:
    workflow = _workflow(workflow_id="workflow-disabled-roster")
    disabled_existing = Agent(
        id="roster-disabled-existing",
        tenant_id="tenant-1",
        name="Existing Disabled Roster",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.DISABLED,
        active_config_snapshot_id="snapshot-disabled-existing",
    )
    disabled_new = Agent(
        id="roster-disabled-new",
        tenant_id="tenant-1",
        name="New Disabled Roster",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.DISABLED,
        active_config_snapshot_id="snapshot-disabled-new",
    )
    external_a2a = Agent(
        id="roster-external-a2a",
        tenant_id="tenant-1",
        name="External A2A",
        agent_kind=AgentKind.EXTERNAL_A2A,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.DISABLED,
        active_config_snapshot_id="snapshot-external-a2a",
    )
    existing_binding = WorkflowAgentNodeBinding(
        id="binding-existing-disabled",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id=workflow.id,
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="node-existing",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id=disabled_existing.id,
        current_snapshot_id="snapshot-disabled-existing",
        node_job_config=WorkflowNodeJobConfig(),
    )
    sqlite_session.add_all(
        [
            disabled_existing,
            disabled_new,
            external_a2a,
            _snapshot(snapshot_id="snapshot-disabled-existing", agent_id=disabled_existing.id),
            _snapshot(snapshot_id="snapshot-disabled-new", agent_id=disabled_new.id),
            _snapshot(snapshot_id="snapshot-external-a2a", agent_id=external_a2a.id),
            existing_binding,
        ]
    )
    sqlite_session.commit()

    # Preserving an existing disabled native roster binding succeeds across draft sync and publish.
    workflow.graph = json.dumps(
        {
            "nodes": [
                {
                    "id": "node-existing",
                    "data": {
                        "type": "agent",
                        "version": "2",
                        "agent_node_kind": "dify_agent",
                        "agent_binding": {"binding_type": "roster_agent", "agent_id": disabled_existing.id},
                    },
                },
            ],
            "edges": [],
        }
    )
    WorkflowAgentPublishService.sync_agent_bindings_for_draft(
        session=sqlite_session, draft_workflow=workflow, account_id="account-1"
    )
    sqlite_session.flush()
    published = _workflow(workflow_id="workflow-disabled-roster-pub", version="2026-12-18")
    WorkflowAgentPublishService.copy_agent_node_bindings_to_published(
        session=sqlite_session, draft_workflow=workflow, published_workflow=published
    )
    sqlite_session.flush()
    published_existing = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(
            WorkflowAgentNodeBinding.workflow_id == published.id,
            WorkflowAgentNodeBinding.node_id == "node-existing",
        )
    )
    assert published_existing is not None
    assert published_existing.agent_id == disabled_existing.id

    # Adding a NEW disabled native roster binding on a new node is rejected.
    workflow.graph = json.dumps(
        {
            "nodes": [
                {
                    "id": "node-existing",
                    "data": {
                        "type": "agent",
                        "version": "2",
                        "agent_node_kind": "dify_agent",
                        "agent_binding": {"binding_type": "roster_agent", "agent_id": disabled_existing.id},
                    },
                },
                {
                    "id": "node-new-disabled",
                    "data": {
                        "type": "agent",
                        "version": "2",
                        "agent_node_kind": "dify_agent",
                        "agent_binding": {"binding_type": "roster_agent", "agent_id": disabled_new.id},
                    },
                },
            ],
            "edges": [],
        }
    )
    with pytest.raises(ValueError, match="unavailable or unpublished roster agent"):
        WorkflowAgentPublishService.sync_agent_bindings_for_draft(
            session=sqlite_session, draft_workflow=workflow, account_id="account-1"
        )
