"""Unit tests for MCP workspace tool provider controller session boundaries."""

from __future__ import annotations

import json
from inspect import unwrap
from types import TracebackType

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

from controllers.console.workspace import tool_providers as tool_providers_module
from controllers.console.workspace.tool_providers import (
    MCPAuthPayload,
    MCPAuthResponse,
    MCPProviderDeletePayload,
    MCPProviderUpdatePayload,
    SimpleResultResponse,
    ToolMCPAuthApi,
    ToolMCPCallbackApi,
    ToolMCPDetailApi,
    ToolMCPListAllApi,
    ToolMCPUpdateApi,
    ToolProviderApiEntityResponse,
    ToolProviderListResponse,
    ToolProviderMCPApi,
)
from core.entities.mcp_provider import MCPProviderEntity
from core.helper import encrypter
from core.mcp.entities import AuthAction, AuthActionType, AuthResult, OAuthCallbackState
from core.mcp.error import MCPAuthError, MCPError, MCPRefreshTokenError
from core.mcp.types import OAuthClientInformation, OAuthTokens, Tool
from models.account import Account
from models.tools import MCPToolProvider
from services.tools.mcp_tools_manage_service import (
    MCPToolManageService,
    ProviderUrlValidationData,
    ServerUrlValidationResult,
)

PROVIDER_ID = "0b2bd1e4-3a7d-4a0b-9f2a-9b2d6f3c1e55"
TENANT_ID = "3f0a1c4e-1f3d-4a4e-9a1f-2a6f8c5d0b11"
USER_ID = "00000000-0000-4000-8000-000000000010"
SERVER_URL = "https://mcp.example.com/sse"


@pytest.fixture(autouse=True)
def passthrough_encrypter(monkeypatch: pytest.MonkeyPatch) -> None:
    """Bypass tenant RSA key lookups so MCP credential persistence tests stay pure SQLite."""

    def _encrypt(_tenant_id: str, token: str) -> str:
        return token

    def _decrypt(_tenant_id: str, token: str) -> str:
        return token

    def _batch_decrypt(_tenant_id: str, tokens: list[str]) -> list[str]:
        return list(tokens)

    monkeypatch.setattr(encrypter, "encrypt_token", _encrypt)
    monkeypatch.setattr(encrypter, "decrypt_token", _decrypt)
    monkeypatch.setattr(encrypter, "batch_decrypt_token", _batch_decrypt)


def _persist_provider(
    sqlite_session_factory: sessionmaker[Session],
    *,
    provider_id: str = PROVIDER_ID,
    name: str = "Docs MCP",
    server_identifier: str = "docs_mcp",
    server_url: str = SERVER_URL,
    authed: bool = False,
    encrypted_credentials: str | None = None,
) -> MCPToolProvider:
    provider = MCPToolProvider(
        name=name,
        server_identifier=server_identifier,
        server_url=server_url,
        server_url_hash=f"hash-{provider_id}",
        icon="icon",
        tenant_id=TENANT_ID,
        user_id=USER_ID,
        authed=authed,
        encrypted_credentials=encrypted_credentials,
    )
    provider.id = provider_id
    with sqlite_session_factory.begin() as session:
        session.add(provider)
    return provider


def _persist_account(sqlite_session_factory: sessionmaker[Session]) -> Account:
    account = Account(name="Workspace Owner", email="owner@example.com")
    account.id = USER_ID
    with sqlite_session_factory.begin() as session:
        session.add(account)
    return account


class _SuccessfulMCPClient:
    def __init__(
        self,
        *,
        server_url: str,
        headers: dict[str, str],
        timeout: float | None,
        sse_read_timeout: float | None,
    ) -> None:
        self.server_url = server_url
        self.headers = headers
        self.timeout = timeout
        self.sse_read_timeout = sse_read_timeout

    def __enter__(self) -> _SuccessfulMCPClient:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


class _FailingMCPClient:
    def __init__(self, error: BaseException) -> None:
        self._error = error
        self.calls: list[tuple[str, dict[str, str], float | None, float | None]] = []

    def __call__(
        self,
        *,
        server_url: str,
        headers: dict[str, str],
        timeout: float | None,
        sse_read_timeout: float | None,
    ) -> _FailingMCPClient:
        self.calls.append((server_url, headers, timeout, sse_read_timeout))
        return self

    def __enter__(self) -> _FailingMCPClient:
        raise self._error

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


def test_tool_provider_mcp_put_updates_provider_in_two_short_sessions(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _persist_provider(sqlite_session_factory)
    observed_validation_data: list[ProviderUrlValidationData] = []

    def _validate_standalone(
        *,
        tenant_id: str,
        new_server_url: str,
        validation_data: ProviderUrlValidationData,
    ) -> ServerUrlValidationResult:
        assert tenant_id == TENANT_ID
        assert new_server_url == SERVER_URL
        observed_validation_data.append(validation_data)
        return ServerUrlValidationResult(needs_validation=False)

    monkeypatch.setattr(MCPToolManageService, "validate_server_url_standalone", staticmethod(_validate_standalone))

    api = ToolProviderMCPApi(session_maker=sqlite_session_factory)
    payload = MCPProviderUpdatePayload(
        provider_id=PROVIDER_ID,
        server_url=SERVER_URL,
        name="Updated Docs MCP",
        icon="icon",
        icon_type="emoji",
        icon_background="#FFFFFF",
        server_identifier="docs_mcp_v2",
    )

    raw_response = unwrap(api.put)(api, payload, TENANT_ID)
    response = SimpleResultResponse.model_validate(raw_response)

    assert response.result == "success"
    assert len(observed_validation_data) == 1
    with sqlite_session_factory() as verify_session:
        updated = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert updated is not None
    assert updated.name == "Updated Docs MCP"
    assert updated.server_identifier == "docs_mcp_v2"


def test_tool_provider_mcp_delete_commits_removal_via_injected_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_provider(sqlite_session_factory)
    api = ToolProviderMCPApi()
    payload = MCPProviderDeletePayload(provider_id=PROVIDER_ID)

    raw_response = unwrap(api.delete)(api, sqlite_session, payload, TENANT_ID)
    sqlite_session.commit()
    response = SimpleResultResponse.model_validate(raw_response)

    assert response.result == "success"
    with sqlite_session_factory() as verify_session:
        assert verify_session.get(MCPToolProvider, PROVIDER_ID) is None


def test_tool_mcp_detail_get_reads_provider_via_injected_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session_factory)
    _persist_provider(sqlite_session_factory)
    api = ToolMCPDetailApi()

    raw_response = unwrap(api.get)(api, sqlite_session, TENANT_ID, PROVIDER_ID)
    response = ToolProviderApiEntityResponse.model_validate(raw_response)

    assert response.id == PROVIDER_ID
    assert response.name == "Docs MCP"
    assert response.author == "Workspace Owner"


def test_tool_mcp_detail_get_falls_back_to_anonymous_without_global_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_provider(sqlite_session_factory)
    api = ToolMCPDetailApi()

    raw_response = unwrap(api.get)(api, sqlite_session, TENANT_ID, PROVIDER_ID)
    response = ToolProviderApiEntityResponse.model_validate(raw_response)

    assert response.id == PROVIDER_ID
    assert response.author == "Anonymous"


def test_tool_mcp_list_all_get_reads_providers_via_injected_session(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_account(sqlite_session_factory)
    _persist_provider(sqlite_session_factory)
    api = ToolMCPListAllApi()

    raw_response = unwrap(api.get)(api, sqlite_session, TENANT_ID)
    response = ToolProviderListResponse.model_validate(raw_response)

    assert [item.id for item in response.root] == [PROVIDER_ID]
    assert response.root[0].author == "Workspace Owner"


def test_tool_mcp_update_get_refreshes_and_persists_tools(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _persist_account(sqlite_session_factory)
    _persist_provider(sqlite_session_factory, authed=True)

    def _retrieve_tools(
        _self: MCPToolManageService,
        _server_url: str,
        _headers: dict[str, str],
        _provider_entity: MCPProviderEntity,
    ) -> list[Tool]:
        return [Tool(name="search_docs", description="Search documentation", inputSchema={"type": "object"})]

    monkeypatch.setattr(MCPToolManageService, "_retrieve_remote_mcp_tools", _retrieve_tools)
    api = ToolMCPUpdateApi()

    raw_response = unwrap(api.get)(api, sqlite_session, TENANT_ID, PROVIDER_ID)
    sqlite_session.commit()
    response = ToolProviderApiEntityResponse.model_validate(raw_response)

    assert response.id == PROVIDER_ID
    assert [tool.name for tool in response.tools] == ["search_docs"]
    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert json.loads(persisted.tools)[0]["name"] == "search_docs"


def test_tool_mcp_auth_post_marks_provider_authed_when_client_connects(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _persist_provider(sqlite_session_factory, authed=False)
    monkeypatch.setattr(tool_providers_module, "MCPClient", _SuccessfulMCPClient)

    api = ToolMCPAuthApi(session_maker=sqlite_session_factory)
    raw_response = unwrap(api.post)(api, MCPAuthPayload(provider_id=PROVIDER_ID), TENANT_ID)
    response = MCPAuthResponse.model_validate(raw_response)

    assert response.result == "success"
    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is True


def test_tool_mcp_auth_post_executes_oauth_actions_on_auth_error(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _persist_provider(sqlite_session_factory, authed=False)
    failing_client = _FailingMCPClient(MCPAuthError("auth required"))
    monkeypatch.setattr(tool_providers_module, "MCPClient", failing_client)

    def _fake_auth(
        _provider_entity: MCPProviderEntity,
        _authorization_code: str | None = None,
        *,
        resource_metadata_url: str | None = None,
        scope_hint: str | None = None,
    ) -> AuthResult:
        assert resource_metadata_url is None
        assert scope_hint is None
        return AuthResult(
            actions=[
                AuthAction(
                    action_type=AuthActionType.SAVE_TOKENS,
                    data={"access_token": "tok-123"},
                    provider_id=PROVIDER_ID,
                    tenant_id=TENANT_ID,
                )
            ],
            response={"result": "success"},
        )

    monkeypatch.setattr(tool_providers_module, "auth", _fake_auth)

    api = ToolMCPAuthApi(session_maker=sqlite_session_factory)
    raw_response = unwrap(api.post)(api, MCPAuthPayload(provider_id=PROVIDER_ID), TENANT_ID)
    response = MCPAuthResponse.model_validate(raw_response)

    assert response.result == "success"
    assert failing_client.calls[0][0] == SERVER_URL
    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is True
    assert persisted.credentials["access_token"] == "tok-123"


def test_tool_mcp_auth_post_clears_credentials_on_refresh_token_error(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _persist_provider(
        sqlite_session_factory,
        authed=True,
        encrypted_credentials=json.dumps({"access_token": "stale-token"}),
    )
    monkeypatch.setattr(tool_providers_module, "MCPClient", _FailingMCPClient(MCPAuthError("expired")))

    def _fail_refresh(
        _provider_entity: MCPProviderEntity,
        _authorization_code: str | None = None,
        *,
        resource_metadata_url: str | None = None,
        scope_hint: str | None = None,
    ) -> AuthResult:
        assert resource_metadata_url is None
        assert scope_hint is None
        raise MCPRefreshTokenError("refresh expired")

    monkeypatch.setattr(tool_providers_module, "auth", _fail_refresh)

    api = ToolMCPAuthApi(session_maker=sqlite_session_factory)
    with pytest.raises(ValueError, match="Failed to refresh token"):
        unwrap(api.post)(api, MCPAuthPayload(provider_id=PROVIDER_ID), TENANT_ID)

    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is False
    assert persisted.credentials == {}


def test_tool_mcp_auth_post_clears_credentials_on_connection_error(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _persist_provider(
        sqlite_session_factory,
        authed=True,
        encrypted_credentials=json.dumps({"access_token": "stale-token"}),
    )
    monkeypatch.setattr(tool_providers_module, "MCPClient", _FailingMCPClient(MCPError("connection refused")))

    api = ToolMCPAuthApi(session_maker=sqlite_session_factory)
    with pytest.raises(ValueError, match="Failed to connect to MCP server"):
        unwrap(api.post)(api, MCPAuthPayload(provider_id=PROVIDER_ID), TENANT_ID)

    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is False
    assert persisted.credentials == {}


def test_tool_mcp_callback_get_exchanges_code_then_persists_tokens(
    app: Flask,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _persist_provider(sqlite_session_factory, authed=False)

    def _fake_handle_callback(state_key: str, authorization_code: str) -> tuple[OAuthCallbackState, OAuthTokens]:
        assert state_key == "state-xyz"
        assert authorization_code == "code-123"
        state = OAuthCallbackState(
            provider_id=PROVIDER_ID,
            tenant_id=TENANT_ID,
            server_url=SERVER_URL,
            client_information=OAuthClientInformation(client_id="client-1"),
            code_verifier="verifier-1",
            redirect_uri="https://console.example.com/oauth-callback",
        )
        tokens = OAuthTokens(access_token="oauth-access-token", token_type="Bearer")
        return state, tokens

    monkeypatch.setattr(tool_providers_module, "handle_callback", _fake_handle_callback)

    api = ToolMCPCallbackApi(session_maker=sqlite_session_factory)
    with app.test_request_context("/mcp/oauth/callback?code=code-123&state=state-xyz"):
        response = api.get()

    assert response.status_code == 302
    assert response.location is not None
    assert response.location.endswith("/oauth-callback")
    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is True
    assert persisted.credentials["access_token"] == "oauth-access-token"
