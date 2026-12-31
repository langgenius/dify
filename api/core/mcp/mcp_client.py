import logging
import re
from contextlib import AbstractContextManager, ExitStack
from queue import Queue
from types import TracebackType
from typing import Any, Protocol, Self, TypedDict
from urllib.parse import urlparse

from flask import has_request_context, request
from pydantic import JsonValue

from core.mcp.client.sse_client import sse_client
from core.mcp.client.streamable_client import streamablehttp_client
from core.mcp.error import MCPConnectionError
from core.mcp.session.client_session import ClientSession
from core.mcp.types import CallToolResult, InitializeResult, ListToolsResult, Tool

logger = logging.getLogger(__name__)

_MAX_DISCOVERED_TOOLS = 10_000
# Bound round trips independently of inventory size, including empty continuation pages.
_MAX_TOOL_DISCOVERY_REQUESTS = 100


type MCPToolArguments = dict[str, JsonValue]


class MCPTransportCall(TypedDict):
    """Keyword arguments the client passes when it opens an MCP transport."""

    url: str
    headers: dict[str, str] | None
    timeout: float | None
    sse_read_timeout: float | None


class _MCPSession(Protocol):
    """A connected MCP session: the subset of ClientSession that MCPClient drives."""

    def __enter__(self) -> Self: ...

    def __exit__(
        self, exc_type: type[BaseException] | None, exc_val: BaseException | None, exc_tb: TracebackType | None
    ) -> None: ...

    def initialize(self) -> InitializeResult: ...

    def list_tools(self, cursor: str | None = None) -> ListToolsResult: ...

    def call_tool(self, name: str, arguments: MCPToolArguments | None = None) -> CallToolResult: ...


class _MCPSessionFactory(Protocol):
    """Constructs a session over a connected pair of transport streams."""

    def __call__(self, read_stream: Queue[Any], write_stream: Queue[Any]) -> _MCPSession: ...


class _MCPTransportFactory(Protocol):
    """Opens a transport context manager from the MCP client connection settings."""

    def __call__(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: Any = None,
        sse_read_timeout: Any = None,
    ) -> AbstractContextManager[Any]: ...


class MCPClient:
    def __init__(
        self,
        server_url: str,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        sse_read_timeout: float | None = None,
        sse_transport: _MCPTransportFactory | None = None,
        streamable_transport: _MCPTransportFactory | None = None,
        session_factory: _MCPSessionFactory | None = None,
    ):
        self.server_url = server_url
        self.headers = headers.copy() if headers else {}
        self.timeout = timeout
        self.sse_read_timeout = sse_read_timeout
        self._sse_transport: _MCPTransportFactory = sse_transport or sse_client
        self._streamable_transport: _MCPTransportFactory = streamable_transport or streamablehttp_client
        self._session_factory: _MCPSessionFactory = session_factory or ClientSession

        # Substitute placeholders with incoming request headers if in a request context
        if has_request_context() and self.headers:
            pattern = re.compile(r"\{\{\s*request\.headers?\.(.+?)\s*\}\}", re.IGNORECASE)
            for key, value in list(self.headers.items()):
                if isinstance(value, str):

                    def replace_func(match):
                        header_name = match.group(1)
                        return request.headers.get(header_name, "")

                    self.headers[key] = pattern.sub(replace_func, value)

        # Initialize session and client objects
        self._session: _MCPSession | None = None
        self._exit_stack = ExitStack()
        self._initialized = False

    def _reset_exit_stack(self) -> None:
        """Close any entered transport/session contexts without masking the triggering error."""
        try:
            self._exit_stack.close()
        except Exception:
            logger.warning("Error closing partial MCP connection", exc_info=True)
        finally:
            self._exit_stack = ExitStack()
            self._session = None

    def __enter__(self):
        try:
            self._initialize()
            self._initialized = True
            return self
        except BaseException:
            self._reset_exit_stack()
            self._initialized = False
            raise

    def __exit__(self, exc_type: type | None, exc_value: BaseException | None, traceback: TracebackType | None):
        self.cleanup()

    def _initialize(
        self,
    ):
        """Initialize the client with fallback to SSE if streamable connection fails"""
        connection_methods: dict[str, _MCPTransportFactory] = {
            "mcp": self._streamable_transport,
            "sse": self._sse_transport,
        }

        parsed_url = urlparse(self.server_url)
        path = parsed_url.path or ""
        method_name = path.rstrip("/").split("/")[-1] if path else ""
        if method_name in connection_methods:
            client_factory = connection_methods[method_name]
            self.connect_server(client_factory, method_name)
        else:
            try:
                logger.debug("Not supported method %s found in URL path, trying default 'mcp' method.", method_name)
                self.connect_server(self._sse_transport, "sse")
            except (MCPConnectionError, ValueError):
                logger.debug("MCP connection failed with 'sse', falling back to 'mcp' method.")
                # The SSE transport and ClientSession can already be entered when
                # the handshake fails. Close that partial connection before
                # opening the fallback so both transports are never live at once.
                self._reset_exit_stack()
                self.connect_server(self._streamable_transport, "mcp")

    def connect_server(self, client_factory: _MCPTransportFactory, method_name: str) -> None:
        """
        Connect to the MCP server using streamable http or sse.
        Default to streamable http.
        Args:
            client_factory: The client factory to use(streamablehttp_client or sse_client).
            method_name: The method name to use(mcp or sse).
        """
        try:
            transport_call: MCPTransportCall = {
                "url": self.server_url,
                "headers": self.headers,
                "timeout": self.timeout,
                "sse_read_timeout": self.sse_read_timeout,
            }
            streams_context = client_factory(**transport_call)

            # Use exit_stack to manage context managers properly
            if method_name == "mcp":
                read_stream, write_stream, _ = self._exit_stack.enter_context(streams_context)
                streams = (read_stream, write_stream)
            else:  # sse_client
                streams = self._exit_stack.enter_context(streams_context)

            session_context = self._session_factory(*streams)
            self._session = self._exit_stack.enter_context(session_context)
            self._session.initialize()
        except BaseException:
            self._reset_exit_stack()
            raise

    def list_tools(self) -> list[Tool]:
        """List the complete tool inventory within tool and request limits, or raise."""
        if not self._session:
            raise ValueError("Session not initialized.")
        response = self._session.list_tools()
        requests_sent = 1
        tools: list[Tool] = []
        seen_cursors: set[str] = set()
        while True:
            tool_count = len(tools) + len(response.tools)
            if tool_count > _MAX_DISCOVERED_TOOLS:
                raise MCPConnectionError("MCP tools/list exceeded the 10,000-tool discovery limit.")
            if tool_count == _MAX_DISCOVERED_TOOLS and response.nextCursor is not None:
                raise MCPConnectionError("MCP tools/list reached the 10,000-tool discovery limit with more pages.")
            tools.extend(response.tools)
            if response.nextCursor is None:
                return tools
            if response.nextCursor in seen_cursors:
                raise MCPConnectionError("MCP tools/list returned a repeated pagination cursor.")
            if requests_sent >= _MAX_TOOL_DISCOVERY_REQUESTS:
                raise MCPConnectionError("MCP tools/list reached the 100-request discovery limit with more pages.")
            seen_cursors.add(response.nextCursor)
            response = self._session.list_tools(cursor=response.nextCursor)
            requests_sent += 1

    def invoke_tool(self, tool_name: str, tool_args: MCPToolArguments) -> CallToolResult:
        """Call a tool"""
        if not self._session:
            raise ValueError("Session not initialized.")
        return self._session.call_tool(tool_name, tool_args)

    def cleanup(self):
        """Clean up resources"""
        try:
            # ExitStack will handle proper cleanup of all managed context managers
            self._exit_stack.close()
        except Exception as e:
            logger.exception("Error during cleanup")
            raise ValueError(f"Error during cleanup: {e}") from e
        finally:
            self._session = None
            self._initialized = False
