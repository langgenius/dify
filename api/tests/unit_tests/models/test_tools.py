import json
from uuid import uuid4

import pytest
from pydantic import ValidationError
from sqlalchemy.orm import Session

from core.tools.entities.tool_entities import ApiProviderSchemaType, ToolParameter
from models.account import Account, Tenant
from models.model import App, AppMode
from models.tools import (
    ApiToolProvider,
    BuiltinToolProvider,
    DeprecatedPublishedAppTool,
    MCPToolProvider,
    ToolOAuthTenantClient,
    WorkflowToolProvider,
)


def _persist_provider(session: Session, *, user_id: str) -> MCPToolProvider:
    provider = MCPToolProvider(
        name="Test Provider",
        server_identifier=f"test-provider-{uuid4().hex[:8]}",
        server_url="https://example.com/mcp",
        server_url_hash=uuid4().hex,
        icon="icon",
        tenant_id=str(uuid4()),
        user_id=user_id,
    )
    session.add(provider)
    session.flush()
    return provider


def test_load_user_returns_account_or_none_through_the_given_session(sqlite_session: Session) -> None:
    account = _persist_account(sqlite_session)
    provider = _persist_provider(sqlite_session, user_id=account.id)

    result = provider.load_user(sqlite_session)
    assert result is not None
    assert result.id == account.id
    assert result.name == account.name

    missing = _persist_provider(sqlite_session, user_id=str(uuid4()))
    assert missing.load_user(sqlite_session) is None


class TestBuiltinToolProviderValidation:
    """Test suite for BuiltinToolProvider model validation and operations."""

    def test_builtin_tool_provider_credentials_property(self) -> None:
        """Test credentials property parses JSON and defaults to empty dict for None/empty."""
        credentials_data = {
            "api_key": "sk-test123",
            "auth_type": "api_key",
            "endpoint": "https://api.example.com",
        }
        builtin_provider = BuiltinToolProvider(
            tenant_id=str(uuid4()),
            user_id=str(uuid4()),
            provider="custom_provider",
            name="Custom Provider Key",
            encrypted_credentials=json.dumps(credentials_data),
        )
        assert builtin_provider.credentials == credentials_data

        for raw in (None, ""):
            empty_provider = BuiltinToolProvider(
                tenant_id=str(uuid4()),
                user_id=str(uuid4()),
                provider="test_provider",
                name="Test Provider",
                encrypted_credentials=raw,
            )
            assert empty_provider.credentials == {}


class TestApiToolProviderValidation:
    """Test suite for ApiToolProvider model validation and operations."""

    def test_api_tool_provider_schema_type_property(self) -> None:
        """Test schema_type property converts string to enum."""
        # Arrange
        api_provider = _api_tool_provider(tenant_id=str(uuid4()))

        # Act
        result = api_provider.schema_type

        # Assert
        assert result == ApiProviderSchemaType.OPENAPI

    def test_api_tool_provider_tools_property(self) -> None:
        """Test tools property parses JSON and returns ApiToolBundle list."""
        # Arrange
        tools_data: list[dict[str, object]] = [
            {
                "author": "test",
                "server_url": "https://api.weather.com",
                "method": "get",
                "summary": "Get weather information",
                "operation_id": "getWeather",
                "parameters": [],
                "openapi": {
                    "operation_id": "getWeather",
                    "parameters": [],
                    "method": "get",
                    "path": "/weather",
                    "server_url": "https://api.weather.com",
                },
            },
            {
                "author": "test",
                "server_url": "https://api.location.com",
                "method": "get",
                "summary": "Get location data",
                "operation_id": "getLocation",
                "parameters": [],
                "openapi": {
                    "operation_id": "getLocation",
                    "parameters": [],
                    "method": "get",
                    "path": "/location",
                    "server_url": "https://api.location.com",
                },
            },
        ]
        api_provider = _api_tool_provider(tenant_id=str(uuid4()))
        api_provider.tools_str = json.dumps(tools_data)

        # Act
        result = api_provider.tools

        # Assert
        assert len(result) == 2
        assert result[0].operation_id == "getWeather"
        assert result[1].operation_id == "getLocation"

    def test_api_tool_provider_credentials_property(self) -> None:
        """Test credentials property parses JSON correctly."""
        # Arrange
        credentials_data = {
            "auth_type": "api_key_header",
            "api_key_header": "Authorization",
            "api_key_value": "Bearer test_token",
            "api_key_header_prefix": "bearer",
        }
        api_provider = _api_tool_provider(tenant_id=str(uuid4()))
        api_provider.credentials_str = json.dumps(credentials_data)

        # Act
        result = api_provider.credentials

        # Assert
        assert result["auth_type"] == "api_key_header"
        assert result["api_key_header"] == "Authorization"
        assert result["api_key_value"] == "Bearer test_token"


class TestToolOAuthModels:
    """Test suite for OAuth client models (system and tenant level)."""

    def test_oauth_tenant_client_oauth_params_property(self) -> None:
        """Test oauth_params property parses JSON and defaults to empty dict when None."""
        params_data = {
            "client_id": "test_client_123",
            "client_secret": "secret_456",
            "redirect_uri": "https://app.example.com/callback",
        }
        oauth_client = ToolOAuthTenantClient(
            tenant_id=str(uuid4()),
            plugin_id="builtin.dropbox",
            provider="dropbox",
        )
        assert oauth_client.oauth_params == {}

        oauth_client.encrypted_oauth_params = json.dumps(params_data)
        assert oauth_client.oauth_params == params_data


def _persist_account(session: Session) -> Account:
    account = Account(name="Test Account", email="test@example.com")
    session.add(account)
    session.flush()
    return account


def _persist_tenant(session: Session) -> Tenant:
    tenant = Tenant(name="Test Tenant")
    session.add(tenant)
    session.flush()
    return tenant


def _persist_app(session: Session, *, tenant_id: str) -> App:
    app = App(
        tenant_id=tenant_id,
        name="Test App",
        mode=AppMode.WORKFLOW,
        enable_site=True,
        enable_api=True,
        created_by=str(uuid4()),
    )
    session.add(app)
    session.flush()
    return app


def _api_tool_provider(*, tenant_id: str) -> ApiToolProvider:
    return ApiToolProvider(
        tenant_id=tenant_id,
        user_id=str(uuid4()),
        name="Test API Provider",
        icon="{}",
        schema="{}",
        schema_type_str=ApiProviderSchemaType.OPENAPI,
        description="",
        tools_str="[]",
        credentials_str="{}",
    )


def _workflow_tool_provider(*, tenant_id: str, app_id: str, user_id: str) -> WorkflowToolProvider:
    return WorkflowToolProvider(
        name="Test Workflow Provider",
        label="Test Workflow Provider",
        icon="{}",
        app_id=app_id,
        version="1",
        user_id=user_id,
        tenant_id=tenant_id,
        description="",
    )


class TestApiToolProviderSessionAccessors:
    def test_tenant_returns_persisted_tenant_or_none(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        provider = _api_tool_provider(tenant_id=tenant.id)

        result = provider.tenant(session=sqlite_session)
        assert result is not None
        assert result.id == tenant.id
        assert _api_tool_provider(tenant_id=str(uuid4())).tenant(session=sqlite_session) is None

    def test_user_returns_persisted_user_or_none(self, sqlite_session: Session) -> None:
        account = _persist_account(sqlite_session)
        provider = _api_tool_provider(tenant_id=str(uuid4()))
        provider.user_id = account.id
        sqlite_session.add(provider)
        sqlite_session.flush()

        result = provider.user(session=sqlite_session)
        assert result is not None
        assert result.id == account.id
        assert _api_tool_provider(tenant_id=str(uuid4())).user(session=sqlite_session) is None


class TestWorkflowToolProviderSessionAccessors:
    def test_user_returns_persisted_user_or_none(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        app = _persist_app(sqlite_session, tenant_id=tenant.id)
        account = _persist_account(sqlite_session)
        provider = _workflow_tool_provider(tenant_id=tenant.id, app_id=app.id, user_id=account.id)

        result = provider.user(session=sqlite_session)
        assert result is not None
        assert result.id == account.id
        assert (
            _workflow_tool_provider(tenant_id=tenant.id, app_id=app.id, user_id=str(uuid4())).user(
                session=sqlite_session
            )
            is None
        )

    def test_tenant_returns_persisted_tenant_or_none(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        app = _persist_app(sqlite_session, tenant_id=tenant.id)
        provider = _workflow_tool_provider(tenant_id=tenant.id, app_id=app.id, user_id=str(uuid4()))

        result = provider.tenant(session=sqlite_session)
        assert result is not None
        assert result.id == tenant.id
        assert (
            _workflow_tool_provider(tenant_id=str(uuid4()), app_id=app.id, user_id=str(uuid4())).tenant(
                session=sqlite_session
            )
            is None
        )

    def test_app_returns_persisted_app_or_none(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        app = _persist_app(sqlite_session, tenant_id=tenant.id)
        provider = _workflow_tool_provider(tenant_id=tenant.id, app_id=app.id, user_id=str(uuid4()))

        result = provider.app(session=sqlite_session)
        assert result is not None
        assert result.id == app.id
        assert (
            _workflow_tool_provider(tenant_id=tenant.id, app_id=str(uuid4()), user_id=str(uuid4())).app(
                session=sqlite_session
            )
            is None
        )


def _mcp_provider(
    *, encrypted_credentials: str | None = None, encrypted_headers: str | None = None, tools: str = "[]"
) -> MCPToolProvider:
    return MCPToolProvider(
        name="MCP Provider",
        server_identifier="mcp-provider",
        server_url="https://example.com/mcp",
        server_url_hash=uuid4().hex,
        icon="icon",
        tenant_id=str(uuid4()),
        user_id=str(uuid4()),
        encrypted_credentials=encrypted_credentials,
        encrypted_headers=encrypted_headers,
        tools=tools,
    )


class TestTypedJsonProperties:
    """Test JSON-backed properties validate the stored payload against their declared types."""

    def test_api_tool_provider_credentials_rejects_non_object_json(self) -> None:
        """A stored JSON array must not be coerced into a dict."""
        api_provider = ApiToolProvider(
            tenant_id=str(uuid4()),
            user_id=str(uuid4()),
            name="Broken API",
            icon="{}",
            schema="{}",
            schema_type_str=ApiProviderSchemaType.OPENAPI,
            description="Broken API",
            tools_str="[]",
            credentials_str=json.dumps(["ab"]),
        )

        with pytest.raises(ValidationError):
            _ = api_provider.credentials

    def test_api_tool_provider_credentials_rejects_malformed_json(self) -> None:
        api_provider = ApiToolProvider(
            tenant_id=str(uuid4()),
            user_id=str(uuid4()),
            name="Broken API",
            icon="{}",
            schema="{}",
            schema_type_str=ApiProviderSchemaType.OPENAPI,
            description="Broken API",
            tools_str="[]",
            credentials_str="{not json",
        )

        with pytest.raises(ValidationError):
            _ = api_provider.credentials

    def test_builtin_tool_provider_credentials_rejects_non_object_json(self) -> None:
        builtin_provider = BuiltinToolProvider(
            name="Default",
            tenant_id=str(uuid4()),
            user_id=str(uuid4()),
            provider="google",
            encrypted_credentials="null",
        )

        with pytest.raises(ValidationError):
            _ = builtin_provider.credentials

    def test_oauth_tenant_client_params_rejects_non_object_json(self) -> None:
        oauth_client = ToolOAuthTenantClient(
            tenant_id=str(uuid4()),
            plugin_id="langgenius/google",
            provider="google",
        )
        oauth_client.encrypted_oauth_params = json.dumps(["client_id"])

        with pytest.raises(ValidationError):
            _ = oauth_client.oauth_params

    def test_mcp_provider_credentials_empty_when_not_an_object(self) -> None:
        provider = _mcp_provider(encrypted_credentials=json.dumps(["token"]))

        assert provider.credentials == {}

    def test_mcp_provider_headers_parses_string_mapping(self) -> None:
        provider = _mcp_provider(encrypted_headers=json.dumps({"Authorization": "Bearer token"}))

        assert provider.headers == {"Authorization": "Bearer token"}

    def test_mcp_provider_headers_empty_when_not_a_string_mapping(self) -> None:
        provider = _mcp_provider(encrypted_headers=json.dumps(["Authorization"]))

        assert provider.headers == {}

    def test_mcp_provider_tool_dict_parses_tool_list(self) -> None:
        tools = [{"name": "search", "inputSchema": {"type": "object"}}]
        provider = _mcp_provider(tools=json.dumps(tools))

        assert provider.tool_dict == tools

    @pytest.mark.parametrize("stored_tools", [json.dumps({"name": "search"}), "not json"])
    def test_mcp_provider_tool_dict_empty_when_not_a_list_of_objects(self, stored_tools: str) -> None:
        provider = _mcp_provider(tools=stored_tools)

        assert provider.tool_dict == []

    def test_workflow_tool_provider_parameter_configurations(self) -> None:
        configurations = [{"name": "query", "description": "Search query", "form": "llm"}]
        provider = WorkflowToolProvider(
            name="workflow_tool",
            label="Workflow Tool",
            icon="{}",
            app_id=str(uuid4()),
            user_id=str(uuid4()),
            tenant_id=str(uuid4()),
            description="Workflow tool",
            parameter_configuration=json.dumps(configurations),
            version="1",
        )

        result = provider.parameter_configurations

        assert len(result) == 1
        assert result[0].name == "query"
        assert result[0].form == ToolParameter.ToolParameterForm.LLM

    def test_workflow_tool_provider_parameter_configurations_rejects_invalid_item(self) -> None:
        configurations = [{"name": "query", "description": "Search query", "form": "unknown"}]
        provider = WorkflowToolProvider(
            name="workflow_tool",
            label="Workflow Tool",
            icon="{}",
            app_id=str(uuid4()),
            user_id=str(uuid4()),
            tenant_id=str(uuid4()),
            description="Workflow tool",
            parameter_configuration=json.dumps(configurations),
            version="1",
        )

        with pytest.raises(ValidationError):
            _ = provider.parameter_configurations

    def test_deprecated_published_app_tool_description_i18n(self) -> None:
        tool = DeprecatedPublishedAppTool(
            app_id=str(uuid4()),
            user_id=str(uuid4()),
            description=json.dumps({"en_US": "Search the web", "zh_Hans": "搜索网页"}),
            llm_description="Search the web",
            query_description="Search query",
            query_name="query",
            tool_name="search",
            author="test",
        )

        result = tool.description_i18n

        assert result.en_US == "Search the web"
        assert result.zh_Hans == "搜索网页"
