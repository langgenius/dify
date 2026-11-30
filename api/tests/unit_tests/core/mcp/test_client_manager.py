"""Unit tests for the pooled MCP client manager."""

import threading
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from core.entities.mcp_provider import MCPProviderEntity
from core.mcp.client_manager import MCPClientManager, _PooledClient
from core.mcp.error import MCPAuthError, MCPConnectionError
from core.mcp.types import CallToolResult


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


class TestMCPClientManager:
    def test_same_scope_reuses_connection(self) -> None:
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            client = MagicMock()
            factory.return_value = client

            first = _invoke(manager)
            second = _invoke(manager)

            assert first is second
            assert factory.call_count == 1
            assert client.invoke_tool.call_count == 2
            client.cleanup.assert_not_called()

    def test_changing_credentials_still_reuse_connection(self) -> None:
        """Header changes alone do not split the pool for a configured provider."""
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            client = MagicMock()
            factory.return_value = client

            _invoke(manager, headers={"Authorization": "Bearer old"})
            _invoke(manager, headers={"Authorization": "Bearer refreshed"})

            assert factory.call_count == 1

    def test_request_header_template_uses_the_current_request(self) -> None:
        manager = MCPClientManager()
        app = Flask(__name__)
        headers = {"X-Tool-Locale": "lang={{ Request.Header.Accept-Language }}"}

        with (
            patch("core.mcp.mcp_client.streamablehttp_client") as transport,
            patch("core.mcp.mcp_client.ClientSession"),
        ):
            transport.return_value.__enter__.return_value = (MagicMock(), MagicMock(), None)
            try:
                for language in ("en", "fr"):
                    with app.test_request_context(headers={"Accept-Language": language}):
                        _invoke(manager, headers=headers)

                assert [call.kwargs["headers"]["X-Tool-Locale"] for call in transport.call_args_list] == [
                    "lang=en",
                    "lang=fr",
                ]
                assert transport.return_value.__exit__.call_count == 2
            finally:
                manager.close_all()

    def test_distinct_users_get_distinct_connections(self) -> None:
        """A stateful server must not share one session across end users."""
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            factory.side_effect = [MagicMock(), MagicMock()]

            _invoke(manager, user_id="user-1")
            _invoke(manager, user_id="user-2")

            assert factory.call_count == 2

    def test_distinct_tenants_and_providers_get_distinct_connections(self) -> None:
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            factory.side_effect = [MagicMock(), MagicMock(), MagicMock()]

            _invoke(manager, tenant_id="tenant-1")
            _invoke(manager, tenant_id="tenant-2")
            _invoke(manager, provider_id="provider-2")

            assert factory.call_count == 3

    @pytest.mark.parametrize(
        ("app_id", "conversation_id"),
        [("app-2", "conversation-1"), ("app-1", "conversation-2")],
    )
    def test_scope_changes_get_distinct_connections(self, app_id: str, conversation_id: str) -> None:
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            factory.side_effect = [MagicMock(), MagicMock()]

            first = _invoke(manager, app_id="app-1", conversation_id="conversation-1")
            assert _invoke(manager, app_id="app-1", conversation_id="conversation-1") is first
            assert _invoke(manager, app_id=app_id, conversation_id=conversation_id) is not first
            assert factory.call_count == 2

    def test_updated_provider_uses_a_fresh_connection(self) -> None:
        manager = MCPClientManager()
        provider = MagicMock(spec=MCPProviderEntity, updated_at=datetime.fromisoformat("2026-11-10T00:00:00"))
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            factory.side_effect = [MagicMock(), MagicMock()]
            original = _invoke(manager, provider_entity=provider)

            provider.updated_at = datetime.fromisoformat("2026-11-11T00:00:00")
            assert _invoke(manager, provider_entity=provider) is not original
            assert factory.call_count == 2

    def test_forwarded_identity_uses_a_fresh_client_with_each_token(self) -> None:
        manager = MCPClientManager()
        first_headers = {"X-Dify-SSO-Token": "first"}
        second_headers = {"X-Dify-SSO-Token": "second"}
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            first, second = MagicMock(), MagicMock()
            first.__enter__.return_value = first
            second.__enter__.return_value = second
            factory.side_effect = [first, second]

            assert (
                _invoke(manager, headers=first_headers, forward_identity_active=True) is first.invoke_tool.return_value
            )
            assert (
                _invoke(manager, headers=second_headers, forward_identity_active=True)
                is second.invoke_tool.return_value
            )
            assert [call.kwargs["headers"] for call in factory.call_args_list] == [first_headers, second_headers]
            first.__exit__.assert_called_once()
            second.__exit__.assert_called_once()
            assert manager._clients == {}

    def test_missing_user_uses_a_dedicated_connection(self) -> None:
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            first, second = MagicMock(), MagicMock()
            factory.side_effect = [first, second]

            _invoke(manager, user_id=None)
            _invoke(manager, user_id=None)

            first.__exit__.assert_called_once()
            second.__exit__.assert_called_once()
            assert manager._clients == {}

    def test_entry_evicted_before_invocation_is_replaced(self) -> None:
        manager = MCPClientManager()
        acquire = manager._acquire
        with (
            patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory,
            patch.object(manager, "_acquire", wraps=acquire) as acquire_mock,
        ):
            stale, live = MagicMock(), MagicMock()
            factory.side_effect = [stale, live]

            def evict_next_entry(
                key: str,
                server_url: str,
                headers: dict[str, str] | None,
                timeout: float | None,
                sse_read_timeout: float | None,
                provider_entity: MCPProviderEntity | None,
            ) -> _PooledClient:
                entry = acquire(key, server_url, headers, timeout, sse_read_timeout, provider_entity)
                acquire_mock.side_effect = None
                manager.close_all()
                return entry

            acquire_mock.side_effect = evict_next_entry

            assert _invoke(manager) is live.invoke_tool.return_value
            stale.invoke_tool.assert_not_called()
            stale.cleanup.assert_called_once()

    def test_dead_connection_is_evicted_without_replaying_the_call(self) -> None:
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            dead, alive = MagicMock(), MagicMock()
            dead.invoke_tool.side_effect = MCPConnectionError("connection reset")
            factory.side_effect = [dead, alive]

            with pytest.raises(MCPConnectionError, match="connection reset"):
                _invoke(manager)

            assert factory.call_count == 1
            dead.invoke_tool.assert_called_once()
            dead.cleanup.assert_called_once()

            assert _invoke(manager) is alive.invoke_tool.return_value
            assert factory.call_count == 2

    def test_terminal_auth_error_evicts_without_replaying_the_call(self) -> None:
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            client = MagicMock()
            client.invoke_tool.side_effect = MCPAuthError("401")
            replacement = MagicMock()
            factory.side_effect = [client, replacement]

            with pytest.raises(MCPAuthError, match="401"):
                _invoke(manager)

            assert factory.call_count == 1
            client.invoke_tool.assert_called_once()
            client.cleanup.assert_called_once()
            assert _invoke(manager) is replacement.invoke_tool.return_value

    def test_value_error_evicts_without_retry(self) -> None:
        """Transport-level parsing failures corrupt the session: drop it, do not re-invoke."""
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            broken = MagicMock()
            broken.invoke_tool.side_effect = ValueError("Unexpected content type")
            factory.side_effect = [broken, MagicMock()]

            with pytest.raises(ValueError, match="Unexpected content type"):
                _invoke(manager)

            # No retry happened, but the entry was dropped for the next call.
            assert factory.call_count == 1
            _invoke(manager)
            assert factory.call_count == 2
            broken.cleanup.assert_called_once()

    def test_blocked_call_does_not_block_other_scopes(self) -> None:
        """A hung call on one connection must not wedge calls on other connections."""
        manager = MCPClientManager()
        release = threading.Event()
        hung_entered = threading.Event()

        def hung_invoke(**_kwargs: object) -> str:
            hung_entered.set()
            release.wait(10)
            return "hung-ok"

        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:

            def make_client(**kwargs: object) -> MagicMock:
                client = MagicMock()
                headers = kwargs.get("headers")
                if isinstance(headers, dict) and headers.get("X-User") == "hung":
                    client.invoke_tool.side_effect = hung_invoke
                return client

            factory.side_effect = make_client

            hung_thread = threading.Thread(
                target=lambda: _invoke(manager, user_id="user-hung", headers={"X-User": "hung"})
            )
            hung_thread.start()
            assert hung_entered.wait(2)

            other_results = []
            other_thread = threading.Thread(target=lambda: other_results.append(_invoke(manager, user_id="user-2")))
            other_thread.start()
            other_thread.join(timeout=3)

            assert not other_thread.is_alive(), "a hung call on one connection blocked an unrelated scope"
            assert other_results[0] is not None

            release.set()
            hung_thread.join(timeout=3)

    def test_evicting_in_flight_entry_does_not_wedge_new_acquires(self) -> None:
        """Idle eviction of an entry whose call is still running must not block the same key."""
        manager = MCPClientManager(idle_ttl_seconds=0)
        release = threading.Event()
        hung_entered = threading.Event()

        def hung_invoke(**_kwargs: object) -> str:
            hung_entered.set()
            release.wait(10)
            return "hung-ok"

        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:

            def make_client(**kwargs: object) -> MagicMock:
                client = MagicMock()
                headers = kwargs.get("headers")
                if isinstance(headers, dict) and headers.get("X-User") == "hung":
                    client.invoke_tool.side_effect = hung_invoke
                return client

            factory.side_effect = make_client

            hung_thread = threading.Thread(
                target=lambda: _invoke(manager, user_id="user-a", headers={"X-User": "hung"})
            )
            hung_thread.start()
            assert hung_entered.wait(2)

            same_key_results = []
            same_key_thread = threading.Thread(
                target=lambda: same_key_results.append(_invoke(manager, user_id="user-a"))
            )
            same_key_thread.start()
            same_key_thread.join(timeout=3)

            assert not same_key_thread.is_alive(), "eviction of an in-flight entry blocked its own key"
            assert same_key_results[0] is not None

            release.set()
            hung_thread.join(timeout=3)

    def test_idle_ttl_closes_stale_connection(self) -> None:
        manager = MCPClientManager(idle_ttl_seconds=0)
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            stale, fresh = MagicMock(), MagicMock()
            factory.side_effect = [stale, fresh]

            _invoke(manager)
            _invoke(manager)

            assert factory.call_count == 2
            stale.cleanup.assert_called_once()

    def test_max_size_evicts_least_recently_used(self) -> None:
        manager = MCPClientManager(max_size=1)
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            oldest, newest = MagicMock(), MagicMock()
            factory.side_effect = [oldest, newest]

            _invoke(manager, user_id="user-a")
            _invoke(manager, user_id="user-b")

            assert factory.call_count == 2
            oldest.cleanup.assert_called_once()

    def test_failed_initialize_is_not_pooled(self) -> None:
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            failing = MagicMock()
            failing.__enter__.side_effect = MCPConnectionError("server down")
            ok = MagicMock()
            factory.side_effect = [failing, ok]

            with pytest.raises(MCPConnectionError):
                _invoke(manager)

            result = _invoke(manager)
            assert result is ok.invoke_tool.return_value

    def test_close_all_closes_every_connection(self) -> None:
        manager = MCPClientManager()
        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:
            clients = [MagicMock(), MagicMock()]
            factory.side_effect = clients
            _invoke(manager, user_id="user-a")
            _invoke(manager, user_id="user-b")

            manager.close_all()

            for client in clients:
                client.cleanup.assert_called_once()
            assert manager._clients == {}

    def test_same_key_race_neither_call_raises_and_loser_is_closed(self) -> None:
        """Two callers racing on one key must both succeed on one pooled connection.

        A Barrier inside the mocked ``__enter__`` forces both callers to
        connect concurrently before either registers, mirroring the race the
        loser branch exists for.
        """
        manager = MCPClientManager()
        both_connecting = threading.Barrier(2, timeout=5)
        created: list[MagicMock] = []
        created_lock = threading.Lock()

        with patch("core.mcp.client_manager.MCPClientWithAuthRetry") as factory:

            def make_client(**_kwargs: object) -> MagicMock:
                client = MagicMock()

                def slow_enter() -> MagicMock:
                    both_connecting.wait()
                    return client

                client.__enter__.side_effect = slow_enter
                with created_lock:
                    created.append(client)
                return client

            factory.side_effect = make_client

            results: list[object] = []
            errors: list[BaseException] = []

            def call() -> None:
                try:
                    results.append(_invoke(manager))
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=call) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=5)

            assert not any(thread.is_alive() for thread in threads)
            assert errors == []
            assert len(manager._clients) == 1
            assert sum(client.cleanup.call_count for client in created) == 1
            assert results[0] is results[1]
