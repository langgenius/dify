from unittest.mock import Mock

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from models import Dataset
from models.agent import Agent, AgentHomeSnapshot, AgentScope, AgentSource, AgentStatus, AgentWorkingResourceStatus
from repositories.agent.agent_workspace_repository import AgentWorkspaceRepository
from repositories.app.console_repository import ConsoleAppRepository
from repositories.knowledge.dataset_repository import SQLAlchemyDatasetRepository
from repositories.workspace.resource_cleanup_repository import WorkspaceResourceCleanupRepository
from services.workspace import resource_cleanup_service as module


def _service(session_factory: sessionmaker[Session]) -> module.WorkspaceResourceCleanupService:
    return module.WorkspaceResourceCleanupService(
        session_factory=session_factory,
        apps=ConsoleAppRepository(session_factory=session_factory),
        datasets=SQLAlchemyDatasetRepository(
            revoke_keys_after_commit=lambda _session, _tokens: None,
            session_factory=session_factory,
        ),
        agent_resources=WorkspaceResourceCleanupRepository(session_factory=session_factory),
    )


def test_agent_sweep_covers_all_scopes_and_retains_other_tenants(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    agents = [
        Agent(
            id="roster",
            tenant_id="target",
            name="Roster",
            scope=AgentScope.ROSTER,
            source=AgentSource.WORKFLOW,
            backing_app_id="missing-app",
        ),
        Agent(
            id="inline", tenant_id="target", name="Inline", scope=AgentScope.WORKFLOW_ONLY, source=AgentSource.WORKFLOW
        ),
        Agent(
            id="archived",
            tenant_id="target",
            name="Archived",
            scope=AgentScope.ROSTER,
            source=AgentSource.WORKFLOW,
            status=AgentStatus.ARCHIVED,
        ),
        Agent(id="other", tenant_id="other-tenant", name="Other", scope=AgentScope.ROSTER, source=AgentSource.WORKFLOW),
    ]
    snapshot = AgentHomeSnapshot(id="home", tenant_id="target", agent_id="inline", snapshot_ref="backend-home")
    sqlite_session.add_all([*agents, snapshot])
    sqlite_session.commit()
    collection = Mock()
    app_cleanup = Mock()
    monkeypatch.setattr(module, "enqueue_agent_resource_collection", collection)
    monkeypatch.setattr(module, "remove_app_and_related_data_task", app_cleanup)

    def assert_committed(**_kwargs: object) -> None:
        sqlite_session.expire_all()
        inline_agent = sqlite_session.get(Agent, "inline")
        assert inline_agent is not None
        assert inline_agent.status == AgentStatus.ARCHIVED
        home_snapshot = sqlite_session.get(AgentHomeSnapshot, "home")
        assert home_snapshot is not None
        assert home_snapshot.status == AgentWorkingResourceStatus.RETIRED

    collection.side_effect = assert_committed
    _service(sqlite_session_factory)._retire_agents("target")
    payload = collection.call_args.kwargs
    assert set(payload["purge_agent_ids"]) == {"roster", "inline", "archived"}
    assert payload["home_snapshot_ids"] == ["home"]
    other_agent = sqlite_session.get(Agent, "other")
    assert other_agent is not None
    assert other_agent.status == AgentStatus.ACTIVE
    app_cleanup.delay.assert_called_once_with(tenant_id="target", app_id="missing-app")


def test_dataset_deletion_schedules_even_without_index_configuration(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sqlite_session.add_all(
        [
            Dataset(id="dataset", tenant_id="target", name="Empty", created_by="owner"),
            Dataset(id="other-dataset", tenant_id="other", name="Other", created_by="owner"),
        ]
    )
    sqlite_session.commit()
    cleanup_dispatch = Mock()
    monkeypatch.setattr(module, "dispatch_dataset_cleanup", cleanup_dispatch)
    _service(sqlite_session_factory)._delete_dataset("target", "other-dataset")
    cleanup_dispatch.assert_not_called()

    def assert_committed(_cleanup: object) -> None:
        sqlite_session.expire_all()
        assert sqlite_session.get(Dataset, "dataset") is None

    cleanup_dispatch.side_effect = assert_committed
    _service(sqlite_session_factory)._delete_dataset("target", "dataset")
    sqlite_session.expire_all()
    assert sqlite_session.get(Dataset, "dataset") is None
    assert sqlite_session.get(Dataset, "other-dataset") is not None
    cleanup_dispatch.assert_called_once()
    cleanup = cleanup_dispatch.call_args.args[0]
    assert cleanup.id == "dataset"
    assert cleanup.workspace_id == "target"
    assert cleanup.indexing_technique is None
    assert cleanup.doc_form == "text_model"


def test_agent_collection_failure_propagates_and_retirement_can_be_retried(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    sqlite_session.add(
        Agent(id="agent", tenant_id="target", name="Agent", scope=AgentScope.ROSTER, source=AgentSource.WORKFLOW)
    )
    sqlite_session.commit()
    collection = Mock(side_effect=RuntimeError("broker unavailable"))
    monkeypatch.setattr(module, "enqueue_agent_resource_collection", collection)
    with pytest.raises(RuntimeError, match="broker unavailable"):
        _service(sqlite_session_factory)._retire_agents("target")
    collection.side_effect = None
    _service(sqlite_session_factory)._retire_agents("target")
    assert collection.call_args.kwargs["purge_agent_ids"] == ["agent"]


def test_working_resources_are_retired_even_when_the_app_is_missing(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from models.agent import (
        AgentConfigVersionKind,
        AgentWorkspace,
        AgentWorkspaceBinding,
        AgentWorkspaceOwnerType,
    )

    workspace = AgentWorkspace(
        id="working",
        tenant_id="target",
        app_id="missing-app",
        owner_type=AgentWorkspaceOwnerType.CONVERSATION,
        owner_id="conversation",
        owner_scope_key="conversation",
        backend_workspace_ref="backend-workspace",
    )
    binding = AgentWorkspaceBinding(
        id="binding",
        tenant_id="target",
        app_id="missing-app",
        workspace_id="working",
        agent_id="missing-agent",
        agent_config_version_id="config",
        agent_config_version_kind=AgentConfigVersionKind.SNAPSHOT,
        backend_binding_ref="backend-binding",
    )
    sqlite_session.add_all([workspace, binding])
    sqlite_session.commit()
    collection = Mock()
    monkeypatch.setattr(module, "enqueue_agent_resource_collection", collection)
    _service(sqlite_session_factory)._retire_agents("target")
    sqlite_session.expire_all()
    working_workspace = sqlite_session.get(AgentWorkspace, "working")
    assert working_workspace is not None
    assert working_workspace.status == AgentWorkingResourceStatus.RETIRED
    working_binding = sqlite_session.get(AgentWorkspaceBinding, "binding")
    assert working_binding is not None
    assert working_binding.status == AgentWorkingResourceStatus.RETIRED
    assert collection.call_args.kwargs["workspace_ids"] == ["working"]
    assert collection.call_args.kwargs["binding_ids"] == ["binding"]


def test_resource_failure_does_not_skip_the_other_groups(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from models import App
    from models.enums import AppStatus
    from models.model import AppMode

    sqlite_session.add_all(
        [
            App(
                id="app",
                tenant_id="target",
                name="App",
                mode=AppMode.WORKFLOW,
                status=AppStatus.NORMAL,
                enable_site=True,
                enable_api=True,
            ),
            Dataset(id="dataset", tenant_id="target", name="Dataset", created_by="owner"),
        ]
    )
    sqlite_session.commit()
    app_service = Mock()
    app_service.return_value.delete_app.side_effect = RuntimeError("app failed")
    monkeypatch.setattr(module, "AppService", app_service)
    datasets = Mock()
    agents = Mock()
    monkeypatch.setattr(module.WorkspaceResourceCleanupService, "_delete_dataset", datasets)
    monkeypatch.setattr(module.WorkspaceResourceCleanupService, "_retire_agents", agents)
    with pytest.raises(RuntimeError, match="app:app"):
        _service(sqlite_session_factory).cleanup("target")
    datasets.assert_called_once_with("target", "dataset")
    agents.assert_called_once_with("target")


def test_agent_skill_snapshots_and_orphan_homes_are_included(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from models.skill import AgentSkillBindingSnapshot

    sqlite_session.add_all(
        [
            AgentHomeSnapshot(id="orphan-home", tenant_id="target", agent_id="missing", snapshot_ref="backend"),
            AgentSkillBindingSnapshot(
                id="target-binding",
                tenant_id="target",
                agent_id="missing",
                config_snapshot_id="config",
                skill_id="skill",
                priority=0,
            ),
            AgentSkillBindingSnapshot(
                id="other-binding",
                tenant_id="other",
                agent_id="missing",
                config_snapshot_id="config",
                skill_id="skill",
                priority=0,
            ),
        ]
    )
    sqlite_session.commit()
    collection = Mock()
    monkeypatch.setattr(module, "enqueue_agent_resource_collection", collection)
    _service(sqlite_session_factory)._retire_agents("target")
    sqlite_session.expire_all()
    assert sqlite_session.get(AgentSkillBindingSnapshot, "target-binding") is None
    assert sqlite_session.get(AgentSkillBindingSnapshot, "other-binding") is not None
    orphan_home = sqlite_session.get(AgentHomeSnapshot, "orphan-home")
    assert orphan_home is not None
    assert orphan_home.status == AgentWorkingResourceStatus.RETIRED
    assert collection.call_args.kwargs["home_snapshot_ids"] == ["orphan-home"]


def test_direct_cleanup_does_not_resolve_a_console_login(
    app: Flask,
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import MagicMock

    from models import App
    from models.enums import AppStatus
    from models.model import AppMode
    from services import app_service

    sqlite_session.add(
        App(
            id="app",
            tenant_id="target",
            name="App",
            mode=AppMode.WORKFLOW,
            status=AppStatus.NORMAL,
            enable_site=True,
            enable_api=True,
        )
    )
    sqlite_session.commit()
    user = MagicMock()
    user.__bool__.side_effect = AssertionError("inner API must not load a console user")
    monkeypatch.setattr(app_service, "current_user", user)
    monkeypatch.setattr(app_service.app_was_deleted, "send", Mock())
    monkeypatch.setattr(app_service, "build_resource_access_token_cleanup_service", Mock())
    monkeypatch.setattr(app_service, "remove_app_and_related_data_task", Mock())
    retirement = Mock()
    monkeypatch.setattr(app_service, "retire_unowned_workflow_agents", retirement)
    monkeypatch.setattr(app_service, "enqueue_agent_resource_collection", Mock())
    features = Mock()
    features.is_webapp_auth_enabled.return_value = False
    monkeypatch.setattr(app_service, "SystemFeatureService", features)
    monkeypatch.setattr(app_service, "BillingService", Mock())
    monkeypatch.setattr(module, "enqueue_agent_resource_collection", Mock())
    with app.test_request_context(method="DELETE"):
        _service(sqlite_session_factory).cleanup("target")
    sqlite_session.expire_all()
    assert sqlite_session.get(App, "app") is None
    assert retirement.call_args.kwargs["account_id"] is None
    user.__bool__.assert_not_called()


def test_tenant_home_snapshot_retirement_is_tenant_scoped_and_idempotent(sqlite_session: Session) -> None:
    from datetime import datetime

    retired_at = datetime(2026, 1, 1)
    sqlite_session.add_all(
        [
            AgentHomeSnapshot(id="active", tenant_id="target", agent_id="agent", snapshot_ref="a"),
            AgentHomeSnapshot(
                id="retired",
                tenant_id="target",
                agent_id="missing",
                snapshot_ref="b",
                status=AgentWorkingResourceStatus.RETIRED,
                retired_at=retired_at,
            ),
            AgentHomeSnapshot(id="other", tenant_id="other", agent_id="agent", snapshot_ref="c"),
        ]
    )
    sqlite_session.commit()
    ids = AgentWorkspaceRepository(session=sqlite_session).retire_home_snapshots_for_tenant(tenant_id="target")
    sqlite_session.commit()
    assert set(ids) == {"active", "retired"}
    active = sqlite_session.get(AgentHomeSnapshot, "active")
    retired = sqlite_session.get(AgentHomeSnapshot, "retired")
    other = sqlite_session.get(AgentHomeSnapshot, "other")
    assert active is not None
    assert active.status == AgentWorkingResourceStatus.RETIRED
    assert retired is not None
    assert retired.retired_at == retired_at
    assert other is not None
    assert other.status == AgentWorkingResourceStatus.ACTIVE


def test_workspace_connection_cleanup_is_tenant_scoped_and_repeatable(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select

    from models.api_based_extension import APIBasedExtension
    from models.credential_permission import CredentialPermission, CredentialType
    from models.dataset import ExternalKnowledgeApis, ExternalKnowledgeBindings
    from models.oauth import DatasourceOauthParamConfig, DatasourceOauthTenantParamConfig, DatasourceProvider
    from models.source import DataSourceApiKeyAuthBinding, DataSourceOauthBinding
    from models.tools import ToolOAuthTenantClient

    for tenant in ("target", "other"):
        sqlite_session.add(
            APIBasedExtension(tenant_id=tenant, name="hook", api_endpoint="https://example.org", api_key="key")
        )
        sqlite_session.add(DatasourceOauthTenantParamConfig(tenant_id=tenant, plugin_id="plugin", provider="source"))
        client = ToolOAuthTenantClient(tenant_id=tenant, plugin_id="plugin", provider="tool")
        client.encrypted_oauth_params = "{}"
        knowledge_api = ExternalKnowledgeApis(
            tenant_id=tenant, name="api", description="", settings="{}", created_by="member", updated_by=None
        )
        sqlite_session.add_all(
            [
                client,
                knowledge_api,
                ExternalKnowledgeBindings(
                    tenant_id=tenant,
                    external_knowledge_api_id=knowledge_api.id,
                    dataset_id="dataset",
                    external_knowledge_id="external",
                    created_by="member",
                ),
                DatasourceProvider(
                    tenant_id=tenant,
                    name="credential",
                    provider="source",
                    plugin_id="plugin",
                    auth_type="api-key",
                    encrypted_credentials={},
                ),
                DataSourceApiKeyAuthBinding(tenant_id=tenant, category="crawl", provider="source"),
                DataSourceOauthBinding(tenant_id=tenant, access_token="token", provider="source", source_info={}),
            ]
        )
        for kind in (CredentialType.BUILTIN_TOOL_PROVIDER, CredentialType.PROVIDER_CREDENTIAL):
            sqlite_session.add(
                CredentialPermission(
                    tenant_id=tenant, credential_id="credential", credential_type=kind, account_id="member"
                )
            )
    sqlite_session.add(DatasourceOauthParamConfig(plugin_id="plugin", provider="source", system_credentials={}))
    sqlite_session.commit()
    monkeypatch.setattr(module, "enqueue_agent_resource_collection", Mock())
    service = _service(sqlite_session_factory)
    service.cleanup("target")
    service.cleanup("target")
    for model in (
        APIBasedExtension,
        DatasourceOauthTenantParamConfig,
        ToolOAuthTenantClient,
        ExternalKnowledgeApis,
        ExternalKnowledgeBindings,
        DatasourceProvider,
        DataSourceApiKeyAuthBinding,
        DataSourceOauthBinding,
    ):
        assert sqlite_session.scalars(select(model.tenant_id)).all() == ["other"]
    assert sqlite_session.scalar(select(DatasourceOauthParamConfig.plugin_id)) == "plugin"
    remaining = set(
        sqlite_session.execute(select(CredentialPermission.tenant_id, CredentialPermission.credential_type)).tuples()
    )
    assert remaining == {
        ("other", CredentialType.BUILTIN_TOOL_PROVIDER),
        ("other", CredentialType.PROVIDER_CREDENTIAL),
        ("target", CredentialType.PROVIDER_CREDENTIAL),
    }


def test_tool_cleanup_retries_after_cache_failure_and_preserves_other_workspace(
    sqlite_session: Session, sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from sqlalchemy import select

    from core.tools.entities.tool_entities import ApiProviderSchemaType, ToolProviderType
    from models.tools import ApiToolProvider, BuiltinToolProvider, MCPToolProvider, ToolLabelBinding
    from repositories.workspace import connection_cleanup

    for tenant in ("target", "other"):
        api_tool = ApiToolProvider(
            tenant_id=tenant,
            user_id="owner",
            name="api",
            icon="",
            schema="{}",
            schema_type_str=ApiProviderSchemaType.OPENAPI,
            description="",
            tools_str="[]",
            credentials_str="{}",
        )
        mcp = MCPToolProvider(
            tenant_id=tenant,
            user_id="owner",
            name="mcp",
            server_identifier="server",
            server_url="encrypted",
            server_url_hash="hash",
            icon=None,
        )
        builtin = BuiltinToolProvider(tenant_id=tenant, user_id="owner", name="key", provider="tool")
        sqlite_session.add_all([api_tool, mcp, builtin])
        for kind, tool_id in ((ToolProviderType.API, api_tool.id), (ToolProviderType.MCP, mcp.id)):
            sqlite_session.add(ToolLabelBinding(tool_type=kind, tool_id=tool_id, label_name=tenant))
    sqlite_session.commit()
    cache_delete = Mock(side_effect=RuntimeError("cache unavailable"))
    monkeypatch.setattr(connection_cleanup.ToolProviderCredentialsCache, "delete", cache_delete)
    api_cache_delete = Mock()
    monkeypatch.setattr(connection_cleanup.SingletonProviderCredentialsCache, "delete", api_cache_delete)
    monkeypatch.setattr(module, "enqueue_agent_resource_collection", Mock())
    service = _service(sqlite_session_factory)
    with pytest.raises(RuntimeError, match="connections"):
        service.cleanup("target")
    assert set(sqlite_session.scalars(select(ApiToolProvider.tenant_id))) == {"target", "other"}

    cache_delete.side_effect = None
    service.cleanup("target")
    service.cleanup("target")
    assert cache_delete.call_count == api_cache_delete.call_count == 2
    for model in (ApiToolProvider, MCPToolProvider, BuiltinToolProvider):
        assert sqlite_session.scalars(select(model.tenant_id)).all() == ["other"]
    assert sqlite_session.scalars(select(ToolLabelBinding.label_name)).all() == ["other", "other"]
