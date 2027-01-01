"""Unit tests for MCP workspace tool provider controller session boundaries."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from functools import partial
from inspect import unwrap
from tempfile import TemporaryDirectory
from types import TracebackType
from typing import override
from urllib.parse import parse_qs

import httpx
import pytest
from flask import Flask
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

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
from core.mcp.auth.auth_flow import auth
from core.mcp.entities import AuthAction, AuthActionType, AuthResult, OAuthCallbackState
from core.mcp.error import MCPAuthError, MCPError, MCPRefreshTokenError
from core.mcp.types import OAuthClientInformation, OAuthTokens, Tool
from extensions.ext_key_provider import key_provider_manager
from extensions.ext_storage import storage
from models.account import Account, Tenant
from models.engine import db
from models.tools import MCPToolProvider
from services.tools.mcp_tools_manage_service import MCPToolManageService
from tests.helpers.unit.config_override import config_overrides_context

PROVIDER_ID = "0b2bd1e4-3a7d-4a0b-9f2a-9b2d6f3c1e55"
TENANT_ID = "3f0a1c4e-1f3d-4a4e-9a1f-2a6f8c5d0b11"
USER_ID = "00000000-0000-4000-8000-000000000010"
SERVER_URL = "https://mcp.example.com/sse"


@pytest.fixture(autouse=True)
def tenant_encryption_app(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
) -> Iterator[Flask]:
    """Provision a real local RSA key pair for the test tenant on SQLite."""
    previous_storage = storage.__dict__.copy()
    previous_key_provider = key_provider_manager._provider
    with (
        TemporaryDirectory(prefix="mcp-provider-keys-") as storage_path,
        config_overrides_context(
            KEY_PROVIDER_TYPE="local",
            STORAGE_TYPE="local",
            STORAGE_LOCAL_PATH=storage_path,
        ),
    ):
        test_app = Flask(__name__)
        test_app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url))
        db.init_app(test_app)
        storage.init_app(test_app)
        key_provider_manager.init_app(test_app)

        with sqlite_session_factory.begin() as session:
            tenant = Tenant(name="MCP Workspace")
            tenant.id = TENANT_ID
            session.add(tenant)
            session.flush()
            tenant.encrypt_public_key = key_provider_manager.provider.generate_key_pair(tenant.id)

        try:
            with test_app.app_context():
                yield test_app
        finally:
            with test_app.app_context():
                db.session.remove()
                db.engine.dispose()
            storage.__dict__.clear()
            storage.__dict__.update(previous_storage)
            key_provider_manager._provider = previous_key_provider


def _persist_provider(
    sqlite_session_factory: sessionmaker[Session],
    *,
    provider_id: str = PROVIDER_ID,
    name: str = "Docs MCP",
    server_identifier: str = "docs_mcp",
    server_url: str = SERVER_URL,
    authed: bool = False,
    credentials: dict[str, str] | None = None,
) -> MCPToolProvider:
    encrypted_credentials = (
        json.dumps({key: encrypter.encrypt_token(TENANT_ID, value) for key, value in credentials.items()})
        if credentials is not None
        else None
    )
    provider = MCPToolProvider(
        name=name,
        server_identifier=server_identifier,
        server_url=encrypter.encrypt_token(TENANT_ID, server_url),
        server_url_hash=hashlib.sha256(server_url.encode()).hexdigest(),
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
        exc_value: BaseException | None,
        traceback: TracebackType | None,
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
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        return None


class _StaticToolsMCPService(MCPToolManageService):
    def __init__(
        self,
        session: Session,
        tools: list[Tool],
        calls: list[tuple[str, dict[str, str], str]],
    ) -> None:
        super().__init__(session=session)
        self._static_tools = tools
        self._calls = calls

    @override
    def _retrieve_remote_mcp_tools(
        self,
        server_url: str,
        headers: dict[str, str],
        provider_entity: MCPProviderEntity,
    ) -> list[Tool]:
        self._calls.append((server_url, headers, provider_entity.id))
        return list(self._static_tools)


def test_tool_provider_mcp_put_updates_provider_in_two_short_sessions(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_provider(sqlite_session_factory)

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
    with sqlite_session_factory() as verify_session:
        updated = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert updated is not None
    assert updated.name == "Updated Docs MCP"
    assert updated.server_identifier == "docs_mcp_v2"
    assert updated.to_entity().decrypt_server_url() == SERVER_URL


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
) -> None:
    _persist_account(sqlite_session_factory)
    _persist_provider(sqlite_session_factory, authed=True)

    discovered = [Tool(name="search_docs", description="Search documentation", inputSchema={"type": "object"})]
    calls: list[tuple[str, dict[str, str], str]] = []
    api = ToolMCPUpdateApi(service_factory=lambda session: _StaticToolsMCPService(session, discovered, calls))

    raw_response = unwrap(api.get)(api, sqlite_session, TENANT_ID, PROVIDER_ID)
    sqlite_session.commit()
    response = ToolProviderApiEntityResponse.model_validate(raw_response)

    assert response.id == PROVIDER_ID
    assert [tool.name for tool in response.tools] == ["search_docs"]
    assert calls == [(SERVER_URL, {}, PROVIDER_ID)]
    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert json.loads(persisted.tools)[0]["name"] == "search_docs"


def test_tool_mcp_auth_post_marks_provider_authed_when_client_connects(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_provider(sqlite_session_factory, authed=False)

    api = ToolMCPAuthApi(
        session_maker=sqlite_session_factory,
        mcp_client_factory=_SuccessfulMCPClient,
    )
    raw_response = unwrap(api.post)(api, MCPAuthPayload(provider_id=PROVIDER_ID), TENANT_ID)
    response = MCPAuthResponse.model_validate(raw_response)

    assert response.result == "success"
    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is True


def test_tool_mcp_auth_post_executes_oauth_actions_on_auth_error(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_provider(sqlite_session_factory, authed=False)
    failing_client = _FailingMCPClient(MCPAuthError("auth required"))

    def _fake_auth(
        provider: MCPProviderEntity,
        authorization_code: str | None = None,
        *,
        resource_metadata_url: str | None = None,
        scope_hint: str | None = None,
    ) -> AuthResult:
        assert provider.id == PROVIDER_ID
        assert authorization_code is None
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

    api = ToolMCPAuthApi(
        session_maker=sqlite_session_factory,
        mcp_client_factory=failing_client,
        auth_handler=_fake_auth,
    )
    raw_response = unwrap(api.post)(api, MCPAuthPayload(provider_id=PROVIDER_ID), TENANT_ID)
    response = MCPAuthResponse.model_validate(raw_response)

    assert response.result == "success"
    assert failing_client.calls[0][0] == SERVER_URL
    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is True
    assert persisted.to_entity().decrypt_credentials()["access_token"] == "tok-123"


# spec: mcp-client/token-refresh-without-a-new-refresh-token-keeps-the-stored-one
def test_tool_mcp_auth_post_refreshes_repeatedly_when_server_issues_no_new_refresh_token(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_provider(sqlite_session_factory, authed=True)
    with sqlite_session_factory.begin() as session:
        MCPToolManageService(session=session).save_oauth_data(
            PROVIDER_ID,
            TENANT_ID,
            {
                "access_token": "access-0",
                "token_type": "Bearer",
                "refresh_token": "long-lived-refresh-token",
                "client_information": {"client_id": "client-id"},
            },
        )

    sent_refresh_tokens: list[str] = []

    def _authorization_server(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/.well-known/oauth-authorization-server":
            return httpx.Response(
                200,
                json={
                    "authorization_endpoint": "https://mcp.example.com/authorize",
                    "token_endpoint": "https://mcp.example.com/token",
                    "response_types_supported": ["code"],
                    "grant_types_supported": ["authorization_code", "refresh_token"],
                },
            )
        if request.url.path == "/token":
            sent_refresh_tokens.extend(parse_qs(request.content.decode())["refresh_token"])
            return httpx.Response(
                200, json={"access_token": f"access-{len(sent_refresh_tokens)}", "token_type": "Bearer"}
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(_authorization_server)) as http_client:
        api = ToolMCPAuthApi(
            session_maker=sqlite_session_factory,
            mcp_client_factory=_FailingMCPClient(MCPAuthError("access token expired")),
            auth_handler=partial(auth, http_get=http_client.get, http_post=http_client.post),
        )
        responses = [unwrap(api.post)(api, MCPAuthPayload(provider_id=PROVIDER_ID), TENANT_ID) for _ in range(2)]

    assert [MCPAuthResponse.model_validate(response).result for response in responses] == ["success", "success"]
    assert sent_refresh_tokens == ["long-lived-refresh-token"] * 2
    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    tokens = persisted.to_entity().retrieve_tokens()
    assert tokens is not None
    assert tokens.access_token == "access-2"
    assert tokens.refresh_token == "long-lived-refresh-token"


def test_tool_mcp_auth_post_clears_credentials_on_refresh_token_error(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_provider(
        sqlite_session_factory,
        authed=True,
        credentials={"access_token": "stale-token"},
    )

    def _fail_refresh(
        provider: MCPProviderEntity,
        authorization_code: str | None = None,
        *,
        resource_metadata_url: str | None = None,
        scope_hint: str | None = None,
    ) -> AuthResult:
        assert provider.id == PROVIDER_ID
        assert authorization_code is None
        assert resource_metadata_url is None
        assert scope_hint is None
        raise MCPRefreshTokenError("refresh expired")

    api = ToolMCPAuthApi(
        session_maker=sqlite_session_factory,
        mcp_client_factory=_FailingMCPClient(MCPAuthError("expired")),
        auth_handler=_fail_refresh,
    )
    with pytest.raises(ValueError, match="Failed to refresh token"):
        unwrap(api.post)(api, MCPAuthPayload(provider_id=PROVIDER_ID), TENANT_ID)

    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is False
    assert persisted.credentials == {}


def test_tool_mcp_auth_post_clears_credentials_on_connection_error(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _persist_provider(
        sqlite_session_factory,
        authed=True,
        credentials={"access_token": "stale-token"},
    )

    api = ToolMCPAuthApi(
        session_maker=sqlite_session_factory,
        mcp_client_factory=_FailingMCPClient(MCPError("connection refused")),
    )
    with pytest.raises(ValueError, match="Failed to connect to MCP server"):
        unwrap(api.post)(api, MCPAuthPayload(provider_id=PROVIDER_ID), TENANT_ID)

    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is False
    assert persisted.credentials == {}


def test_tool_mcp_callback_get_exchanges_code_then_persists_tokens(
    tenant_encryption_app: Flask,
    sqlite_session_factory: sessionmaker[Session],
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

    api = ToolMCPCallbackApi(
        session_maker=sqlite_session_factory,
        callback_handler=_fake_handle_callback,
    )
    with tenant_encryption_app.test_request_context("/mcp/oauth/callback?code=code-123&state=state-xyz"):
        response = api.get()

    assert response.status_code == 302
    assert response.location is not None
    assert response.location.endswith("/oauth-callback")
    with sqlite_session_factory() as verify_session:
        persisted = verify_session.get(MCPToolProvider, PROVIDER_ID)
    assert persisted is not None
    assert persisted.authed is True
    assert persisted.to_entity().decrypt_credentials()["access_token"] == "oauth-access-token"
