from collections.abc import Generator, Mapping
from contextlib import ExitStack, contextmanager
from datetime import timedelta
from queue import Queue
from threading import Thread
from types import SimpleNamespace, TracebackType
from unittest.mock import MagicMock, Mock, patch

import httpx
import pytest
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from core.entities.mcp_provider import MCPProviderEntity
from core.mcp.auth_client import MCPClientWithAuthRetry
from core.mcp.error import MCPAuthError, MCPConnectionError
from core.mcp.mcp_client import MCPClient
from core.mcp.session.client_session import ClientSession
from core.mcp.types import (
    CallToolResult,
    ErrorData,
    JSONRPCError,
    JSONRPCMessage,
    JSONRPCRequest,
    JSONRPCResponse,
    ListToolsRequest,
    ListToolsResult,
    SessionMessage,
    TextContent,
    Tool,
    ToolAnnotations,
)
from tests.helpers.unit.core.mcp.fixtures import make_provider

"""Unit tests for MCP client."""


class TestMCPClient:
    """Test suite for MCPClient."""

    def test_init(self):
        """Test client initialization."""
        client = MCPClient(
            server_url="http://test.example.com/mcp",
            headers={"Authorization": "Bearer test"},
            timeout=30.0,
            sse_read_timeout=60.0,
        )

        assert client.server_url == "http://test.example.com/mcp"
        assert client.headers == {"Authorization": "Bearer test"}
        assert client.timeout == 30.0
        assert client.sse_read_timeout == 60.0
        assert client._session is None
        assert isinstance(client._exit_stack, ExitStack)
        assert client._initialized is False

    def test_init_defaults(self):
        """Test client initialization with defaults."""
        client = MCPClient(server_url="http://test.example.com")

        assert client.server_url == "http://test.example.com"
        assert client.headers == {}
        assert client.timeout is None
        assert client.sse_read_timeout is None

    def test_init_with_dynamic_request_headers(self):
        """Test client initialization with dynamic request headers."""
        from flask import Flask

        app = Flask("test")
        with app.test_request_context(headers={"X-Custom-Auth": "my-secret-token", "X-User-Id": "user123"}):
            client = MCPClient(
                server_url="http://test.example.com",
                headers={
                    "Authorization": "Bearer {{request.headers.X-Custom-Auth}}",
                    "X-Request-User": "{{request.header.X-User-Id}}",
                    "X-Static-Header": "static-val",
                },
            )

            assert client.headers == {
                "Authorization": "Bearer my-secret-token",
                "X-Request-User": "user123",
                "X-Static-Header": "static-val",
            }

    def test_init_with_dynamic_request_headers_missing(self):
        """Test client initialization with dynamic request headers that are missing."""
        from flask import Flask

        app = Flask("test")
        with app.test_request_context(headers={}):
            client = MCPClient(
                server_url="http://test.example.com",
                headers={
                    "Authorization": "Bearer {{request.headers.X-Custom-Auth}}",
                },
            )

            assert client.headers == {
                "Authorization": "Bearer ",
            }

    def test_init_with_dynamic_request_headers_no_context(self):
        """Test client initialization with dynamic request headers but no request context."""
        client = MCPClient(
            server_url="http://test.example.com",
            headers={
                "Authorization": "Bearer {{request.headers.X-Custom-Auth}}",
            },
        )

        assert client.headers == {
            "Authorization": "Bearer {{request.headers.X-Custom-Auth}}",
        }

    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_initialize_with_mcp_url(self, mock_client_session, mock_streamable_client):
        """Test initialization with MCP URL."""
        # Setup mocks
        mock_read_stream = Mock()
        mock_write_stream = Mock()
        mock_client_context = Mock()
        mock_streamable_client.return_value.__enter__.return_value = (
            mock_read_stream,
            mock_write_stream,
            mock_client_context,
        )

        mock_session = Mock()
        mock_client_session.return_value.__enter__.return_value = mock_session

        client = MCPClient(server_url="http://test.example.com/mcp")
        client._initialize()

        # Verify streamable client was called
        mock_streamable_client.assert_called_once_with(
            url="http://test.example.com/mcp",
            headers={},
            timeout=None,
            sse_read_timeout=None,
        )

        # Verify session was created
        mock_client_session.assert_called_once_with(mock_read_stream, mock_write_stream)
        mock_session.initialize.assert_called_once()
        assert client._session == mock_session

    @patch("core.mcp.mcp_client.sse_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_initialize_with_sse_url(self, mock_client_session, mock_sse_client):
        """Test initialization with SSE URL."""
        # Setup mocks
        mock_read_stream = Mock()
        mock_write_stream = Mock()
        mock_sse_client.return_value.__enter__.return_value = (mock_read_stream, mock_write_stream)

        mock_session = Mock()
        mock_client_session.return_value.__enter__.return_value = mock_session

        client = MCPClient(server_url="http://test.example.com/sse")
        client._initialize()

        # Verify SSE client was called
        mock_sse_client.assert_called_once_with(
            url="http://test.example.com/sse",
            headers={},
            timeout=None,
            sse_read_timeout=None,
        )

        # Verify session was created
        mock_client_session.assert_called_once_with(mock_read_stream, mock_write_stream)
        mock_session.initialize.assert_called_once()
        assert client._session == mock_session

    @patch("core.mcp.mcp_client.sse_client")
    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_initialize_with_unknown_method_fallback_to_sse(
        self, mock_client_session, mock_streamable_client, mock_sse_client
    ):
        """Test initialization with unknown method falls back to SSE."""
        # Setup mocks
        mock_read_stream = Mock()
        mock_write_stream = Mock()
        mock_sse_client.return_value.__enter__.return_value = (mock_read_stream, mock_write_stream)

        mock_session = Mock()
        mock_client_session.return_value.__enter__.return_value = mock_session

        client = MCPClient(server_url="http://test.example.com/unknown")
        client._initialize()

        # Verify SSE client was tried
        mock_sse_client.assert_called_once()
        mock_streamable_client.assert_not_called()

        # Verify session was created
        assert client._session == mock_session

    @patch("core.mcp.mcp_client.sse_client")
    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_initialize_fallback_from_sse_to_mcp(self, mock_client_session, mock_streamable_client, mock_sse_client):
        """Test initialization falls back from SSE to MCP on connection error."""
        # Setup SSE to fail
        mock_sse_client.side_effect = MCPConnectionError("SSE connection failed")

        # Setup MCP to succeed
        mock_read_stream = Mock()
        mock_write_stream = Mock()
        mock_client_context = Mock()
        mock_streamable_client.return_value.__enter__.return_value = (
            mock_read_stream,
            mock_write_stream,
            mock_client_context,
        )

        mock_session = Mock()
        mock_client_session.return_value.__enter__.return_value = mock_session

        client = MCPClient(server_url="http://test.example.com/unknown")
        client._initialize()

        # Verify both were tried
        mock_sse_client.assert_called_once()
        mock_streamable_client.assert_called_once()

        # Verify session was created with MCP
        assert client._session == mock_session

    @patch("core.mcp.mcp_client.sse_client")
    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_initialize_fallback_closes_partial_sse_connection(
        self, mock_client_session, mock_streamable_client, mock_sse_client
    ):
        """A failed SSE handshake is closed before streamable HTTP fallback starts."""
        events: list[str] = []

        sse_context = MagicMock()
        sse_context.__enter__.return_value = (Mock(), Mock())
        sse_context.__exit__.side_effect = lambda *_args: events.append("sse_closed")
        mock_sse_client.return_value = sse_context

        mcp_context = MagicMock()
        mcp_context.__enter__.side_effect = lambda *_args: events.append("mcp_opened") or (Mock(), Mock(), Mock())
        mock_streamable_client.return_value = mcp_context

        failed_session_context = MagicMock()
        failed_session = Mock()
        failed_session.initialize.side_effect = MCPConnectionError("SSE handshake failed")
        failed_session_context.__enter__.return_value = failed_session
        failed_session_context.__exit__.side_effect = lambda *_args: events.append("session_closed")

        live_session_context = MagicMock()
        live_session = Mock()
        live_session_context.__enter__.return_value = live_session
        mock_client_session.side_effect = [failed_session_context, live_session_context]

        client = MCPClient(server_url="http://test.example.com/unknown")
        client._initialize()

        assert events[:3] == ["session_closed", "sse_closed", "mcp_opened"]
        failed_session_context.__exit__.assert_called_once()
        sse_context.__exit__.assert_called_once()
        assert client._session is live_session

    @patch("core.mcp.client.sse_client.ssrf_proxy_sse_connect")
    @patch("core.mcp.client.sse_client.create_ssrf_proxy_mcp_http_client")
    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_initialize_fallback_from_sse_transport_error_to_mcp(
        self, mock_client_session, mock_streamable_client, mock_http_client, mock_sse_connect
    ):
        """A transport failure on the SSE probe must still fall back to streamable HTTP.

        Uses the real sse_client so the exception translation between the two
        layers is exercised: an httpx error leaking out of sse_client skips the
        fallback entirely and reaches the console API as an opaque 500.
        """
        mock_sse_connect.side_effect = httpx.ConnectError("[Errno 111] Connection refused")

        mock_read_stream = Mock()
        mock_write_stream = Mock()
        mock_client_context = Mock()
        mock_streamable_client.return_value.__enter__.return_value = (
            mock_read_stream,
            mock_write_stream,
            mock_client_context,
        )

        mock_session = Mock()
        mock_client_session.return_value.__enter__.return_value = mock_session

        client = MCPClient(server_url="http://test.example.com/unknown")
        client._initialize()

        mock_streamable_client.assert_called_once()
        assert client._session == mock_session

    @patch("core.mcp.client.sse_client.ssrf_proxy_sse_connect")
    @patch("core.mcp.client.sse_client.create_ssrf_proxy_mcp_http_client")
    def test_initialize_sse_transport_error_raises_mcp_error(self, mock_http_client, mock_sse_connect):
        """When both transports fail the caller gets an MCPError, never a raw httpx error.

        The console MCP endpoints only translate MCPError/ValueError into a 4xx;
        anything else becomes `{"code": "unknown", "status": 500}`.
        """
        mock_sse_connect.side_effect = httpx.ConnectError("[Errno 111] Connection refused")

        client = MCPClient(server_url="http://test.example.com/sse")

        with pytest.raises(MCPConnectionError) as exc_info:
            client._initialize()

        assert "Connection refused" in str(exc_info.value)

    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_connect_server_mcp(self, mock_client_session, mock_streamable_client):
        """Test connect_server with MCP method."""
        # Setup mocks
        mock_read_stream = Mock()
        mock_write_stream = Mock()
        mock_client_context = Mock()
        mock_streamable_client.return_value.__enter__.return_value = (
            mock_read_stream,
            mock_write_stream,
            mock_client_context,
        )

        mock_session = Mock()
        mock_client_session.return_value.__enter__.return_value = mock_session

        client = MCPClient(server_url="http://test.example.com")
        client.connect_server(mock_streamable_client, "mcp")

        # Verify correct streams were passed
        mock_client_session.assert_called_once_with(mock_read_stream, mock_write_stream)
        mock_session.initialize.assert_called_once()

    @patch("core.mcp.mcp_client.sse_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_connect_server_sse(self, mock_client_session, mock_sse_client):
        """Test connect_server with SSE method."""
        # Setup mocks
        mock_read_stream = Mock()
        mock_write_stream = Mock()
        mock_sse_client.return_value.__enter__.return_value = (mock_read_stream, mock_write_stream)

        mock_session = Mock()
        mock_client_session.return_value.__enter__.return_value = mock_session

        client = MCPClient(server_url="http://test.example.com")
        client.connect_server(mock_sse_client, "sse")

        # Verify correct streams were passed
        mock_client_session.assert_called_once_with(mock_read_stream, mock_write_stream)
        mock_session.initialize.assert_called_once()

    def test_context_manager_enter(self):
        """Test context manager enter."""
        client = MCPClient(server_url="http://test.example.com")

        with patch.object(client, "_initialize") as mock_initialize:
            result = client.__enter__()

            assert result == client
            assert client._initialized is True
            mock_initialize.assert_called_once()

    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_enter_closes_partial_connection_on_initialize_failure(self, mock_client_session, mock_streamable_client):
        """Failed handshake in __enter__ closes entered transport and session contexts."""
        events: list[str] = []

        mcp_context = MagicMock()
        mcp_context.__enter__.return_value = (Mock(), Mock(), Mock())
        mcp_context.__exit__.side_effect = lambda *_args: events.append("mcp_closed")
        mock_streamable_client.return_value = mcp_context

        session_context = MagicMock()
        session = Mock()
        session.initialize.side_effect = MCPAuthError("401 Unauthorized")
        session_context.__enter__.return_value = session
        session_context.__exit__.side_effect = lambda *_args: events.append("session_closed")
        mock_client_session.return_value = session_context

        client = MCPClient(server_url="http://test.example.com/mcp")
        with pytest.raises(MCPAuthError, match="401 Unauthorized"):
            with client:
                pass

        assert events == ["session_closed", "mcp_closed"]
        session_context.__exit__.assert_called_once()
        mcp_context.__exit__.assert_called_once()
        assert client._session is None
        assert client._initialized is False

    @patch("core.mcp.mcp_client.sse_client")
    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_enter_closes_both_transports_when_fallback_fails(
        self, mock_client_session, mock_streamable_client, mock_sse_client
    ):
        """When both SSE and streamable HTTP handshakes fail, neither transport leaks."""
        events: list[str] = []

        sse_context = MagicMock()
        sse_context.__enter__.return_value = (Mock(), Mock())
        sse_context.__exit__.side_effect = lambda *_args: events.append("sse_closed")
        mock_sse_client.return_value = sse_context

        mcp_context = MagicMock()
        mcp_context.__enter__.side_effect = lambda *_args: events.append("mcp_opened") or (Mock(), Mock(), Mock())
        mcp_context.__exit__.side_effect = lambda *_args: events.append("mcp_closed")
        mock_streamable_client.return_value = mcp_context

        sse_session_context = MagicMock()
        sse_session = Mock()
        sse_session.initialize.side_effect = MCPConnectionError("SSE handshake failed")
        sse_session_context.__enter__.return_value = sse_session
        sse_session_context.__exit__.side_effect = lambda *_args: events.append("sse_session_closed")

        mcp_session_context = MagicMock()
        mcp_session = Mock()
        mcp_session.initialize.side_effect = MCPConnectionError("MCP handshake failed")
        mcp_session_context.__enter__.return_value = mcp_session
        mcp_session_context.__exit__.side_effect = lambda *_args: events.append("mcp_session_closed")

        mock_client_session.side_effect = [sse_session_context, mcp_session_context]

        client = MCPClient(server_url="http://test.example.com/unknown")
        with pytest.raises(MCPConnectionError, match="MCP handshake failed"):
            with client:
                pass

        assert events == [
            "sse_session_closed",
            "sse_closed",
            "mcp_opened",
            "mcp_session_closed",
            "mcp_closed",
        ]
        assert client._session is None
        assert client._initialized is False

    def test_context_manager_exit(self):
        """Test context manager exit."""
        client = MCPClient(server_url="http://test.example.com")

        with patch.object(client, "cleanup") as mock_cleanup:
            exc_type: type[BaseException] | None = None
            exc_val: BaseException | None = None
            exc_tb: TracebackType | None = None
            client.__exit__(exc_type, exc_val, exc_tb)

            mock_cleanup.assert_called_once()

    def test_list_tools_not_initialized(self):
        """Test list_tools when session not initialized."""
        client = MCPClient(server_url="http://test.example.com")

        with pytest.raises(ValueError, match="Session not initialized\\.") as exc_info:
            client.list_tools()

        assert "Session not initialized" in str(exc_info.value)

    def test_list_tools_success(self):
        """Test successful list_tools call."""
        client = MCPClient(server_url="http://test.example.com")

        # Setup mock session
        mock_session = Mock()
        expected_tools = [
            Tool(
                name="test-tool",
                description="A test tool",
                inputSchema={"type": "object", "properties": {}},
                annotations=ToolAnnotations(title="Test Tool"),
            )
        ]
        mock_session.list_tools.return_value = ListToolsResult(tools=expected_tools)
        client._session = mock_session

        result = client.list_tools()

        assert result == expected_tools
        mock_session.list_tools.assert_called_once()

    def test_invoke_tool_not_initialized(self):
        """Test invoke_tool when session not initialized."""
        client = MCPClient(server_url="http://test.example.com")

        with pytest.raises(ValueError, match="Session not initialized\\.") as exc_info:
            client.invoke_tool("test-tool", {"arg": "value"})

        assert "Session not initialized" in str(exc_info.value)

    def test_invoke_tool_success(self):
        """Test successful invoke_tool call."""
        client = MCPClient(server_url="http://test.example.com")

        # Setup mock session
        mock_session = Mock()
        expected_result = CallToolResult(
            content=[TextContent(type="text", text="Tool executed successfully")],
            isError=False,
        )
        mock_session.call_tool.return_value = expected_result
        client._session = mock_session

        result = client.invoke_tool("test-tool", {"arg": "value"})

        assert result == expected_result
        mock_session.call_tool.assert_called_once_with("test-tool", {"arg": "value"})

    def test_cleanup(self):
        """Test cleanup method."""
        client = MCPClient(server_url="http://test.example.com")
        cleaned = []
        client._exit_stack.callback(cleaned.append, "closed")
        client._session = Mock()
        client._initialized = True

        client.cleanup()

        assert cleaned == ["closed"]
        assert client._session is None
        assert client._initialized is False

    def test_cleanup_with_error(self):
        """Test cleanup method with error."""
        client = MCPClient(server_url="http://test.example.com")

        def fail_cleanup():
            raise RuntimeError("Cleanup error")

        client._exit_stack.callback(fail_cleanup)
        client._session = Mock()
        client._initialized = True

        with pytest.raises(ValueError, match="Error during cleanup: Cleanup error") as exc_info:
            client.cleanup()

        assert "Error during cleanup: Cleanup error" in str(exc_info.value)
        assert client._session is None
        assert client._initialized is False

    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    def test_full_context_manager_flow(self, mock_client_session, mock_streamable_client):
        """Test full context manager flow."""
        # Setup mocks
        mock_read_stream = Mock()
        mock_write_stream = Mock()
        mock_client_context = Mock()
        mock_streamable_client.return_value.__enter__.return_value = (
            mock_read_stream,
            mock_write_stream,
            mock_client_context,
        )

        mock_session = Mock()
        mock_client_session.return_value.__enter__.return_value = mock_session

        expected_tools = [Tool(name="test-tool", description="Test", inputSchema={})]
        mock_session.list_tools.return_value = ListToolsResult(tools=expected_tools)

        with MCPClient(server_url="http://test.example.com/mcp") as client:
            assert client._initialized is True
            assert client._session == mock_session

            # Test tool operations
            tools = client.list_tools()
            assert tools == expected_tools

        # After exit, should be cleaned up
        assert client._initialized is False
        assert client._session is None

    def test_headers_passed_to_clients(self):
        """Test that headers are properly passed to underlying clients."""
        custom_headers = {
            "Authorization": "Bearer test-token",
            "X-Custom-Header": "test-value",
        }

        with patch("core.mcp.mcp_client.streamablehttp_client") as mock_streamable_client:
            with patch("core.mcp.mcp_client.ClientSession") as mock_client_session:
                # Setup mocks
                mock_read_stream = Mock()
                mock_write_stream = Mock()
                mock_client_context = Mock()
                mock_streamable_client.return_value.__enter__.return_value = (
                    mock_read_stream,
                    mock_write_stream,
                    mock_client_context,
                )

                mock_session = Mock()
                mock_client_session.return_value.__enter__.return_value = mock_session

                client = MCPClient(
                    server_url="http://test.example.com/mcp",
                    headers=custom_headers,
                    timeout=30.0,
                    sse_read_timeout=60.0,
                )
                client._initialize()

                # Verify headers were passed
                mock_streamable_client.assert_called_once_with(
                    url="http://test.example.com/mcp",
                    headers=custom_headers,
                    timeout=30.0,
                    sse_read_timeout=60.0,
                )


class TestMCPClientWithAuthRetry:
    """Test suite for MCPClientWithAuthRetry."""

    @pytest.fixture
    def provider(self, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.setattr(MCPProviderEntity, "_decrypt_dict", lambda _self, data: data.copy())
        return make_provider(
            credentials={
                "access_token": "new-token",
                "token_type": "Bearer",
                "expires_in": 3600,
                "refresh_token": "refresh-token",
            }
        )

    @pytest.fixture
    def auth_client(self, provider):
        client = MCPClientWithAuthRetry(
            server_url="http://test.example.com",
            headers={"Authorization": "Bearer old-token"},
            provider_entity=provider,
            authorization_code="test-code",
        )
        return client

    def test_init(self, provider):
        """Test initialization."""
        client = MCPClientWithAuthRetry(
            server_url="http://test.example.com",
            headers={"Authorization": "Bearer test"},
            timeout=30.0,
            provider_entity=provider,
            authorization_code="initial-code",
        )

        assert client.server_url == "http://test.example.com"
        assert client.headers == {"Authorization": "Bearer test"}
        assert client.timeout == 30.0
        assert client.provider_entity == provider
        assert client.authorization_code == "initial-code"
        assert client._has_retried is False

    @patch("services.tools.mcp_tools_manage_service.MCPToolManageService")
    def test_handle_auth_error_success(
        self,
        mock_service_class,
        auth_client,
        provider,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
    ):
        monkeypatch.setattr("core.mcp.auth_client.db", SimpleNamespace(engine=sqlite_engine))

        mock_service = mock_service_class.return_value
        new_provider = make_provider(
            credentials={
                "access_token": "new-access-token",
                "token_type": "Bearer",
                "expires_in": 3600,
                "refresh_token": "new-refresh-token",
            }
        )
        mock_service.get_provider_entity_by_server_identifier.return_value = new_provider

        # MCPAuthError parses resource_metadata and scope from www_authenticate_header
        www_auth = 'Bearer resource_metadata="http://meta", scope="read"'
        error = MCPAuthError("Auth failed", www_authenticate_header=www_auth)

        auth_client._handle_auth_error(error)

        service_session = mock_service_class.call_args.kwargs["session"]
        assert isinstance(service_session, Session)
        assert service_session.in_transaction() is False

        # Verify service calls - error.resource_metadata_url and error.scope_hint are parsed from header
        mock_service.auth_with_actions.assert_called_once_with(
            provider,
            "test-code",
            resource_metadata_url="http://meta",
            scope_hint="read",
        )
        mock_service.get_provider_entity_by_server_identifier.assert_called_once_with(
            server_identifier=provider.server_identifier, tenant_id=provider.tenant_id
        )

        # Verify client updates
        assert auth_client.headers["Authorization"] == "Bearer new-access-token"
        assert auth_client.authorization_code is None
        assert auth_client._has_retried is True
        assert auth_client.provider_entity == new_provider

    def test_handle_auth_error_no_provider(self, auth_client):
        """Test auth error handling when no provider entity is set."""
        auth_client.provider_entity = None
        error = MCPAuthError("Auth failed")

        with pytest.raises(MCPAuthError) as exc_info:
            auth_client._handle_auth_error(error)

        assert exc_info.value == error

    def test_handle_auth_error_already_retried(self, auth_client):
        """Test auth error handling when already retried."""
        auth_client._has_retried = True
        error = MCPAuthError("Auth failed")

        with pytest.raises(MCPAuthError) as exc_info:
            auth_client._handle_auth_error(error)

        assert exc_info.value == error

    @patch("services.tools.mcp_tools_manage_service.MCPToolManageService")
    def test_handle_auth_error_no_token(
        self,
        mock_service_class,
        auth_client,
        provider,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
    ):
        """Test auth error handling when no token is received."""
        monkeypatch.setattr("core.mcp.auth_client.db", SimpleNamespace(engine=sqlite_engine))
        mock_service = mock_service_class.return_value

        new_provider = make_provider(credentials={})
        mock_service.get_provider_entity_by_server_identifier.return_value = new_provider

        error = MCPAuthError("Auth failed")

        with pytest.raises(MCPAuthError) as exc_info:
            auth_client._handle_auth_error(error)

        assert "Authentication failed - no token received" in str(exc_info.value)

    @patch("services.tools.mcp_tools_manage_service.MCPToolManageService")
    def test_handle_auth_error_generic_exception(
        self,
        mock_service_class,
        auth_client,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
    ):
        """Test auth error handling when a generic exception occurs."""
        monkeypatch.setattr("core.mcp.auth_client.db", SimpleNamespace(engine=sqlite_engine))
        service = mock_service_class.return_value

        def fail_statement(*_args, **_kwargs):
            raise RuntimeError("DB error")

        def execute_statement(*_args, **_kwargs):
            service_session = mock_service_class.call_args.kwargs["session"]
            service_session.execute(text("SELECT 1"))

        service.auth_with_actions.side_effect = execute_statement
        event.listen(sqlite_engine, "before_cursor_execute", fail_statement)

        error = MCPAuthError("Auth failed")

        try:
            with pytest.raises(MCPAuthError) as exc_info:
                auth_client._handle_auth_error(error)
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", fail_statement)

        assert "Authentication retry failed: DB error" in str(exc_info.value)

    @patch("services.tools.mcp_tools_manage_service.MCPToolManageService")
    def test_handle_auth_error_mcp_auth_error_propagation(
        self,
        mock_service_class,
        auth_client,
        monkeypatch: pytest.MonkeyPatch,
        sqlite_engine: Engine,
    ):
        """Test that MCPAuthError during refresh is propagated as is."""
        monkeypatch.setattr("core.mcp.auth_client.db", SimpleNamespace(engine=sqlite_engine))
        mock_service = mock_service_class.return_value
        mock_service.auth_with_actions.side_effect = MCPAuthError("Refresh failed")

        error = MCPAuthError("Initial auth failed")

        with pytest.raises(MCPAuthError) as exc_info:
            auth_client._handle_auth_error(error)

        assert "Refresh failed" in str(exc_info.value)

    def test_execute_with_retry_success_first_try(self, auth_client):
        """Test execution success on first try."""
        mock_func = MagicMock(return_value="success")

        result = auth_client._execute_with_retry(mock_func, "arg1", kwarg1="val1")

        assert result == "success"
        mock_func.assert_called_once_with("arg1", kwarg1="val1")
        assert auth_client._has_retried is False

    @patch.object(MCPClientWithAuthRetry, "_handle_auth_error")
    @patch.object(MCPClientWithAuthRetry, "_initialize")
    def test_execute_with_retry_success_on_retry_initialized(self, mock_initialize, mock_handle_auth, auth_client):
        """Test execution success on retry after auth error when client was already initialized."""
        mock_func = MagicMock()
        mock_func.side_effect = [MCPAuthError("Auth failed"), "success"]

        auth_client._initialized = True
        auth_client._exit_stack = MagicMock()

        result = auth_client._execute_with_retry(mock_func, "arg")

        assert result == "success"
        assert mock_func.call_count == 2
        mock_handle_auth.assert_called_once()
        mock_initialize.assert_called_once()
        auth_client._exit_stack.close.assert_called_once()
        assert auth_client._has_retried is False

    @patch.object(MCPClientWithAuthRetry, "_handle_auth_error")
    @patch.object(MCPClientWithAuthRetry, "_initialize")
    def test_execute_with_retry_success_on_retry_not_initialized(self, mock_initialize, mock_handle_auth, auth_client):
        """Test retry when client was NOT initialized (skips cleanup/re-init)."""
        mock_func = MagicMock()
        mock_func.side_effect = [MCPAuthError("Auth failed"), "result"]

        auth_client._initialized = False

        result = auth_client._execute_with_retry(mock_func, "arg")

        assert result == "result"
        assert mock_func.call_count == 2
        mock_handle_auth.assert_called_once()
        mock_initialize.assert_not_called()
        assert auth_client._has_retried is False

    @patch.object(MCPClientWithAuthRetry, "_handle_auth_error")
    def test_execute_with_retry_failure_on_retry(self, mock_handle_auth, auth_client):
        """Test execution failure even after retry."""
        mock_func = MagicMock()
        mock_func.side_effect = [MCPAuthError("First fail"), MCPAuthError("Second fail")]

        with pytest.raises(MCPAuthError) as exc_info:
            auth_client._execute_with_retry(mock_func, "arg")

        assert "Second fail" in str(exc_info.value)
        assert mock_func.call_count == 2
        mock_handle_auth.assert_called_once()
        assert auth_client._has_retried is False

    @patch.object(MCPClientWithAuthRetry, "_execute_with_retry")
    def test_auth_client_context_manager_enter(self, mock_execute_retry, auth_client):
        """Test context manager __enter__."""
        auth_client.__enter__()

        mock_execute_retry.assert_called_once()
        func = mock_execute_retry.call_args[0][0]

        with patch("core.mcp.mcp_client.MCPClient.__enter__") as mock_base_enter:
            result = func()
            assert result == auth_client
            mock_base_enter.assert_called_once()

    @patch.object(MCPClientWithAuthRetry, "_execute_with_retry")
    def test_auth_client_list_tools(self, mock_execute_retry, auth_client):
        """Test list_tools with retry."""
        auth_client.list_tools()

        mock_execute_retry.assert_called_once()
        assert mock_execute_retry.call_args[0][0].__name__ == "list_tools"

    @patch.object(MCPClientWithAuthRetry, "_execute_with_retry")
    def test_auth_client_invoke_tool(self, mock_execute_retry, auth_client):
        """Test invoke_tool with retry."""
        auth_client.invoke_tool("test-tool", {"arg": "val"})

        mock_execute_retry.assert_called_once()
        assert mock_execute_retry.call_args[0][0].__name__ == "invoke_tool"
        assert mock_execute_retry.call_args[0][1] == "test-tool"
        assert mock_execute_retry.call_args[0][2] == {"arg": "val"}

    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    @patch.object(MCPClientWithAuthRetry, "_handle_auth_error")
    def test_enter_closes_failed_connection_before_auth_retry(
        self, mock_handle_auth, mock_client_session, mock_streamable_client, provider
    ):
        """An auth failure during __enter__ closes the failed transport before retrying."""
        events: list[str] = []

        first_transport = MagicMock()
        first_transport.__enter__.return_value = (Mock(), Mock(), Mock())
        first_transport.__exit__.side_effect = lambda *_args: events.append("first_transport_closed")

        second_transport = MagicMock()
        second_transport.__enter__.side_effect = lambda *_args: (
            events.append("second_transport_opened") or (Mock(), Mock(), Mock())
        )
        second_transport.__exit__.side_effect = lambda *_args: events.append("second_transport_closed")
        mock_streamable_client.side_effect = [first_transport, second_transport]

        first_session_context = MagicMock()
        first_session = Mock()
        first_session.initialize.side_effect = MCPAuthError("401 Unauthorized")
        first_session_context.__enter__.return_value = first_session
        first_session_context.__exit__.side_effect = lambda *_args: events.append("first_session_closed")

        second_session_context = MagicMock()
        second_session = Mock()
        second_session_context.__enter__.return_value = second_session
        second_session_context.__exit__.side_effect = lambda *_args: events.append("second_session_closed")
        mock_client_session.side_effect = [first_session_context, second_session_context]

        mock_handle_auth.side_effect = lambda _err: events.append("auth_refreshed")

        auth_client = MCPClientWithAuthRetry(
            server_url="http://test.example.com/mcp",
            provider_entity=provider,
            authorization_code="test-code",
        )
        with auth_client as entered:
            assert entered is auth_client
            assert auth_client._session is second_session
            assert events == [
                "first_session_closed",
                "first_transport_closed",
                "auth_refreshed",
                "second_transport_opened",
            ]

        assert events == [
            "first_session_closed",
            "first_transport_closed",
            "auth_refreshed",
            "second_transport_opened",
            "second_session_closed",
            "second_transport_closed",
        ]

    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    @patch.object(MCPClientWithAuthRetry, "_handle_auth_error")
    def test_enter_closes_failed_connection_when_auth_refresh_fails(
        self, mock_handle_auth, mock_client_session, mock_streamable_client, provider
    ):
        """If OAuth refresh fails after an initial 401, the partial connection is closed and the error propagates."""
        events: list[str] = []

        first_transport = MagicMock()
        first_transport.__enter__.return_value = (Mock(), Mock(), Mock())
        first_transport.__exit__.side_effect = lambda *_args: events.append("first_transport_closed")
        mock_streamable_client.return_value = first_transport

        first_session_context = MagicMock()
        first_session = Mock()
        first_session.initialize.side_effect = MCPAuthError("401 Unauthorized")
        first_session_context.__enter__.return_value = first_session
        first_session_context.__exit__.side_effect = lambda *_args: events.append("first_session_closed")
        mock_client_session.return_value = first_session_context

        mock_handle_auth.side_effect = MCPAuthError("Refresh failed")

        auth_client = MCPClientWithAuthRetry(
            server_url="http://test.example.com/mcp",
            provider_entity=provider,
            authorization_code="test-code",
        )
        with pytest.raises(MCPAuthError, match="Refresh failed"):
            with auth_client:
                pass

        assert events == ["first_session_closed", "first_transport_closed"]
        assert auth_client._session is None
        assert auth_client._initialized is False

    @patch("core.mcp.mcp_client.streamablehttp_client")
    @patch("core.mcp.mcp_client.ClientSession")
    @patch.object(MCPClientWithAuthRetry, "_handle_auth_error")
    def test_enter_closes_both_connections_when_retry_handshake_fails(
        self, mock_handle_auth, mock_client_session, mock_streamable_client, provider
    ):
        """If OAuth refresh succeeds but the second handshake fails, both connections are closed."""
        events: list[str] = []

        first_transport = MagicMock()
        first_transport.__enter__.return_value = (Mock(), Mock(), Mock())
        first_transport.__exit__.side_effect = lambda *_args: events.append("first_transport_closed")

        second_transport = MagicMock()
        second_transport.__enter__.side_effect = lambda *_args: (
            events.append("second_transport_opened") or (Mock(), Mock(), Mock())
        )
        second_transport.__exit__.side_effect = lambda *_args: events.append("second_transport_closed")
        mock_streamable_client.side_effect = [first_transport, second_transport]

        first_session_context = MagicMock()
        first_session = Mock()
        first_session.initialize.side_effect = MCPAuthError("401 Unauthorized")
        first_session_context.__enter__.return_value = first_session
        first_session_context.__exit__.side_effect = lambda *_args: events.append("first_session_closed")

        second_session_context = MagicMock()
        second_session = Mock()
        second_session.initialize.side_effect = MCPConnectionError("Second handshake failed")
        second_session_context.__enter__.return_value = second_session
        second_session_context.__exit__.side_effect = lambda *_args: events.append("second_session_closed")
        mock_client_session.side_effect = [first_session_context, second_session_context]

        mock_handle_auth.side_effect = lambda _err: events.append("auth_refreshed")

        auth_client = MCPClientWithAuthRetry(
            server_url="http://test.example.com/mcp",
            provider_entity=provider,
            authorization_code="test-code",
        )
        with pytest.raises(MCPConnectionError, match="Second handshake failed"):
            with auth_client:
                pass

        assert events == [
            "first_session_closed",
            "first_transport_closed",
            "auth_refreshed",
            "second_transport_opened",
            "second_session_closed",
            "second_transport_closed",
        ]
        assert auth_client._session is None
        assert auth_client._initialized is False


"""Offline pagination regressions using the real client and in-memory JSON-RPC."""


def tool(name: str) -> Tool:
    return Tool(name=name, description=name, inputSchema={"type": "object", "properties": {}})


@contextmanager
def client_for_pages(
    pages: Mapping[str | None, ListToolsResult | ErrorData], client: MCPClient | None = None
) -> Generator[tuple[MCPClient, list[ListToolsRequest]]]:
    incoming: Queue[SessionMessage | Exception | None] = Queue()
    outgoing: Queue[SessionMessage | None] = Queue()
    requests: list[ListToolsRequest] = []
    errors: list[Exception] = []

    def serve_pages() -> None:
        while (message := outgoing.get()) is not None:
            request = message.message.root
            assert isinstance(request, JSONRPCRequest)
            try:
                payload = ListToolsRequest.model_validate({"method": request.method, "params": request.params})
                requests.append(payload)
                cursor = payload.params.cursor if payload.params is not None else None
                page = pages[cursor]
                response: JSONRPCResponse | JSONRPCError
                if isinstance(page, ErrorData):
                    response = JSONRPCError(jsonrpc="2.0", id=request.id, error=page)
                else:
                    response = JSONRPCResponse(
                        jsonrpc="2.0",
                        id=request.id,
                        result=page.model_dump(mode="json", by_alias=True, exclude_none=True),
                    )
            except Exception as error:
                errors.append(error)
                response = JSONRPCError(
                    jsonrpc="2.0", id=request.id, error=ErrorData(code=500, message="Unexpected pagination request")
                )
            incoming.put(SessionMessage(message=JSONRPCMessage(response)))

    thread = Thread(target=serve_pages, daemon=True)
    thread.start()
    client = client if client is not None else MCPClient("http://127.0.0.1:1/mcp")
    try:
        with client._exit_stack:
            client._session = client._exit_stack.enter_context(
                ClientSession(incoming, outgoing, read_timeout_seconds=timedelta(seconds=2))
            )
            yield client, requests
    finally:
        outgoing.put(None)
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert not errors, errors


def test_single_page_control() -> None:
    with client_for_pages({None: ListToolsResult(tools=[tool("alpha")])}) as (client, requests):
        assert [x.name for x in client.list_tools()] == ["alpha"]
        assert len(requests) == 1


@pytest.mark.parametrize("first_page", [[tool("alpha")], []], ids=["populated-first-page", "empty-first-page"])
def test_all_pages_are_available(first_page: list[Tool]) -> None:
    cursor = "opaque:+/=?page2"
    with client_for_pages(
        {
            None: ListToolsResult(tools=first_page, nextCursor=cursor),
            cursor: ListToolsResult(tools=[tool("beta")]),
        }
    ) as (client, requests):
        expected = [t.name for t in first_page] + ["beta"]
        assert [x.name for x in client.list_tools()] == expected
        assert requests[1].params is not None
        assert requests[1].params.cursor == cursor


def test_no_session_control() -> None:
    with pytest.raises(ValueError, match="Session not initialized"):
        MCPClient("http://127.0.0.1:1/mcp").list_tools()


@pytest.mark.parametrize("cursors", [("opaque-A", "opaque-A"), ("opaque-A", "opaque-B", "opaque-A")])
def test_repeated_cursor_is_a_bounded_error(cursors: tuple[str, ...]) -> None:
    pages = {
        None if index == 0 else cursors[index - 1]: ListToolsResult(tools=[tool(f"page-{index}")], nextCursor=cursor)
        for index, cursor in enumerate(cursors)
    }
    with client_for_pages(pages) as (client, requests):
        with pytest.raises(MCPConnectionError, match="repeated pagination cursor"):
            client.list_tools()
        assert len(requests) == len(cursors)


def test_later_page_auth_error_restarts_clean_inventory(monkeypatch: pytest.MonkeyPatch) -> None:
    client = MCPClientWithAuthRetry("http://127.0.0.1:1/mcp")
    old_pages = {
        None: ListToolsResult(tools=[tool("stale-alpha")], nextCursor="opaque-old"),
        "opaque-old": ErrorData(code=401, message="controlled later-page authentication failure"),
    }
    new_pages = {
        None: ListToolsResult(tools=[tool("fresh-alpha")], nextCursor="opaque-new"),
        "opaque-new": ListToolsResult(tools=[tool("beta")]),
    }
    auth_errors: list[MCPAuthError] = []
    cleanup: list[str] = []
    reconnects: list[str] = []
    with (
        client_for_pages(old_pages, client) as (_, old_requests),
        client_for_pages(new_pages) as (
            reconnected_client,
            new_requests,
        ),
    ):
        old_session = client._session
        assert old_session is not None
        client._initialized = True
        client._exit_stack.callback(lambda: cleanup.append("closed"))

        def reconnect() -> None:
            reconnects.append("reconnected")
            client._session = reconnected_client._session

        # Patch only the OAuth exchange and transport reconnect, not session requests.
        monkeypatch.setattr(client, "_handle_auth_error", auth_errors.append)
        monkeypatch.setattr(client, "_initialize", reconnect)
        assert [t.name for t in client.list_tools()] == ["fresh-alpha", "beta"]
        assert [p.params.cursor if p.params is not None else None for p in old_requests] == [None, "opaque-old"]
        assert [p.params.cursor if p.params is not None else None for p in new_requests] == [None, "opaque-new"]
        assert len(auth_errors) == 1
        assert str(auth_errors[0]) == "controlled later-page authentication failure"
        assert cleanup == ["closed"]
        assert reconnects == ["reconnected"]
        assert old_session._receiver_future is not None
        assert old_session._receiver_future.done()
        assert client._has_retried is False


@pytest.mark.parametrize("page_sizes", [(10_000,), (9_999, 1)], ids=["single-page", "two-pages"])
def test_exact_tool_limit_on_terminal_page(page_sizes: tuple[int, ...]) -> None:
    pages: dict[str | None, ListToolsResult] = {}
    expected: list[str] = []
    for index, size in enumerate(page_sizes):
        names = [f"page-{index}-tool-{number}" for number in range(size)]
        expected.extend(names)
        cursor = None if index == 0 else f"page-{index}"
        next_cursor = f"page-{index + 1}" if index + 1 < len(page_sizes) else None
        pages[cursor] = ListToolsResult(tools=[tool(name) for name in names], nextCursor=next_cursor)
    with client_for_pages(pages) as (client, requests):
        assert [result.name for result in client.list_tools()] == expected
        assert len(requests) == len(page_sizes)


@pytest.mark.parametrize("next_cursor", [None, "more"])
@pytest.mark.parametrize("page_sizes", [(10_001,), (9_999, 2)], ids=["oversized-page", "accumulated-overflow"])
def test_tool_limit_overflow_never_returns_partial_inventory(
    page_sizes: tuple[int, ...], next_cursor: str | None
) -> None:
    pages: dict[str | None, ListToolsResult] = {}
    for index, size in enumerate(page_sizes):
        cursor = None if index == 0 else f"page-{index}"
        continuation = f"page-{index + 1}" if index + 1 < len(page_sizes) else next_cursor
        pages[cursor] = ListToolsResult(
            tools=[tool(f"page-{index}-tool-{number}") for number in range(size)], nextCursor=continuation
        )
    with client_for_pages(pages) as (client, requests):
        with pytest.raises(MCPConnectionError, match="10,000-tool discovery limit"):
            client.list_tools()
        assert len(requests) == len(page_sizes)


@pytest.mark.parametrize("next_cursor", ["more", ""])
@pytest.mark.parametrize("first_page_size", [10_000, 9_999], ids=["single-page", "two-pages"])
def test_exact_tool_limit_with_continuation_fails_without_fetching_again(
    first_page_size: int, next_cursor: str
) -> None:
    pages: dict[str | None, ListToolsResult] = {
        None: ListToolsResult(
            tools=[tool(f"tool-{number}") for number in range(first_page_size)],
            nextCursor=next_cursor if first_page_size == 10_000 else "last-tool",
        )
    }
    if first_page_size < 10_000:
        pages["last-tool"] = ListToolsResult(tools=[tool("tool-9999")], nextCursor=next_cursor)
    with client_for_pages(pages) as (client, requests):
        with pytest.raises(MCPConnectionError, match="10,000-tool discovery limit"):
            client.list_tools()
        assert len(requests) == (1 if first_page_size == 10_000 else 2)


@pytest.mark.parametrize("auth_retry", [False, True], ids=["base-client", "auth-retry-client"])
def test_empty_pages_exhaust_request_budget_without_extra_request_or_auth_retry(auth_retry: bool) -> None:
    client = MCPClientWithAuthRetry("http://127.0.0.1:1/mcp") if auth_retry else MCPClient("http://127.0.0.1:1/mcp")
    pages = {
        None if index == 0 else f"fresh-cursor-{index - 1}": ListToolsResult(
            tools=[], nextCursor=f"fresh-cursor-{index}"
        )
        for index in range(100)
    }
    with client_for_pages(pages, client) as (_, requests):
        with pytest.raises(MCPConnectionError, match="100-request discovery limit") as exc_info:
            client.list_tools()
        assert not isinstance(exc_info.value, MCPAuthError)
        assert len(requests) == 100


@pytest.mark.parametrize(
    "last_page_tools", [[], [tool("last-page-tool")]], ids=["empty-terminal", "populated-terminal"]
)
def test_terminal_page_on_last_allowed_request_succeeds(last_page_tools: list[Tool]) -> None:
    pages = {
        None if index == 0 else f"fresh-cursor-{index - 1}": ListToolsResult(
            tools=[], nextCursor=f"fresh-cursor-{index}"
        )
        for index in range(99)
    }
    pages["fresh-cursor-98"] = ListToolsResult(tools=last_page_tools)
    with client_for_pages(pages) as (client, requests):
        assert client.list_tools() == last_page_tools
        assert len(requests) == 100


@pytest.mark.parametrize("error_on_first_page", [True, False], ids=["first-page", "later-page"])
def test_session_error_propagates_unchanged(error_on_first_page: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    error = RuntimeError("controlled session error")
    calls: list[str | None] = []
    with client_for_pages({None: ListToolsResult(tools=[tool("alpha")], nextCursor="more")}) as (client, _):
        session = client._session
        assert session is not None
        list_tools = session.list_tools

        def fail_on_page(cursor: str | None = None) -> ListToolsResult:
            calls.append(cursor)
            if error_on_first_page or cursor is not None:
                raise error
            return list_tools(cursor=cursor)

        monkeypatch.setattr(session, "list_tools", fail_on_page)
        with pytest.raises(RuntimeError) as exc_info:
            client.list_tools()
        assert exc_info.value is error
        assert calls == ([None] if error_on_first_page else [None, "more"])


def test_empty_string_is_an_opaque_continuation_cursor() -> None:
    with client_for_pages(
        {
            None: ListToolsResult(tools=[tool("alpha")], nextCursor=""),
            "": ListToolsResult(tools=[tool("beta")]),
        }
    ) as (client, requests):
        assert [result.name for result in client.list_tools()] == ["alpha", "beta"]
        assert len(requests) == 2
        assert requests[1].params is not None
        assert requests[1].params.cursor == ""
