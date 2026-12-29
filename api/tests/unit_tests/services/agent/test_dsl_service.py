import json
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from core.workflow.file_reference import build_file_reference
from domain.workflow.agent_node import (
    AGENT_NODE_JOB_DSL_KEY,
    AGENT_NODE_KIND,
    AGENT_NODE_VERSION,
    AGENT_PACKAGE_REF_KEY,
    iter_agent_v2_nodes,
)
from graphon.enums import BuiltinNodeTypes
from models.account import Account
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigRevisionOperation,
    AgentConfigSnapshot,
    AgentDebugConversation,
    AgentIconType,
    AgentScope,
    AgentSource,
    AgentStatus,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import (
    AgentConfigFileRefConfig,
    AgentConfigSkillRefConfig,
    AgentSoulConfig,
    AgentSoulModelConfig,
    WorkflowNodeJobConfig,
)
from models.base import Base
from models.dataset import Dataset
from models.enums import AppStatus
from models.model import App, AppMode, AppModelConfig, IconType
from models.skill import AgentSkillBinding, AgentSkillBindingSnapshot, Skill
from models.tools import ToolFile
from models.workflow import Workflow, WorkflowType
from repositories.agent.agent_package_resources import SQLAlchemyAgentAppYamlImportStore, load_package_soul_facts
from repositories.agent.agent_roster_queries import unique_roster_name
from repositories.agent.agent_skill_bindings import restore_package_workspace_skill_bindings
from repositories.workflow.agent_package_export import read_workflow_agent_package_source
from repositories.workflow.agent_package_import import (
    SQLAlchemyWorkflowAgentPackageImportStore,
    _agent_icon_type,
    _create_snapshot,
    _create_workflow_only_agent,
    clone_inline_workflow_agent,
)
from services.agent.dependency_service import extract_package_dependencies
from services.agent.dsl_entities import (
    AgentNodeBindingDict,
    AgentNodeDataDict,
    AgentNodeGraphDict,
    AgentNodeGraphNodeDict,
    AgentPackage,
    AgentPackageMetadata,
    AgentPackageOmittedAsset,
    AgentPackageWorkspaceSkill,
    make_portable_agent_package,
    parse_agent_node_graph,
)
from services.agent.package_soul import resolve_package_soul
from services.agent.package_store import AgentPackageExportSource, PackageSoulFacts
from services.agent.roster_package import import_agent_app_yaml_package
from services.entities.dsl_entities import DslImportWarning
from services.workflow.agent_package_export import export_workflow_agent_packages
from services.workflow.agent_package_import import (
    graph_without_package_bindings,
    import_workflow_agent_packages,
    is_agent_v2_graph,
)
from tests.helpers.unit.model_factories import make_upload_file, make_workflow


def _agent(
    *,
    agent_id: str = "agent-1",
    app_id: str | None = None,
    name: str = "Portable Agent",
    scope: AgentScope = AgentScope.ROSTER,
    source: AgentSource = AgentSource.AGENT_APP,
) -> Agent:
    agent = Agent(
        tenant_id="tenant-1",
        name=name,
        description="description",
        role="researcher",
        scope=scope,
        source=source,
        status=AgentStatus.ACTIVE,
        app_id=app_id,
        icon_type=AgentIconType.EMOJI,
        icon="R",
    )
    agent.id = agent_id
    return agent


def _snapshot(
    *,
    snapshot_id: str = "snapshot-1",
    agent_id: str = "agent-1",
    version: int = 1,
    soul: AgentSoulConfig | None = None,
) -> AgentConfigSnapshot:
    snapshot = AgentConfigSnapshot(
        tenant_id="tenant-1",
        agent_id=agent_id,
        version=version,
        home_snapshot_id="home-1",
        config_snapshot=soul or AgentSoulConfig(),
        created_by="account-1",
    )
    snapshot.id = snapshot_id
    return snapshot


def _app(*, name: str = "", description: str = "", mode: AppMode = AppMode.AGENT_CHAT) -> App:
    return App(
        id="app-1",
        tenant_id="tenant-1",
        name=name,
        description=description,
        mode=mode,
        status=AppStatus.NORMAL,
        enable_site=False,
        enable_api=False,
        api_rpm=0,
        api_rph=0,
    )


def _account() -> Account:
    account = Account(name="Owner", email="owner@example.com")
    account.id = "account-1"
    return account


def _workflow(*, workflow_id: str = "workflow-1") -> Workflow:
    return Workflow(
        id=workflow_id,
        tenant_id="tenant-1",
        app_id="app-1",
        type=WorkflowType.WORKFLOW,
        version=Workflow.VERSION_DRAFT,
        graph=json.dumps({"nodes": [], "edges": []}),
        _features={},
        created_by="account-1",
        _environment_variables=[],
        _conversation_variables=[],
    )


def _agent_node(node_id: str, binding: AgentNodeBindingDict | None = None) -> AgentNodeGraphNodeDict:
    data: AgentNodeDataDict = {
        "type": BuiltinNodeTypes.AGENT,
        "version": AGENT_NODE_VERSION,
        "agent_node_kind": AGENT_NODE_KIND,
    }
    if binding is not None:
        data["agent_binding"] = binding
    return {"id": node_id, "data": data}


@pytest.mark.parametrize("include_assets", [False, True])
def test_make_portable_agent_package_strips_workspace_credentials_and_assets(include_assets: bool) -> None:
    soul = AgentSoulConfig.model_validate(
        {
            "model": {
                "plugin_id": "langgenius/openai",
                "model_provider": "langgenius/openai/openai",
                "model": "gpt-test",
                "credential_ref": {"type": "provider", "id": "model-secret"},
            },
            "tools": {
                "dify_tools": [
                    {
                        "provider_id": "langgenius/google/google",
                        "provider_type": "plugin",
                        "tool_name": "search",
                        "credential_type": "api-key",
                        "credential_ref": {"type": "tool", "id": "tool-secret"},
                        "max_calls_per_run": 3,
                        "runtime_parameters": {
                            "query": "hello",
                            "upload_file_id": "upload-1",
                            "api_key": "plain-secret",
                        },
                    }
                ],
                "cli_tools": [
                    {
                        "name": "cli",
                        "env": {
                            "secret_refs": [
                                {
                                    "name": "TOKEN",
                                    "value": "plain-secret",
                                    "credential_id": "credential-1",
                                }
                            ]
                        },
                    }
                ],
            },
            "env": {"secret_refs": [{"name": "GLOBAL_TOKEN", "value": "plain-secret", "id": "secret-1"}]},
            "config_skills": [{"name": "research", "file_id": "skill-file"}, {"name": "missing", "is_missing": True}],
            "config_files": [
                {"name": "guide.md", "file_kind": "upload_file", "file_id": "config-file", "mime_type": "text/markdown"}
            ],
            "human": {
                "contacts": [
                    {
                        "id": "human-1",
                        "tenant_id": "tenant-1",
                        "name": "Reviewer",
                        "email": "reviewer@example.com",
                    }
                ]
            },
        }
    )

    original = soul.model_dump(mode="json")
    package = make_portable_agent_package(_agent(), soul, include_assets=include_assets)
    assert soul.model_dump(mode="json") == original
    serialized = package.model_dump(mode="json")

    assert package.soul.model is not None
    assert package.soul.model.credential_ref is None
    assert package.soul.tools.dify_tools[0].credential_type == "unauthorized"
    assert package.soul.tools.dify_tools[0].credential_ref is None
    assert package.soul.tools.dify_tools[0].max_calls_per_run == 3
    assert AgentPackage.model_validate_json(package.model_dump_json()).soul.tools.dify_tools[0].max_calls_per_run == 3
    assert package.soul.tools.dify_tools[0].runtime_parameters["upload_file_id"] is None
    assert package.soul.tools.dify_tools[0].runtime_parameters["api_key"] is None
    assert package.soul.config_skills[0].name == "research"
    assert package.soul.config_skills[0].file_id == ("skill-file" if include_assets else "")
    assert package.soul.config_skills[0].is_missing is (not include_assets)
    assert package.soul.config_files[0].name == "guide.md"
    assert package.soul.config_files[0].file_id == ("config-file" if include_assets else "")
    assert package.soul.config_files[0].is_missing is (not include_assets)
    assert package.soul.config_skills[1].is_missing
    assert package.soul.config_files[0].mime_type == "text/markdown"
    assert [asset.kind for asset in package.omitted_assets] == (
        ["skill"] if include_assets else ["skill", "skill", "file"]
    )
    assert [asset.name for asset in package.omitted_assets] == (
        ["missing"] if include_assets else ["research", "missing", "guide.md"]
    )
    assert "plain-secret" not in str(serialized)
    assert "model-secret" not in str(serialized)
    assert "tool-secret" not in str(serialized)
    assert ("skill-file" in str(serialized)) is include_assets
    assert ("config-file" in str(serialized)) is include_assets
    assert package.soul.human.contacts[0].id is None
    assert package.soul.human.contacts[0].name == "Reviewer"

    package.soul.config_skills[0].description = "Changed"
    package.soul.config_files[0].name = "changed.md"
    package.soul.tools.cli_tools[0].env.secret_refs[0].name = "CHANGED"
    assert soul.model_dump(mode="json") == original


def test_agent_package_round_trips_as_strict_dsl_dto() -> None:
    package = make_portable_agent_package(_agent(), AgentSoulConfig())

    restored = AgentPackage.model_validate(package.model_dump(mode="json"))

    assert restored == package


def test_agent_package_normalizes_legacy_null_missing_asset_file_ids() -> None:
    package = make_portable_agent_package(
        _agent(),
        AgentSoulConfig.model_validate(
            {
                "config_skills": [{"name": "research", "file_id": "skill-file"}],
                "config_files": [{"name": "guide.md", "file_kind": "tool_file", "file_id": "config-file"}],
            }
        ),
    ).model_dump(mode="json")
    package["soul"]["config_skills"][0]["file_id"] = None
    package["soul"]["config_files"][0]["file_id"] = None

    restored = AgentPackage.model_validate(package)

    assert restored.soul.config_skills[0].file_id == ""
    assert restored.soul.config_files[0].file_id == ""
    assert restored.model_dump(mode="json")["soul"]["config_skills"][0]["file_id"] == ""
    assert restored.model_dump(mode="json")["soul"]["config_files"][0]["file_id"] == ""


@pytest.mark.parametrize(
    ("target", "asset"),
    [
        (
            "config_skills",
            AgentConfigSkillRefConfig(name="research", file_id="skill-file"),
        ),
        (
            "config_files",
            AgentConfigFileRefConfig(name="guide.md", file_kind="tool_file", file_id="config-file"),
        ),
    ],
)
def test_agent_package_rejects_null_file_id_for_available_assets(
    target: str, asset: AgentConfigSkillRefConfig | AgentConfigFileRefConfig
) -> None:
    package = make_portable_agent_package(_agent(), AgentSoulConfig()).model_dump(mode="json")
    asset_payload = asset.model_dump(mode="json")
    # Simulate a malformed export: an available asset whose file_id arrived as null.
    asset_payload["file_id"] = None
    package["soul"][target] = [asset_payload]

    with pytest.raises(ValidationError):
        AgentPackage.model_validate(package)


def test_import_warnings_cover_runtime_setup_removed_from_package() -> None:
    soul = AgentSoulConfig.model_validate(
        {
            "tools": {
                "dify_tools": [
                    {
                        "provider_id": "langgenius/google/google",
                        "provider_type": "plugin",
                        "tool_name": "search",
                        "credential_type": "unauthorized",
                    }
                ],
                "cli_tools": [{"name": "cli", "env": {"secret_refs": [{"name": "CLI_TOKEN"}]}}],
            },
            "env": {"secret_refs": [{"name": "GLOBAL_TOKEN"}]},
            "human": {"contacts": [{"name": "Reviewer", "email": "reviewer@example.com"}]},
            "knowledge": {"spaces": [{"id": "knowledge", "control_space_id": str(uuid4()), "name": "Knowledge"}]},
        }
    )
    resolved, warnings = resolve_package_soul(
        package=make_portable_agent_package(_agent(), soul),
        package_path="agent_packages.agent_1",
        facts=PackageSoulFacts(dataset_ids=frozenset(), tool_file_ids=frozenset(), upload_file_ids=frozenset()),
        previous=None,
    )

    assert resolved.knowledge.spaces[0].is_missing
    assert not soul.knowledge.spaces[0].is_missing
    assert [warning.code for warning in warnings] == [
        "agent_tool_authorization_required",
        "agent_secret_required",
        "agent_secret_required",
        "agent_human_contact_unresolved",
        "agent_knowledge_fs_rebind_required",
    ]


def test_agent_package_rejects_unknown_schema_version() -> None:
    package = make_portable_agent_package(_agent(), AgentSoulConfig()).model_dump(mode="json")
    package["schema_version"] = 2

    with pytest.raises(ValidationError):
        AgentPackage.model_validate(package)


def test_parse_agent_node_graph_preserves_other_graph_fields() -> None:
    graph = json.loads(
        json.dumps(
            {
                "nodes": [
                    {
                        "id": "agent-1",
                        "data": {
                            "type": BuiltinNodeTypes.AGENT,
                            "version": AGENT_NODE_VERSION,
                            "agent_node_kind": AGENT_NODE_KIND,
                            "agent_parameters": {"prompt": "preserve this"},
                        },
                        "position": {"x": 1, "y": 2},
                    }
                ],
                "edges": [],
                "viewport": {"x": 1, "y": 2, "zoom": 1},
            }
        )
    )

    assert parse_agent_node_graph(graph) == graph


def test_export_workflow_packages_deduplicates_exact_pins_of_shared_agent(sqlite_session: Session) -> None:
    """Saved historical pins determine package identity; the original graph stays unchanged."""
    pins = {"node-1": "snapshot-2", "node-2": "snapshot-1", "node-3": "snapshot-2"}
    graph: AgentNodeGraphDict = {"nodes": [_agent_node(node_id) for node_id in pins], "edges": []}
    agent = _agent()
    agent.active_config_snapshot_id = "snapshot-3"
    snapshots = [
        _snapshot(snapshot_id=f"snapshot-{version}", version=version, soul=AgentSoulConfig(config_note=note))
        for version, note in [(1, "old"), (2, "pinned"), (3, "active")]
    ]
    bindings = [
        WorkflowAgentNodeBinding(
            id=f"binding-{node_id}",
            tenant_id="tenant-1",
            app_id="app-1",
            workflow_id="workflow-1",
            workflow_version=Workflow.VERSION_DRAFT,
            node_id=node_id,
            agent_id="agent-1",
            current_snapshot_id=snapshot_id,
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            node_job_config={"workflow_prompt": node_id},
            created_by="account-1",
        )
        for node_id, snapshot_id in pins.items()
    ]
    sqlite_session.add_all([agent, *snapshots, *bindings])
    sqlite_session.commit()

    source = read_workflow_agent_package_source(sqlite_session, workflow=_workflow(), graph=graph, include_assets=False)
    # Assembly consumes detached values; it does not need the ORM rows or a live Session.
    sqlite_session.close()
    portable_graph, packages = export_workflow_agent_packages(source, resource_exporter=None)

    assert list(packages) == ["agent_1", "agent_2"]
    assert packages["agent_1"].soul.config_note == "pinned"
    assert packages["agent_2"].soul.config_note == "old"
    for node, package_ref in zip(portable_graph["nodes"], ["agent_1", "agent_2", "agent_1"], strict=True):
        assert node["data"]["agent_binding"] == {
            "binding_type": WorkflowAgentBindingType.ROSTER_AGENT.value,
            AGENT_PACKAGE_REF_KEY: package_ref,
        }
        assert node["data"][AGENT_NODE_JOB_DSL_KEY]["workflow_prompt"] == node["id"]
    assert graph == {"nodes": [_agent_node(node_id) for node_id in pins], "edges": []}
    assert source.graph == graph


def test_export_workflow_packages_collects_assets_and_requires_exporter(sqlite_session: Session) -> None:
    graph: AgentNodeGraphDict = {"nodes": [_agent_node("node-1")], "edges": []}
    binding = WorkflowAgentNodeBinding(
        id="binding-node-1",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="node-1",
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        node_job_config={"workflow_prompt": "work"},
        created_by="account-1",
    )
    sqlite_session.add_all([_agent(), _snapshot(), binding])
    sqlite_session.commit()

    source = read_workflow_agent_package_source(sqlite_session, workflow=_workflow(), graph=graph, include_assets=True)
    sqlite_session.close()

    with pytest.raises(ValueError, match="requires a resource exporter"):
        export_workflow_agent_packages(source, resource_exporter=None)

    collected: list[tuple[str, str]] = []

    class _Collector:
        def collect_package(self, *, source: AgentPackageExportSource, package_ref: str) -> AgentPackage:
            collected.append((source.agent_id, package_ref))
            return AgentPackage(metadata=source.metadata, soul=source.soul)

    _, packages = export_workflow_agent_packages(source, resource_exporter=_Collector())
    assert collected == [("agent-1", "agent_1")]
    assert list(packages) == ["agent_1"]


def test_export_workflow_packages_rejects_binding_outside_workflow_scope(sqlite_session: Session) -> None:
    """Bindings outside the admitted owner chain cannot satisfy a native node's pin."""
    bindings = [
        WorkflowAgentNodeBinding(
            tenant_id=tenant_id,
            app_id=app_id,
            workflow_id=workflow_id,
            workflow_version=workflow_version,
            node_id="node-1",
            agent_id="agent-1",
            current_snapshot_id="snapshot-1",
            binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
            node_job_config=WorkflowNodeJobConfig(),
        )
        for tenant_id, app_id, workflow_id, workflow_version in [
            ("tenant-2", "app-1", "workflow-1", Workflow.VERSION_DRAFT),
            ("tenant-1", "app-2", "workflow-1", Workflow.VERSION_DRAFT),
            ("tenant-1", "app-1", "workflow-2", Workflow.VERSION_DRAFT),
            ("tenant-1", "app-1", "workflow-1", "published"),
        ]
    ]
    sqlite_session.add_all([_agent(), _snapshot(), *bindings])
    sqlite_session.commit()

    with pytest.raises(ValueError, match="no complete persisted binding"):
        read_workflow_agent_package_source(
            sqlite_session,
            workflow=_workflow(),
            graph={"nodes": [_agent_node("node-1")], "edges": []},
            include_assets=False,
        )


@pytest.mark.parametrize(
    ("foreign_row", "expected_error"),
    [
        ("agent_tenant", "source Agent is unavailable"),
        ("snapshot_tenant", "source snapshot is unavailable"),
        ("snapshot_agent", "source snapshot is unavailable"),
    ],
)
def test_export_workflow_packages_rejects_foreign_pinned_source(
    sqlite_session: Session, foreign_row: str, expected_error: str
) -> None:
    """An owned binding must resolve its Agent and exact Agent-owned snapshot in the same tenant."""
    agent = _agent()
    snapshot = _snapshot()
    if foreign_row == "agent_tenant":
        agent.tenant_id = "tenant-2"
    elif foreign_row == "snapshot_tenant":
        snapshot.tenant_id = "tenant-2"
    else:
        snapshot.agent_id = "agent-2"
        sqlite_session.add(_agent(agent_id="agent-2", name="Another Agent"))
    binding = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="node-1",
        agent_id=agent.id,
        current_snapshot_id=snapshot.id,
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        node_job_config=WorkflowNodeJobConfig(),
    )
    sqlite_session.add_all([agent, snapshot, binding])
    sqlite_session.commit()

    with pytest.raises(ValueError, match=expected_error):
        read_workflow_agent_package_source(
            sqlite_session,
            workflow=_workflow(),
            graph={"nodes": [_agent_node("node-1")], "edges": []},
            include_assets=False,
        )


def test_workflow_package_roundtrip_preserves_mode_with_a_destination_generation(sqlite_session: Session) -> None:
    source_generation = str(uuid4())
    source = _workflow()
    graph: AgentNodeGraphDict = {"nodes": [_agent_node("session-node")], "edges": []}
    binding = WorkflowAgentNodeBinding(
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id=source.id,
        workflow_version="draft",
        node_id="session-node",
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config=WorkflowNodeJobConfig(
            workflow_prompt="Classify one message", continue_agent_session=False, session_generation=source_generation
        ),
    )
    account = _account()
    sqlite_session.add_all([_app(mode=AppMode.ADVANCED_CHAT), account, _agent(), _snapshot(), binding])
    sqlite_session.commit()
    export_source = read_workflow_agent_package_source(
        sqlite_session, workflow=source, graph=graph, include_assets=False
    )
    portable_graph, packages = export_workflow_agent_packages(export_source, resource_exporter=None)
    portable_node = portable_graph["nodes"][0]["data"]
    assert portable_node["continue_agent_session"] is False
    assert portable_node[AGENT_NODE_JOB_DSL_KEY]["continue_agent_session"] is False

    destination = _workflow(workflow_id="destination-workflow")
    import_result = import_workflow_agent_packages(
        store=SQLAlchemyWorkflowAgentPackageImportStore(
            session=sqlite_session,
            workflow=destination,
            account_id=account.id,
        ),
        tenant_id=destination.tenant_id,
        portable_graph=portable_graph,
        raw_packages={key: package.model_dump(mode="json") for key, package in packages.items()},
        saved_agents=None,
    )
    imported_graph = import_result.graph
    warnings = import_result.warnings
    sqlite_session.flush()
    imported = sqlite_session.scalar(
        select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.workflow_id == destination.id)
    )
    assert imported is not None
    assert warnings == []
    assert imported.node_job_config.continue_agent_session is False
    assert imported.node_job_config.workflow_prompt == "Classify one message"
    assert str(UUID(imported.node_job_config.session_generation)) == imported.node_job_config.session_generation
    assert imported.node_job_config.session_generation != source_generation
    assert imported_graph["nodes"][0]["data"]["agent_session_generation"] == imported.node_job_config.session_generation
    assert binding.node_job_config.session_generation == source_generation


def test_graph_without_package_bindings_removes_portable_fields() -> None:
    graph_nodes: list[AgentNodeGraphNodeDict] = [
        _agent_node(
            "portable",
            {
                "binding_type": WorkflowAgentBindingType.INLINE_AGENT.value,
                AGENT_PACKAGE_REF_KEY: "agent_1",
            },
        ),
        _agent_node("persisted", {"binding_type": "inline_agent", "agent_id": "agent-1"}),
    ]
    graph: AgentNodeGraphDict = {"nodes": graph_nodes, "edges": []}
    for node in graph_nodes:
        node["data"][AGENT_NODE_JOB_DSL_KEY] = {"workflow_prompt": "work"}

    result = graph_without_package_bindings(graph)

    assert "agent_binding" not in result["nodes"][0]["data"]
    assert result["nodes"][1]["data"]["agent_binding"]["agent_id"] == "agent-1"
    assert all(AGENT_NODE_JOB_DSL_KEY not in node["data"] for node in result["nodes"])
    assert AGENT_NODE_JOB_DSL_KEY in graph_nodes[0]["data"]


def test_import_agent_app_package_creates_config_and_unpublished_draft(sqlite_session: Session) -> None:
    """Stage the imported Agent, configuration, skill bindings, and Build mapping in the App transaction."""
    soul = AgentSoulConfig(config_note="portable")
    local_skill = Skill(
        id="skill-local",
        tenant_id="tenant-1",
        name="local-skill",
        display_name="Local Skill",
        description="Local",
        created_by="account-1",
    )
    foreign_skill = Skill(
        id="skill-foreign",
        tenant_id="tenant-2",
        name="foreign-skill",
        display_name="Foreign Skill",
        description="Foreign",
        created_by="account-1",
    )
    package = make_portable_agent_package(
        _agent(),
        soul,
        workspace_skills=[
            AgentPackageWorkspaceSkill(name="foreign-skill", priority=2),
            AgentPackageWorkspaceSkill(name="local-skill", priority=1),
        ],
    )
    package.omitted_assets = [AgentPackageOmittedAsset(kind="file", name="guide.md")]
    app = _app(mode=AppMode.AGENT)
    app.icon_type = IconType.LINK
    app.icon = "https://example.com/override.png"
    app.icon_background = "#123456"
    sqlite_session.add_all([app, local_skill, foreign_skill])
    sqlite_session.commit()
    transaction = sqlite_session.begin()

    result = import_agent_app_yaml_package(
        store=SQLAlchemyAgentAppYamlImportStore(
            session=sqlite_session,
            app=app,
            account_id=_account().id,
        ),
        tenant_id=app.tenant_id,
        package=package,
    )

    assert result.warnings == [
        DslImportWarning(
            code="agent_file_omitted",
            path="agent.omitted_assets",
            message="Agent file 'guide.md' was not included in the portable package.",
            details={"kind": "file", "name": "guide.md"},
        ),
        DslImportWarning(
            code="agent_workspace_skill_unresolved",
            path="agent.workspace_skills",
            message="Workspace Skill 'foreign-skill' is unavailable in the target workspace.",
            details={"name": "foreign-skill"},
        ),
    ]
    agent = sqlite_session.get(Agent, result.agent_id)
    assert agent is not None
    assert agent.name == "Portable Agent"
    assert agent.tenant_id == app.tenant_id
    assert agent.app_id == app.id
    assert agent.backing_app_id == app.id
    assert agent.source == AgentSource.IMPORTED
    assert agent.scope == AgentScope.ROSTER
    assert agent.icon_type == AgentIconType.LINK
    assert agent.icon == app.icon
    assert agent.icon_background == app.icon_background
    assert agent.active_config_is_published is False
    snapshot = sqlite_session.get(AgentConfigSnapshot, result.snapshot_id)
    assert snapshot is not None
    assert snapshot.version == 1
    assert snapshot.config_snapshot.config_note == "portable"
    skill_bindings = sqlite_session.scalars(
        select(AgentSkillBinding).where(AgentSkillBinding.agent_id == agent.id)
    ).all()
    assert [(item.skill_id, item.priority) for item in skill_bindings] == [("skill-local", 1)]
    skill_snapshots = sqlite_session.scalars(
        select(AgentSkillBindingSnapshot).where(AgentSkillBindingSnapshot.config_snapshot_id == snapshot.id)
    ).all()
    assert [(item.skill_id, item.priority) for item in skill_snapshots] == [("skill-local", 1)]
    revision = sqlite_session.scalar(
        select(AgentConfigRevision).where(AgentConfigRevision.current_snapshot_id == snapshot.id)
    )
    assert revision is not None
    assert revision.operation == AgentConfigRevisionOperation.IMPORT_PACKAGE
    assert app.name == "Portable Agent"
    assert app.description == "description"
    model_config = sqlite_session.get(AppModelConfig, app.app_model_config_id)
    assert model_config is not None
    assert model_config.app_id == app.id
    assert model_config.created_by == "account-1"
    assert agent.active_config_snapshot_id == result.snapshot_id
    mapping = sqlite_session.scalar(select(AgentDebugConversation).where(AgentDebugConversation.agent_id == agent.id))
    assert mapping is not None
    assert mapping.app_id == app.id
    assert mapping.account_id == "account-1"
    assert mapping.draft_type == AgentConfigDraftType.DEBUG_BUILD
    draft = sqlite_session.scalar(
        select(AgentConfigDraft).where(
            AgentConfigDraft.agent_id == agent.id,
            AgentConfigDraft.draft_type == AgentConfigDraftType.DRAFT,
        )
    )
    assert draft is not None
    assert draft.base_snapshot_id == result.snapshot_id
    assert draft.config_snapshot.config_note == "portable"
    assert transaction.is_active


def test_import_workflow_packages_materializes_every_package_binding_as_inline(
    sqlite_session: Session,
) -> None:
    package = make_portable_agent_package(_agent(), AgentSoulConfig())
    graph_nodes: list[AgentNodeGraphNodeDict] = [
        _agent_node(
            "roster-1",
            {"binding_type": WorkflowAgentBindingType.ROSTER_AGENT.value, AGENT_PACKAGE_REF_KEY: "agent_1"},
        ),
        _agent_node(
            "roster-2",
            {"binding_type": WorkflowAgentBindingType.ROSTER_AGENT.value, AGENT_PACKAGE_REF_KEY: "agent_1"},
        ),
        _agent_node(
            "inline",
            {"binding_type": WorkflowAgentBindingType.INLINE_AGENT.value, AGENT_PACKAGE_REF_KEY: "agent_1"},
        ),
        _agent_node("missing-binding"),
    ]
    # A graph imported from an untrusted document may carry a wrongly typed reference.
    # The untrusted document is raw JSON, so build it as text and let it arrive unparsed.
    invalid_ref_node: AgentNodeGraphNodeDict = json.loads(
        json.dumps(
            {
                "id": "invalid-ref",
                "data": {
                    "type": BuiltinNodeTypes.AGENT,
                    "version": AGENT_NODE_VERSION,
                    "agent_node_kind": AGENT_NODE_KIND,
                    "agent_binding": {AGENT_PACKAGE_REF_KEY: 1},
                },
            }
        )
    )
    graph_nodes.append(invalid_ref_node)
    graph: AgentNodeGraphDict = {"nodes": graph_nodes, "edges": []}
    for node in graph_nodes[:3]:
        node["data"][AGENT_NODE_JOB_DSL_KEY] = {"workflow_prompt": node["id"]}
    old_binding = WorkflowAgentNodeBinding(
        id="old-binding",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="old-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="old-inline-agent",
        current_snapshot_id="old-snapshot",
        node_job_config={},
        created_by="account-1",
    )
    sqlite_session.add(old_binding)
    sqlite_session.commit()
    workflow = _workflow()

    import_result = import_workflow_agent_packages(
        store=SQLAlchemyWorkflowAgentPackageImportStore(
            session=sqlite_session,
            workflow=workflow,
            account_id=_account().id,
        ),
        tenant_id=workflow.tenant_id,
        portable_graph=graph,
        raw_packages={"agent_1": package.model_dump(mode="json")},
        saved_agents=None,
    )
    result = import_result.graph
    warnings = import_result.warnings
    retirement_candidates = import_result.retirement_candidates

    assert sqlite_session.get(WorkflowAgentNodeBinding, old_binding.id) is None
    assert retirement_candidates == {"old-inline-agent"}
    assert warnings == []
    bindings = [result["nodes"][index]["data"]["agent_binding"] for index in range(3)]
    imported_agent_ids = [binding["agent_id"] for binding in bindings]
    assert len(set(imported_agent_ids)) == 3
    assert all(binding["binding_type"] == WorkflowAgentBindingType.INLINE_AGENT.value for binding in bindings)
    imported_agents = [sqlite_session.get(Agent, agent_id) for agent_id in imported_agent_ids]
    assert all(agent is not None for agent in imported_agents)
    assert {agent.scope for agent in imported_agents if agent is not None} == {AgentScope.WORKFLOW_ONLY}
    assert {agent.source for agent in imported_agents if agent is not None} == {AgentSource.IMPORTED}
    assert AGENT_NODE_JOB_DSL_KEY not in result["nodes"][0]["data"]
    assert json.loads(workflow.graph) == result
    added_bindings = sqlite_session.scalars(
        select(WorkflowAgentNodeBinding).where(WorkflowAgentNodeBinding.workflow_id == workflow.id)
    ).all()
    assert len(added_bindings) == 3
    assert all(binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT for binding in added_bindings)


@pytest.mark.parametrize(
    ("binding", "error"),
    [
        (
            {"binding_type": WorkflowAgentBindingType.INLINE_AGENT.value, AGENT_PACKAGE_REF_KEY: "missing"},
            "unknown package",
        ),
        ({"binding_type": "invalid", AGENT_PACKAGE_REF_KEY: "agent_1"}, "invalid binding type"),
    ],
)
def test_import_workflow_packages_rejects_invalid_package_binding(
    sqlite_session: Session, binding: AgentNodeBindingDict, error: str
) -> None:
    package = make_portable_agent_package(_agent(), AgentSoulConfig())
    existing = WorkflowAgentNodeBinding(
        id="existing-binding",
        tenant_id="tenant-1",
        app_id="app-1",
        workflow_id="workflow-1",
        workflow_version=Workflow.VERSION_DRAFT,
        node_id="existing-node",
        binding_type=WorkflowAgentBindingType.INLINE_AGENT,
        agent_id="existing-agent",
        current_snapshot_id="existing-snapshot",
        node_job_config={},
        created_by="account-1",
    )
    sqlite_session.add(existing)
    sqlite_session.commit()
    workflow = _workflow()

    with pytest.raises(ValueError, match=error):
        import_workflow_agent_packages(
            store=SQLAlchemyWorkflowAgentPackageImportStore(
                session=sqlite_session,
                workflow=workflow,
                account_id=_account().id,
            ),
            tenant_id=workflow.tenant_id,
            portable_graph={"nodes": [_agent_node("node-1", binding)], "edges": []},
            raw_packages={"agent_1": package.model_dump(mode="json")},
            saved_agents=None,
        )
    assert sqlite_session.get(WorkflowAgentNodeBinding, existing.id) is not None


def test_import_workflow_packages_marks_upload_files_used_and_warns_on_missing_skills(
    sqlite_session: Session,
) -> None:
    upload_id = str(uuid4())
    upload_file = make_upload_file(file_id=upload_id, tenant_id="tenant-1")
    job_file_id = str(uuid4())
    job_upload_file = make_upload_file(file_id=job_file_id, tenant_id="tenant-1")
    local_skill = Skill(
        id="skill-1",
        tenant_id="tenant-1",
        name="research",
        display_name="Research",
        description="desc",
        created_by="account-1",
    )
    sqlite_session.add_all([upload_file, job_upload_file, local_skill])
    sqlite_session.commit()
    package = AgentPackage.model_validate(
        {
            "metadata": {"name": "Imported Inline"},
            "soul": {
                "config_files": [
                    {"name": "brief.pdf", "file_kind": "upload_file", "file_id": upload_id, "is_missing": False}
                ]
            },
            "workspace_skills": [
                {"name": "research", "priority": 1},
                {"name": "absent-skill", "priority": 2},
            ],
        }
    )
    node = _agent_node(
        "node-1",
        {"binding_type": WorkflowAgentBindingType.INLINE_AGENT.value, AGENT_PACKAGE_REF_KEY: "agent_1"},
    )
    node["data"][AGENT_NODE_JOB_DSL_KEY] = {"workflow_prompt": f"Use {build_file_reference(record_id=job_file_id)}"}
    workflow = _workflow()

    result = import_workflow_agent_packages(
        store=SQLAlchemyWorkflowAgentPackageImportStore(
            session=sqlite_session,
            workflow=workflow,
            account_id=_account().id,
        ),
        tenant_id=workflow.tenant_id,
        portable_graph={"nodes": [node], "edges": []},
        raw_packages={"agent_1": package.model_dump(mode="json")},
        saved_agents=None,
    )

    sqlite_session.refresh(upload_file)
    assert upload_file.used is True
    assert upload_file.used_by == "account-1"
    assert [warning.code for warning in result.warnings] == ["agent_workspace_skill_unresolved"]
    imported_agent_id = result.graph["nodes"][0]["data"]["agent_binding"]["agent_id"]
    bound_skills = sqlite_session.scalars(
        select(AgentSkillBinding).where(AgentSkillBinding.agent_id == imported_agent_id)
    ).all()
    assert [item.skill_id for item in bound_skills] == ["skill-1"]


def test_clone_inline_binding_copies_soul(sqlite_session: Session) -> None:
    source_agent = _agent()
    source_soul = AgentSoulConfig(
        config_note="source",
        config_skills=[AgentConfigSkillRefConfig(name="summarizer", file_id="skill-file-1")],
        config_files=[AgentConfigFileRefConfig(name="brief.pdf", file_kind="upload_file", file_id="config-file-1")],
    )
    source_snapshot = _snapshot(soul=source_soul)
    workflow = _workflow()
    sqlite_session.add(make_upload_file(file_id="config-file-1", tenant_id="tenant-1"))
    sqlite_session.flush()

    agent, snapshot = clone_inline_workflow_agent(
        sqlite_session,
        workflow=workflow,
        node_id="target-node",
        source_agent=source_agent,
        source_snapshot=source_snapshot,
        account_id="account-1",
    )

    assert sqlite_session.get(Agent, agent.id) is agent
    assert agent.name == source_agent.name
    assert agent.scope == AgentScope.WORKFLOW_ONLY
    assert agent.source == AgentSource.WORKFLOW
    assert agent.workflow_node_id == "target-node"
    assert agent.workflow_id == workflow.id
    assert agent.app_id == workflow.app_id
    assert agent.icon_type == source_agent.icon_type
    assert agent.active_config_is_published is True
    assert agent.active_config_snapshot_id == snapshot.id
    assert sqlite_session.get(AgentConfigSnapshot, snapshot.id) is snapshot
    assert snapshot.agent_id == agent.id
    assert snapshot.version == 1
    assert snapshot.config_snapshot.config_note == "source"
    assert [(item.name, item.file_kind, item.file_id) for item in snapshot.config_snapshot.config_skills] == [
        ("summarizer", "tool_file", "skill-file-1")
    ]
    assert [(item.name, item.file_kind, item.file_id) for item in snapshot.config_snapshot.config_files] == [
        ("brief.pdf", "upload_file", "config-file-1")
    ]
    revision = sqlite_session.scalar(
        select(AgentConfigRevision).where(AgentConfigRevision.current_snapshot_id == snapshot.id)
    )
    assert revision is not None
    assert revision.operation == AgentConfigRevisionOperation.CREATE_VERSION


def test_extract_package_dependencies_covers_models_features_tools_and_knowledge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_dependency = Mock(side_effect=lambda provider: f"model:{provider}")
    tool_dependency = Mock(side_effect=lambda provider: f"tool:{provider}")
    monkeypatch.setattr(
        "services.agent.dependency_service.DependenciesAnalysisService.analyze_model_provider_dependency",
        model_dependency,
    )
    monkeypatch.setattr(
        "services.agent.dependency_service.DependenciesAnalysisService.analyze_tool_dependency",
        tool_dependency,
    )
    soul = AgentSoulConfig.model_validate(
        {
            "model": {"plugin_id": "model-plugin", "model_provider": "provider/model", "model": "model"},
            "app_features": {
                "suggested_questions_after_answer": {
                    "enabled": True,
                    "model": {"provider": "provider/follow-up", "name": "follow-up-model"},
                }
            },
            "tools": {
                "dify_tools": [
                    {
                        "provider_id": "provider/tool",
                        "provider_type": "plugin",
                        "credential_type": "unauthorized",
                    },
                    {
                        "plugin_id": "plugin-id",
                        "provider": "fallback-provider",
                        "provider_type": "plugin",
                        "credential_type": "unauthorized",
                    },
                ]
            },
            "knowledge": {
                "sets": [
                    {
                        "id": "set-1",
                        "name": "Set",
                        "datasets": [{"id": "dataset-1", "name": "Docs"}],
                        "query": {"mode": "user_query", "value": "query"},
                        "retrieval": {
                            "mode": "single",
                            "model": {"provider": "provider/retrieval", "name": "embed", "mode": "embedding"},
                        },
                        "metadata_filtering": {
                            "mode": "automatic",
                            "model_config": {
                                "provider": "provider/metadata",
                                "name": "metadata-model",
                                "mode": "chat",
                            },
                        },
                    },
                    {
                        "id": "set-2",
                        "name": "Reranked Set",
                        "datasets": [{"id": "dataset-2", "name": "Reranked Docs"}],
                        "query": {"mode": "user_query", "value": "query"},
                        "retrieval": {
                            "mode": "multiple",
                            "top_k": 5,
                            "reranking_enable": True,
                            "reranking_mode": "reranking_model",
                            "reranking_model": {"provider": "provider/rerank", "model": "rerank"},
                        },
                    },
                    {
                        "id": "set-3",
                        "name": "Weighted Set",
                        "datasets": [{"id": "dataset-3", "name": "Weighted Docs"}],
                        "query": {"mode": "user_query", "value": "query"},
                        "retrieval": {
                            "mode": "multiple",
                            "top_k": 5,
                            "reranking_enable": True,
                            "reranking_mode": "weighted_score",
                            "weights": {
                                "vector_setting": {
                                    "embedding_provider_name": "provider/embedding",
                                    "embedding_model_name": "embedding-model",
                                    "vector_weight": 0.7,
                                },
                                "keyword_setting": {"keyword_weight": 0.3},
                            },
                        },
                    },
                ]
            },
        }
    )

    dependencies = extract_package_dependencies({"agent_1": make_portable_agent_package(_agent(), soul)})

    assert dependencies == [
        "model:provider/model",
        "model:provider/follow-up",
        "tool:provider/tool",
        "tool:plugin-id/fallback-provider",
        "model:provider/retrieval",
        "model:provider/metadata",
        "model:provider/rerank",
        "model:provider/embedding",
    ]


def test_extract_package_dependencies_ignores_inactive_knowledge_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_dependency = Mock(side_effect=lambda provider: f"model:{provider}")
    monkeypatch.setattr(
        "services.agent.dependency_service.DependenciesAnalysisService.analyze_model_provider_dependency",
        model_dependency,
    )
    soul = AgentSoulConfig.model_validate(
        {
            "knowledge": {
                "sets": [
                    {
                        "id": "set-1",
                        "name": "Set",
                        "datasets": [{"id": "dataset-1", "name": "Docs"}],
                        "query": {"mode": "user_query", "value": "query"},
                        "retrieval": {
                            "mode": "multiple",
                            "top_k": 5,
                            "reranking_enable": False,
                            "reranking_mode": "weighted_score",
                            "reranking_model": {"provider": "provider/inactive-rerank", "model": "rerank"},
                            "weights": {
                                "vector_setting": {
                                    "embedding_provider_name": "provider/inactive-embedding",
                                }
                            },
                            "model": {
                                "provider": "provider/inactive-retrieval",
                                "name": "retrieval-model",
                                "mode": "chat",
                            },
                        },
                        "metadata_filtering": {
                            "mode": "disabled",
                            "model_config": {
                                "provider": "provider/inactive-metadata",
                                "name": "metadata-model",
                                "mode": "chat",
                            },
                        },
                    }
                ]
            }
        }
    )

    dependencies = extract_package_dependencies({"agent_1": make_portable_agent_package(_agent(), soul)})

    assert dependencies == []
    model_dependency.assert_not_called()


def test_create_workflow_only_agent_sets_backing_app_and_snapshot(sqlite_session: Session) -> None:
    """Stage a hidden runtime App and the inline Agent version in the same transaction."""
    workflow = make_workflow(workflow_id="workflow-1")
    sqlite_session.add_all([_app(mode=AppMode.WORKFLOW), workflow])
    sqlite_session.commit()
    transaction = sqlite_session.begin()
    soul = AgentSoulConfig(
        model=AgentSoulModelConfig(
            plugin_id="langgenius/openai",
            model_provider="langgenius/openai/openai",
            model="gpt-test",
        )
    )

    agent, snapshot = _create_workflow_only_agent(
        sqlite_session,
        workflow=workflow,
        node_id="node-1",
        account_id="account-1",
        metadata=AgentPackageMetadata(name="Inline", icon_type=AgentIconType.EMOJI.value),
        soul=soul,
        source=AgentSource.IMPORTED,
        operation=AgentConfigRevisionOperation.IMPORT_PACKAGE,
    )

    assert sqlite_session.get(Agent, agent.id) is agent
    assert sqlite_session.get(AgentConfigSnapshot, snapshot.id) is snapshot
    assert agent.scope == AgentScope.WORKFLOW_ONLY
    assert agent.app_id == workflow.app_id
    assert agent.workflow_id == workflow.id
    assert agent.workflow_node_id == "node-1"
    assert agent.backing_app_id != workflow.app_id
    backing_app = sqlite_session.get(App, agent.backing_app_id)
    assert backing_app is not None
    assert backing_app.tenant_id == workflow.tenant_id
    assert backing_app.name == "Inline"
    assert backing_app.mode == AppMode.AGENT
    assert backing_app.enable_site is False
    assert backing_app.enable_api is False
    model_config = sqlite_session.get(AppModelConfig, backing_app.app_model_config_id)
    assert model_config is not None
    assert model_config.app_id == backing_app.id
    assert model_config.created_by == "account-1"
    assert agent.active_config_snapshot_id == snapshot.id
    assert agent.active_config_has_model is True
    assert agent.active_config_is_published is True
    revision = sqlite_session.scalar(
        select(AgentConfigRevision).where(AgentConfigRevision.current_snapshot_id == snapshot.id)
    )
    assert revision is not None
    assert revision.operation == AgentConfigRevisionOperation.IMPORT_PACKAGE
    assert transaction.is_active


def test_resolve_package_soul_preserves_existing_and_marks_missing_knowledge(sqlite_session: Session) -> None:
    existing_id, foreign_id, missing_id = (str(uuid4()) for _ in range(3))
    soul = AgentSoulConfig.model_validate(
        {
            "config_skills": [{"name": "skill", "file_kind": "tool_file", "file_id": "skill-file"}],
            "config_files": [{"name": "Guide", "file_kind": "upload_file", "file_id": "guide-file"}],
            "knowledge": {
                "sets": [
                    {
                        "id": "set-1",
                        "name": "Set",
                        "datasets": [
                            {"id": existing_id, "name": "Existing"},
                            {"id": missing_id, "name": "Missing"},
                            {"id": foreign_id, "name": "Foreign"},
                            {"id": "malformed", "name": "Malformed"},
                        ],
                        "query": {"mode": "user_query", "value": "query"},
                        "retrieval": {"mode": "multiple", "top_k": 3},
                    }
                ]
            },
        }
    )
    sqlite_session.add_all(
        [
            Dataset(id=existing_id, tenant_id="tenant-1", name="Existing", created_by="account-1"),
            Dataset(id=foreign_id, tenant_id="tenant-2", name="Foreign", created_by="account-1"),
        ]
    )
    sqlite_session.flush()

    package = make_portable_agent_package(_agent(), soul)
    resolved, warnings = resolve_package_soul(
        package=package,
        package_path="agent_packages.agent_1",
        facts=load_package_soul_facts(sqlite_session, tenant_id="tenant-1", soul=package.soul),
        previous=None,
    )

    datasets = resolved.knowledge.sets[0].datasets
    assert datasets[0].id == existing_id
    assert all(dataset.id and dataset.id.startswith("missing-dataset-") for dataset in datasets[1:])
    assert [dataset.id for dataset in soul.knowledge.sets[0].datasets] == [
        existing_id,
        missing_id,
        foreign_id,
        "malformed",
    ]
    assert resolved.config_skills[0].model_dump(mode="json") == {
        "name": "skill",
        "description": "",
        "file_kind": "tool_file",
        "file_id": "",
        "is_missing": True,
        "size": None,
        "hash": None,
        "mime_type": "application/zip",
    }
    assert resolved.config_files[0].model_dump(mode="json") == {
        "name": "Guide",
        "file_kind": "upload_file",
        "file_id": "",
        "is_missing": True,
        "size": None,
        "hash": None,
        "mime_type": None,
    }
    assert [warning.code for warning in warnings] == [
        "agent_skill_omitted",
        "agent_file_omitted",
        "agent_knowledge_unresolved",
        "agent_knowledge_unresolved",
        "agent_knowledge_unresolved",
    ]


@pytest.mark.parametrize(
    ("field", "file_kind"),
    [("config_skills", "tool_file"), ("config_files", "tool_file"), ("config_files", "upload_file")],
)
@pytest.mark.parametrize("availability", ["local", "foreign", "deleted", "invalid_id"])
def test_resolve_legacy_package_asset_references(
    sqlite_session: Session, field: str, file_kind: str, availability: str
) -> None:
    tenant_id = "tenant-2" if availability == "foreign" else "tenant-1"
    file_id = "legacy-file-id" if availability == "invalid_id" else str(uuid4())
    if availability in {"local", "foreign"}:
        if file_kind == "upload_file":
            row = make_upload_file(file_id=file_id, tenant_id=tenant_id)
        else:
            row = ToolFile(
                tenant_id=tenant_id,
                user_id="account-1",
                conversation_id=None,
                file_key="tools/asset.zip",
                mimetype="application/zip",
            )
            row.id = file_id
        sqlite_session.add(row)
        sqlite_session.flush()
    package = AgentPackage.model_validate(
        {
            "metadata": {"name": "Legacy Agent"},
            "soul": {field: [{"name": "asset", "file_kind": file_kind, "file_id": file_id, "size": 42}]},
        }
    )

    resolved, warnings = resolve_package_soul(
        package=package,
        package_path="agent_packages.agent_1",
        facts=load_package_soul_facts(sqlite_session, tenant_id="tenant-1", soul=package.soul),
        previous=None,
    )

    ref = (resolved.config_skills if field == "config_skills" else resolved.config_files)[0]
    assert ref.is_missing is (availability != "local")
    assert ref.file_id == (file_id if availability == "local" else "")
    assert ref.name == "asset"
    assert ref.size == 42
    original_ref = (package.soul.config_skills if field == "config_skills" else package.soul.config_files)[0]
    assert original_ref.file_id == file_id
    if availability == "local":
        assert warnings == []
    else:
        kind = "skill" if field == "config_skills" else "file"
        assert [warning.code for warning in warnings] == [f"agent_{kind}_missing"]
        assert warnings[0].path == f"agent_packages.agent_1.soul.{field}.0"


def test_create_snapshot_increments_version_and_records_revision(sqlite_session: Session) -> None:
    agent = _agent()
    sqlite_session.add_all(
        [
            agent,
            _snapshot(snapshot_id="snapshot-1", version=1),
            _snapshot(snapshot_id="snapshot-2", version=2),
        ]
    )
    sqlite_session.commit()

    snapshot = _create_snapshot(
        sqlite_session,
        tenant_id="tenant-1",
        agent=agent,
        account_id="account-1",
        soul=AgentSoulConfig(config_note="version 3"),
        operation=AgentConfigRevisionOperation.IMPORT_PACKAGE,
    )

    assert snapshot.version == 3
    assert snapshot.home_snapshot_id is None
    assert sqlite_session.get(AgentConfigSnapshot, snapshot.id) is snapshot
    revision = sqlite_session.scalar(
        select(AgentConfigRevision).where(AgentConfigRevision.current_snapshot_id == snapshot.id)
    )
    assert revision is not None
    assert revision.operation == AgentConfigRevisionOperation.IMPORT_PACKAGE


def test_unique_roster_name_uses_first_available_suffix(sqlite_session: Session) -> None:
    sqlite_session.add_all(
        [
            _agent(agent_id="agent-1", name="Agent"),
            _agent(agent_id="agent-2", name="Agent import"),
            _agent(agent_id="decoy-agent", name="Agent import 2", scope=AgentScope.WORKFLOW_ONLY),
        ]
    )
    sqlite_session.commit()

    result = unique_roster_name(sqlite_session, tenant_id="tenant-1", requested="Agent")

    assert result == "Agent import 2"


def test_icon_type_and_graph_detection() -> None:
    assert _agent_icon_type(AgentIconType.EMOJI.value) == AgentIconType.EMOJI
    assert _agent_icon_type(None) is None
    assert is_agent_v2_graph({"nodes": [_agent_node("agent")]}) is True
    assert is_agent_v2_graph({"nodes": ["invalid", {"data": {"type": "start"}}]}) is False
    assert list(iter_agent_v2_nodes({"nodes": "not-a-list"})) == []
    assert [node_id for node_id, _ in iter_agent_v2_nodes({"nodes": ["bad", _agent_node("agent-1")]})] == ["agent-1"]


def test_restore_package_workspace_skill_bindings_preserves_db_collation_matching() -> None:
    """Case-insensitive database collations still resolve workspace Skills by SQL equality."""
    engine = create_engine("sqlite:///:memory:")
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE skills (
                        id VARCHAR(36) PRIMARY KEY,
                        tenant_id VARCHAR(36) NOT NULL,
                        name VARCHAR(64) COLLATE NOCASE NOT NULL,
                        display_name VARCHAR(128) NOT NULL DEFAULT '',
                        icon VARCHAR(16) NOT NULL DEFAULT '',
                        description VARCHAR(1024) NOT NULL DEFAULT '',
                        name_manually_edited BOOLEAN NOT NULL DEFAULT 0,
                        visibility VARCHAR(32) NOT NULL DEFAULT 'workspace',
                        latest_published_version_id VARCHAR(36),
                        created_by VARCHAR(36),
                        updated_by VARCHAR(36),
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    )
                    """
                )
            )
            Base.metadata.tables["agent_skill_bindings"].create(conn)
            Base.metadata.tables["agent_skill_binding_snapshots"].create(conn)
            conn.execute(
                text(
                    "INSERT INTO skills (id, tenant_id, name, display_name) VALUES (:id, :tenant_id, :name, :display)"
                ),
                {"id": "skill-1", "tenant_id": "tenant-1", "name": "local-skill", "display": "Local Skill"},
            )

        with Session(engine) as session:
            missing = restore_package_workspace_skill_bindings(
                session,
                tenant_id="tenant-1",
                agent_id="agent-1",
                snapshot_id="snapshot-1",
                workspace_skills=[
                    AgentPackageWorkspaceSkill(name="LOCAL-SKILL", priority=1),
                    AgentPackageWorkspaceSkill(name="absent-skill", priority=2),
                ],
                account_id="account-1",
            )
            session.flush()
            bindings = session.scalars(select(AgentSkillBinding)).all()
            snapshots = session.scalars(select(AgentSkillBindingSnapshot)).all()

            assert missing == ("absent-skill",)
            assert [(item.skill_id, item.priority) for item in bindings] == [("skill-1", 1)]
            assert [(item.skill_id, item.priority) for item in snapshots] == [("skill-1", 1)]
    finally:
        engine.dispose()
