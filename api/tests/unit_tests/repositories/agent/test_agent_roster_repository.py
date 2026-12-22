"""Roster visibility, publication state and referenced workflow queries."""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from enums import AppStatus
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
from models.agent_config_entities import WorkflowNodeJobConfig
from models.model import AppMode, IconType
from models.workflow import Workflow
from repositories.agent.agent_roster_queries import (
    load_published_workflows_by_agent_id,
    load_reference_counts_by_agent_id,
)
from repositories.agent.agent_roster_repository import (
    list_invite_options_in_session,
    load_active_config_is_published_by_agent_id,
    load_published_references_by_agent_id,
)
from services.entities.agent_entities import AgentSoulConfig
from tests.helpers.unit.agent_model_factories import (
    agent_soul_with_model,
    make_test_agent,
    make_test_agent_app,
    make_test_agent_workflow,
)


def test_invite_options_include_only_configured_agents(sqlite_session: Session) -> None:
    session = sqlite_session
    created_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    updated_at = datetime(2026, 1, 3, 3, 4, 5, tzinfo=UTC)
    version_created_at = datetime(2026, 1, 4, 3, 4, 5, tzinfo=UTC)
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Analyst",
        description="",
        role="researcher",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
    )
    agent.created_at = created_at
    agent.updated_at = updated_at
    version = AgentConfigSnapshot(
        id="version-1",
        tenant_id="tenant-1",
        agent_id="agent-1",
        version=1,
        config_snapshot=agent_soul_with_model(),
    )
    version.created_at = version_created_at
    agent.active_config_snapshot_id = "version-1"
    agent.active_config_has_model = True
    agent.active_config_is_published = True
    unconfigured_agent = Agent(
        id="agent-2",
        tenant_id="tenant-1",
        name="Draft Agent",
        description="",
        role="draft",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
    )
    unconfigured_agent.active_config_snapshot_id = "version-2"
    unconfigured_agent.active_config_has_model = False
    unconfigured_agent.updated_at = datetime(2026, 1, 1, 3, 4, 5, tzinfo=UTC)
    unconfigured_version = AgentConfigSnapshot(
        id="version-2",
        tenant_id="tenant-1",
        agent_id="agent-2",
        version=1,
        config_snapshot=AgentSoulConfig(),
    )
    workflow_row = make_test_agent_workflow()
    binding = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id=workflow_row.id,
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="node-1",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id=agent.id,
        current_snapshot_id=version.id,
        node_job_config=WorkflowNodeJobConfig(),
    )
    publish_revision = AgentConfigRevision(
        tenant_id="tenant-1",
        agent_id=agent.id,
        current_snapshot_id=version.id,
        revision=1,
        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
    )
    app = make_test_agent_app(app_id=workflow_row.app_id)
    session.add_all(
        [agent, unconfigured_agent, version, unconfigured_version, workflow_row, binding, publish_revision, app]
    )
    session.commit()
    invited = list_invite_options_in_session(
        session, tenant_id="tenant-1", page=1, limit=20, app_id="app-1", keyword=None, accessible_agent_ids=None
    )

    assert [item.id for item in invited.data] == ["agent-1"]
    assert invited.total == 1
    option = invited.data[0]
    assert option.active_config_snapshot is not None
    assert option.active_config_snapshot.id == "version-1"
    assert option.role == "researcher"
    assert option.created_at == int(created_at.timestamp())
    assert option.updated_at == int(updated_at.timestamp())
    assert option.active_config_snapshot.created_at == int(version_created_at.timestamp())
    assert option.active_config_is_published is True
    assert option.reference_count == 1
    assert invited.data[0].is_in_current_workflow is True
    assert invited.data[0].existing_node_ids == ("node-1",)


def test_invite_options_uses_db_filtered_pagination(sqlite_session: Session) -> None:
    session = sqlite_session
    configured_agent = Agent(
        id="agent-2",
        tenant_id="tenant-1",
        name="Ready Agent",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="version-2",
        active_config_has_model=True,
        active_config_is_published=True,
    )
    version = AgentConfigSnapshot(
        id="version-2",
        tenant_id="tenant-1",
        agent_id="agent-2",
        version=1,
        config_snapshot=agent_soul_with_model(),
    )
    publish_revision = AgentConfigRevision(
        tenant_id="tenant-1",
        agent_id=configured_agent.id,
        current_snapshot_id=version.id,
        revision=1,
        operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
    )
    session.add_all([configured_agent, version, publish_revision])
    session.commit()

    result = list_invite_options_in_session(
        session, tenant_id="tenant-1", page=1, limit=1, app_id=None, keyword=None, accessible_agent_ids=None
    )

    assert result.total == 1
    assert result.has_more is False
    assert [item.id for item in result.data] == ["agent-2"]


def test_active_config_is_published_flags_use_stored_agent_state() -> None:
    agent = Agent(
        id="agent-1",
        tenant_id="tenant-1",
        name="Published",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="version-1",
        active_config_is_published=True,
    )
    draft_agent = Agent(
        id="agent-2",
        tenant_id="tenant-1",
        name="Draft",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id=None,
        active_config_is_published=True,
    )
    dirty_agent = Agent(
        id="agent-3",
        tenant_id="tenant-1",
        name="Dirty",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id="version-3",
        active_config_is_published=False,
    )
    flags = load_active_config_is_published_by_agent_id(tenant_id="tenant-1", agents=[agent, draft_agent, dirty_agent])

    assert flags == {"agent-1": True, "agent-2": False, "agent-3": False}


def test_active_config_is_published_skips_empty_agent_ids() -> None:
    empty_id_agent = Agent(
        id="",
        tenant_id="tenant-1",
        name="Broken",
        description="",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        status=AgentStatus.ACTIVE,
        active_config_snapshot_id=None,
    )
    assert load_active_config_is_published_by_agent_id(tenant_id="tenant-1", agents=[empty_id_agent]) == {}


def test_published_references_include_app_display_fields_and_sort_by_updated_at(sqlite_session: Session) -> None:
    session = sqlite_session
    recent_updated_at = datetime(2026, 1, 7, 3, 4, 5, tzinfo=UTC)
    stale_updated_at = datetime(2026, 1, 6, 3, 4, 5, tzinfo=UTC)
    bindings = [
        WorkflowAgentNodeBinding(
            tenant_id="tenant-1",
            agent_id="agent-1",
            app_id="app-stale",
            workflow_id="workflow-stale",
            workflow_version="published-stale",
            node_id="node-b",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            current_snapshot_id="version-1",
            node_job_config=WorkflowNodeJobConfig(),
        ),
        WorkflowAgentNodeBinding(
            tenant_id="tenant-1",
            agent_id="agent-1",
            app_id="app-recent",
            workflow_id="workflow-recent",
            workflow_version="published-recent",
            node_id="node-a",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            current_snapshot_id="version-1",
            node_job_config=WorkflowNodeJobConfig(),
        ),
    ]
    stale_app = make_test_agent_app(app_id="app-stale", name="Stale Workflow", mode=AppMode.ADVANCED_CHAT)
    stale_app.workflow_id = "workflow-stale"
    stale_app.icon = "old"
    stale_app.icon_background = "#F3F4F6"
    stale_app.updated_at = stale_updated_at
    recent_app = make_test_agent_app(app_id="app-recent", name="Recent Workflow", mode=AppMode.ADVANCED_CHAT)
    recent_app.workflow_id = "workflow-recent"
    recent_app.icon_type = IconType.IMAGE
    recent_app.icon = "upload-file-id"
    recent_app.icon_background = "#E0F2FE"
    recent_app.updated_at = recent_updated_at
    session.add_all([*bindings, stale_app, recent_app])
    session.commit()
    result = load_published_references_by_agent_id(session, tenant_id="tenant-1", agent_ids=["agent-1"])

    references = result["agent-1"]
    assert [item.app_id for item in references] == ["app-recent", "app-stale"]
    assert references[0].app_icon_type == "image"
    assert references[0].app_icon == "upload-file-id"
    assert references[0].app_icon_background == "#E0F2FE"
    assert references[0].app_updated_at == int(recent_updated_at.timestamp())
    assert references[0].workflow_version == "published-recent"


def test_reference_counts_include_draft_and_published_bindings_once_per_app(sqlite_session: Session) -> None:
    session = sqlite_session
    bindings = [
        WorkflowAgentNodeBinding(
            tenant_id="tenant-1",
            agent_id="agent-1",
            app_id="app-1",
            workflow_id="workflow-draft",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id="node-draft",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            current_snapshot_id="version-1",
            node_job_config=WorkflowNodeJobConfig(),
        ),
        WorkflowAgentNodeBinding(
            tenant_id="tenant-1",
            agent_id="agent-1",
            app_id="app-1",
            workflow_id="workflow-published",
            workflow_version="v1",
            node_id="node-published",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            current_snapshot_id="version-1",
            node_job_config=WorkflowNodeJobConfig(),
        ),
        WorkflowAgentNodeBinding(
            tenant_id="tenant-1",
            agent_id="agent-1",
            app_id="app-2",
            workflow_id="workflow-stale",
            workflow_version="old-version",
            node_id="node-stale",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            current_snapshot_id="version-1",
            node_job_config=WorkflowNodeJobConfig(),
        ),
    ]
    app_one = make_test_agent_app(app_id="app-1", mode=AppMode.ADVANCED_CHAT)
    app_one.workflow_id = "workflow-published"
    app_two = make_test_agent_app(app_id="app-2", mode=AppMode.ADVANCED_CHAT)
    app_two.workflow_id = "workflow-stale"
    draft_workflow = make_test_agent_workflow(workflow_id="workflow-draft", app_id="app-1")
    published_workflow = make_test_agent_workflow(workflow_id="workflow-published", app_id="app-1")
    published_workflow.version = "v1"
    stale_workflow = make_test_agent_workflow(workflow_id="workflow-stale", app_id="app-2")
    stale_workflow.version = "current-version"
    session.add_all([*bindings, app_one, app_two, draft_workflow, published_workflow, stale_workflow])
    session.commit()
    result = load_reference_counts_by_agent_id(session, tenant_id="tenant-1", agent_ids=["agent-1"], calling_apps={})

    assert result == {"agent-1": 1}


class TestPublishedWorkflowReferences:
    def test_groups_bindings_by_workflow_app_and_sorts_by_name_on_tie(self, sqlite_session: Session) -> None:
        session = sqlite_session
        agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1")
        bindings = [
            WorkflowAgentNodeBinding(
                tenant_id="tenant-1",
                agent_id="agent-1",
                app_id="wf-app-1",
                workflow_id="wf-1",
                workflow_version="v1",
                node_id="node-b",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                current_snapshot_id="version-1",
                node_job_config=WorkflowNodeJobConfig(),
            ),
            WorkflowAgentNodeBinding(
                tenant_id="tenant-1",
                agent_id="agent-1",
                app_id="wf-app-1",
                workflow_id="wf-1",
                workflow_version="v1",
                node_id="node-a",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                current_snapshot_id="version-1",
                node_job_config=WorkflowNodeJobConfig(),
            ),
            WorkflowAgentNodeBinding(
                tenant_id="tenant-1",
                agent_id="agent-1",
                app_id="wf-app-2",
                workflow_id="wf-2",
                workflow_version="v2",
                node_id="node-a",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                current_snapshot_id="version-1",
                node_job_config=WorkflowNodeJobConfig(),
            ),
        ]
        beta_app = make_test_agent_app(app_id="wf-app-1", name="Beta Flow", mode=AppMode.WORKFLOW)
        beta_app.workflow_id = "wf-1"
        alpha_app = make_test_agent_app(app_id="wf-app-2", name="Alpha Flow", mode=AppMode.ADVANCED_CHAT)
        alpha_app.workflow_id = "wf-2"
        beta_app.updated_at = alpha_app.updated_at = datetime(2026, 1, 6, 3, 4, 5, tzinfo=UTC)
        session.add_all([agent, *bindings, beta_app, alpha_app])
        session.commit()
        result = load_published_references_by_agent_id(session, tenant_id="tenant-1", agent_ids=[agent.id])[agent.id]

        assert [r.app_name for r in result] == ["Alpha Flow", "Beta Flow"]
        beta = next(r for r in result if r.app_id == "wf-app-1")
        assert beta.node_ids == ("node-a", "node-b")  # deduped + sorted
        assert beta.workflow_id == "wf-1"
        assert beta.workflow_version == "v1"

    def test_returns_empty_when_no_agent_ids(self, sqlite_session: Session) -> None:
        assert load_published_references_by_agent_id(sqlite_session, tenant_id="tenant-1", agent_ids=[]) == {}

    def test_returns_empty_when_no_bindings(self, sqlite_session: Session) -> None:
        session = sqlite_session
        session.add(make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1"))
        session.commit()
        assert load_published_references_by_agent_id(session, tenant_id="tenant-1", agent_ids=["agent-1"]) == {}

    def test_skips_orphaned_binding_whose_app_is_gone(self, sqlite_session: Session) -> None:
        session = sqlite_session
        agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1")
        binding = WorkflowAgentNodeBinding(
            tenant_id="tenant-1",
            agent_id=agent.id,
            app_id="wf-app-gone",
            workflow_id="wf-9",
            workflow_version="v9",
            node_id="node-a",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            current_snapshot_id="version-1",
            node_job_config=WorkflowNodeJobConfig(),
        )
        session.add_all([agent, binding])
        session.commit()
        assert load_published_references_by_agent_id(session, tenant_id="tenant-1", agent_ids=["agent-1"]) == {}

    def test_skips_historical_published_workflow_versions(self, sqlite_session: Session) -> None:
        session = sqlite_session
        agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1")
        bindings = [
            WorkflowAgentNodeBinding(
                tenant_id="tenant-1",
                agent_id=agent.id,
                app_id="wf-app-1",
                workflow_id="old-wf",
                workflow_version="old",
                node_id="old",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                current_snapshot_id="version-1",
                node_job_config=WorkflowNodeJobConfig(),
            ),
            WorkflowAgentNodeBinding(
                tenant_id="tenant-1",
                agent_id=agent.id,
                app_id="wf-app-1",
                workflow_id="current-wf",
                workflow_version="v2",
                node_id="new",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                current_snapshot_id="version-1",
                node_job_config=WorkflowNodeJobConfig(),
            ),
        ]
        app = make_test_agent_app(app_id="wf-app-1", name="Flow", mode=AppMode.WORKFLOW)
        app.workflow_id = "current-wf"
        session.add_all([agent, *bindings, app])
        session.commit()
        result = load_published_references_by_agent_id(session, tenant_id="tenant-1", agent_ids=[agent.id])[agent.id]

        assert len(result) == 1
        assert result[0].workflow_id == "current-wf"
        assert result[0].node_ids == ("new",)

    def test_includes_disabled_referencing_workflow_apps_with_app_status(self, sqlite_session: Session) -> None:
        session = sqlite_session
        agent = make_test_agent(source=AgentSource.AGENT_APP, app_id="app-1")
        agent_app = make_test_agent_app(app_id="app-1", name="Roster Agent App", mode=AppMode.AGENT)
        version = AgentConfigSnapshot(
            id="version-1",
            tenant_id="tenant-1",
            agent_id=agent.id,
            version=1,
            config_snapshot=agent_soul_with_model(),
        )
        publish_revision = AgentConfigRevision(
            tenant_id="tenant-1",
            agent_id=agent.id,
            current_snapshot_id=version.id,
            revision=1,
            operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
        )
        agent.active_config_snapshot_id = version.id
        agent.active_config_has_model = True
        agent.active_config_is_published = True

        normal_app = make_test_agent_app(app_id="wf-app-normal", name="Active Flow", mode=AppMode.WORKFLOW)
        normal_app.workflow_id = "wf-normal"
        normal_app.status = AppStatus.NORMAL
        disabled_app = make_test_agent_app(app_id="wf-app-disabled", name="Disabled Flow", mode=AppMode.WORKFLOW)
        disabled_app.workflow_id = "wf-disabled"
        disabled_app.status = AppStatus.DISABLED

        normal_wf = make_test_agent_workflow(workflow_id="wf-normal", app_id=normal_app.id)
        normal_wf.version = "v1"
        disabled_wf = make_test_agent_workflow(workflow_id="wf-disabled", app_id=disabled_app.id)
        disabled_wf.version = "v1"

        bindings = [
            WorkflowAgentNodeBinding(
                tenant_id="tenant-1",
                agent_id=agent.id,
                app_id=normal_app.id,
                workflow_id=normal_wf.id,
                workflow_version="v1",
                node_id="node-normal",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                current_snapshot_id=version.id,
                node_job_config=WorkflowNodeJobConfig(),
            ),
            WorkflowAgentNodeBinding(
                tenant_id="tenant-1",
                agent_id=agent.id,
                app_id=disabled_app.id,
                workflow_id=disabled_wf.id,
                workflow_version="v1",
                node_id="node-disabled",
                binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
                current_snapshot_id=version.id,
                node_job_config=WorkflowNodeJobConfig(),
            ),
        ]
        session.add_all(
            [agent, agent_app, version, publish_revision, normal_app, disabled_app, normal_wf, disabled_wf, *bindings]
        )
        session.commit()

        assert load_reference_counts_by_agent_id(
            session, tenant_id="tenant-1", agent_ids=[agent.id], calling_apps={}
        ) == {agent.id: 2}

        published_workflows = load_published_workflows_by_agent_id(session, tenant_id="tenant-1", agent_ids=[agent.id])
        assert {ref.app.id: ref.app.status for ref in published_workflows[agent.id]} == {
            normal_app.id: AppStatus.NORMAL,
            disabled_app.id: AppStatus.DISABLED,
        }

        published_refs = load_published_references_by_agent_id(session, tenant_id="tenant-1", agent_ids=[agent.id])
        assert {ref.app_id: ref.app_status for ref in published_refs[agent.id]} == {
            normal_app.id: AppStatus.NORMAL,
            disabled_app.id: AppStatus.DISABLED,
        }

        invite_options = list_invite_options_in_session(
            session,
            tenant_id="tenant-1",
            page=1,
            limit=20,
            app_id=normal_app.id,
            keyword=None,
            accessible_agent_ids=None,
        )
        assert len(invite_options.data) == 1
        assert invite_options.data[0].reference_count == 2
        assert {ref.app_id: ref.app_status for ref in invite_options.data[0].published_references} == {
            normal_app.id: AppStatus.NORMAL,
            disabled_app.id: AppStatus.DISABLED,
        }
