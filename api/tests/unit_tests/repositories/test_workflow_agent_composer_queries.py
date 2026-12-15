from functools import partial

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from domain.app_quota import UNLIMITED_APP_QUOTA
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentIconType,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import WorkflowNodeJobConfig
from models.model import App, AppMode
from models.workflow import Workflow
from repositories.knowledge_fs_app_bindings import stage_published_agent_knowledge_bindings
from repositories.workflow_agent_composer_queries import (
    WorkflowComposerRepository,
    project_workflow_composer_state,
    read_workflow_agent_impact,
    read_workflow_composer_state,
    stage_workflow_node_job,
)
from services.agent.workflow_composer_store import (
    WorkflowComposerBindingChangedError,
    WorkflowComposerTarget,
    WorkflowComposerTargetKind,
    render_workflow_composer_state,
)
from services.app_service import AppService
from services.entities.agent_entities import (
    AgentSoulConfig,
    ComposerSavePayload,
    ComposerSaveStrategy,
    ComposerSoulLockPayload,
    ComposerVariant,
)
from services.knowledge_fs.runtime import get_knowledge_fs_runtime
from tests.helpers.unit.agent_model_factories import (
    agent_soul_with_model,
    make_test_agent,
    make_test_agent_account,
    make_test_agent_app,
    make_test_agent_snapshot,
    make_test_agent_workflow,
)
from tests.helpers.unit.model_factories import make_dataset


def test_workflow_composer_reads_active_and_historical_roster_snapshots(sqlite_session: Session) -> None:
    """Project the active or explicitly selected roster snapshot without app settings or binding writes."""
    workflow = make_test_agent_workflow()
    agent = make_test_agent()
    app_soul = AgentSoulConfig.model_validate(
        {
            "prompt": {"system_prompt": "Answer carefully"},
            "app_features": {"opening_statement": "Hello"},
            "app_variables": [{"name": "company_name", "type": "string"}],
        }
    )
    bound_snapshot = make_test_agent_snapshot(snapshot_id="bound-version", version=1)
    historical_snapshot = make_test_agent_snapshot(snapshot_id="historical-version", version=2, agent_soul=app_soul)
    active_snapshot = make_test_agent_snapshot(snapshot_id="active-version", version=3, agent_soul=app_soul)
    agent.active_config_snapshot_id = active_snapshot.id
    binding = WorkflowAgentNodeBinding(
        tenant_id=workflow.tenant_id,
        app_id=workflow.app_id,
        workflow_id=workflow.id,
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="node-1",
        node_job_config=WorkflowNodeJobConfig(),
        agent_id=agent.id,
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        current_snapshot_id=bound_snapshot.id,
    )
    sqlite_session.add_all([workflow, agent, bound_snapshot, historical_snapshot, active_snapshot, binding])
    sqlite_session.commit()

    current = read_workflow_composer_state(
        session=sqlite_session, tenant_id=workflow.tenant_id, app_id=workflow.app_id, node_id=binding.node_id
    )
    historical = read_workflow_composer_state(
        session=sqlite_session,
        tenant_id=workflow.tenant_id,
        app_id=workflow.app_id,
        node_id=binding.node_id,
        snapshot_id=historical_snapshot.id,
    )

    assert current.active_config_snapshot is not None
    assert current.active_config_snapshot.id == active_snapshot.id
    assert current.binding is not None
    assert current.binding.current_snapshot_id == active_snapshot.id
    assert historical.active_config_snapshot is not None
    assert historical.active_config_snapshot.id == historical_snapshot.id
    assert historical.binding is not None
    assert historical.binding.current_snapshot_id == historical_snapshot.id
    for state in (current, historical):
        assert state.agent_soul["prompt"] == app_soul.prompt.model_dump(mode="json")
        assert state.agent_soul["app_features"] == {}
        assert state.agent_soul["app_variables"] == []
    assert binding.current_snapshot_id == bound_snapshot.id


def test_workflow_composer_impact_includes_roster_agent_references(sqlite_session: Session) -> None:
    """Count direct snapshot references and roster bindings to the same Agent."""
    session = sqlite_session
    bindings = [
        WorkflowAgentNodeBinding(
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id=node_id,
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            agent_id="agent-1",
            current_snapshot_id="version-1",
            node_job_config=WorkflowNodeJobConfig(),
        )
        for node_id in ("node-1", "node-2")
    ]
    session.add_all(bindings)
    session.add(make_test_agent_snapshot(snapshot_id="older-version"))
    session.commit()

    for snapshot_id in ("version-1", "older-version"):
        impact = read_workflow_agent_impact(session, tenant_id="tenant-1", current_snapshot_id=snapshot_id)
        assert impact["current_snapshot_id"] == snapshot_id
        assert impact["workflow_node_count"] == 2
        assert {binding["node_id"] for binding in impact["bindings"]} == {"node-1", "node-2"}


def test_serialize_workflow_state_changes_lock_and_save_options(sqlite_session: Session) -> None:
    session = sqlite_session
    binding = WorkflowAgentNodeBinding(
        app_id="app-1",
        workflow_version="draft",
        id="binding-1",
        tenant_id="tenant-1",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id="agent-1",
        current_snapshot_id="version-1",
        workflow_id="workflow-1",
        node_id="node-1",
        node_job_config='{"workflow_prompt":"do work"}',
    )
    agent = Agent(
        tenant_id="tenant-1",
        id="agent-1",
        name="Analyst",
        description="Clarifies tenders",
        role="Tender Analyst",
        icon_type=AgentIconType.EMOJI,
        icon="robot",
        icon_background="#F5F3FF",
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ACTIVE,
    )
    version = AgentConfigSnapshot(
        tenant_id="tenant-1",
        agent_id="agent-1",
        id="version-1",
        version=1,
        config_snapshot='{"prompt":{"system_prompt":"x"}}',
    )
    state = render_workflow_composer_state(
        project_workflow_composer_state(
            session, binding=binding, agent=agent, version=version, account_id=None, include_draft_files=True
        )
    )

    soul_lock = state["soul_lock"]
    assert isinstance(soul_lock, dict)
    assert soul_lock["locked"] is True
    agent_data = state["agent"]
    assert isinstance(agent_data, dict)
    assert agent_data["role"] == "Tender Analyst"
    assert agent_data["icon_type"] == "emoji"
    assert agent_data["icon"] == "robot"
    assert agent_data["icon_background"] == "#F5F3FF"
    save_options = state["save_options"]
    assert isinstance(save_options, list)
    assert "save_as_new_version" in save_options
    agent_soul = state["agent_soul"]
    assert isinstance(agent_soul, dict)
    assert agent_soul["app_features"] == {}
    effective = state["effective_declared_outputs"]
    assert isinstance(effective, list)
    effective_names = [o["name"] for o in effective]
    assert effective_names == ["text"]


def test_serialize_workflow_state_passes_user_declared_outputs_through_effective(sqlite_session: Session) -> None:
    session = sqlite_session
    binding = WorkflowAgentNodeBinding(
        app_id="app-1",
        workflow_version="draft",
        id="binding-1",
        tenant_id="tenant-1",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id="agent-1",
        current_snapshot_id="version-1",
        workflow_id="workflow-1",
        node_id="node-1",
        node_job_config=(
            '{"workflow_prompt":"work","declared_outputs":[{"name":"summary","type":"string","required":true}]}'
        ),
    )
    agent = Agent(
        tenant_id="tenant-1",
        id="agent-1",
        name="Analyst",
        description="",
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ACTIVE,
    )
    version = AgentConfigSnapshot(
        tenant_id="tenant-1",
        agent_id="agent-1",
        id="version-1",
        version=1,
        config_snapshot='{"prompt":{"system_prompt":"x"}}',
    )
    state = render_workflow_composer_state(
        project_workflow_composer_state(
            session, binding=binding, agent=agent, version=version, account_id=None, include_draft_files=True
        )
    )

    effective = state["effective_declared_outputs"]
    assert isinstance(effective, list)
    assert [o["name"] for o in effective] == ["text", "summary"]
    assert effective[0]["required"] is False
    assert effective[1]["type"] == "string"
    assert effective[1]["required"] is True


@pytest.mark.parametrize(
    ("strategy", "operation"),
    [
        (ComposerSaveStrategy.SAVE_TO_CURRENT_VERSION, AgentConfigRevisionOperation.SAVE_CURRENT_VERSION),
        (ComposerSaveStrategy.SAVE_AS_NEW_VERSION, AgentConfigRevisionOperation.SAVE_NEW_VERSION),
    ],
)
def test_workflow_composer_version_save_retains_home_and_previous_snapshot(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    strategy: ComposerSaveStrategy,
    operation: AgentConfigRevisionOperation,
) -> None:
    """Append the selected revision without replacing the immutable source snapshot."""
    app = make_test_agent_app(mode=AppMode.WORKFLOW)
    workflow = make_test_agent_workflow()
    agent = make_test_agent()
    source = make_test_agent_snapshot()
    source.home_snapshot_id = "home-source"
    agent.active_config_snapshot_id = source.id
    binding = WorkflowAgentNodeBinding(
        tenant_id=agent.tenant_id,
        app_id=app.id,
        workflow_id=workflow.id,
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id=agent.id,
        current_snapshot_id=source.id,
        node_job_config=WorkflowNodeJobConfig(),
    )
    sqlite_session.add_all([app, workflow, agent, source, binding])
    sqlite_session.commit()

    soul = agent_soul_with_model()
    soul.prompt.system_prompt = "new instructions"
    result = WorkflowComposerRepository(session_factory=sqlite_session_factory).save_version(
        tenant_id=agent.tenant_id,
        target=WorkflowComposerTarget(WorkflowComposerTargetKind.WORKFLOW, app.id),
        node_id=binding.node_id,
        account_id="account-1",
        payload=ComposerSavePayload(
            variant=ComposerVariant.WORKFLOW,
            save_strategy=strategy,
            soul_lock=ComposerSoulLockPayload(locked=False),
            agent_soul=soul,
            version_note="retain Home",
        ),
        expected_publication_app_id=None,
    )

    assert result.active_config_snapshot is not None
    with sqlite_session_factory() as observer:
        new = observer.get_one(AgentConfigSnapshot, result.active_config_snapshot.id)
        assert new.id != source.id
        assert new.home_snapshot_id == source.home_snapshot_id
        assert new.version == 2
        assert AgentSoulConfig.model_validate(new.config_snapshot_dict).prompt.system_prompt == "new instructions"
        assert observer.get_one(AgentConfigSnapshot, source.id).config_snapshot_dict == source.config_snapshot_dict
        revision = observer.scalars(
            select(AgentConfigRevision).where(AgentConfigRevision.current_snapshot_id == new.id)
        ).one()
        assert revision.operation is operation
        assert revision.previous_snapshot_id == source.id


@pytest.fixture
def workflow_composer_store(sqlite_session_factory: sessionmaker[Session]) -> WorkflowComposerRepository:
    """Wire the real roster save and its KnowledgeFS transaction participant."""
    return WorkflowComposerRepository(
        session_factory=sqlite_session_factory,
        stage_publication_bindings=partial(
            stage_published_agent_knowledge_bindings,
            load_stager=lambda: get_knowledge_fs_runtime(sqlite_session_factory).app_bindings,
        ),
    )


@pytest.mark.parametrize("strategy", [ComposerSaveStrategy.SAVE_AS_NEW_AGENT, ComposerSaveStrategy.SAVE_TO_ROSTER])
def test_workflow_composer_roster_save_retains_omitted_node_job(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    workflow_composer_store: WorkflowComposerRepository,
    strategy: ComposerSaveStrategy,
) -> None:
    """Preserve the existing job and report which inline Agent the save displaced."""
    account = make_test_agent_account()
    app = make_test_agent_app(mode=AppMode.WORKFLOW)
    workflow = make_test_agent_workflow()
    inline_agent = make_test_agent(scope=AgentScope.WORKFLOW_ONLY, source=AgentSource.WORKFLOW)
    original = make_test_agent_snapshot()
    inline_agent.active_config_snapshot_id = original.id
    job = WorkflowNodeJobConfig.model_validate(
        {
            "workflow_prompt": "Keep this task",
            "output_routes": {
                "enabled": True,
                "routes": [{"id": "accepted", "name": "Accept"}, {"id": "rejected", "name": "Reject"}],
            },
        }
    )
    binding = WorkflowAgentNodeBinding(
        tenant_id=inline_agent.tenant_id,
        app_id=app.id,
        workflow_id=workflow.id,
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id=inline_agent.id,
        current_snapshot_id=original.id,
        node_job_config=job,
    )
    sqlite_session.add_all([account, app, workflow, inline_agent, original, binding])
    sqlite_session.commit()

    store = workflow_composer_store
    payload = ComposerSavePayload(
        variant=ComposerVariant.WORKFLOW,
        save_strategy=strategy,
        agent_soul=agent_soul_with_model() if strategy is ComposerSaveStrategy.SAVE_AS_NEW_AGENT else None,
    )
    tenant_id = inline_agent.tenant_id
    target = WorkflowComposerTarget(WorkflowComposerTargetKind.WORKFLOW, app.id)
    source = store.roster_save_source(tenant_id=tenant_id, target=target, node_id=binding.node_id, payload=payload)
    saved = store.save_roster(
        tenant_id=tenant_id,
        target=target,
        node_id=binding.node_id,
        account_id=account.id,
        payload=payload,
        source=source,
        settings=AppService.prepare_creation(tenant_id, source.params),
        default_model=None,
        quota=UNLIMITED_APP_QUOTA,
    )

    assert saved.displaced_inline_agent_id == inline_agent.id
    assert saved.created_app.agent_id != inline_agent.id
    with sqlite_session_factory() as observer:
        updated = observer.get_one(WorkflowAgentNodeBinding, binding.id)
        assert updated.binding_type is WorkflowAgentBindingType.ROSTER_AGENT
        assert updated.agent_id == saved.created_app.agent_id
        assert WorkflowNodeJobConfig.model_validate(updated.node_job_config_dict) == job
        agent = observer.get_one(Agent, saved.created_app.agent_id)
        assert agent.active_config_has_model is True
        assert agent.active_config_is_published is True


def test_workflow_composer_roster_save_rejects_revised_binding(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    workflow_composer_store: WorkflowComposerRepository,
) -> None:
    """Reject an Agent save when a separate transaction moved the prepared binding's snapshot."""
    account, app, workflow = (
        make_test_agent_account(),
        make_test_agent_app(mode=AppMode.WORKFLOW),
        make_test_agent_workflow(),
    )
    agent = make_test_agent(scope=AgentScope.WORKFLOW_ONLY, source=AgentSource.WORKFLOW)
    original = make_test_agent_snapshot()
    revised = make_test_agent_snapshot(snapshot_id="revised-snapshot", version=2)
    binding = WorkflowAgentNodeBinding(
        tenant_id=agent.tenant_id,
        app_id=app.id,
        workflow_id=workflow.id,
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id=agent.id,
        current_snapshot_id=original.id,
        node_job_config=WorkflowNodeJobConfig(),
    )
    sqlite_session.add_all([account, app, workflow, agent, original, revised, binding])
    sqlite_session.commit()

    store = workflow_composer_store
    tenant_id = agent.tenant_id
    target = WorkflowComposerTarget(WorkflowComposerTargetKind.WORKFLOW, app.id)
    payload = ComposerSavePayload(variant=ComposerVariant.WORKFLOW, save_strategy=ComposerSaveStrategy.SAVE_TO_ROSTER)
    source = store.roster_save_source(tenant_id=tenant_id, target=target, node_id=binding.node_id, payload=payload)
    assert source.binding is not None
    assert source.binding.current_snapshot_id == original.id
    settings = AppService.prepare_creation(tenant_id, source.params)
    with sqlite_session_factory.begin() as concurrent:
        concurrent.get_one(WorkflowAgentNodeBinding, binding.id).current_snapshot_id = revised.id

    with pytest.raises(WorkflowComposerBindingChangedError):
        store.save_roster(
            tenant_id=tenant_id,
            target=target,
            node_id=binding.node_id,
            account_id=account.id,
            payload=payload,
            source=source,
            settings=settings,
            default_model=None,
            quota=UNLIMITED_APP_QUOTA,
        )

    with sqlite_session_factory() as observer:
        assert observer.scalars(select(App.id)).all() == [app.id]
        assert observer.scalars(select(Agent.id)).all() == [agent.id]
        assert observer.get_one(WorkflowAgentNodeBinding, binding.id).current_snapshot_id == revised.id


def test_node_job_only_updates_inline_agent_soul(sqlite_session: Session) -> None:
    """Stage a new revision and rebase a shared draft while retaining the existing node job and Home snapshot."""
    session = sqlite_session
    inline_agent = Agent(
        tenant_id="tenant-1",
        name="Agent",
        source=AgentSource.WORKFLOW,
        id="inline-agent-1",
        scope=AgentScope.WORKFLOW_ONLY,
        active_config_snapshot_id="inline-version-1",
        active_config_has_model=False,
        updated_by=None,
    )
    current_snapshot = AgentConfigSnapshot(
        id="inline-version-1",
        tenant_id="tenant-1",
        agent_id="inline-agent-1",
        version=1,
        home_snapshot_id="home-inline-1",
        config_snapshot='{"prompt":{"system_prompt":"old"}}',
    )
    normal_draft = AgentConfigDraft(
        id="draft-1",
        tenant_id="tenant-1",
        agent_id="inline-agent-1",
        draft_type=AgentConfigDraftType.DRAFT,
        account_id=None,
        draft_owner_key="",
        base_snapshot_id="inline-version-1",
        home_snapshot_id="home-inline-1",
        config_snapshot=AgentSoulConfig.model_validate({"prompt": {"system_prompt": "old"}}),
    )
    binding = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version="draft",
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="inline-agent-1",
        current_snapshot_id="inline-version-1",
        node_job_config=WorkflowNodeJobConfig.model_validate(
            {
                "workflow_prompt": "use prior output",
                "declared_outputs": [{"name": "summary", "type": "string"}],
                "output_routes": {
                    "enabled": True,
                    "routes": [{"id": "accepted", "name": "Accept"}, {"id": "rejected", "name": "Reject"}],
                },
            }
        ),
    )
    original_node_job = binding.node_job_config_dict
    session.add_all([inline_agent, current_snapshot, normal_draft, binding])
    session.commit()
    payload = ComposerSavePayload.model_validate(
        {
            "variant": ComposerVariant.WORKFLOW.value,
            "save_strategy": ComposerSaveStrategy.NODE_JOB_ONLY.value,
            "agent_soul": {
                "model": {
                    "plugin_id": "langgenius/openai/openai",
                    "model_provider": "openai",
                    "model": "gpt-4o",
                },
                "prompt": {"system_prompt": "new"},
            },
        }
    )

    updated_binding = stage_workflow_node_job(
        session=session,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        node_id="node-1",
        account_id="account-1",
        binding=binding,
        payload=payload,
    )

    assert updated_binding.current_snapshot_id is not None
    assert updated_binding.current_snapshot_id != current_snapshot.id
    next_snapshot = session.get_one(AgentConfigSnapshot, updated_binding.current_snapshot_id)
    assert next_snapshot.version == 2
    assert next_snapshot.config_snapshot_dict["prompt"]["system_prompt"] == "new"
    revision = session.scalars(select(AgentConfigRevision).where(AgentConfigRevision.agent_id == inline_agent.id)).one()
    assert revision.previous_snapshot_id == current_snapshot.id
    assert revision.current_snapshot_id == next_snapshot.id
    assert revision.operation == AgentConfigRevisionOperation.SAVE_CURRENT_VERSION
    assert updated_binding.node_job_config_dict == original_node_job
    assert updated_binding.updated_by == "account-1"
    assert inline_agent.active_config_snapshot_id == next_snapshot.id
    assert inline_agent.active_config_has_model is True
    assert inline_agent.updated_by == "account-1"
    assert normal_draft.id == "draft-1"
    assert normal_draft.base_snapshot_id == next_snapshot.id
    assert normal_draft.home_snapshot_id == next_snapshot.home_snapshot_id == current_snapshot.home_snapshot_id
    assert normal_draft.config_snapshot_dict == next_snapshot.config_snapshot_dict
    assert normal_draft.updated_by == "account-1"


def test_node_job_only_switches_roster_binding_to_inline_agent(sqlite_session: Session) -> None:
    """Starting from scratch rebinds the node and preserves its existing job and roster source."""
    session = sqlite_session
    roster_agent = make_test_agent(agent_id="roster-agent-1", source=AgentSource.AGENT_APP, app_id="source-app")
    roster_snapshot = make_test_agent_snapshot(snapshot_id="roster-version-1", agent_id=roster_agent.id)
    roster_agent.active_config_snapshot_id = roster_snapshot.id
    existing_node_job = WorkflowNodeJobConfig(workflow_prompt="keep the existing task")
    binding = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version="draft",
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id=roster_agent.id,
        current_snapshot_id=roster_snapshot.id,
        node_job_config=existing_node_job,
        created_by="account-1",
        updated_by="account-1",
    )
    session.add_all([roster_agent, roster_snapshot, binding])
    session.commit()

    payload = ComposerSavePayload.model_validate(
        {
            "variant": ComposerVariant.WORKFLOW.value,
            "save_strategy": ComposerSaveStrategy.NODE_JOB_ONLY.value,
            "binding": {"binding_type": WorkflowAgentBindingType.INLINE_AGENT.value},
            "agent_soul": {"prompt": {"system_prompt": "start from scratch"}},
        }
    )

    updated_binding = stage_workflow_node_job(
        session=session,
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        node_id="node-1",
        account_id="account-1",
        binding=binding,
        payload=payload,
    )

    assert updated_binding is binding
    assert binding.node_job_config is existing_node_job
    session.commit()
    session.expire_all()

    assert binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT
    assert binding.agent_id is not None
    assert binding.agent_id != roster_agent.id
    assert binding.current_snapshot_id is not None
    assert binding.node_job_config_dict["workflow_prompt"] == "keep the existing task"
    assert binding.updated_by == "account-1"

    inline_agent = session.get_one(Agent, binding.agent_id)
    inline_snapshot = session.get_one(AgentConfigSnapshot, binding.current_snapshot_id)
    assert (inline_agent.tenant_id, inline_agent.app_id, inline_agent.workflow_id, inline_agent.workflow_node_id) == (
        "tenant-1",
        "app-1",
        "workflow-1",
        "node-1",
    )
    assert inline_agent.scope is AgentScope.WORKFLOW_ONLY
    assert inline_agent.source is AgentSource.WORKFLOW
    assert inline_agent.created_by == "account-1"
    assert inline_agent.active_config_snapshot_id == inline_snapshot.id
    assert (inline_snapshot.tenant_id, inline_snapshot.agent_id) == (inline_agent.tenant_id, inline_agent.id)
    assert inline_snapshot.config_snapshot_dict["prompt"]["system_prompt"] == "start from scratch"
    assert roster_agent.active_config_snapshot_id == roster_snapshot.id
    assert roster_agent.status is AgentStatus.ACTIVE


def test_node_job_only_rejects_start_from_scratch_with_existing_inline_binding_id(sqlite_session: Session) -> None:
    """A fresh inline binding cannot adopt the client-supplied Agent ID."""
    session = sqlite_session
    binding = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version="draft",
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id="roster-agent-1",
        current_snapshot_id="roster-version-1",
        node_job_config=WorkflowNodeJobConfig(),
    )
    payload = ComposerSavePayload.model_validate(
        {
            "variant": ComposerVariant.WORKFLOW.value,
            "save_strategy": ComposerSaveStrategy.NODE_JOB_ONLY.value,
            "binding": {
                "binding_type": WorkflowAgentBindingType.INLINE_AGENT.value,
                "agent_id": "existing-inline-agent",
            },
        }
    )

    with pytest.raises(ValueError, match="Start from Scratch"):
        stage_workflow_node_job(
            session=session,
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            node_id="node-1",
            account_id="account-1",
            binding=binding,
            payload=payload,
        )


def test_node_job_only_rejects_inline_binding_pointing_to_roster_agent(sqlite_session: Session) -> None:
    """An inconsistent persisted binding must not let the node overwrite a roster Agent's Soul."""
    session = sqlite_session
    roster_agent = Agent(
        tenant_id="tenant-1", name="Agent", source=AgentSource.ROSTER, id="agent-1", scope=AgentScope.ROSTER
    )

    binding = WorkflowAgentNodeBinding(
        node_job_config=WorkflowNodeJobConfig(),
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version="draft",
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="agent-1",
        current_snapshot_id="inline-version-1",
    )
    session.add_all([roster_agent, binding])
    session.commit()
    payload = ComposerSavePayload.model_validate(
        {
            "variant": ComposerVariant.WORKFLOW.value,
            "save_strategy": ComposerSaveStrategy.NODE_JOB_ONLY.value,
            "agent_soul": {"prompt": {"system_prompt": "new"}},
        }
    )

    with pytest.raises(ValueError, match="workflow-only agent"):
        stage_workflow_node_job(
            session=session,
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            node_id="node-1",
            account_id="account-1",
            binding=binding,
            payload=payload,
        )


def test_workflow_composer_finds_malformed_missing_and_foreign_datasets(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session]
) -> None:
    owned = make_dataset(dataset_id="550e8400-e29b-41d4-a716-446655440000")
    foreign = make_dataset(dataset_id="550e8400-e29b-41d4-a716-446655440001", tenant_id="other-tenant")
    missing_id = "550e8400-e29b-41d4-a716-446655440002"
    sqlite_session.add_all([owned, foreign])
    sqlite_session.commit()

    assert WorkflowComposerRepository(session_factory=sqlite_session_factory).missing_composer_datasets(
        tenant_id=owned.tenant_id, dataset_ids=["not-a-uuid", owned.id, missing_id, foreign.id]
    ) == ["not-a-uuid", missing_id, foreign.id]
