"""HTTP surface of knowledge-agent connections: MCP endpoint, OAuth endpoints, discovery."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from flask import Flask, Response
from sqlalchemy import event
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.test import EnvironBuilder

import controllers.mcp.knowledge_agent as module
from controllers.mcp import oauth
from controllers.mcp._http import MAX_BODY
from extensions.application_services.authorization_server import authorization_url_settings
from extensions.application_services.knowledge_agent import (
    build_knowledge_agent_policy,
)
from services.authorization_server.adapters import DCR_RATE_WINDOW_SECONDS
from services.authorization_server.clients import CLIENT_METADATA_MAX_BYTES
from services.authorization_server.contracts import AuthorizationUrls, AuthorizationUrlSettings, OAuthTokens
from services.authorization_server.errors import CONNECTIONS_UNAVAILABLE, OAuthError, OAuthErrorCode
from services.authorization_server.oauth import ACCESS_TOKEN_TTL_SECONDS
from services.knowledge_agent.contracts import KnowledgeAgentPrincipal
from services.knowledge_agent.errors import (
    AgentAccessDisabledError,
    InvalidBearerError,
    KnowledgeAgentError,
    WorkspaceMemberDisabledError,
)
from services.knowledge_agent.mcp_server import KnowledgeAgentMcpServer
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from tests.helpers.unit.knowledge_agent import (
    KNOWLEDGE_FS_FEATURES,
    KNOWLEDGE_FS_RUNTIME,
    SETTINGS,
    FakeKnowledgeDocumentDetail,
    FakeKnowledgeDocuments,
    FakeKnowledgeFacade,
    FakeKnowledgeRuntime,
    FakeKnowledgeTidy,
    SpaceListing,
    World,
    authorize,
    code_form,
    console,
    knowledge_agent_world,
    knowledge_fs_features,
    register,
    token_request,
    world_application_services,
)
from tests.helpers.unit.knowledge_fs_documents import logical_document_page

if TYPE_CHECKING:
    from _typeshed.wsgi import StartResponse, WSGIEnvironment

PRINCIPAL = KnowledgeAgentPrincipal(
    account_id="acct",
    tenant_id="tenant",
    grant_id="grant",
    token_id="token",
    kind="personal",
    client_name="CI",
    control_space_ids=("kb-1",),
)


class StubService:
    """Stands in for the knowledge access service, the authorization server and the MCP server's factory."""

    def __init__(self) -> None:
        self.auth: KnowledgeAgentPrincipal | KnowledgeAgentError = PRINCIPAL
        self.tokens: list[str] = []
        # Each bearer the route counted against its rate limit, then each it authenticated, in order.
        self.steps: list[str] = []
        self.exchanges: list[tuple[dict[str, object], AuthorizationUrls]] = []
        self.revoked: list[dict[str, object]] = []
        self.servers_built: list[str] = []
        self.name_lookups: list[dict[str, object]] = []
        self.facade = FakeKnowledgeFacade()

    def count_against_limit(self, token: str) -> None:
        self.steps.append(f"limit {token}")

    def authenticate(self, token: str) -> KnowledgeAgentPrincipal:
        self.tokens.append(token)
        self.steps.append(f"authenticate {token}")
        if isinstance(self.auth, KnowledgeAgentError):
            raise self.auth
        return self.auth

    def knowledge_bases_for(
        self, principal: KnowledgeAgentPrincipal, *, among: Iterable[str] | None = None
    ) -> set[str]:
        granted = set(principal.control_space_ids)
        return granted if among is None else granted & set(among)

    def require_enabled(self) -> None:
        return None

    def exchange_token(self, form: dict[str, object], urls: AuthorizationUrls) -> OAuthTokens:
        self.exchanges.append((form, urls))
        raise OAuthError(OAuthErrorCode.INVALID_GRANT, "The authorization code is invalid")

    def revoke_token(self, form: dict[str, object]) -> None:
        self.revoked.append(form)

    def list_spaces(self, **query: object) -> SpaceListing:
        self.name_lookups.append(query)
        return SpaceListing()

    def create_mcp_server(self, console_url: str) -> KnowledgeAgentMcpServer:
        self.servers_built.append(console_url)
        return KnowledgeAgentMcpServer(
            facade=self.facade,
            document_detail=FakeKnowledgeDocumentDetail(self.facade),
            documents=FakeKnowledgeDocuments(self.facade),
            tidy=FakeKnowledgeTidy(self.facade),
            spaces=self,
            names=self,
            console_url=console_url,
        )


@dataclass(frozen=True)
class _StubAuthorizationServer:
    server: StubService
    urls: AuthorizationUrlSettings


@dataclass(frozen=True)
class _StubKnowledgeAgent:
    policy: KnowledgeAgentAccessPolicy
    authentication: StubService
    create_mcp_server: Callable[[str], KnowledgeAgentMcpServer]


@dataclass(frozen=True)
class _StubServices:
    authorization_server: _StubAuthorizationServer
    knowledge_agent: _StubKnowledgeAgent


@pytest.fixture
def service(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
) -> StubService:
    """The routes over the stub, behind the deployment's own switches and public URLs as configured per request."""
    stub = StubService()
    config_overrides(
        KNOWLEDGE_AGENT_ACCESS_ENABLED=True,
        SERVICE_API_URL="https://dify.test",
        CONSOLE_WEB_URL="https://cloud.dify.test",
    )
    monkeypatch.setattr(KNOWLEDGE_FS_FEATURES, lambda: knowledge_fs_features(enabled=True))
    policy = build_knowledge_agent_policy(database_client=sqlite_session_factory)

    def services() -> _StubServices:
        urls = authorization_url_settings()
        return _StubServices(
            authorization_server=_StubAuthorizationServer(server=stub, urls=urls),
            knowledge_agent=_StubKnowledgeAgent(
                policy=policy,
                authentication=stub,
                create_mcp_server=lambda root: stub.create_mcp_server(urls.console_web_url or root),
            ),
        )

    for route in (module, oauth):
        monkeypatch.setattr(route, "application_services", services)
    monkeypatch.setattr(module, "enforce_bearer_rate_limit", stub.count_against_limit)
    return stub


def _post(app: Flask, body: dict[str, object], headers: dict[str, str] | None = None) -> Response:
    with app.test_request_context(
        "/mcp/knowledge",
        method="POST",
        data=json.dumps(body),
        headers={"Content-Type": "application/json", **(headers or {})},
        base_url="https://dify.test",
    ):
        return module.KnowledgeAgentMcpApi().post()


# spec: knowledge-agent-access/no-token
def test_unauthenticated_requests_get_a_discovery_challenge(app: Flask, service: StubService) -> None:
    response = _post(app, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response.status_code == 401
    assert (
        'resource_metadata="https://dify.test/.well-known/oauth-protected-resource/mcp/knowledge"'
        in response.headers["WWW-Authenticate"]
    )
    assert service.tokens == []


def test_invalid_tokens_and_disabled_workspaces_are_refused(app: Flask, service: StubService) -> None:
    service.auth = InvalidBearerError()
    response = _post(app, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, {"Authorization": "Bearer dfok_x"})
    assert response.status_code == 401
    assert 'error="invalid_token"' in response.headers["WWW-Authenticate"]
    assert json.loads(response.get_data()) == {
        "error": "invalid_token",
        "error_description": "The access token is invalid or expired",
    }
    service.auth = AgentAccessDisabledError()
    response = _post(app, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, {"Authorization": "Bearer dfok_x"})
    assert response.status_code == 403
    assert "WWW-Authenticate" not in response.headers
    assert json.loads(response.get_data()) == {
        "error": "agent_access_disabled",
        "error_description": "Agent access is turned off for this workspace",
    }
    service.auth = WorkspaceMemberDisabledError()
    response = _post(app, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, {"Authorization": "Bearer dfok_x"})
    assert response.status_code == 403
    assert "WWW-Authenticate" not in response.headers
    assert json.loads(response.get_data()) == {
        "error": "workspace_member_disabled",
        "error_description": "Your access to this workspace is disabled",
    }


def test_a_disabled_workspace_seat_is_refused_without_a_bearer_challenge(app: Flask, service: StubService) -> None:
    service.auth = WorkspaceMemberDisabledError()
    response = _post(app, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, {"Authorization": "Bearer dfok_x"})
    assert response.status_code == 403
    assert "WWW-Authenticate" not in response.headers
    assert json.loads(response.get_data()) == {
        "error": "workspace_member_disabled",
        "error_description": "Your access to this workspace is disabled",
    }


# spec: knowledge-agent-access/revoked-or-unknown-token
def test_a_bearer_is_counted_against_its_rate_limit_before_it_is_authenticated(
    app: Flask, service: StubService
) -> None:
    service.auth = InvalidBearerError()
    _post(app, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    _post(app, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, {"Authorization": "Bearer dfok_x"})
    assert service.steps == ["limit dfok_x", "authenticate dfok_x"]


# spec: knowledge-agent-access/list-tools
# spec: knowledge-agent-access/messages-notifications-and-other-methods
def test_tools_list_over_stateless_http(app: Flask, service: StubService) -> None:
    response = _post(
        app,
        {"jsonrpc": "2.0", "id": 7, "method": "tools/list"},
        {"Authorization": "Bearer dfok_token", "MCP-Protocol-Version": "2025-06-18"},
    )
    assert response.status_code == 200
    body = json.loads(response.get_data())
    assert body["id"] == 7
    assert len(body["result"]["tools"]) == 11
    assert service.tokens == ["dfok_token"]
    notification = _post(
        app, {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"Authorization": "Bearer dfok_x"}
    )
    assert notification.status_code == 202


# spec: knowledge-agent-access/allowed-origins
# spec: knowledge-agent-access/browser-page-from-another-site
@pytest.mark.usefixtures("service")
def test_foreign_origins_get_and_delete_are_refused(app: Flask) -> None:
    foreign = _post(app, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, {"Origin": "https://evil.example"})
    assert foreign.status_code == 403
    allowed = _post(
        app,
        {"jsonrpc": "2.0", "id": 1, "method": "ping"},
        {"Origin": "https://cloud.dify.test", "Authorization": "Bearer dfok_x"},
    )
    assert allowed.status_code == 200
    with app.test_request_context("/mcp/knowledge", method="GET"):
        assert module.KnowledgeAgentMcpApi().get().status_code == 405
        assert module.KnowledgeAgentMcpApi().delete().status_code == 405


# spec: knowledge-agent-access/feature-disabled
@pytest.mark.usefixtures("service")
def test_the_endpoint_disappears_when_the_deployment_switch_is_off(
    app: Flask, config_overrides: Callable[..., None]
) -> None:
    config_overrides(KNOWLEDGE_AGENT_ACCESS_ENABLED=False)
    response = _post(app, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, {"Authorization": "Bearer dfok_x"})
    assert response.status_code == 404


def test_token_errors_use_the_oauth_error_shape(app: Flask, service: StubService) -> None:
    with app.test_request_context(
        "/mcp/knowledge/oauth/token",
        method="POST",
        data="grant_type=authorization_code&code=x&client_id=y",
        content_type="application/x-www-form-urlencoded",
    ):
        response = oauth.McpOAuthTokenApi().post()
    assert response.status_code == 400
    assert json.loads(response.get_data()) == {
        "error": "invalid_grant",
        "error_description": "The authorization code is invalid",
    }
    form, urls = service.exchanges[0]
    assert form == {"grant_type": "authorization_code", "code": "x", "client_id": "y"}
    assert urls.token == "https://dify.test/openapi/v1/oauth/token"


# spec: knowledge-agent-access/agent-revokes-its-own-token
def test_revocation_always_answers_200(app: Flask, service: StubService) -> None:
    with app.test_request_context(
        "/mcp/knowledge/oauth/revoke",
        method="POST",
        data="token=dfokr_unknown",
        content_type="application/x-www-form-urlencoded",
    ):
        response = oauth.McpOAuthRevokeApi().post()
    assert response.status_code == 200
    assert service.revoked == [{"token": "dfokr_unknown"}]


# -- End to end: the real service behind the routes ------------------------------------------------


def _document_facade() -> FakeKnowledgeFacade:
    """The facade answering the one operation these tests reach; it records who each call ran as."""
    facade = FakeKnowledgeFacade()
    facade.answers["list_logical_documents"] = logical_document_page(
        {
            "data": [
                {
                    "active": None,
                    "createdAt": "2026-10-01T08:00:00Z",
                    "id": "doc-1",
                    "knowledgeSpaceId": "space-1",
                    "rowVersion": 1,
                    "status": "ready",
                    "title": "Handbook",
                    "updatedAt": "2026-11-01T00:00:00Z",
                    "userMetadata": {},
                }
            ],
            "nextCursor": None,
        }
    )
    return facade


@pytest.fixture
def world(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[World, FakeKnowledgeFacade]]:
    """The routes wired to the real access service over the service tests' doubles."""
    facade = _document_facade()
    monkeypatch.setattr(module, "enforce_bearer_rate_limit", lambda _token: None)
    monkeypatch.setattr(KNOWLEDGE_FS_RUNTIME, lambda _maker: FakeKnowledgeRuntime(facade=facade))
    with knowledge_agent_world(sqlite_session_factory) as built:
        services = world_application_services(built, facade)
        for route in (module, oauth):
            monkeypatch.setattr(route, "application_services", lambda: services)
        yield built, facade


def _call_tool(app: Flask, token: str, name: str, arguments: dict[str, object]) -> Response:
    return _post(
        app,
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}},
        {"Authorization": f"Bearer {token}"},
    )


def _token_request(app: Flask, form: dict[str, str]) -> Response:
    with app.test_request_context("/mcp/knowledge/oauth/token", method="POST", data=form, base_url="https://dify.test"):
        return oauth.McpOAuthTokenApi().post()


# spec: knowledge-agent-access/a-knowledge-base-the-member-can-read-but-did-not-choose
# spec: knowledge-agent-access/delete-a-personal-token
# spec: knowledge-agent-access/revoked-personal-token
def test_a_personal_token_reads_its_bases_and_nothing_else_until_it_is_revoked(
    app: Flask, world: tuple[World, FakeKnowledgeFacade]
) -> None:
    built, facade = world
    created = built.agent_connections.create_personal_token(console(built), token_request("kb-handbook", name="CI"))
    token = created.token

    listed = _call_tool(app, token, "list_documents", {"knowledgeBaseId": "kb-handbook"})
    assert listed.status_code == 200
    result = json.loads(listed.get_data())["result"]
    assert result["structuredContent"]["documents"][0]["id"] == "doc-1"
    assert facade.calls == [
        (
            "list_logical_documents",
            {
                "tenant_id": built.tenant,
                "account_id": built.member,
                "control_space_id": "kb-handbook",
                "cursor": None,
                "limit": 50,
            },
        )
    ]

    # A base the member can read but did not choose for this token, under either spelling.
    spellings: list[dict[str, object]] = [{"knowledgeBaseId": "kb-finance"}, {"knowledge_base_id": "kb-finance"}]
    for arguments in spellings:
        refused = json.loads(_call_tool(app, token, "list_documents", arguments).get_data())["result"]
        assert refused["isError"] is True
    assert len(facade.calls) == 1

    built.agent_connections.revoke_grant(console(built), created.grant.id)
    revoked = _call_tool(app, token, "list_documents", {"knowledgeBaseId": "kb-handbook"})
    assert revoked.status_code == 401
    assert 'error="invalid_token"' in revoked.headers["WWW-Authenticate"]
    assert json.loads(revoked.get_data())["error"] == "invalid_token"
    assert len(facade.calls) == 1


# spec: knowledge-agent-access/authorization-code-replayed
def test_the_token_endpoint_redeems_a_code_once_and_a_replay_ends_the_connection(
    app: Flask, world: tuple[World, FakeKnowledgeFacade]
) -> None:
    built, _ = world
    flow = authorize(built, client_id=register(built), spaces=["kb-handbook"])

    issued = _token_request(app, code_form(flow))
    assert issued.status_code == 200
    assert issued.headers["Cache-Control"] == "no-store"
    assert issued.headers["Pragma"] == "no-cache"
    tokens = json.loads(issued.get_data())
    assert list(tokens) == ["access_token", "token_type", "expires_in", "refresh_token", "scope"]
    assert tokens["token_type"] == "Bearer"
    assert tokens["expires_in"] == ACCESS_TOKEN_TTL_SECONDS
    assert tokens["scope"] == "knowledge:read"
    assert (
        _call_tool(app, tokens["access_token"], "list_documents", {"knowledgeBaseId": "kb-handbook"}).status_code == 200
    )

    replay = _token_request(app, code_form(flow))
    assert replay.status_code == 400
    assert json.loads(replay.get_data()) == {
        "error": "invalid_grant",
        "error_description": "The authorization code was already used",
    }
    after = _call_tool(app, tokens["access_token"], "list_documents", {"knowledgeBaseId": "kb-handbook"})
    assert after.status_code == 401


# spec: knowledge-agent-access/plain-http-redirect-to-a-remote-host
@pytest.mark.usefixtures("world")
def test_registration_answers_201_and_reports_bad_metadata_and_the_rate_limit(app: Flask) -> None:
    def post(body: object) -> Response:
        with app.test_request_context(
            "/mcp/knowledge/oauth/register",
            method="POST",
            json=body,
            environ_base={"REMOTE_ADDR": "10.1.1.1"},
        ):
            return oauth.McpOAuthRegisterApi().post()

    created = post({"client_name": "Codex", "redirect_uris": ["http://localhost/callback"]})
    assert created.status_code == 201
    registered = json.loads(created.get_data())
    assert registered["client_id"].startswith("dfokc_")
    assert isinstance(registered["client_id_issued_at"], int)
    assert {key: value for key, value in registered.items() if key not in {"client_id", "client_id_issued_at"}} == {
        "client_name": "Codex",
        "redirect_uris": ["http://localhost/callback"],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    assert list(registered)[:2] == ["client_id", "client_id_issued_at"]

    bad = post({"redirect_uris": ["http://evil.example/cb"]})
    assert bad.status_code == 400
    assert json.loads(bad.get_data())["error"] == "invalid_redirect_uri"

    limited = None
    for _ in range(25):
        limited = post({"redirect_uris": ["http://localhost/callback"]})
        if limited.status_code != 201:
            break
    assert limited is not None
    assert limited.status_code == 429
    assert json.loads(limited.get_data())["error"] == "slow_down"
    assert limited.headers["Retry-After"] == str(DCR_RATE_WINDOW_SECONDS)
    assert limited.headers["Cache-Control"] == "no-store"
    assert "Retry-After" not in bad.headers


# spec: knowledge-agent-access/deployment-ceiling
def test_registration_reports_the_deployment_wide_ceiling_with_retry_after(
    app: Flask, world: tuple[World, FakeKnowledgeFacade]
) -> None:
    built, _ = world
    built.redis.set("authorization_server:dcr-global", str(SETTINGS.client_registrations_per_hour), ex=1500, nx=True)
    with app.test_request_context(
        "/mcp/knowledge/oauth/register",
        method="POST",
        json={"redirect_uris": ["http://localhost/callback"]},
        environ_base={"REMOTE_ADDR": "10.1.1.1"},
    ):
        refused = oauth.McpOAuthRegisterApi().post()
    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "1500"
    assert json.loads(refused.get_data()) == {
        "error": "temporarily_unavailable",
        "error_description": "Client registration is temporarily unavailable; try again later",
    }


def test_registration_is_limited_by_the_address_the_shared_helper_reports(
    app: Flask, world: tuple[World, FakeKnowledgeFacade]
) -> None:
    """``extract_remote_ip`` is the WSGI address: forwarded only when the proxy middleware is on."""
    built, _ = world

    def environ() -> WSGIEnvironment:
        return EnvironBuilder(
            "/mcp/knowledge/oauth/register",
            method="POST",
            json={"redirect_uris": ["http://localhost/callback"]},
            headers=[("X-Forwarded-For", "203.0.113.9")],
            environ_base={"REMOTE_ADDR": "172.18.0.5"},
        ).get_environ()

    def register_app(environ: WSGIEnvironment, _start_response: StartResponse) -> Iterable[bytes]:
        with app.request_context(environ):
            assert oauth.McpOAuthRegisterApi().post().status_code == 201
        return []

    def _ignore_start(*_args: object) -> Callable[[bytes], object]:
        return lambda _data: None

    # Default deployment: the header is not trusted, the key is the proxy's socket address.
    register_app(environ(), _ignore_start)
    assert built.redis.values["authorization_server:dcr:172.18.0.5"] == 1
    assert "authorization_server:dcr:203.0.113.9" not in built.redis.values

    # RESPECT_XFORWARD_HEADERS_ENABLED installs exactly this middleware (extensions/ext_proxy_fix.py).
    ProxyFix(register_app, x_for=1, x_port=1)(environ(), _ignore_start)
    assert built.redis.values["authorization_server:dcr:203.0.113.9"] == 1
    assert built.redis.values["authorization_server:dcr:172.18.0.5"] == 1


# -- Public URLs and the Host header -----------------------------------------------------------------


def _post_from(app: Flask, *, host: str, origin: str | None) -> Response:
    """A `ping` reaching the endpoint under ``host`` (what the caller put in the Host header)."""
    headers = {"Content-Type": "application/json", "Authorization": "Bearer dfok_x"}
    if origin is not None:
        headers["Origin"] = origin
    with app.test_request_context(
        "/mcp/knowledge",
        method="POST",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
        headers=headers,
        base_url=host,
    ):
        return module.KnowledgeAgentMcpApi().post()


# spec: knowledge-agent-access/allowed-origins
# spec: knowledge-agent-access/browser-page-from-another-site
@pytest.mark.usefixtures("service")
def test_the_request_host_never_enters_the_origin_allow_list(app: Flask, config_overrides: Callable[..., None]) -> None:
    """Regression: the Host header was allow-listed, so a rebinding page (Origin == Host) got through."""
    # Configured: only the configured origins, whatever host the request names.
    rebinding = _post_from(app, host="http://attacker.example:5001", origin="http://attacker.example:5001")
    assert rebinding.status_code == 403
    assert json.loads(rebinding.get_data())["error"] == "forbidden_origin"
    assert _post_from(app, host="http://attacker.example:5001", origin="https://cloud.dify.test").status_code == 200
    assert _post_from(app, host="https://dify.test", origin="https://dify.test/").status_code == 200
    assert _post_from(app, host="https://dify.test", origin="http://localhost:3000").status_code == 403

    # Nothing configured: still not the request host; loopback origins and CLI agents keep working.
    config_overrides(SERVICE_API_URL="", CONSOLE_WEB_URL="")
    assert (
        _post_from(app, host="http://attacker.example:5001", origin="http://attacker.example:5001").status_code == 403
    )
    assert _post_from(app, host="http://localhost:5001", origin="http://attacker.example:5001").status_code == 403
    for local in ("http://localhost:3000", "http://127.0.0.1:6274", "http://[::1]:3000"):
        assert _post_from(app, host="http://localhost:5001", origin=local).status_code == 200
    assert _post_from(app, host="http://192.168.1.20:5001", origin=None).status_code == 200
    # An origin that does not parse, or the opaque one, is not a loopback origin.
    for opaque in ("http://[::1", "null"):
        assert _post_from(app, host="http://localhost:5001", origin=opaque).status_code == 403


# -- Request body cap --------------------------------------------------------------------------------


class _CountingBody:
    """A request body of ``size`` bytes that counts what is taken from it."""

    def __init__(self, size: int) -> None:
        self.left = size
        self.taken = 0

    def read(self, size: int = -1) -> bytes:
        count = self.left if size is None or size < 0 else min(size, self.left)
        self.left -= count
        self.taken += count
        return b" " * count

    def readline(self, size: int = -1) -> bytes:
        return self.read(size)


# spec: knowledge-agent-access/number-of-redirect-addresses
@pytest.mark.usefixtures("world")
def test_a_registration_body_over_the_client_metadata_cap_is_refused(app: Flask) -> None:
    """A registration is capped like a metadata document, since it no longer has a redirect URI count."""
    with app.test_request_context(
        "/openapi/v1/oauth/register",
        method="POST",
        json={"redirect_uris": ["http://localhost/callback"], "client_name": "n" * CLIENT_METADATA_MAX_BYTES},
        environ_base={"REMOTE_ADDR": "10.1.1.2"},
    ):
        refused = oauth.McpOAuthRegisterApi().post()
    assert refused.status_code == 413
    assert json.loads(refused.get_data())["error"] == "payload_too_large"


def _oversized(
    app: Flask, path: str, view: Callable[[], Response], *, declared: bool, content_type: str = "application/json"
) -> tuple[Response, _CountingBody]:
    body = _CountingBody(3 * MAX_BODY)
    environ = EnvironBuilder(
        path,
        method="POST",
        content_type=content_type,
        headers=[("Authorization", "Bearer dfok_x")],
        base_url="https://dify.test",
    ).get_environ()
    environ["wsgi.input"] = body
    if declared:
        environ["CONTENT_LENGTH"] = str(body.left)
    else:
        # Chunked transfer: no declared length; the server marks the stream as terminated.
        environ.pop("CONTENT_LENGTH", None)
        environ["wsgi.input_terminated"] = True
    with app.request_context(environ):
        return view(), body


# spec: knowledge-agent-access/oversized-body
@pytest.mark.usefixtures("service")
@pytest.mark.parametrize("declared", [True, False], ids=["content-length", "chunked"])
def test_oversized_bodies_are_refused_without_being_loaded(app: Flask, declared: bool) -> None:
    """Regression: the whole body was read into memory and cut to the cap afterwards."""
    views: list[tuple[str, Callable[[], Response], str]] = [
        ("/mcp/knowledge", lambda: module.KnowledgeAgentMcpApi().post(), "application/json"),
        ("/mcp/knowledge/oauth/register", lambda: oauth.McpOAuthRegisterApi().post(), "application/json"),
        (
            "/mcp/knowledge/oauth/token",
            lambda: oauth.McpOAuthTokenApi().post(),
            "application/x-www-form-urlencoded",
        ),
        (
            "/mcp/knowledge/oauth/revoke",
            lambda: oauth.McpOAuthRevokeApi().post(),
            "application/x-www-form-urlencoded",
        ),
    ]
    for path, view, content_type in views:
        response, body = _oversized(app, path, view, declared=declared, content_type=content_type)
        assert response.status_code == 413, path
        # A declared length is refused before anything is read; otherwise reading stops at the cap.
        assert body.taken <= (0 if declared else MAX_BODY + 1), path
        assert json.loads(response.get_data())["error"] in {"payload_too_large", "invalid_request"}


# spec: knowledge-agent-access/oversized-body
def test_a_body_of_exactly_the_cap_is_still_read(app: Flask, service: StubService) -> None:
    padding = " " * (MAX_BODY - len('{"jsonrpc":"2.0","id":1,"method":"ping"}'))
    with app.test_request_context(
        "/mcp/knowledge",
        method="POST",
        data='{"jsonrpc":"2.0","id":1,"method":"ping"}' + padding,
        headers={"Content-Type": "application/json", "Authorization": "Bearer dfok_x"},
        base_url="https://dify.test",
    ):
        response = module.KnowledgeAgentMcpApi().post()
    assert response.status_code == 200
    assert service.tokens == ["dfok_x"]


# -- Cost of a request -------------------------------------------------------------------------------


def test_a_tool_call_costs_three_statements_and_two_permission_lookups(
    app: Flask, world: tuple[World, FakeKnowledgeFacade], sqlite_session_factory: sessionmaker[Session]
) -> None:
    """Pins the per-request cost so it cannot creep back up (it was seven statements and more).

    Nothing is cached to get there: the bearer, the connection, the member, the workspace switch
    and the knowledge base's sharing are all still read on this very request.
    """
    built, facade = world
    created = built.agent_connections.create_personal_token(
        console(built), token_request("kb-handbook", "kb-finance", name="CI")
    )
    token = created.token
    # The first request also stamps last use.
    assert _call_tool(app, token, "list_documents", {"knowledgeBaseId": "kb-handbook"}).status_code == 200

    statements: list[str] = []

    def record(_connection: object, _cursor: object, statement: str, *_rest: object) -> None:
        statements.append(statement)

    engine = sqlite_session_factory.kw["bind"]
    built.spaces.calls.clear()
    event.listen(engine, "before_cursor_execute", record)
    try:
        listed = _call_tool(app, token, "list_documents", {"knowledgeBaseId": "kb-handbook"})
        typical = list(statements)
        typical_lookups = list(built.spaces.calls)
        statements.clear()
        built.spaces.calls.clear()
        # The protocol's own methods and a base outside the connection resolve no knowledge base.
        for method in ("ping", "tools/list"):
            _post(app, {"jsonrpc": "2.0", "id": 1, "method": method}, {"Authorization": f"Bearer {token}"})
        _call_tool(app, token, "list_documents", {"knowledgeBaseId": "kb-board"})
        cheap_lookups = list(built.spaces.calls)
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert listed.status_code == 200
    assert len(facade.calls) == 2
    assert len(typical) == 3, typical
    assert all(statement.lstrip().upper().startswith("SELECT") for statement in typical)
    assert "JOIN oauth_grants" in typical[1]
    assert typical_lookups == [("readable", ("kb-handbook",)), ("blocked", ("kb-handbook",))]
    assert cheap_lookups == []
    assert len(statements) == 3 * 3, statements

    # Still nothing cached: revocation and unsharing apply to the very next request.
    built.spaces.readable_ids.discard("kb-handbook")
    refused = json.loads(_call_tool(app, token, "list_documents", {"knowledgeBaseId": "kb-handbook"}).get_data())
    assert refused["result"]["isError"] is True
    built.agent_connections.revoke_grant(console(built), created.grant.id)
    assert _call_tool(app, token, "list_documents", {"knowledgeBaseId": "kb-handbook"}).status_code == 401


# -- What the endpoint refuses before a tool runs ----------------------------------------------------


def _post_raw(app: Flask, data: str, headers: dict[str, str] | None = None) -> Response:
    with app.test_request_context(
        "/mcp/knowledge",
        method="POST",
        data=data,
        headers={"Content-Type": "application/json", "Authorization": "Bearer dfok_x", **(headers or {})},
        base_url="https://dify.test",
    ):
        return module.KnowledgeAgentMcpApi().post()


@pytest.mark.parametrize(
    ("header", "token"),
    [("Basic dfok_x", None), ("Bearer", None), ("Bearer    ", None), ("dfok_x", None), ("bearer   dfok_x  ", "dfok_x")],
)
# spec: knowledge-agent-access/no-token
def test_only_a_bearer_token_is_authenticated(app: Flask, service: StubService, header: str, token: str | None) -> None:
    response = _post_raw(app, '{"jsonrpc":"2.0","id":1,"method":"ping"}', {"Authorization": header})
    if token is None:
        assert response.status_code == 401
        assert json.loads(response.get_data()) == {
            "error": "unauthorized",
            "error_description": "Sign in to use the knowledge base",
        }
        assert response.headers["WWW-Authenticate"].endswith('scope="knowledge:read"')
        assert response.headers["Cache-Control"] == "no-store"
        assert service.tokens == []
    else:
        assert response.status_code == 200
        assert service.tokens == [token]


@pytest.mark.parametrize(
    ("body", "code", "message"),
    [
        ('{"jsonrpc": "2.0", "id": 1, "method": ', -32700, "Parse error"),
        ("tools/list", -32700, "Parse error"),
        ("", -32600, "Invalid request"),
        ("null", -32600, "Invalid request"),
        ('"ping"', -32600, "Invalid request"),
        # Batches were removed from the protocol; an array is not a request.
        ('[{"jsonrpc": "2.0", "id": 1, "method": "ping"}]', -32600, "Invalid request"),
    ],
)
# spec: knowledge-agent-access/malformed-body
# spec: knowledge-agent-access/unknown-tool-or-method
def test_a_body_that_is_not_one_json_rpc_message_is_a_400(
    app: Flask, service: StubService, body: str, code: int, message: str
) -> None:
    response = _post_raw(app, body)
    assert response.status_code == 400
    assert json.loads(response.get_data()) == {
        "jsonrpc": "2.0",
        "id": None,
        "error": {"code": code, "message": message},
    }
    # The caller was authenticated first: an anonymous caller learns nothing about parsing.
    assert service.tokens == ["dfok_x"]


# spec: knowledge-agent-access/unsupported-protocol-version
def test_an_unsupported_protocol_version_header_is_refused_except_on_initialize(
    app: Flask, service: StubService
) -> None:
    old = {"MCP-Protocol-Version": "1999-01-01"}
    refused = _post_raw(app, '{"jsonrpc":"2.0","id":"req-9","method":"tools/list"}', old)
    assert refused.status_code == 400
    assert json.loads(refused.get_data()) == {
        "jsonrpc": "2.0",
        "id": "req-9",
        "error": {"code": -32600, "message": "Unsupported MCP-Protocol-Version: 1999-01-01"},
    }
    # Initialize negotiates in its body, so the header is not what decides.
    initialize = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"1999-01-01"}}'
    negotiated = _post_raw(app, initialize, old)
    assert negotiated.status_code == 200
    assert json.loads(negotiated.get_data())["result"]["protocolVersion"] == "2025-06-18"
    for supported in ("2024-11-05", "2025-03-26", "2025-06-18", ""):
        accepted = _post_raw(app, '{"jsonrpc":"2.0","id":1,"method":"ping"}', {"MCP-Protocol-Version": supported})
        assert accepted.status_code == 200
    assert len(service.tokens) == 6


# spec: knowledge-agent-access/feature-disabled
def test_the_endpoint_answers_404_while_agent_knowledge_base_is_off(
    app: Flask, service: StubService, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(KNOWLEDGE_FS_FEATURES, lambda: knowledge_fs_features(enabled=False))
    response = _post_raw(app, '{"jsonrpc":"2.0","id":1,"method":"tools/list"}')
    assert response.status_code == 404
    assert json.loads(response.get_data()) == {"error": "not_found", "error_description": CONNECTIONS_UNAVAILABLE}
    assert service.servers_built == []
    assert service.tokens == []


# spec: knowledge-agent-access/messages-notifications-and-other-methods
def test_get_and_delete_say_which_method_to_use(app: Flask) -> None:
    with app.test_request_context("/mcp/knowledge", method="GET"):
        for response in (module.KnowledgeAgentMcpApi().get(), module.KnowledgeAgentMcpApi().delete()):
            assert response.status_code == 405
            assert response.headers["Allow"] == "POST"
            assert json.loads(response.get_data()) == {"error": "method_not_allowed", "error_description": "Use POST"}


# -- OAuth endpoints: body formats -------------------------------------------------------------------


def _oauth_post(app: Flask, path: str, view: Callable[[], Response], data: str, content_type: str) -> Response:
    with app.test_request_context(
        f"/mcp/knowledge/oauth/{path}",
        method="POST",
        data=data,
        content_type=content_type,
        base_url="https://dify.test",
    ):
        return view()


def test_the_token_endpoint_also_takes_a_json_object(app: Flask, service: StubService) -> None:
    form = {"grant_type": "authorization_code", "code": "x", "client_id": "y"}
    view = oauth.McpOAuthTokenApi().post
    for content_type in ("application/json", "application/vnd.api+json"):
        response = _oauth_post(app, "token", view, json.dumps(form), content_type)
        assert json.loads(response.get_data())["error"] == "invalid_grant"
    assert [exchanged for exchanged, _ in service.exchanges] == [form, form]
    # An empty JSON body is an empty form: the service says what is missing.
    _oauth_post(app, "token", view, "", "application/json")
    assert service.exchanges[-1][0] == {}

    for body in ("{not json", "[]", '"grant_type=refresh_token"', "null", "7"):
        refused = _oauth_post(app, "token", view, body, "application/json")
        assert refused.status_code == 400
        assert json.loads(refused.get_data()) == {
            "error": "invalid_request",
            "error_description": "Body must be a JSON object",
        }
        assert refused.headers["Cache-Control"] == "no-store"
    assert len(service.exchanges) == 3


def test_revocation_reports_a_missing_token_and_takes_json_too(
    app: Flask, world: tuple[World, FakeKnowledgeFacade]
) -> None:
    built, _ = world
    token = built.agent_connections.create_personal_token(console(built), token_request("kb-handbook", name="CI")).token
    view = oauth.McpOAuthRevokeApi().post

    missing = _oauth_post(app, "revoke", view, "token_type_hint=access_token", "application/x-www-form-urlencoded")
    assert missing.status_code == 400
    assert json.loads(missing.get_data()) == {"error": "invalid_request", "error_description": "token is required"}
    assert _call_tool(app, token, "list_documents", {"knowledgeBaseId": "kb-handbook"}).status_code == 200

    revoked = _oauth_post(app, "revoke", view, json.dumps({"token": token}), "application/json")
    assert revoked.status_code == 200
    assert revoked.get_data() == b""
    assert _call_tool(app, token, "list_documents", {"knowledgeBaseId": "kb-handbook"}).status_code == 401


@pytest.mark.usefixtures("world")
@pytest.mark.parametrize(
    ("data", "content_type"),
    [
        ("redirect_uris=http://localhost/callback", "application/x-www-form-urlencoded"),
        ('{"redirect_uris": ["http://localhost/callback"]', "application/json"),
        ('["http://localhost/callback"]', "application/json"),
        ("", "application/json"),
        ('{"redirect_uris": ["http://localhost/callback"]}', "text/plain"),
    ],
)
def test_registration_takes_a_json_object_and_nothing_else(app: Flask, data: str, content_type: str) -> None:
    response = _oauth_post(app, "register", oauth.McpOAuthRegisterApi().post, data, content_type)
    assert response.status_code == 400
    assert json.loads(response.get_data()) == {
        "error": "invalid_client_metadata",
        "error_description": "Body must be a JSON object",
    }


# spec: knowledge-agent-access/feature-disabled
def test_registration_is_a_404_while_the_deployment_switch_is_off(
    app: Flask, world: tuple[World, FakeKnowledgeFacade]
) -> None:
    built, _ = world
    built.deployment.on = False
    body = json.dumps({"redirect_uris": ["http://localhost/callback"]})
    view = oauth.McpOAuthRegisterApi().post
    response = _oauth_post(app, "register", view, body, "application/json")
    assert response.status_code == 404
    assert json.loads(response.get_data()) == {
        "error": "agent_access_unavailable",
        "error_description": "MCP connections are not enabled",
    }
    # Refused before it was counted or stored.
    assert built.redis.values == {}
    built.deployment.on = True
    assert _oauth_post(app, "register", view, body, "application/json").status_code == 201
