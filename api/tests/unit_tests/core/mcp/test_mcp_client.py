from collections.abc import Generator, Mapping
from contextlib import AbstractContextManager, ExitStack, contextmanager
from datetime import timedelta
from queue import Queue
from threading import Thread
from types import TracebackType
from typing import Self
from unittest.mock import MagicMock, Mock, patch

import httpx
import pytest
from sqlalchemy import event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from core.entities.mcp_provider import MCPProviderEntity
from core.mcp.auth_client import MCPClientWithAuthRetry
from core.mcp.error import MCPAuthError, MCPConnectionError
from core.mcp.mcp_client import MCPClient, MCPToolArguments, MCPTransportCall
from core.mcp.session.client_session import ClientSession
from core.mcp.types import (
    CallToolResult,
    ErrorData,
    Implementation,
    InitializeResult,
    JSONRPCError,
    JSONRPCMessage,
    JSONRPCRequest,
    JSONRPCResponse,
    ListToolsRequest,
    ListToolsResult,
    ServerCapabilities,
    SessionMessage,
    TextContent,
    Tool,
    ToolAnnotations,
)
from tests.helpers.unit.core.mcp.fixtures import make_provider

"""Unit tests for MCP client."""


class _FakeStreamsContext:
    """A transport context manager that records its entry and exit."""

    def __init__(
        self,
        streams: tuple[object, ...],
        events: list[str] | None = None,
        enter_event: str | None = None,
        exit_event: str | None = None,
    ) -> None:
        self._streams = streams
        self._events = events
        self._enter_event = enter_event
        self._exit_event = exit_event
        self.exited = False

    def __enter__(self) -> tuple[object, ...]:
        if self._events is not None and self._enter_event is not None:
            self._events.append(self._enter_event)
        return self._streams

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.exited = True
        if self._events is not None and self._exit_event is not None:
            self._events.append(self._exit_event)


class _FakeTransportFactory:
    """A scripted transport factory implementing the MCP transport boundary."""

    def __init__(
        self,
        streams: tuple[object, ...] = (),
        *,
        error: Exception | None = None,
        events: list[str] | None = None,
        enter_event: str | None = None,
        exit_event: str | None = None,
    ) -> None:
        self.calls: list[MCPTransportCall] = []
        self.contexts: list[_FakeStreamsContext] = []
        self._streams = streams
        self._error = error
        self._events = events
        self._enter_event = enter_event
        self._exit_event = exit_event

    def __call__(
        self,
        url: str,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        sse_read_timeout: float | None = None,
    ) -> AbstractContextManager[object]:
        self.calls.append({"url": url, "headers": headers, "timeout": timeout, "sse_read_timeout": sse_read_timeout})
        if self._error is not None:
            raise self._error
        context = _FakeStreamsContext(self._streams, self._events, self._enter_event, self._exit_event)
        self.contexts.append(context)
        return context


class _FakeSession:
    """A connected MCP session fake implementing the MCPClient session boundary."""

    def __init__(
        self,
        read_stream: Queue[object],
        write_stream: Queue[object],
        *,
        events: list[str] | None = None,
        init_error: Exception | None = None,
    ) -> None:
        self.read_stream = read_stream
        self.write_stream = write_stream
        self._events = events
        self._init_error = init_error
        self.initialize_calls = 0
        self.exit_count = 0
        self.tools: list[Tool] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.exit_count += 1
        if self._events is not None:
            self._events.append("session_closed")

    def initialize(self) -> InitializeResult:
        self.initialize_calls += 1
        if self._init_error is not None:
            raise self._init_error
        return InitializeResult(
            protocolVersion="2024-11-05",
            capabilities=ServerCapabilities(),
            serverInfo=Implementation(name="fake", version="1.0"),
        )

    def list_tools(self, cursor: str | None = None) -> ListToolsResult:
        return ListToolsResult(tools=self.tools)

    def call_tool(self, name: str, arguments: MCPToolArguments | None = None) -> CallToolResult:
        return CallToolResult(content=[])


class _FakeSessionFactory:
    """Creates scripted fake sessions and records the streams it receives."""

    def __init__(
        self,
        *,
        init_errors: list[Exception | None] | None = None,
        events: list[str] | None = None,
    ) -> None:
        self.calls: list[tuple[Queue[object], Queue[object]]] = []
        self.sessions: list[_FakeSession] = []
        self._init_errors = list(init_errors) if init_errors else []
        self._events = events

    def __call__(self, read_stream: Queue[object], write_stream: Queue[object]) -> _FakeSession:
        self.calls.append((read_stream, write_stream))
        init_error = self._init_errors.pop(0) if self._init_errors else None
        session = _FakeSession(read_stream, write_stream, events=self._events, init_error=init_error)
        self.sessions.append(session)
        return session


class TestMCPClient:
    """Test suite for MCPClient."""

    def test_init(self) -> None:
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
        assert not client._initialized

    def test_init_defaults(self) -> None:
        """Test client initialization with defaults."""
        client = MCPClient(server_url="http://test.example.com")

        assert client.server_url == "http://test.example.com"
        assert client.headers == {}
        assert client.timeout is None
        assert client.sse_read_timeout is None

    def test_init_with_dynamic_request_headers(self) -> None:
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

    def test_init_with_dynamic_request_headers_missing(self) -> None:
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

    def test_init_with_dynamic_request_headers_no_context(self) -> None:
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

    def test_initialize_with_mcp_url(self) -> None:
        """Test initialization with MCP URL."""
        read_stream = Mock()
        write_stream = Mock()
        transport = _FakeTransportFactory((read_stream, write_stream, Mock()))
        sessions = _FakeSessionFactory()

        client = MCPClient(
            server_url="http://test.example.com/mcp",
            streamable_transport=transport,
            session_factory=sessions,
        )
        client._initialize()

        assert transport.calls == [
            {"url": "http://test.example.com/mcp", "headers": {}, "timeout": None, "sse_read_timeout": None}
        ]
        assert sessions.calls == [(read_stream, write_stream)]
        assert sessions.sessions[0].initialize_calls == 1
        assert client._session is sessions.sessions[0]

    def test_initialize_with_sse_url(self) -> None:
        """Test initialization with SSE URL."""
        read_stream = Mock()
        write_stream = Mock()
        transport = _FakeTransportFactory((read_stream, write_stream))
        sessions = _FakeSessionFactory()

        client = MCPClient(server_url="http://test.example.com/sse", sse_transport=transport, session_factory=sessions)
        client._initialize()

        assert transport.calls == [
            {"url": "http://test.example.com/sse", "headers": {}, "timeout": None, "sse_read_timeout": None}
        ]
        assert sessions.calls == [(read_stream, write_stream)]
        assert sessions.sessions[0].initialize_calls == 1
        assert client._session is sessions.sessions[0]

    def test_initialize_with_unknown_method_fallback_to_sse(self) -> None:
        """Test initialization with unknown method falls back to SSE."""
        read_stream = Mock()
        write_stream = Mock()
        sse_transport = _FakeTransportFactory((read_stream, write_stream))
        streamable_transport = _FakeTransportFactory()
        sessions = _FakeSessionFactory()

        client = MCPClient(
            server_url="http://test.example.com/unknown",
            sse_transport=sse_transport,
            streamable_transport=streamable_transport,
            session_factory=sessions,
        )
        client._initialize()

        assert len(sse_transport.calls) == 1
        assert streamable_transport.calls == []
        assert client._session is sessions.sessions[0]

    def test_initialize_fallback_from_sse_to_mcp(self) -> None:
        """Test initialization falls back from SSE to MCP on connection error."""
        read_stream = Mock()
        write_stream = Mock()
        sse_transport = _FakeTransportFactory(error=MCPConnectionError("SSE connection failed"))
        streamable_transport = _FakeTransportFactory((read_stream, write_stream, Mock()))
        sessions = _FakeSessionFactory()

        client = MCPClient(
            server_url="http://test.example.com/unknown",
            sse_transport=sse_transport,
            streamable_transport=streamable_transport,
            session_factory=sessions,
        )
        client._initialize()

        assert len(sse_transport.calls) == 1
        assert len(streamable_transport.calls) == 1
        assert client._session is sessions.sessions[0]

    def test_initialize_fallback_closes_partial_sse_connection(self) -> None:
        """A failed SSE handshake is closed before streamable HTTP fallback starts."""
        events: list[str] = []
        sse_transport = _FakeTransportFactory((Mock(), Mock()), events=events, exit_event="sse_closed")
        streamable_transport = _FakeTransportFactory((Mock(), Mock(), Mock()), events=events, enter_event="mcp_opened")
        sessions = _FakeSessionFactory(init_errors=[MCPConnectionError("SSE handshake failed")], events=events)

        client = MCPClient(
            server_url="http://test.example.com/unknown",
            sse_transport=sse_transport,
            streamable_transport=streamable_transport,
            session_factory=sessions,
        )
        client._initialize()

        assert events[:3] == ["session_closed", "sse_closed", "mcp_opened"]
        assert sessions.sessions[0].exit_count == 1
        assert sse_transport.contexts[0].exited
        assert client._session is sessions.sessions[-1]

    @patch("core.mcp.client.sse_client.ssrf_proxy_sse_connect")
    @patch("core.mcp.client.sse_client.create_ssrf_proxy_mcp_http_client")
    def test_initialize_fallback_from_sse_transport_error_to_mcp(
        self,
        mock_http_client: MagicMock,
        mock_sse_connect: MagicMock,
    ) -> None:
        """A transport failure on the SSE probe must still fall back to streamable HTTP.

        Uses the real sse_client so the exception translation between the two
        layers is exercised: an httpx error leaking out of sse_client skips the
        fallback entirely and reaches the console API as an opaque 500.
        """
        mock_sse_connect.side_effect = httpx.ConnectError("[Errno 111] Connection refused")

        read_stream = Mock()
        write_stream = Mock()
        streamable_transport = _FakeTransportFactory((read_stream, write_stream, Mock()))
        sessions = _FakeSessionFactory()

        client = MCPClient(
            server_url="http://test.example.com/unknown",
            streamable_transport=streamable_transport,
            session_factory=sessions,
        )
        client._initialize()

        assert len(streamable_transport.calls) == 1
        assert client._session is sessions.sessions[-1]

    @patch("core.mcp.client.sse_client.ssrf_proxy_sse_connect")
    @patch("core.mcp.client.sse_client.create_ssrf_proxy_mcp_http_client")
    def test_initialize_sse_transport_error_raises_mcp_error(
        self, mock_http_client: MagicMock, mock_sse_connect: MagicMock
    ) -> None:
        """When both transports fail the caller gets an MCPError, never a raw httpx error.

        The console MCP endpoints only translate MCPError/ValueError into a 4xx;
        anything else becomes `{"code": "unknown", "status": 500}`.
        """
        mock_sse_connect.side_effect = httpx.ConnectError("[Errno 111] Connection refused")

        client = MCPClient(server_url="http://test.example.com/sse")

        with pytest.raises(MCPConnectionError) as exc_info:
            client._initialize()

        assert "Connection refused" in str(exc_info.value)

    def test_connect_server_mcp(self) -> None:
        """Test connect_server with MCP method."""
        read_stream = Mock()
        write_stream = Mock()
        transport = _FakeTransportFactory((read_stream, write_stream, Mock()))
        sessions = _FakeSessionFactory()
        client = MCPClient(server_url="http://test.example.com", session_factory=sessions)
        client.connect_server(transport, "mcp")

        assert sessions.calls == [(read_stream, write_stream)]
        assert sessions.sessions[0].initialize_calls == 1

    def test_connect_server_sse(self) -> None:
        """Test connect_server with SSE method."""
        read_stream = Mock()
        write_stream = Mock()
        transport = _FakeTransportFactory((read_stream, write_stream))
        sessions = _FakeSessionFactory()
        client = MCPClient(server_url="http://test.example.com", session_factory=sessions)
        client.connect_server(transport, "sse")

        assert sessions.calls == [(read_stream, write_stream)]
        assert sessions.sessions[0].initialize_calls == 1

    def test_context_manager_enter(self) -> None:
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

    def test_list_tools_not_initialized(self) -> None:
        """Test list_tools when session not initialized."""
        client = MCPClient(server_url="http://test.example.com")

        with pytest.raises(ValueError, match="Session not initialized\\.") as exc_info:
            client.list_tools()

        assert "Session not initialized" in str(exc_info.value)

    def test_list_tools_success(self) -> None:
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

    def test_invoke_tool_not_initialized(self) -> None:
        """Test invoke_tool when session not initialized."""
        client = MCPClient(server_url="http://test.example.com")

        with pytest.raises(ValueError, match="Session not initialized\\.") as exc_info:
            client.invoke_tool("test-tool", {"arg": "value"})

        assert "Session not initialized" in str(exc_info.value)

    def test_invoke_tool_success(self) -> None:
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

    def test_cleanup(self) -> None:
        """Test cleanup method."""
        client = MCPClient(server_url="http://test.example.com")
        cleaned = []
        client._exit_stack.callback(cleaned.append, "closed")
        client._session = Mock()
        client._initialized = True

        client.cleanup()

        assert cleaned == ["closed"]
        assert client._session is None
        assert not client._initialized

    def test_cleanup_with_error(self) -> None:
        """Test cleanup method with error."""
        client = MCPClient(server_url="http://test.example.com")

        def fail_cleanup() -> None:
            raise RuntimeError("Cleanup error")

        client._exit_stack.callback(fail_cleanup)
        client._session = Mock()
        client._initialized = True

        with pytest.raises(ValueError, match="Error during cleanup: Cleanup error") as exc_info:
            client.cleanup()

        assert "Error during cleanup: Cleanup error" in str(exc_info.value)
        assert client._session is None
        assert not client._initialized

    def test_full_context_manager_flow(self) -> None:
        """Test full context manager flow."""
        read_stream = Mock()
        write_stream = Mock()
        transport = _FakeTransportFactory((read_stream, write_stream, Mock()))
        sessions = _FakeSessionFactory()
        expected_tools = [Tool(name="test-tool", description="Test", inputSchema={})]

        with MCPClient(
            server_url="http://test.example.com/mcp",
            streamable_transport=transport,
            session_factory=sessions,
        ) as client:
            assert client._initialized is True
            assert client._session is sessions.sessions[0]

            client._session.tools = expected_tools
            tools = client.list_tools()
            assert tools == expected_tools

        # After exit, should be cleaned up
        assert not client._initialized
        assert client._session is None
        assert transport.contexts[0].exited
        assert sessions.sessions[0].exit_count == 1

    def test_headers_passed_to_clients(self) -> None:
        """Test that headers are properly passed to underlying clients."""
        custom_headers = {
            "Authorization": "Bearer test-token",
            "X-Custom-Header": "test-value",
        }
        transport = _FakeTransportFactory((Mock(), Mock(), Mock()))
        sessions = _FakeSessionFactory()

        client = MCPClient(
            server_url="http://test.example.com/mcp",
            headers=custom_headers,
            timeout=30.0,
            sse_read_timeout=60.0,
            streamable_transport=transport,
            session_factory=sessions,
        )
        client._initialize()

        assert transport.calls == [
            {
                "url": "http://test.example.com/mcp",
                "headers": custom_headers,
                "timeout": 30.0,
                "sse_read_timeout": 60.0,
            }
        ]


class TestMCPClientWithAuthRetry:
    """Test suite for MCPClientWithAuthRetry."""

    @pytest.fixture
    def provider(self, monkeypatch: pytest.MonkeyPatch) -> MCPProviderEntity:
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
    def auth_client(self, provider: MCPProviderEntity) -> MCPClientWithAuthRetry:
        client = MCPClientWithAuthRetry(
            server_url="http://test.example.com",
            headers={"Authorization": "Bearer old-token"},
            provider_entity=provider,
            authorization_code="test-code",
        )
        return client

    def test_init(self, provider: MCPProviderEntity) -> None:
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

    # spec: mcp-client/runtime-401-triggers-token-refresh-and-single-transparent-retry
    @patch("services.tools.mcp_tools_manage_service.MCPToolManageService")
    def test_handle_auth_error_success(
        self,
        mock_service_class: MagicMock,
        auth_client: MCPClientWithAuthRetry,
        provider: MCPProviderEntity,
        sqlite_engine: Engine,
    ) -> None:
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

    def test_handle_auth_error_no_provider(self, auth_client: MCPClientWithAuthRetry) -> None:
        """Test auth error handling when no provider entity is set."""
        auth_client.provider_entity = None
        error = MCPAuthError("Auth failed")

        with pytest.raises(MCPAuthError) as exc_info:
            auth_client._handle_auth_error(error)

        assert exc_info.value == error

    def test_handle_auth_error_already_retried(self, auth_client: MCPClientWithAuthRetry) -> None:
        """Test auth error handling when already retried."""
        auth_client._has_retried = True
        error = MCPAuthError("Auth failed")

        with pytest.raises(MCPAuthError) as exc_info:
            auth_client._handle_auth_error(error)

        assert exc_info.value == error

    @patch("services.tools.mcp_tools_manage_service.MCPToolManageService")
    def test_handle_auth_error_no_token(
        self,
        mock_service_class: MagicMock,
        auth_client: MCPClientWithAuthRetry,
        provider: MCPProviderEntity,
        sqlite_engine: Engine,
    ) -> None:
        """Test auth error handling when no token is received."""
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
        mock_service_class: MagicMock,
        auth_client: MCPClientWithAuthRetry,
        sqlite_engine: Engine,
    ) -> None:
        """Test auth error handling when a generic exception occurs."""
        service = mock_service_class.return_value

        def fail_statement(*_args, **_kwargs) -> None:
            raise RuntimeError("DB error")

        def execute_statement(*_args, **_kwargs) -> None:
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
        mock_service_class: MagicMock,
        auth_client: MCPClientWithAuthRetry,
        sqlite_engine: Engine,
    ) -> None:
        """Test that MCPAuthError during refresh is propagated as is."""
        mock_service = mock_service_class.return_value
        mock_service.auth_with_actions.side_effect = MCPAuthError("Refresh failed")

        error = MCPAuthError("Initial auth failed")

        with pytest.raises(MCPAuthError) as exc_info:
            auth_client._handle_auth_error(error)

        assert "Refresh failed" in str(exc_info.value)

    def test_execute_with_retry_success_first_try(self, auth_client: MCPClientWithAuthRetry) -> None:
        """Test execution success on first try."""
        mock_func = MagicMock(return_value="success")

        result = auth_client._execute_with_retry(mock_func, "arg1", kwarg1="val1")

        assert result == "success"
        mock_func.assert_called_once_with("arg1", kwarg1="val1")
        assert auth_client._has_retried is False

    # spec: mcp-client/runtime-401-triggers-token-refresh-and-single-transparent-retry
    @patch.object(MCPClientWithAuthRetry, "_handle_auth_error")
    @patch.object(MCPClientWithAuthRetry, "_initialize")
    def test_execute_with_retry_success_on_retry_initialized(
        self, mock_initialize: MagicMock, mock_handle_auth: MagicMock, auth_client: MCPClientWithAuthRetry
    ) -> None:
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
    def test_execute_with_retry_success_on_retry_not_initialized(
        self, mock_initialize: MagicMock, mock_handle_auth: MagicMock, auth_client: MCPClientWithAuthRetry
    ) -> None:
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
    def test_execute_with_retry_failure_on_retry(
        self, mock_handle_auth: MagicMock, auth_client: MCPClientWithAuthRetry
    ) -> None:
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
    def test_auth_client_context_manager_enter(
        self, mock_execute_retry: MagicMock, auth_client: MCPClientWithAuthRetry
    ) -> None:
        """Test context manager __enter__."""
        auth_client.__enter__()

        mock_execute_retry.assert_called_once()
        func = mock_execute_retry.call_args[0][0]

        with patch("core.mcp.mcp_client.MCPClient.__enter__") as mock_base_enter:
            result = func()
            assert result == auth_client
            mock_base_enter.assert_called_once()

    @patch.object(MCPClientWithAuthRetry, "_execute_with_retry")
    def test_auth_client_list_tools(self, mock_execute_retry: MagicMock, auth_client: MCPClientWithAuthRetry) -> None:
        """Test list_tools with retry."""
        auth_client.list_tools()

        mock_execute_retry.assert_called_once()
        assert mock_execute_retry.call_args[0][0].__name__ == "list_tools"

    @patch.object(MCPClientWithAuthRetry, "_execute_with_retry")
    def test_auth_client_invoke_tool(self, mock_execute_retry: MagicMock, auth_client: MCPClientWithAuthRetry) -> None:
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


# spec: mcp-client/paginated-tool-discovery-stops-on-cursor-loop-or-10-000-tool-limit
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
        assert isinstance(old_session, ClientSession)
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


# spec: mcp-client/paginated-tool-discovery-stops-on-cursor-loop-or-10-000-tool-limit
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


# spec: mcp-client/paginated-tool-discovery-stops-on-cursor-loop-or-10-000-tool-limit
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
