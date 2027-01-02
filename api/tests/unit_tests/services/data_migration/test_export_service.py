import pytest
from sqlalchemy import Engine, event, select
from sqlalchemy.orm import Session

from core.tools.entities.tool_bundle import ApiToolBundle
from core.tools.tool_manager import ApiToolProviderDetail
from extensions.ext_database import db
from models import TenantAccountJoin, TenantAccountRole
from models.model import App, AppMode
from models.tools import MCPToolProvider, ToolLabelBinding, WorkflowToolProvider
from models.workflow import Workflow, WorkflowType
from services.data_migration.dependency_discovery_service import DiscoveredDependency
from services.data_migration.entities import (
    ConflictStrategy,
    DependencyKind,
    ExportedApiTool,
    ExportSelection,
    IdStrategy,
    ImportOptions,
    MigrationDataError,
    ResourceReportItem,
    ResourceType,
)
from services.data_migration.export_service import ExportConfigParser, MigrationExportService
from services.data_migration.import_service import ImportRequest, MigrationImportService
from services.tools.workflow_tools_manage_service import WorkflowToolManageService
from tests.helpers.unit.model_factories import make_account, make_tenant

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_OTHER_TENANT_ID = "22222222-2222-2222-2222-222222222222"
_USER_ID = "33333333-3333-3333-3333-333333333333"


def test_export_config_parser_accepts_new_scripted_shape() -> None:
    selection = ExportConfigParser().parse(
        {
            "source_tenant": {"mode": "single", "name": "admin's Workspace"},
            "apps": {"modes": ["workflow", "advanced-chat"], "ids": ["app-1"], "all": False},
            "include_referenced_tools": True,
            "additional_tools": {
                "api_tools": ["weather"],
                "workflow_tools": ["workflow-tool-1"],
                "mcp_tools": ["mcp-1"],
            },
            "include_secrets": False,
            "import_options": {
                "create_app_api_token_on_import": True,
                "id_strategy": "preserve-id",
                "conflict_strategy": "fail",
            },
        }
    )

    assert selection.source_tenant_name == "admin's Workspace"
    assert selection.app_ids == ["app-1"]
    assert selection.export_all_apps is False
    assert selection.additional_api_tools == ["weather"]
    assert selection.additional_workflow_tools == ["workflow-tool-1"]
    assert selection.additional_mcp_tools == ["mcp-1"]
    assert selection.include_secrets is False
    assert selection.import_options.create_app_api_token_on_import is True
    assert selection.import_options.id_strategy == IdStrategy.PRESERVE_ID
    assert selection.import_options.conflict_strategy == ConflictStrategy.FAIL


def test_export_config_parser_defaults_to_secret_free_all_apps() -> None:
    selection = ExportConfigParser().parse(
        {
            "source_tenant": {"name": "source"},
            "apps": {"all": True},
        }
    )

    assert selection.export_all_apps is True
    assert selection.include_referenced_tools is True
    assert selection.include_secrets is False


def test_export_config_parser_requires_explicit_source_tenant_name_for_new_shape() -> None:
    with pytest.raises(MigrationDataError, match="source_tenant.name"):
        ExportConfigParser().parse({"source_tenant": {"mode": "single"}, "apps": {"all": True}})


def test_export_config_parser_accepts_limited_backwards_draft_shape() -> None:
    selection = ExportConfigParser().parse(
        {
            "tenant_name": "legacy-source",
            "workflows": ["app-1"],
            "tools": ["weather"],
            "workflow_tools": ["wf-tool-1"],
            "mcp_tools": ["mcp-1"],
            "export_all_workflows": False,
        }
    )

    assert selection.source_tenant_name == "legacy-source"
    assert selection.app_ids == ["app-1"]
    assert selection.additional_api_tools == ["weather"]
    assert selection.additional_workflow_tools == ["wf-tool-1"]
    assert selection.additional_mcp_tools == ["mcp-1"]
    assert selection.include_secrets is False


def test_export_config_parser_rejects_unsupported_app_modes() -> None:
    with pytest.raises(MigrationDataError, match="Unsupported app modes"):
        ExportConfigParser().parse(
            {
                "source_tenant": {"name": "source"},
                "apps": {"modes": ["chat"], "all": True},
            }
        )


def _api_provider_detail(credentials: dict[str, str]) -> ApiToolProviderDetail:
    return ApiToolProviderDetail(
        schema_type="openapi",
        schema='{"openapi": "3.0.0"}',
        tools=[
            ApiToolBundle(
                server_url="https://weather.example.com",
                method="get",
                author="caller",
                openapi={},
                operation_id="forecast",
            )
        ],
        icon={"background": "#252525", "content": "W"},
        description="Weather",
        credentials=credentials,
        privacy_policy=None,
        custom_disclaimer="",
        labels=[],
    )


def _fake_user_get_api_provider(
    provider: str, tenant_id: str, mask: bool = True, *, session: Session
) -> ApiToolProviderDetail:
    """Serve one provider named ``weather`` in ``tenant-1``, masking its secret when asked."""
    session.get_bind()  # like the real lookup, fail when the session is not bound
    if (tenant_id, provider) != ("tenant-1", "weather"):
        raise ValueError(f"you have not added provider {provider}")
    return _api_provider_detail({"api_key": "******" if mask else "secret"})


def _exported_weather_tool() -> ExportedApiTool:
    return ExportedApiTool(
        schema_type="openapi",
        schema='{"openapi": "3.0.0"}',
        icon={"background": "#252525", "content": "W"},
        description="Weather",
        privacy_policy=None,
        custom_disclaimer="",
        labels=[],
        provider_name="weather",
        source_tenant_id="tenant-1",
    )


@pytest.mark.parametrize("sqlite_session", [()], indirect=True)
def test_secret_free_api_tool_export_omits_credentials_and_tools(sqlite_session: Session) -> None:
    service = MigrationExportService(api_tool_provider_reader=_fake_user_get_api_provider)
    report_items: list[ResourceReportItem] = []

    tools = service._export_api_tools(
        "tenant-1",
        ["weather"],
        include_secrets=False,
        report_items=report_items,
        session=sqlite_session,
    )

    assert tools == [_exported_weather_tool()]
    assert report_items == [ResourceReportItem(ResourceType.API_TOOL, "weather", "weather", "exported")]


@pytest.mark.parametrize("sqlite_session", [()], indirect=True)
def test_api_tool_export_with_secrets_keeps_unmasked_credentials(sqlite_session: Session) -> None:
    service = MigrationExportService(api_tool_provider_reader=_fake_user_get_api_provider)
    report_items: list[ResourceReportItem] = []

    tools = service._export_api_tools(
        "tenant-1",
        ["weather"],
        include_secrets=True,
        report_items=report_items,
        session=sqlite_session,
    )

    expected = _exported_weather_tool()
    expected["credentials"] = {"api_key": "secret"}
    assert tools == [expected]


@pytest.mark.parametrize("sqlite_session", [()], indirect=True)
def test_api_tool_export_reports_a_missing_provider_as_unresolved(sqlite_session: Session) -> None:
    service = MigrationExportService(api_tool_provider_reader=_fake_user_get_api_provider)
    report_items: list[ResourceReportItem] = []

    tools = service._export_api_tools(
        "tenant-1",
        ["missing"],
        include_secrets=False,
        report_items=report_items,
        session=sqlite_session,
    )

    assert tools == []
    assert report_items == [
        ResourceReportItem(
            ResourceType.API_TOOL, "missing", "missing", "unresolved", "you have not added provider missing"
        )
    ]


@pytest.mark.parametrize("sqlite_session", [()], indirect=True)
def test_secret_free_mcp_dependencies_are_dependency_only(sqlite_session: Session) -> None:
    service = MigrationExportService()
    dependencies: list[dict[str, object]] = []
    mcp_tools: list[dict[str, object]] = []
    report_items = []

    service._export_mcp_tools(
        tenant_id="tenant-1",
        provider_ids=["mcp-1"],
        include_secrets=False,
        exported_mcp_tools=mcp_tools,
        dependencies=dependencies,
        report_items=report_items,
        session=sqlite_session,
    )

    assert not sqlite_session.in_transaction()
    assert mcp_tools == []
    assert dependencies == [
        {
            "kind": DependencyKind.MCP_TOOL.value,
            "provider_id": "mcp-1",
            "provider_name": None,
            "source": "mcp_provider",
        }
    ]
    assert report_items[0].status == "dependency-only"
    assert report_items[0].name == "mcp_tool mcp-1"


@pytest.mark.parametrize("sqlite_session", [(MCPToolProvider,)], indirect=True)
def test_get_mcp_provider_does_not_compare_non_uuid_identifier_to_uuid_id(sqlite_session: Session) -> None:
    sqlite_session.add(
        MCPToolProvider(
            name="Other tenant provider",
            server_identifier="my-test-mcp",
            server_url="https://example.com/mcp",
            server_url_hash="other-tenant-provider",
            icon=None,
            tenant_id=_OTHER_TENANT_ID,
            user_id=_USER_ID,
            authed=False,
            tools="[]",
        )
    )
    sqlite_session.commit()

    statements = []

    def capture_statement(_conn, _cursor, statement: str, _parameters, _context, _executemany) -> None:
        statements.append(statement)

    bind = sqlite_session.get_bind()
    event.listen(bind, "before_cursor_execute", capture_statement)

    try:
        with pytest.raises(MigrationDataError, match="MCP provider not found"):
            MigrationExportService()._get_mcp_provider(_TENANT_ID, "my-test-mcp", session=sqlite_session)
    finally:
        event.remove(bind, "before_cursor_execute", capture_statement)

    assert len(statements) == 1
    assert "tool_mcp_providers.id =" not in statements[0]
    assert "tool_mcp_providers.server_identifier =" in statements[0]


def test_dependency_ids_are_deduplicated_with_manual_selection_first() -> None:
    service = MigrationExportService()
    provider_ids = service._provider_ids(
        manual_provider_ids=["weather", "weather", "manual"],
        discovered_dependencies=[
            DiscoveredDependency(DependencyKind.API_TOOL, "weather"),
            DiscoveredDependency(DependencyKind.API_TOOL, "forecast"),
            DiscoveredDependency(DependencyKind.WORKFLOW_TOOL, "workflow-tool"),
        ],
        kind=DependencyKind.API_TOOL,
    )

    assert provider_ids == ["weather", "manual", "forecast"]


def test_api_provider_ids_use_provider_name_from_discovered_dependencies() -> None:
    service = MigrationExportService()
    provider_ids = service._provider_ids(
        manual_provider_ids=[],
        discovered_dependencies=[
            DiscoveredDependency(DependencyKind.API_TOOL, "api-provider-id", provider_name="weather"),
        ],
        kind=DependencyKind.API_TOOL,
    )

    assert provider_ids == ["weather"]


def test_mcp_authentication_export_omits_runtime_header_shape() -> None:
    service = MigrationExportService()

    assert service._serialize_mcp_authentication({"Authorization": "Bearer token"}) is None
    assert service._serialize_mcp_authentication({"client_id": "id", "client_secret": "secret"}) == {
        "client_id": "id",
        "client_secret": "secret",
    }


def test_workflow_tool_labels_survive_export_and_reimport(
    sqlite_session: Session, sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(type(db), "engine", property(lambda _: sqlite_engine))
    workflow_id = "55555555-5555-5555-5555-555555555555"
    app = App(
        id="44444444-4444-4444-4444-444444444444",
        tenant_id=_TENANT_ID,
        name="App",
        mode=AppMode.WORKFLOW,
        workflow_id=workflow_id,
        enable_site=True,
        enable_api=True,
    )
    workflow = Workflow(
        id=workflow_id,
        tenant_id=_TENANT_ID,
        app_id=app.id,
        type=WorkflowType.WORKFLOW,
        version="1",
        graph='{"nodes": [], "edges": []}',
        _features="{}",
        created_by=_USER_ID,
        _environment_variables=[],
        _conversation_variables=[],
        _rag_pipeline_variables=[],
    )
    membership = TenantAccountJoin(tenant_id=_TENANT_ID, account_id=_USER_ID, role=TenantAccountRole.OWNER)
    sqlite_session.add_all(
        [make_tenant(tenant_id=_TENANT_ID), make_account(account_id=_USER_ID), membership, app, workflow]
    )
    sqlite_session.commit()
    WorkflowToolManageService.create_workflow_tool(
        user_id=_USER_ID,
        tenant_id=_TENANT_ID,
        workflow_app_id=app.id,
        name="tool",
        label="Tool",
        icon={"content": "T", "background": "#FFFFFF"},
        description="",
        parameters=[],
        labels=["search"],
    )
    selection = ExportSelection(
        source_tenant_name="Test Tenant",
        app_ids=[],
        additional_workflow_tools=list(sqlite_session.scalars(select(WorkflowToolProvider.id))),
        import_options=ImportOptions(conflict_strategy=ConflictStrategy.UPDATE),
    )

    package = MigrationExportService().export(selection, session=sqlite_session).package
    MigrationImportService().import_package(
        ImportRequest(package=package, cli_target_tenant="Test Tenant"), session=sqlite_session
    )

    assert package.workflow_tools[0]["labels"] == ["search"]
    assert list(sqlite_session.scalars(select(ToolLabelBinding.label_name))) == ["search"]
