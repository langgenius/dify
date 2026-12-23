import json
from uuid import uuid4

from sqlalchemy.orm import Session

from core.tools.entities.tool_entities import ApiProviderSchemaType
from models.account import Account, Tenant
from models.model import App, AppMode
from models.tools import (
    ApiToolProvider,
    BuiltinToolProvider,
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


def test_load_user_returns_account_through_the_given_session(sqlite_session: Session) -> None:
    account = _persist_account(sqlite_session)
    provider = _persist_provider(sqlite_session, user_id=account.id)

    result = provider.load_user(sqlite_session)

    assert result is not None
    assert result.id == account.id
    assert result.name == account.name


def test_load_user_returns_none_when_account_is_missing(sqlite_session: Session) -> None:
    provider = _persist_provider(sqlite_session, user_id=str(uuid4()))

    assert provider.load_user(sqlite_session) is None


class TestBuiltinToolProviderValidation:
    """Test suite for BuiltinToolProvider model validation and operations."""

    def test_builtin_tool_provider_credentials_property(self) -> None:
        """Test credentials property parses JSON correctly."""
        # Arrange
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

        # Act
        result = builtin_provider.credentials

        # Assert
        assert result == credentials_data
        assert result["api_key"] == "sk-test123"
        assert result["auth_type"] == "api_key"

    def test_builtin_tool_provider_credentials_empty_when_none(self) -> None:
        """Test credentials property returns empty dict when encrypted_credentials is None."""
        # Arrange
        builtin_provider = BuiltinToolProvider(
            tenant_id=str(uuid4()),
            user_id=str(uuid4()),
            provider="test_provider",
            name="Test Provider",
            encrypted_credentials=None,
        )

        # Act
        result = builtin_provider.credentials

        # Assert
        assert result == {}

    def test_builtin_tool_provider_credentials_empty_when_empty_string(self) -> None:
        """Test credentials property returns empty dict when encrypted_credentials is empty."""
        # Arrange
        builtin_provider = BuiltinToolProvider(
            tenant_id=str(uuid4()),
            user_id=str(uuid4()),
            provider="test_provider",
            name="Test Provider",
            encrypted_credentials="",
        )

        # Act
        result = builtin_provider.credentials

        # Assert
        assert result == {}

    def test_builtin_tool_provider_default_values(self) -> None:
        """Test builtin tool provider default values."""
        # Arrange & Act
        builtin_provider = BuiltinToolProvider(
            tenant_id=str(uuid4()),
            user_id=str(uuid4()),
            provider="test_provider",
            name="Test Provider",
        )

        # Assert
        assert builtin_provider.is_default is False
        assert builtin_provider.credential_type == "api-key"
        assert builtin_provider.expires_at == -1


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

    def test_api_tool_provider_default_custom_disclaimer(self) -> None:
        """Test API tool provider default custom_disclaimer is empty string."""
        # Arrange & Act
        api_provider = _api_tool_provider(tenant_id=str(uuid4()))

        # Assert
        assert api_provider.custom_disclaimer == ""


class TestToolOAuthModels:
    """Test suite for OAuth client models (system and tenant level)."""

    def test_oauth_tenant_client_oauth_params_property(self) -> None:
        """Test oauth_params property parses JSON correctly."""
        # Arrange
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
        # Set encrypted_oauth_params after creation (it has init=False)
        oauth_client.encrypted_oauth_params = json.dumps(params_data)

        # Act
        result = oauth_client.oauth_params

        # Assert
        assert result == params_data
        assert result["client_id"] == "test_client_123"
        assert result["redirect_uri"] == "https://app.example.com/callback"

    def test_oauth_tenant_client_oauth_params_empty_when_none(self) -> None:
        """Test oauth_params returns empty dict when encrypted_oauth_params is None."""
        # Arrange
        oauth_client = ToolOAuthTenantClient(
            tenant_id=str(uuid4()),
            plugin_id="builtin.test",
            provider="test",
        )
        # encrypted_oauth_params has init=False, so a transient instance reads it as None

        # Act
        result = oauth_client.oauth_params

        # Assert
        assert result == {}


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


class TestApiToolProviderTenant:
    def test_returns_persisted_tenant(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        provider = _api_tool_provider(tenant_id=tenant.id)

        result = provider.tenant(session=sqlite_session)

        assert result is not None
        assert result.id == tenant.id

    def test_returns_none_when_tenant_missing(self, sqlite_session: Session) -> None:
        provider = _api_tool_provider(tenant_id=str(uuid4()))

        assert provider.tenant(session=sqlite_session) is None


class TestApiToolProviderUser:
    def test_returns_persisted_user(self, sqlite_session: Session) -> None:
        account = _persist_account(sqlite_session)
        provider = _api_tool_provider(tenant_id=str(uuid4()))
        provider.user_id = account.id
        sqlite_session.add(provider)
        sqlite_session.flush()

        result = provider.user(session=sqlite_session)

        assert result is not None
        assert result.id == account.id

    def test_returns_none_when_user_missing(self, sqlite_session: Session) -> None:
        provider = _api_tool_provider(tenant_id=str(uuid4()))

        assert provider.user(session=sqlite_session) is None


class TestWorkflowToolProviderUser:
    def test_returns_persisted_user(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        app = _persist_app(sqlite_session, tenant_id=tenant.id)
        account = _persist_account(sqlite_session)
        provider = _workflow_tool_provider(tenant_id=tenant.id, app_id=app.id, user_id=account.id)

        result = provider.user(session=sqlite_session)

        assert result is not None
        assert result.id == account.id

    def test_returns_none_when_user_missing(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        app = _persist_app(sqlite_session, tenant_id=tenant.id)
        provider = _workflow_tool_provider(tenant_id=tenant.id, app_id=app.id, user_id=str(uuid4()))

        assert provider.user(session=sqlite_session) is None


class TestWorkflowToolProviderTenant:
    def test_returns_persisted_tenant(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        app = _persist_app(sqlite_session, tenant_id=tenant.id)
        provider = _workflow_tool_provider(tenant_id=tenant.id, app_id=app.id, user_id=str(uuid4()))

        result = provider.tenant(session=sqlite_session)

        assert result is not None
        assert result.id == tenant.id

    def test_returns_none_when_tenant_missing(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        app = _persist_app(sqlite_session, tenant_id=tenant.id)
        provider = _workflow_tool_provider(tenant_id=str(uuid4()), app_id=app.id, user_id=str(uuid4()))

        assert provider.tenant(session=sqlite_session) is None


class TestWorkflowToolProviderApp:
    def test_returns_persisted_app(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        app = _persist_app(sqlite_session, tenant_id=tenant.id)
        provider = _workflow_tool_provider(tenant_id=tenant.id, app_id=app.id, user_id=str(uuid4()))

        result = provider.app(session=sqlite_session)

        assert result is not None
        assert result.id == app.id

    def test_returns_none_when_app_missing(self, sqlite_session: Session) -> None:
        tenant = _persist_tenant(sqlite_session)
        provider = _workflow_tool_provider(tenant_id=tenant.id, app_id=str(uuid4()), user_id=str(uuid4()))

        assert provider.app(session=sqlite_session) is None
