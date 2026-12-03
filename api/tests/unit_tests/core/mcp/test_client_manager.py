"""Exercise the MCP client pool through real clients and a local HTTP transport."""

import threading
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from datetime import datetime
from http import HTTPStatus

import httpx
import pytest
from flask import Flask

from core.entities.mcp_provider import MCPProviderEntity
from core.mcp.client_manager import MCPClientManager, _PooledClient
from core.mcp.error import MCPAuthError, MCPConnectionError
from core.mcp.types import LATEST_PROTOCOL_VERSION, CallToolResult, JSONRPCMessage, JSONRPCRequest, TextContent
from tests.helpers.unit.core.mcp.fixtures import make_provider


@dataclass
class _Session:
    """Record the requests received for one connection and its assigned MCP session ID."""

    id: str
    handshakes: list[httpx.Request] = field(default_factory=list)
    tool_calls: list[httpx.Request] = field(default_factory=list)
    terminations: list[httpx.Request] = field(default_factory=list)


@dataclass
class _MCPServer:
    """Respond to MCP HTTP requests in-process and record each connection's lifecycle."""

    sessions: list[_Session] = field(default_factory=list)
    initialize_status: HTTPStatus = HTTPStatus.OK
    tool_status: HTTPStatus = HTTPStatus.OK
    invalid_tool_result: bool = False
    on_initialize: Callable[[], object] | None = None
    on_tool_call: Callable[[httpx.Request], None] | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def create_client(self, *, headers: dict[str, str], timeout: httpx.Timeout) -> httpx.Client:
        """Create a real HTTP client whose requests terminate at this server."""
        with self._lock:
            session = _Session(id=str(len(self.sessions) + 1))
            self.sessions.append(session)
        return httpx.Client(
            headers=headers,
            timeout=timeout,
            transport=httpx.MockTransport(lambda request: self._respond(session, request)),
        )

    def _respond(self, session: _Session, request: httpx.Request) -> httpx.Response:
        """Return the protocol response for a request and record its relevant side effects."""
        if request.method == "GET":
            return httpx.Response(HTTPStatus.METHOD_NOT_ALLOWED)
        if request.method == "DELETE":
            if request.headers.get("Mcp-Session-Id") != session.id:
                return httpx.Response(HTTPStatus.NOT_FOUND)
            session.terminations.append(request)
            return httpx.Response(HTTPStatus.OK)

        message = JSONRPCMessage.model_validate_json(request.content).root
        if not isinstance(message, JSONRPCRequest):
            return httpx.Response(HTTPStatus.ACCEPTED)
        if message.method == "initialize":
            session.handshakes.append(request)
            if self.on_initialize is not None:
                self.on_initialize()
            if self.initialize_status != HTTPStatus.OK:
                return httpx.Response(self.initialize_status)
            return httpx.Response(
                HTTPStatus.OK,
                headers={"Mcp-Session-Id": session.id},
                json={
                    "jsonrpc": "2.0",
                    "id": message.id,
                    "result": {
                        "protocolVersion": LATEST_PROTOCOL_VERSION,
                        "serverInfo": {"name": "pool-test", "version": "1"},
                        "capabilities": {"tools": {}},
                    },
                },
            )
        if request.headers.get("Mcp-Session-Id") != session.id or message.method != "tools/call":
            return httpx.Response(HTTPStatus.NOT_FOUND)

        session.tool_calls.append(request)
        if self.on_tool_call is not None:
            self.on_tool_call(request)
        if self.tool_status != HTTPStatus.OK:
            return httpx.Response(self.tool_status)
        content = "invalid result" if self.invalid_tool_result else [{"type": "text", "text": session.id}]
        return httpx.Response(HTTPStatus.OK, json={"jsonrpc": "2.0", "id": message.id, "result": {"content": content}})


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> _MCPServer:
    server = _MCPServer()
    monkeypatch.setattr("core.mcp.client.streamable_client.create_ssrf_proxy_mcp_http_client", server.create_client)
    return server


@pytest.fixture
def new_manager() -> Generator[Callable[..., MCPClientManager]]:
    managers: list[MCPClientManager] = []

    def create(*, idle_ttl_seconds: float | None = None, max_size: int | None = None) -> MCPClientManager:
        manager = MCPClientManager(idle_ttl_seconds=idle_ttl_seconds, max_size=max_size)
        managers.append(manager)
        return manager

    yield create
    for manager in managers:
        manager.close_all()


def _invoke(
    manager: MCPClientManager,
    *,
    tenant_id: str = "tenant-1",
    user_id: str | None = "user-1",
    provider_id: str = "provider-1",
    headers: dict[str, str] | None = None,
    app_id: str | None = None,
    conversation_id: str | None = None,
    provider_entity: MCPProviderEntity | None = None,
    forward_identity_active: bool = False,
) -> CallToolResult:
    return manager.invoke_tool(
        tenant_id=tenant_id,
        user_id=user_id,
        app_id=app_id,
        conversation_id=conversation_id,
        server_url="http://test.example.com/mcp",
        provider_id=provider_id,
        headers=headers if headers is not None else {"Authorization": "Bearer token"},
        timeout=30.0,
        sse_read_timeout=60.0,
        provider_entity=provider_entity,
        forward_identity_active=forward_identity_active,
        tool_name="browser_navigate",
        tool_args={"url": "https://example.com"},
    )


def _session_id(result: CallToolResult) -> str:
    content = result.content[0]
    assert isinstance(content, TextContent)
    return content.text


class TestMCPClientManager:
    def test_same_scope_reuses_connection(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager()
        assert _session_id(_invoke(manager)) == _session_id(_invoke(manager))

        (session,) = server.sessions
        assert len(session.handshakes) == 1
        assert len(session.tool_calls) == 2
        assert session.terminations == []

    def test_changing_credentials_still_reuse_connection(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        """Header changes alone do not split the pool for a configured provider."""
        manager = new_manager()
        first = _invoke(manager, headers={"Authorization": "Bearer old"})
        second = _invoke(manager, headers={"Authorization": "Bearer refreshed"})

        assert _session_id(first) == _session_id(second)
        assert len(server.sessions) == 1

    def test_request_header_template_uses_the_current_request(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager()
        app = Flask(__name__)
        headers = {"X-Tool-Locale": "lang={{ Request.Header.Accept-Language }}"}

        for language in ("en", "fr"):
            with app.test_request_context(headers={"Accept-Language": language}):
                _invoke(manager, headers=headers)

        first, second = server.sessions
        assert [session.handshakes[0].headers["X-Tool-Locale"] for session in (first, second)] == ["lang=en", "lang=fr"]
        assert [session.tool_calls[0].headers["X-Tool-Locale"] for session in (first, second)] == ["lang=en", "lang=fr"]
        assert all(len(session.terminations) == 1 for session in (first, second))

    def test_distinct_users_get_distinct_connections(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager()
        assert _session_id(_invoke(manager, user_id="user-1")) != _session_id(_invoke(manager, user_id="user-2"))
        assert len(server.sessions) == 2

    def test_distinct_tenants_and_providers_get_distinct_connections(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager()
        first = _invoke(manager, tenant_id="tenant-1")
        other_tenant = _invoke(manager, tenant_id="tenant-2")
        other_provider = _invoke(manager, provider_id="provider-2")
        assert len({_session_id(first), _session_id(other_tenant), _session_id(other_provider)}) == 3
        assert len(server.sessions) == 3

    @pytest.mark.parametrize(
        ("app_id", "conversation_id"),
        [("app-2", "conversation-1"), ("app-1", "conversation-2")],
    )
    def test_scope_changes_get_distinct_connections(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer, app_id: str, conversation_id: str
    ) -> None:
        manager = new_manager()
        original = _session_id(_invoke(manager, app_id="app-1", conversation_id="conversation-1"))
        assert _session_id(_invoke(manager, app_id="app-1", conversation_id="conversation-1")) == original
        assert _session_id(_invoke(manager, app_id=app_id, conversation_id=conversation_id)) != original
        assert len(server.sessions) == 2

    def test_updated_provider_uses_a_fresh_connection(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager()
        provider = make_provider(credentials={})
        original = _session_id(_invoke(manager, provider_entity=provider))

        provider.updated_at = datetime(2026, 11, 11)
        assert _session_id(_invoke(manager, provider_entity=provider)) != original
        assert len(server.sessions) == 2

    def test_forwarded_identity_uses_a_fresh_client_with_each_token(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager()
        first = _invoke(manager, headers={"X-Dify-SSO-Token": "first"}, forward_identity_active=True)
        second = _invoke(manager, headers={"X-Dify-SSO-Token": "second"}, forward_identity_active=True)

        assert _session_id(first) != _session_id(second)
        assert [session.handshakes[0].headers["X-Dify-SSO-Token"] for session in server.sessions] == ["first", "second"]
        assert all(len(session.terminations) == 1 for session in server.sessions)
        assert manager._clients == {}

    def test_missing_user_uses_a_dedicated_connection(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager()
        assert _session_id(_invoke(manager, user_id=None)) != _session_id(_invoke(manager, user_id=None))
        assert len(server.sessions) == 2
        assert all(len(session.terminations) == 1 for session in server.sessions)
        assert manager._clients == {}

    def test_entry_evicted_before_invocation_is_replaced(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        manager = new_manager()
        acquire = manager._acquire

        def evict_next_entry(
            key: str,
            server_url: str,
            headers: dict[str, str] | None,
            timeout: float | None,
            sse_read_timeout: float | None,
            provider_entity: MCPProviderEntity | None,
        ) -> _PooledClient:
            """Retire the first acquired entry before the caller can use it."""
            entry = acquire(key, server_url, headers, timeout, sse_read_timeout, provider_entity)
            monkeypatch.setattr(manager, "_acquire", acquire)
            manager.close_all()
            return entry

        monkeypatch.setattr(manager, "_acquire", evict_next_entry)
        result = _invoke(manager)

        stale, live = server.sessions
        assert _session_id(result) == live.id
        assert stale.tool_calls == []
        assert len(stale.terminations) == 1

    @pytest.mark.parametrize(
        ("status", "invalid_result", "error", "message"),
        [
            (HTTPStatus.NOT_FOUND, False, MCPConnectionError, "Session terminated"),
            (HTTPStatus.UNAUTHORIZED, False, MCPAuthError, "Authentication failed"),
            (HTTPStatus.OK, True, ValueError, "valid list"),
        ],
        ids=["connection-lost", "terminal-auth-failure", "invalid-tool-result"],
    )
    def test_failed_tool_call_evicts_without_replaying(
        self,
        new_manager: Callable[..., MCPClientManager],
        server: _MCPServer,
        status: HTTPStatus,
        invalid_result: bool,
        error: type[Exception],
        message: str,
    ) -> None:
        manager = new_manager()
        server.tool_status = status
        server.invalid_tool_result = invalid_result

        with pytest.raises(error, match=message):
            _invoke(manager)

        (failed,) = server.sessions
        assert len(failed.tool_calls) == 1
        assert len(failed.terminations) == 1

        server.tool_status = HTTPStatus.OK
        server.invalid_tool_result = False
        result = _invoke(manager)
        _, replacement = server.sessions
        assert _session_id(result) == replacement.id

    @pytest.mark.parametrize("same_scope", [False, True], ids=["unrelated-scope", "evicted-in-flight-scope"])
    def test_blocked_call_does_not_block_another_connection(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer, same_scope: bool
    ) -> None:
        manager = new_manager(idle_ttl_seconds=0 if same_scope else None)
        release = threading.Event()
        hung_entered = threading.Event()

        def on_tool_call(request: httpx.Request) -> None:
            """Block only the connection initialized with the hung test header."""
            if request.headers.get("X-User") == "hung":
                hung_entered.set()
                release.wait(10)

        server.on_tool_call = on_tool_call
        hung_results: list[CallToolResult] = []
        other_results: list[CallToolResult] = []
        hung_thread = threading.Thread(
            target=lambda: hung_results.append(_invoke(manager, user_id="user-a", headers={"X-User": "hung"})),
            daemon=True,
        )
        other_thread = threading.Thread(
            target=lambda: other_results.append(_invoke(manager, user_id="user-a" if same_scope else "user-b")),
            daemon=True,
        )
        hung_thread.start()
        try:
            assert hung_entered.wait(3)
            other_thread.start()
            other_thread.join(timeout=3)
            assert not other_thread.is_alive(), "a hung call blocked another connection"
            first, second = server.sessions
            assert first.terminations == []
            assert _session_id(other_results[0]) == second.id
        finally:
            release.set()
            hung_thread.join(timeout=3)

        assert not hung_thread.is_alive()
        assert _session_id(hung_results[0]) == first.id
        assert len(first.terminations) == int(same_scope)

    def test_idle_ttl_closes_stale_connection(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager(idle_ttl_seconds=0)
        assert _session_id(_invoke(manager)) != _session_id(_invoke(manager))

        stale, fresh = server.sessions
        assert len(stale.terminations) == 1
        assert fresh.terminations == []

    def test_max_size_evicts_least_recently_used(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager(max_size=1)
        _invoke(manager, user_id="user-a")
        _invoke(manager, user_id="user-b")

        oldest, newest = server.sessions
        assert len(oldest.terminations) == 1
        assert newest.terminations == []

    def test_failed_initialize_is_not_pooled(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager()
        server.initialize_status = HTTPStatus.SERVICE_UNAVAILABLE

        with pytest.raises(MCPConnectionError, match="503"):
            _invoke(manager)

        assert manager._clients == {}
        server.initialize_status = HTTPStatus.OK
        result = _invoke(manager)
        failed, replacement = server.sessions
        assert failed.tool_calls == []
        assert _session_id(result) == replacement.id

    def test_close_all_closes_every_connection(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        manager = new_manager()
        _invoke(manager, user_id="user-a")
        _invoke(manager, user_id="user-b")

        manager.close_all()

        assert len(server.sessions) == 2
        assert all(len(session.terminations) == 1 for session in server.sessions)
        assert manager._clients == {}

    def test_same_key_race_neither_call_raises_and_loser_is_closed(
        self, new_manager: Callable[..., MCPClientManager], server: _MCPServer
    ) -> None:
        """Both calls succeed on the connection that wins concurrent registration."""
        manager = new_manager()
        both_connecting = threading.Barrier(2, timeout=5)
        server.on_initialize = both_connecting.wait
        results: list[CallToolResult] = []
        errors: list[Exception] = []

        def call() -> None:
            """Collect the result or report any exception from the racing caller."""
            try:
                results.append(_invoke(manager))
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=call, daemon=True) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=8)

        assert not any(thread.is_alive() for thread in threads)
        assert errors == []
        assert len(manager._clients) == 1
        assert len(server.sessions) == 2
        assert sorted(len(session.terminations) for session in server.sessions) == [0, 1]
        assert sorted(len(session.tool_calls) for session in server.sessions) == [0, 2]
        assert _session_id(results[0]) == _session_id(results[1])
