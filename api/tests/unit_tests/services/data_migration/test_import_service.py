import json
from dataclasses import dataclass
from typing import override

import pytest
import yaml
from sqlalchemy import Executable, Select, event
from sqlalchemy.orm import ORMExecuteState, Session, sessionmaker

from core.entities.mcp_provider import IdentityMode, MCPAuthentication, MCPConfiguration
from core.tools.entities.tool_entities import ApiProviderSchemaType, WorkflowToolParameterConfiguration
from events.app_event import app_published_workflow_was_updated
from models.account import Account, Tenant, TenantAccountJoin, TenantAccountRole
from models.model import App, AppMode
from models.tools import ApiToolProvider, MCPToolProvider, WorkflowToolProvider
from models.workflow import Workflow, WorkflowType
from services.app_dsl_service import AppDslService, Import
from services.data_migration import import_service
from services.data_migration.entities import (
    ConflictStrategy,
    IdStrategy,
    ImportOptions,
    ImportTarget,
    MigrationDataError,
    MigrationPackage,
    ResourceIdMapping,
    ResourceReportItem,
    ResourceType,
)
from services.data_migration.import_service import ImportRequest, ImportTargetResolver, MigrationImportService
from services.enterprise.enterprise_service import EnterpriseService
from services.entities.dsl_entities import ImportStatus
from services.system_feature_service import SystemFeatureService
from tests.helpers.unit.config_override import apply_config_overrides


@dataclass(frozen=True)
class Database:
    """Typed session binding shared by the import service tests."""

    session: Session


@pytest.fixture
def database(sqlite_session: Session) -> Database:
    return Database(session=sqlite_session)


def _persist_tenant_account(
    session: Session,
    *,
    tenant_id: str = "tenant-1",
    tenant_name: str = "target",
    account_id: str = "account-1",
) -> tuple[Tenant, Account]:
    tenant = Tenant(name=tenant_name)
    tenant.id = tenant_id
    account = Account(name="Owner", email="owner@example.com")
    account.id = account_id
    join = TenantAccountJoin(
        tenant_id=tenant_id,
        account_id=account_id,
        current=True,
        role=TenantAccountRole.OWNER,
    )
    session.add_all([tenant, account, join])
    session.commit()
    return tenant, account


def _persist_app(
    session: Session,
    *,
    app_id: str,
    tenant_id: str = "tenant-1",
) -> App:
    app = App(
        id=app_id,
        tenant_id=tenant_id,
        name=f"App {app_id}",
        description="Migration fixture",
        mode=AppMode.WORKFLOW,
        icon_type=None,
        icon="",
        icon_background=None,
        workflow_id=None,
        enable_site=False,
        enable_api=False,
        max_active_requests=None,
        created_by="account-1",
        maintainer="account-1",
    )
    session.add(app)
    session.commit()
    return app


def _persist_workflow_provider(
    session: Session,
    *,
    provider_id: str,
    app_id: str,
    name: str = "embedded_workflow_as_tool",
    tenant_id: str = "tenant-1",
) -> WorkflowToolProvider:
    provider = WorkflowToolProvider(
        name=name,
        label=name,
        icon="{}",
        app_id=app_id,
        version="",
        user_id="account-1",
        tenant_id=tenant_id,
        description="",
        parameter_configuration="[]",
    )
    provider.id = provider_id
    session.add(provider)
    session.commit()
    return provider


def _persist_api_provider(
    session: Session,
    *,
    provider_id: str,
    name: str = "weather",
    tenant_id: str = "tenant-1",
) -> ApiToolProvider:
    provider = ApiToolProvider(
        name=name,
        icon="{}",
        schema="openapi: 3.0.0",
        schema_type_str=ApiProviderSchemaType.OPENAPI,
        user_id="account-1",
        tenant_id=tenant_id,
        description="",
        tools_str="[]",
        credentials_str="{}",
    )
    provider.id = provider_id
    session.add(provider)
    session.commit()
    return provider


def _persist_mcp_provider(
    session: Session,
    *,
    provider_id: str,
    server_identifier: str = "my-test-mcp",
    name: str = "my-test-mcp",
    tenant_id: str = "tenant-1",
) -> MCPToolProvider:
    provider = MCPToolProvider(
        name=name,
        server_identifier=server_identifier,
        server_url="http://localhost:3000/mcp",
        server_url_hash=f"hash-{provider_id}",
        icon=None,
        tenant_id=tenant_id,
        user_id="account-1",
    )
    provider.id = provider_id
    session.add(provider)
    session.commit()
    return provider


def test_target_tenant_precedence_cli_then_config_then_package() -> None:
    package = MigrationPackage.from_mapping(
        {
            "metadata": {
                "version": "1",
                "source_scope": "single",
                "source_tenants": [],
                "target_tenant": {"name": "from-package"},
            }
        }
    )

    resolver = ImportTargetResolver()

    assert (
        resolver.select_target_tenant_name(
            ImportRequest(package=package, cli_target_tenant="from-cli", config_target_tenant="from-config")
        )
        == "from-cli"
    )
    assert (
        resolver.select_target_tenant_name(
            ImportRequest(package=package, cli_target_tenant=None, config_target_tenant="from-config")
        )
        == "from-config"
    )
    assert (
        resolver.select_target_tenant_name(
            ImportRequest(package=package, cli_target_tenant=None, config_target_tenant=None)
        )
        == "from-package"
    )


def test_target_tenant_missing_fails_before_import() -> None:
    package = MigrationPackage.from_mapping({"metadata": {"version": "1", "source_scope": "single"}})

    with pytest.raises(MigrationDataError, match="Target tenant"):
        ImportTargetResolver().select_target_tenant_name(
            ImportRequest(package=package, cli_target_tenant=None, config_target_tenant=None)
        )


def test_package_target_tenant_id_can_be_used_without_name() -> None:
    package = MigrationPackage.from_mapping(
        {"metadata": {"version": "1", "source_scope": "single", "target_tenant": {"id": "tenant-id"}}}
    )

    assert ImportTargetResolver().select_target_tenant_name(ImportRequest(package=package)) == "tenant-id"


def test_target_tenant_name_is_not_treated_as_uuid() -> None:
    resolver = ImportTargetResolver()

    assert resolver._is_uuid("admin's Workspace") is False
    assert resolver._is_uuid("49a99e46-bc2c-4885-91fa-47615f6192b5") is True


def test_package_target_tenant_id_ignores_invalid_uuid(database: Database) -> None:
    package = MigrationPackage.from_mapping(
        {"metadata": {"version": "1", "source_scope": "single", "target_tenant": {"id": "not-a-uuid"}}}
    )

    with pytest.raises(MigrationDataError, match="Target tenant not found"):
        ImportTargetResolver().resolve(ImportRequest(package=package), session=database.session)

    assert database.session.query(Tenant).count() == 0


def test_options_override_replaces_package_defaults(database: Database) -> None:
    package = MigrationPackage.from_mapping(
        {
            "metadata": {
                "version": "1",
                "source_scope": "single",
                "target_tenant": {"name": "target"},
                "import_options": {
                    "create_app_api_token_on_import": True,
                    "conflict_strategy": "update",
                },
            }
        }
    )
    captured_options: list[ImportOptions] = []

    class StubResolver(ImportTargetResolver):
        @override
        def resolve(self, request: ImportRequest, *, session: Session) -> ImportTarget:
            del request, session
            return ImportTarget(
                tenant_id="tenant-1",
                tenant_name="target",
                operator_id="account-1",
                operator_email="owner@example.com",
            )

    class CapturingImportService(MigrationImportService):
        @override
        def _import_workflows(
            self,
            package: MigrationPackage,
            target: ImportTarget,
            options: ImportOptions,
            report_items: list[ResourceReportItem],
            id_mapping: dict[str, str],
            id_mapping_details: list[ResourceIdMapping],
            imported_workflow_ids: set[str] | None = None,
            only_app_ids: set[str] | None = None,
            skip_app_ids: set[str] | None = None,
            *,
            session: Session,
        ) -> None:
            del (
                package,
                target,
                report_items,
                id_mapping,
                id_mapping_details,
                imported_workflow_ids,
                only_app_ids,
                skip_app_ids,
                session,
            )
            captured_options.append(options)

    options_override = ImportOptions(create_app_api_token_on_import=False, conflict_strategy=ConflictStrategy.SKIP)

    CapturingImportService(target_resolver=StubResolver()).import_package(
        ImportRequest(package=package, options_override=options_override),
        session=database.session,
    )

    assert captured_options == [options_override]


def test_only_preserve_id_strategy_reuses_source_app_id() -> None:
    service = MigrationImportService()

    assert service._should_preserve_source_app_id(ImportOptions(id_strategy=IdStrategy.PRESERVE_ID)) is True
    assert service._should_preserve_source_app_id(ImportOptions(id_strategy=IdStrategy.GENERATE_NEW_ID)) is False


def test_find_existing_app_ignores_invalid_uuid(database: Database) -> None:
    _persist_app(database.session, app_id="app-other", tenant_id="tenant-2")
    assert MigrationImportService()._find_existing_app("not-a-uuid", "tenant-1", session=database.session) is None


def test_find_existing_workflow_tool_does_not_compare_invalid_uuid(database: Database) -> None:
    provider = _persist_workflow_provider(database.session, provider_id="provider-1", app_id="app-id", name="tool-name")
    statements: list[Executable] = []

    def capture_statement(orm_execute_state: ORMExecuteState) -> None:
        statements.append(orm_execute_state.statement)

    event.listen(database.session, "do_orm_execute", capture_statement)
    try:
        result = MigrationImportService()._find_existing_workflow_tool(
            "tenant-1", "not-a-uuid", "tool-name", "app-id", session=database.session
        )
    finally:
        event.remove(database.session, "do_orm_execute", capture_statement)

    assert result is provider
    assert isinstance(statements[0], Select)
    where_clause = str(statements[0].whereclause)
    assert f"{WorkflowToolProvider.__tablename__}.id" not in where_clause


def test_find_existing_mcp_tool_does_not_compare_invalid_uuid(database: Database) -> None:
    provider = _persist_mcp_provider(database.session, provider_id="provider-1")
    statements: list[Executable] = []

    def capture_statement(orm_execute_state: ORMExecuteState) -> None:
        statements.append(orm_execute_state.statement)

    event.listen(database.session, "do_orm_execute", capture_statement)
    try:
        result = MigrationImportService()._find_existing_mcp_tool(
            "tenant-1", "my-test-mcp", "my-test-mcp", session=database.session
        )
    finally:
        event.remove(database.session, "do_orm_execute", capture_statement)

    assert result is provider
    assert isinstance(statements[0], Select)
    where_clause = str(statements[0].whereclause)
    assert f"{MCPToolProvider.__tablename__}.id" not in where_clause
    assert f"{MCPToolProvider.__tablename__}.name" not in where_clause


def test_workflow_app_import_closes_read_transaction_before_dsl_overwrite(
    monkeypatch: pytest.MonkeyPatch, database: Database
) -> None:
    class StubAppDslService:
        def __init__(self, session: Session) -> None:
            self.session = session

        def import_app(
            self,
            *,
            account: Account,
            import_mode: str,
            yaml_content: str,
            app_id: str | None = None,
            import_app_id: str | None = None,
        ) -> Import:
            del account, import_mode, yaml_content, app_id, import_app_id
            assert not self.session.in_transaction()
            return Import(id="import-id", status=ImportStatus.COMPLETED, app_id="imported-app-id")

    monkeypatch.setattr(import_service, "AppDslService", StubAppDslService)
    apply_config_overrides(monkeypatch, RBAC_ENABLED=True)
    _, account = _persist_tenant_account(database.session)
    existing_app = _persist_app(database.session, app_id="11111111-1111-4111-8111-111111111111")
    database.session.begin()

    imported_app_id = MigrationImportService()._import_workflow_app(
        account=account,
        workflow_data={"name": "main_chatflow"},
        dsl_content="app:\n  mode: workflow\n",
        app_id="source-app-id",
        existing_app=existing_app,
        options=ImportOptions(id_strategy=IdStrategy.PRESERVE_ID),
        session=database.session,
    )

    assert imported_app_id == "imported-app-id"


@pytest.mark.parametrize("created", [False, True])
def test_only_a_newly_created_workflow_app_is_made_private(
    monkeypatch: pytest.MonkeyPatch, database: Database, created: bool
) -> None:
    result = Import(id="import-id", status=ImportStatus.COMPLETED, app_id="imported-app-id", app_created=created)
    access_updates: list[tuple[str, str]] = []
    monkeypatch.setattr(AppDslService, "import_app", lambda *_args, **_kwargs: result)
    monkeypatch.setattr(SystemFeatureService, "is_webapp_auth_enabled", lambda: True)
    monkeypatch.setattr(
        EnterpriseService.WebAppAuth,
        "update_app_access_mode",
        lambda app_id, access_mode: access_updates.append((app_id, access_mode)),
    )
    _, account = _persist_tenant_account(database.session)

    MigrationImportService()._import_workflow_app(
        account=account,
        workflow_data={"name": "main_chatflow"},
        dsl_content="app:\n  mode: workflow\n",
        app_id=None,
        existing_app=None,
        options=ImportOptions(),
        session=database.session,
    )

    assert access_updates == ([("imported-app-id", "private")] if created else [])


def test_rewrite_workflow_dsl_replaces_tool_provider_ids() -> None:
    dsl_content = yaml.safe_dump(
        {
            "app": {"mode": "workflow"},
            "workflow": {
                "graph": {
                    "nodes": [
                        {
                            "data": {
                                "type": "tool",
                                "provider_id": "source-api-provider-id",
                                "provider_name": "weather",
                            }
                        },
                        {
                            "data": {
                                "type": "agent",
                                "agent_parameters": {
                                    "tools": {
                                        "value": [
                                            {
                                                "provider_id": "source-agent-provider-id",
                                                "provider_name": "agent_weather",
                                            }
                                        ]
                                    }
                                },
                            }
                        },
                    ]
                }
            },
        }
    )

    rewritten = MigrationImportService()._rewrite_workflow_dsl_provider_ids(
        dsl_content,
        {
            "source-api-provider-id": "target-api-provider-id",
            "source-agent-provider-id": "target-agent-provider-id",
        },
    )
    graph = yaml.safe_load(rewritten)["workflow"]["graph"]

    assert graph["nodes"][0]["data"]["provider_id"] == "target-api-provider-id"
    assert (
        graph["nodes"][1]["data"]["agent_parameters"]["tools"]["value"][0]["provider_id"] == "target-agent-provider-id"
    )


def test_rewrite_agent_tool_ids_only_updates_selected_list() -> None:
    dsl = """
    graph:
      nodes:
        - data:
            type: agent
            tools: [null, {provider_id: old}]
            agent_parameters:
              tools:
                value: [{provider_id: old}]
    """

    rewritten = MigrationImportService()._rewrite_workflow_dsl_provider_ids(dsl, {"old": "new"})

    # Compare the entire graph, including the invalid entry omitted from the parsed tool list.
    expected = dsl.replace("provider_id: old", "provider_id: new", 1)
    assert yaml.safe_load(rewritten) == yaml.safe_load(expected)


def test_source_api_provider_ids_are_discovered_from_workflow_dsl() -> None:
    package = MigrationPackage.from_mapping(
        {
            "metadata": {"version": "1", "source_scope": "single"},
            "workflows": [
                {
                    "dsl": yaml.safe_dump(
                        {
                            "workflow": {
                                "graph": {
                                    "nodes": [
                                        {
                                            "data": {
                                                "type": "tool",
                                                "provider_id": "source-api-provider-id",
                                                "provider_name": "weather",
                                                "provider_type": "api",
                                            }
                                        }
                                    ]
                                }
                            }
                        }
                    )
                }
            ],
        }
    )

    assert MigrationImportService()._source_api_provider_ids_by_name(package) == {"weather": {"source-api-provider-id"}}


def test_workflow_tool_import_publishes_referenced_app_before_create(
    monkeypatch: pytest.MonkeyPatch, database: Database
) -> None:
    events: list[tuple[str, str]] = []
    _persist_tenant_account(database.session)
    app_id = "00000000-0000-0000-0000-000000000001"
    _persist_app(database.session, app_id=app_id)

    class PublishingImportService(MigrationImportService):
        @override
        def _ensure_workflow_app_is_published(
            self, target: ImportTarget, account: Account, app_id: str, *, session: Session
        ) -> None:
            del target, account, session
            events.append(("published", app_id))

    def create_workflow_tool(
        *,
        user_id: str,
        tenant_id: str,
        workflow_app_id: str,
        name: str,
        label: str,
        icon: dict[str, str],
        description: str,
        parameters: list[WorkflowToolParameterConfiguration],
        privacy_policy: str,
        labels: list[str],
        import_id: str = "",
    ) -> None:
        del user_id, tenant_id, name, label, icon, description, parameters, privacy_policy, labels, import_id
        events.append(("created", workflow_app_id))
        _persist_workflow_provider(
            database.session,
            provider_id="00000000-0000-0000-0000-000000000010",
            app_id=workflow_app_id,
        )

    monkeypatch.setattr(import_service.WorkflowToolManageService, "create_workflow_tool", create_workflow_tool)
    PublishingImportService()._import_workflow_tools(
        MigrationPackage.from_mapping(
            {
                "metadata": {"version": "1", "source_scope": "single"},
                "workflow_tools": [{"id": "workflow-tool-1", "name": "embedded_workflow_as_tool", "app_id": app_id}],
            }
        ),
        ImportTarget("tenant-1", "target", "account-1", "owner@example.com"),
        ImportOptions(),
        {},
        [],
        [],
        session=database.session,
    )

    assert events == [("published", app_id), ("created", app_id)]


def test_ensure_workflow_app_is_published_updates_current_workflow(
    database: Database,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _, account = _persist_tenant_account(database.session)
    app_id = "00000000-0000-0000-0000-000000000001"
    _persist_app(database.session, app_id=app_id)
    draft_workflow = Workflow.new(
        tenant_id="tenant-1",
        app_id=app_id,
        type=WorkflowType.WORKFLOW.value,
        version=Workflow.VERSION_DRAFT,
        graph=json.dumps(
            {
                "nodes": [
                    {"id": "start", "data": {"type": "start", "title": "Start"}},
                    {"id": "end", "data": {"type": "end", "title": "End", "outputs": []}},
                ],
                "edges": [{"source": "start", "target": "end"}],
            }
        ),
        features=json.dumps({}),
        created_by=account.id,
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
    )
    database.session.add(draft_workflow)
    database.session.commit()

    with app_published_workflow_was_updated.muted():
        MigrationImportService(session_factory=sqlite_session_factory)._ensure_workflow_app_is_published(
            ImportTarget("tenant-1", "target", "account-1", "owner@example.com"),
            account,
            app_id,
            session=database.session,
        )

    database.session.expire_all()
    updated_app = database.session.get(App, app_id)
    assert updated_app is not None
    assert updated_app.workflow_id is not None
    published_workflow = database.session.get(Workflow, updated_app.workflow_id)
    assert published_workflow is not None
    assert published_workflow.version != Workflow.VERSION_DRAFT
    assert published_workflow.marked_name == "Migration import"


def test_ensure_workflow_app_is_published_defaults_to_the_shared_session_factory(database: Database) -> None:
    _, account = _persist_tenant_account(database.session)
    app_id = "00000000-0000-0000-0000-000000000002"
    _persist_app(database.session, app_id=app_id)
    draft_workflow = Workflow.new(
        tenant_id="tenant-1",
        app_id=app_id,
        type=WorkflowType.WORKFLOW.value,
        version=Workflow.VERSION_DRAFT,
        graph=json.dumps(
            {
                "nodes": [
                    {"id": "start", "data": {"type": "start", "title": "Start"}},
                    {"id": "end", "data": {"type": "end", "title": "End", "outputs": []}},
                ],
                "edges": [{"source": "start", "target": "end"}],
            }
        ),
        features=json.dumps({}),
        created_by=account.id,
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
    )
    database.session.add(draft_workflow)
    database.session.commit()

    with app_published_workflow_was_updated.muted():
        MigrationImportService()._ensure_workflow_app_is_published(
            ImportTarget("tenant-1", "target", "account-1", "owner@example.com"),
            account,
            app_id,
            session=database.session,
        )

    database.session.expire_all()
    updated_app = database.session.get(App, app_id)
    assert updated_app is not None
    assert updated_app.workflow_id is not None
    published_workflow = database.session.get(Workflow, updated_app.workflow_id)
    assert published_workflow is not None
    assert published_workflow.version != Workflow.VERSION_DRAFT


@pytest.mark.parametrize("id_strategy", [IdStrategy.PRESERVE_ID, IdStrategy.GENERATE_NEW_ID])
def test_workflow_tool_import_id_follows_id_strategy(
    monkeypatch: pytest.MonkeyPatch, database: Database, id_strategy: IdStrategy
) -> None:
    created_import_ids: list[str] = []
    _persist_tenant_account(database.session)
    source_app_id = "00000000-0000-0000-0000-000000000021"
    target_app_id = "00000000-0000-0000-0000-000000000022"
    source_provider_id = "00000000-0000-0000-0000-000000000020"
    generated_provider_id = "00000000-0000-0000-0000-000000000023"
    _persist_app(database.session, app_id=target_app_id)
    id_mapping: dict[str, str] = {source_app_id: target_app_id}
    id_mapping_details: list[ResourceIdMapping] = []

    class StrategyImportService(MigrationImportService):
        @override
        def _ensure_workflow_app_is_published(
            self, target: ImportTarget, account: Account, app_id: str, *, session: Session
        ) -> None:
            del target, account, app_id, session

    def create_workflow_tool(
        *,
        user_id: str,
        tenant_id: str,
        workflow_app_id: str,
        name: str,
        label: str,
        icon: dict[str, str],
        description: str,
        parameters: list[WorkflowToolParameterConfiguration],
        privacy_policy: str,
        labels: list[str],
        import_id: str = "",
    ) -> None:
        del user_id, tenant_id, name, label, icon, description, parameters, privacy_policy, labels
        created_import_ids.append(import_id)
        _persist_workflow_provider(
            database.session,
            provider_id=import_id or generated_provider_id,
            app_id=workflow_app_id,
        )

    monkeypatch.setattr(import_service.WorkflowToolManageService, "create_workflow_tool", create_workflow_tool)
    StrategyImportService()._import_workflow_tools(
        MigrationPackage.from_mapping(
            {
                "metadata": {"version": "1", "source_scope": "single"},
                "workflow_tools": [
                    {"id": source_provider_id, "name": "embedded_workflow_as_tool", "app_id": source_app_id}
                ],
            }
        ),
        ImportTarget("tenant-1", "target", "account-1", "owner@example.com"),
        ImportOptions(id_strategy=id_strategy),
        id_mapping,
        id_mapping_details,
        [],
        session=database.session,
    )

    expected_import_id = source_provider_id if id_strategy == IdStrategy.PRESERVE_ID else ""
    target_id = expected_import_id or generated_provider_id
    assert created_import_ids == [expected_import_id]
    assert id_mapping[source_provider_id] == target_id
    assert id_mapping_details == [
        ResourceIdMapping(ResourceType.WORKFLOW_TOOL, "embedded_workflow_as_tool", source_provider_id, target_id)
    ]


def test_workflow_tool_skip_records_id_mapping(database: Database) -> None:
    _persist_tenant_account(database.session)
    source_app_id = "00000000-0000-0000-0000-000000000031"
    target_app_id = "00000000-0000-0000-0000-000000000032"
    source_provider_id = "00000000-0000-0000-0000-000000000034"
    _persist_app(database.session, app_id=target_app_id)
    existing = _persist_workflow_provider(
        database.session, provider_id="00000000-0000-0000-0000-000000000033", app_id=target_app_id
    )
    id_mapping: dict[str, str] = {source_app_id: target_app_id}

    class SkipImportService(MigrationImportService):
        @override
        def _ensure_workflow_app_is_published(
            self, target: ImportTarget, account: Account, app_id: str, *, session: Session
        ) -> None:
            del target, account, app_id, session

    SkipImportService()._import_workflow_tools(
        MigrationPackage.from_mapping(
            {
                "metadata": {"version": "1", "source_scope": "single"},
                "workflow_tools": [
                    {"id": source_provider_id, "name": "embedded_workflow_as_tool", "app_id": source_app_id}
                ],
            }
        ),
        ImportTarget("tenant-1", "target", "account-1", "owner@example.com"),
        ImportOptions(conflict_strategy=ConflictStrategy.SKIP, id_strategy=IdStrategy.GENERATE_NEW_ID),
        id_mapping,
        [],
        [],
        session=database.session,
    )

    assert id_mapping[source_provider_id] == existing.id


_MINIMAL_OPENAPI_SCHEMA = """openapi: 3.0.0
info:
  title: Weather
  version: "1.0"
servers:
  - url: https://example.com
paths:
  /ping:
    get:
      operationId: ping
      responses:
        "200":
          description: ok
"""


@pytest.mark.parametrize("conflict_strategy", [ConflictStrategy.SKIP, ConflictStrategy.UPDATE])
def test_api_tool_existing_provider_records_id_mapping(
    database: Database,
    sqlite_session_factory: sessionmaker[Session],
    conflict_strategy: ConflictStrategy,
) -> None:
    _persist_api_provider(database.session, provider_id="target-api-provider-id")
    _persist_api_provider(database.session, provider_id="other-tenant-provider-id", tenant_id="tenant-2")
    id_mapping: dict[str, str] = {}
    id_mapping_details: list[ResourceIdMapping] = []
    report_items: list[ResourceReportItem] = []

    MigrationImportService(session_factory=sqlite_session_factory)._import_api_tools(
        MigrationPackage.from_mapping(
            {
                "metadata": {"version": "1", "source_scope": "single"},
                "tools": [
                    {
                        "id": "source-api-provider-id",
                        "provider_name": "weather",
                        "schema": _MINIMAL_OPENAPI_SCHEMA,
                    }
                ],
            }
        ),
        ImportTarget(
            tenant_id="tenant-1",
            tenant_name="target",
            operator_id="account-1",
            operator_email="owner@example.com",
        ),
        ImportOptions(conflict_strategy=conflict_strategy),
        report_items,
        id_mapping,
        id_mapping_details,
        {"weather": {"source-api-provider-id-from-dsl"}},
        session=database.session,
    )

    assert id_mapping == {
        "source-api-provider-id": "target-api-provider-id",
        "source-api-provider-id-from-dsl": "target-api-provider-id",
    }
    assert (
        ResourceIdMapping(ResourceType.API_TOOL, "weather", "source-api-provider-id", "target-api-provider-id")
        in id_mapping_details
    )


def test_api_tool_create_records_id_mapping(
    database: Database,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    id_mapping: dict[str, str] = {}

    MigrationImportService(session_factory=sqlite_session_factory)._import_api_tools(
        MigrationPackage.from_mapping(
            {
                "metadata": {"version": "1", "source_scope": "single"},
                "tools": [
                    {
                        "id": "source-api-provider-id",
                        "provider_name": "weather",
                        "schema": _MINIMAL_OPENAPI_SCHEMA,
                    }
                ],
            }
        ),
        ImportTarget(
            tenant_id="tenant-1",
            tenant_name="target",
            operator_id="account-1",
            operator_email="owner@example.com",
        ),
        ImportOptions(),
        [],
        id_mapping,
        [],
        {},
        session=database.session,
    )

    database.session.expire_all()
    created_provider = database.session.query(ApiToolProvider).filter_by(tenant_id="tenant-1", name="weather").one()
    assert id_mapping["source-api-provider-id"] == created_provider.id


def test_mcp_tool_import_restores_exported_tool_list(monkeypatch: pytest.MonkeyPatch, database: Database) -> None:
    provider = _persist_mcp_provider(database.session, provider_id="target-provider-id")
    report_items: list[ResourceReportItem] = []

    class StubMCPToolManageService:
        def __init__(self, session: Session) -> None:
            self.session = session

        def update_provider(
            self,
            *,
            tenant_id: str,
            provider_id: str,
            server_url: str,
            name: str,
            icon: str,
            icon_type: str,
            icon_background: str,
            server_identifier: str,
            headers: dict[str, str],
            configuration: MCPConfiguration,
            authentication: MCPAuthentication | None,
            identity_mode: IdentityMode,
        ) -> None:
            del (
                tenant_id,
                provider_id,
                server_url,
                name,
                icon,
                icon_type,
                icon_background,
                server_identifier,
                headers,
                configuration,
                authentication,
                identity_mode,
            )

    monkeypatch.setattr(import_service, "MCPToolManageService", StubMCPToolManageService)

    MigrationImportService()._import_mcp_tools(
        MigrationPackage.from_mapping(
            {
                "metadata": {"version": "1", "source_scope": "single"},
                "mcp_tools": [
                    {
                        "id": "source-provider-id",
                        "name": "my-test-mcp",
                        "server_identifier": "my-test-mcp",
                        "server_url": "http://localhost:3000/mcp",
                        "configuration": {},
                        "tools": [{"name": "echo"}],
                    }
                ],
            }
        ),
        ImportTarget(
            tenant_id="tenant-1",
            tenant_name="target",
            operator_id="account-1",
            operator_email="owner@example.com",
        ),
        ImportOptions(conflict_strategy=ConflictStrategy.UPDATE),
        report_items,
        {},
        [],
        session=database.session,
    )

    database.session.refresh(provider)
    assert provider.tools == '[{"name": "echo"}]'
    assert provider.authed is True


@pytest.mark.parametrize("conflict_strategy", [ConflictStrategy.SKIP, ConflictStrategy.UPDATE])
def test_mcp_tool_existing_provider_records_id_mapping(
    monkeypatch: pytest.MonkeyPatch, database: Database, conflict_strategy: ConflictStrategy
) -> None:
    _persist_mcp_provider(database.session, provider_id="target-mcp-provider-id")
    _persist_mcp_provider(
        database.session,
        provider_id="other-mcp-provider-id",
        server_identifier="other-mcp",
        name="other-mcp",
        tenant_id="tenant-2",
    )
    id_mapping: dict[str, str] = {}
    id_mapping_details: list[ResourceIdMapping] = []

    class StubMCPToolManageService:
        def __init__(self, session: Session) -> None:
            self.session = session

        def update_provider(
            self,
            *,
            tenant_id: str,
            provider_id: str,
            server_url: str,
            name: str,
            icon: str,
            icon_type: str,
            icon_background: str,
            server_identifier: str,
            headers: dict[str, str],
            configuration: MCPConfiguration,
            authentication: MCPAuthentication | None,
            identity_mode: IdentityMode,
        ) -> None:
            del (
                tenant_id,
                provider_id,
                server_url,
                name,
                icon,
                icon_type,
                icon_background,
                server_identifier,
                headers,
                configuration,
                authentication,
                identity_mode,
            )

    monkeypatch.setattr(import_service, "MCPToolManageService", StubMCPToolManageService)

    MigrationImportService()._import_mcp_tools(
        MigrationPackage.from_mapping(
            {
                "metadata": {"version": "1", "source_scope": "single"},
                "mcp_tools": [
                    {
                        "id": "source-mcp-provider-id",
                        "name": "my-test-mcp",
                        "server_identifier": "my-test-mcp",
                        "server_url": "http://localhost:3000/mcp",
                        "configuration": {},
                        "tools": [{"name": "echo"}],
                    }
                ],
            }
        ),
        ImportTarget(
            tenant_id="tenant-1",
            tenant_name="target",
            operator_id="account-1",
            operator_email="owner@example.com",
        ),
        ImportOptions(conflict_strategy=conflict_strategy),
        [],
        id_mapping,
        id_mapping_details,
        session=database.session,
    )

    assert id_mapping["source-mcp-provider-id"] == "target-mcp-provider-id"
    assert "my-test-mcp" not in id_mapping
    assert id_mapping_details == [
        ResourceIdMapping(ResourceType.MCP_TOOL, "my-test-mcp", "source-mcp-provider-id", "target-mcp-provider-id")
    ]


def test_mcp_tool_create_records_id_mapping(monkeypatch: pytest.MonkeyPatch, database: Database) -> None:
    id_mapping: dict[str, str] = {}

    class StubMCPToolManageService:
        def __init__(self, session: Session) -> None:
            self.session = session

        def create_provider(
            self,
            *,
            tenant_id: str,
            user_id: str,
            server_url: str,
            name: str,
            icon: str,
            icon_type: str,
            icon_background: str,
            server_identifier: str,
            headers: dict[str, str],
            configuration: MCPConfiguration,
            authentication: MCPAuthentication | None,
        ) -> None:
            del user_id, server_url, icon, icon_type, icon_background, headers, configuration, authentication
            _persist_mcp_provider(
                database.session,
                provider_id="target-mcp-provider-id",
                server_identifier=server_identifier,
                name=name,
                tenant_id=tenant_id,
            )

    monkeypatch.setattr(import_service, "MCPToolManageService", StubMCPToolManageService)

    MigrationImportService()._import_mcp_tools(
        MigrationPackage.from_mapping(
            {
                "metadata": {"version": "1", "source_scope": "single"},
                "mcp_tools": [
                    {
                        "id": "source-mcp-provider-id",
                        "name": "my-test-mcp",
                        "server_identifier": "my-test-mcp",
                        "server_url": "http://localhost:3000/mcp",
                        "configuration": {},
                    }
                ],
            }
        ),
        ImportTarget(
            tenant_id="tenant-1",
            tenant_name="target",
            operator_id="account-1",
            operator_email="owner@example.com",
        ),
        ImportOptions(),
        [],
        id_mapping,
        [],
        session=database.session,
    )

    assert id_mapping["source-mcp-provider-id"] == "target-mcp-provider-id"


def test_dependency_only_mcp_preflight_reports_missing_target_provider_with_workflow_context(
    database: Database,
) -> None:
    report_items: list[ResourceReportItem] = []
    package = MigrationPackage.from_mapping(
        {
            "metadata": {"version": "1", "source_scope": "single"},
            "dependencies": [
                {
                    "kind": "mcp_tool",
                    "provider_id": "my-test-mcp-server",
                    "provider_name": "my-test-mcp",
                }
            ],
            "workflows": [
                {
                    "name": "workflow2",
                    "dsl": yaml.safe_dump(
                        {
                            "workflow": {
                                "graph": {
                                    "nodes": [
                                        {
                                            "id": "node-1",
                                            "data": {
                                                "type": "tool",
                                                "provider_type": "mcp",
                                                "provider_id": "my-test-mcp-server",
                                                "tool_name": "echo",
                                            },
                                        }
                                    ]
                                }
                            }
                        }
                    ),
                }
            ],
        }
    )

    MigrationImportService()._preflight_dependency_only_mcp(
        package,
        ImportTarget(
            tenant_id="tenant-1",
            tenant_name="target",
            operator_id="account-1",
            operator_email="owner@example.com",
        ),
        report_items,
        session=database.session,
    )

    assert report_items == [
        ResourceReportItem(
            ResourceType.DEPENDENCY,
            "my-test-mcp-server",
            "mcp_tool my-test-mcp",
            "skipped",
            "missing in target tenant; referenced by workflow2 / echo; "
            "configure it manually before running the workflow.",
        )
    ]


def test_dependency_only_mcp_lookup_does_not_compare_non_uuid_identifier_to_uuid_id(database: Database) -> None:
    provider = _persist_mcp_provider(database.session, provider_id="provider-1", server_identifier="my-test-mcp-server")
    statements: list[Executable] = []

    def capture_statement(orm_execute_state: ORMExecuteState) -> None:
        statements.append(orm_execute_state.statement)

    event.listen(database.session, "do_orm_execute", capture_statement)
    try:
        result = MigrationImportService()._find_dependency_only_mcp_provider(
            "tenant-1",
            "my-test-mcp-server",
            "my-test-mcp",
            session=database.session,
        )
    finally:
        event.remove(database.session, "do_orm_execute", capture_statement)

    assert result is provider
    assert isinstance(statements[0], Select)
    where_clause = str(statements[0].whereclause)
    assert f"{MCPToolProvider.__tablename__}.id" not in where_clause


def test_dependency_only_mcp_preflight_reports_available_target_provider(database: Database) -> None:
    report_items: list[ResourceReportItem] = []
    package = MigrationPackage.from_mapping(
        {
            "metadata": {"version": "1", "source_scope": "single"},
            "dependencies": [{"kind": "mcp_tool", "provider_id": "my-test-mcp-server"}],
        }
    )
    _persist_mcp_provider(
        database.session,
        provider_id="target-provider-id",
        server_identifier="my-test-mcp-server",
    )
    _persist_mcp_provider(
        database.session,
        provider_id="other-provider-id",
        server_identifier="other-server",
        name="other-provider",
        tenant_id="tenant-2",
    )

    MigrationImportService()._preflight_dependency_only_mcp(
        package,
        ImportTarget(
            tenant_id="tenant-1",
            tenant_name="target",
            operator_id="account-1",
            operator_email="owner@example.com",
        ),
        report_items,
        session=database.session,
    )

    assert report_items == [
        ResourceReportItem(
            ResourceType.DEPENDENCY,
            "my-test-mcp-server",
            "mcp_tool my-test-mcp",
            "available",
            "MCP provider exists in target tenant.",
        )
    ]


def test_import_package_imports_workflow_tool_provider_apps_before_consumers(database: Database) -> None:
    events: list[tuple[str, str]] = []

    class StubResolver(ImportTargetResolver):
        @override
        def resolve(self, request: ImportRequest, *, session: Session) -> ImportTarget:
            del request, session
            return ImportTarget(
                tenant_id="tenant-1",
                tenant_name="target",
                operator_id="account-1",
                operator_email="owner@example.com",
            )

    class OrderedImportService(MigrationImportService):
        @override
        def _import_api_tools(
            self,
            package: MigrationPackage,
            target: ImportTarget,
            options: ImportOptions,
            report_items: list[ResourceReportItem],
            id_mapping: dict[str, str],
            id_mapping_details: list[ResourceIdMapping],
            source_provider_ids_by_name: dict[str, set[str]],
            *,
            session: Session,
        ) -> None:
            del (
                package,
                target,
                options,
                report_items,
                id_mapping,
                id_mapping_details,
                source_provider_ids_by_name,
                session,
            )
            events.append(("api_tools", "imported"))

        @override
        def _import_workflows(
            self,
            package: MigrationPackage,
            target: ImportTarget,
            options: ImportOptions,
            report_items: list[ResourceReportItem],
            id_mapping: dict[str, str],
            id_mapping_details: list[ResourceIdMapping],
            imported_workflow_ids: set[str] | None = None,
            only_app_ids: set[str] | None = None,
            skip_app_ids: set[str] | None = None,
            *,
            session: Session,
        ) -> None:
            del target, options, report_items, id_mapping_details, session
            selected_app_ids = set(only_app_ids or [])
            skipped_app_ids = set(skip_app_ids or [])
            for workflow_data in package.workflows:
                app_id = workflow_data["id"]
                should_import = (not selected_app_ids or app_id in selected_app_ids) and app_id not in skipped_app_ids
                if should_import:
                    events.append(("workflow", app_id))
                    id_mapping[app_id] = app_id
                    if imported_workflow_ids is not None:
                        imported_workflow_ids.add(app_id)

        @override
        def _import_workflow_tools(
            self,
            package: MigrationPackage,
            target: ImportTarget,
            options: ImportOptions,
            id_mapping: dict[str, str],
            id_mapping_details: list[ResourceIdMapping],
            report_items: list[ResourceReportItem],
            *,
            session: Session,
        ) -> None:
            del target, options, id_mapping, id_mapping_details, report_items, session
            events.append(("workflow_tool", package.workflow_tools[0]["id"]))

        @override
        def _import_mcp_tools(
            self,
            package: MigrationPackage,
            target: ImportTarget,
            options: ImportOptions,
            report_items: list[ResourceReportItem],
            id_mapping: dict[str, str],
            id_mapping_details: list[ResourceIdMapping],
            *,
            session: Session,
        ) -> None:
            del package, target, options, report_items, id_mapping, id_mapping_details, session
            events.append(("mcp_tools", "imported"))

    package = MigrationPackage.from_mapping(
        {
            "metadata": {"version": "1", "source_scope": "single"},
            "workflows": [
                {"id": "provider-app", "name": "embedded", "dsl": "app:\n  mode: workflow\n"},
                {"id": "consumer-app", "name": "main", "dsl": "app:\n  mode: advanced-chat\n"},
            ],
            "workflow_tools": [{"id": "workflow-tool", "name": "embedded_tool", "app_id": "provider-app"}],
        }
    )

    OrderedImportService(target_resolver=StubResolver()).import_package(
        ImportRequest(package=package), session=database.session
    )

    assert events == [
        ("api_tools", "imported"),
        ("mcp_tools", "imported"),
        ("workflow", "provider-app"),
        ("workflow_tool", "workflow-tool"),
        ("workflow", "consumer-app"),
    ]
