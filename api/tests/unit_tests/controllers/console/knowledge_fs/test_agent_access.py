"""Console routes of knowledge-agent connections."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TypedDict
from urllib.parse import parse_qs, urlsplit

import pytest
from flask import Flask
from sqlalchemy.orm import Session, sessionmaker

import controllers.console.knowledge_fs.agent_access as module
from controllers.console.knowledge_fs import request_checks
from controllers.console.knowledge_fs.error import KnowledgeFSDisabledHTTPError
from controllers.console.knowledge_fs.request_checks import knowledge_fs_enabled
from enums.account import TenantAccountRole
from libs.exception import RelayedHTTPError
from libs.login import AccountWithTenant
from machinery.context import RequestContext
from services.authorization_server.authorization import AuthorizationServer
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.contracts import AccessError, utcnow
from services.authorization_server.tokens import GrantStore
from services.knowledge_agent import knowledge_agent_urls
from services.knowledge_agent.access_service import KnowledgeAgentPrincipal
from services.knowledge_agent.grants import KnowledgeAgentGrantConsole
from services.knowledge_agent.oauth import DCR_CLIENT_ID_PREFIX
from services.knowledge_agent.policy import KnowledgeAgentAccessPolicy
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE, KnowledgeAgentResourcePolicy
from services.knowledge_fs.agent_access.adapters import KnowledgeAgentConnections, KnowledgeAgentConsent
from tests.helpers.unit.knowledge_agent import (
    CALLBACK,
    World,
    console_account,
    knowledge_agent_world,
    knowledge_fs_features,
    pkce,
    register,
)


def test_access_errors_keep_their_code_status_and_details() -> None:
    with pytest.raises(RelayedHTTPError) as error, module._agent_errors():
        raise AccessError(
            422, "knowledge_base_agent_access_blocked", "Agent access is turned off", {"knowledge_base_ids": ["kb-2"]}
        )
    assert error.value.code == 422
    assert error.value.data == {
        "code": "knowledge_base_agent_access_blocked",
        "message": "Agent access is turned off",
        "status": 422,
        "details": {"knowledge_base_ids": ["kb-2"]},
    }


@dataclass(frozen=True)
class _KnowledgeFS:
    agent_connections: KnowledgeAgentConnections
    agent_consent: KnowledgeAgentConsent


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


def _knowledge_fs(world: World) -> _KnowledgeFS:
    """The console use cases over the same records, Redis and spaces as the world's MCP service."""
    policy = KnowledgeAgentAccessPolicy(
        session_maker=world.sessions, spaces=world.spaces, enabled=lambda: world.deployment.on
    )
    tokens = GrantStore(spec=KNOWLEDGE_RESOURCE, redis_client=world.redis, clock=utcnow)
    clients = ClientRegistry(
        session_maker=world.sessions,
        redis_client=world.redis,
        fetch_client_metadata=None,
        client_id_prefix=DCR_CLIENT_ID_PREFIX,
        clock=utcnow,
    )
    return _KnowledgeFS(
        agent_connections=KnowledgeAgentConnections(
            grants=KnowledgeAgentGrantConsole(session_maker=world.sessions, tokens=tokens, policy=policy, clock=utcnow)
        ),
        agent_consent=KnowledgeAgentConsent(
            server=AuthorizationServer(
                spec=KNOWLEDGE_RESOURCE,
                policy=KnowledgeAgentResourcePolicy(policy),
                session_maker=world.sessions,
                redis_client=world.redis,
                clients=clients,
                tokens=tokens,
                clock=utcnow,
            )
        ),
    )


# -- End to end: the real service behind the routes ------------------------------------------------


class SignedIn:
    """Who the Console request is from: the member at first; tests switch to the other account."""

    def __init__(self, world: World) -> None:
        self.world = world
        self.account_id = world.member
        self.role: TenantAccountRole | None = TenantAccountRole.NORMAL

    def as_other(self, role: TenantAccountRole | None) -> None:
        self.account_id, self.role = self.world.admin, role

    def current(self) -> AccountWithTenant:
        return AccountWithTenant(console_account(self.account_id, self.role), self.world.tenant)


@pytest.fixture
def signed_in(sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> Iterator[SignedIn]:
    monkeypatch.setattr("libs.oauth_bearer.enforce_bearer_rate_limit", lambda _hash: None)
    monkeypatch.setattr(request_checks, "get_knowledge_fs_features", lambda: knowledge_fs_features(enabled=True))
    with knowledge_agent_world(sqlite_session_factory) as world:
        session = SignedIn(world)
        services = _Services(knowledge_fs=_knowledge_fs(world))
        monkeypatch.setattr(module, "application_services", lambda: services)
        monkeypatch.setattr(module, "current_account_with_tenant", session.current)
        yield session


@contextmanager
def _console_request(app: Flask, method: str, json: object = None) -> Generator[None]:
    with app.test_request_context(
        "/console/api/knowledge-fs/agent-access", method=method, json=json, base_url="https://dify.test"
    ):
        if json is not None:
            module.console_ns.payload  # noqa: B018 - flask-restx reads the JSON body lazily
        yield


def _context() -> RequestContext:
    """The request context the admission builds for the signed-in account."""
    current = module.current_account_with_tenant()
    return RequestContext(
        request_id="request-1", trace_id=None, account_id=current.account.id, active_workspace_id=current.tenant_id
    )


# The route bodies under the feature switch, without the login decorators.
_create_token = knowledge_fs_enabled(inspect.unwrap(module.KnowledgeAgentTokensApi.post))
_list_mine = knowledge_fs_enabled(inspect.unwrap(module.KnowledgeAgentMineApi.get))
_update_grant = knowledge_fs_enabled(inspect.unwrap(module.KnowledgeAgentGrantApi.patch))
_disconnect = knowledge_fs_enabled(inspect.unwrap(module.KnowledgeAgentGrantApi.delete))


# spec: knowledge-agent-access/narrow-a-connection
def test_a_member_creates_lists_narrows_and_disconnects_a_personal_token(app: Flask, signed_in: SignedIn) -> None:
    service = signed_in.world.service
    with _console_request(app, "POST", {"name": "Laptop", "knowledge_base_ids": ["kb-handbook", "kb-finance"]}):
        created, status = _create_token(module.KnowledgeAgentTokensApi(), _context())
    assert status == 201
    token = created["token"]
    grant_id = created["grant"]["id"]
    assert created["grant"]["token_hint"] == token[-4:]
    assert created["grant"]["kind"] == "personal"
    principal = service.authenticate(token)
    assert isinstance(principal, KnowledgeAgentPrincipal)
    assert sorted(principal.control_space_ids) == ["kb-finance", "kb-handbook"]

    # Blocked for agents but not shared with this member: it must not show up in their view.
    signed_in.world.spaces.blocked_ids.add("kb-secret")
    with _console_request(app, "GET"):
        mine = _list_mine(module.KnowledgeAgentMineApi(), _context())
    assert mine["mcp_url"] == "https://dify.test/mcp/knowledge"
    assert mine["blocked_knowledge_base_ids"] == ["kb-board"]
    assert [grant["id"] for grant in mine["grants"]] == [grant_id]
    assert "token" not in mine["grants"][0]

    with _console_request(app, "PATCH", {"knowledge_base_ids": ["kb-finance"]}):
        updated = _update_grant(module.KnowledgeAgentGrantApi(), _context(), grant_id)
    assert updated["knowledge_base_ids"] == ["kb-finance"]

    with _console_request(app, "DELETE"):
        _, status = _disconnect(module.KnowledgeAgentGrantApi(), _context(), grant_id)
    assert status == 204
    assert not isinstance(service.authenticate(token), KnowledgeAgentPrincipal)


# spec: knowledge-agent-access/someone-else-s-connection
def test_other_members_are_refused_and_workspace_admins_may_only_disconnect(app: Flask, signed_in: SignedIn) -> None:
    service = signed_in.world.service
    with _console_request(app, "POST", {"name": "Laptop", "knowledge_base_ids": ["kb-handbook"]}):
        created, _ = _create_token(module.KnowledgeAgentTokensApi(), _context())
    grant_id = created["grant"]["id"]
    grant_api = module.KnowledgeAgentGrantApi()

    def refused_update(knowledge_base_ids: list[str]) -> dict[str, object]:
        with _console_request(app, "PATCH", {"knowledge_base_ids": knowledge_base_ids}):
            with pytest.raises(RelayedHTTPError) as error:
                _update_grant(grant_api, _context(), grant_id)
        return _relayed(error.value)

    def refused_disconnect(target: str) -> dict[str, object]:
        with _console_request(app, "DELETE"):
            with pytest.raises(RelayedHTTPError) as error:
                _disconnect(grant_api, _context(), target)
        return _relayed(error.value)

    # A blocked base is refused with its code and the offending ids.
    blocked = refused_update(["kb-board"])
    assert blocked["status"] == 422
    assert blocked["code"] == "knowledge_base_agent_access_blocked"
    assert blocked["details"] == {"knowledge_base_ids": ["kb-board"]}

    signed_in.as_other(TenantAccountRole.NORMAL)
    for refused in (refused_update(["kb-finance"]), refused_disconnect(grant_id)):
        assert (refused["status"], refused["code"]) == (403, "permission_denied")
    unknown = refused_disconnect("no-such-grant")
    assert (unknown["status"], unknown["code"]) == (404, "agent_grant_not_found")
    assert isinstance(service.authenticate(created["token"]), KnowledgeAgentPrincipal)

    # A workspace admin still cannot edit someone else's connection, but can end it.
    signed_in.as_other(TenantAccountRole.ADMIN)
    refused = refused_update(["kb-finance"])
    assert (refused["status"], refused["code"]) == (403, "permission_denied")
    with _console_request(app, "DELETE"):
        _, status = _disconnect(grant_api, _context(), grant_id)
    assert status == 204
    assert not isinstance(service.authenticate(created["token"]), KnowledgeAgentPrincipal)


def _relayed(error: RelayedHTTPError) -> dict[str, object]:
    data = error.data
    assert data is not None
    return {**data, "status": error.code}


# spec: knowledge-agent-access/blocked-knowledge-base-in-the-picker
def test_the_consent_page_names_only_blocked_bases_the_member_can_read(app: Flask, signed_in: SignedIn) -> None:
    """Regression: the authorize route described the request without saying which member asked."""
    world = signed_in.world
    world.spaces.blocked_ids.add("kb-secret")
    client_id = register(world)
    _, challenge = pkce()
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    describe = knowledge_fs_enabled(inspect.unwrap(module.KnowledgeAgentAuthorizeApi.get))
    with app.test_request_context(
        "/console/api/knowledge-fs/agent-access/authorize", query_string=query, base_url="https://dify.test"
    ):
        described = describe(module.KnowledgeAgentAuthorizeApi(), _context())
    assert described["blocked_knowledge_base_ids"] == ["kb-board"]
    assert described["client"]["name"] == "Claude Code"
    assert (world.tenant, world.member) in world.spaces.checks


# -- The workspace switch, the consent decision, and the feature flag --------------------------------


class WorkspaceView(TypedDict):
    agent_access_enabled: bool
    grants: list[dict[str, object]]


_workspace = knowledge_fs_enabled(inspect.unwrap(module.KnowledgeAgentWorkspaceApi.get))
_set_workspace = knowledge_fs_enabled(inspect.unwrap(module.KnowledgeAgentWorkspaceApi.patch))
_describe = knowledge_fs_enabled(inspect.unwrap(module.KnowledgeAgentAuthorizeApi.get))
_decide = knowledge_fs_enabled(inspect.unwrap(module.KnowledgeAgentAuthorizeApi.post))


def _refused(call: Callable[[], object]) -> dict[str, object]:
    with pytest.raises(RelayedHTTPError) as error:
        call()
    return _relayed(error.value)


# spec: knowledge-agent-access/member-connections-list
# spec: knowledge-agent-access/switch-the-workspace-off-and-on
def test_a_workspace_admin_sees_every_connection_and_switches_agents_off_and_on(
    app: Flask, signed_in: SignedIn
) -> None:
    world = signed_in.world
    workspace_api = module.KnowledgeAgentWorkspaceApi()
    with _console_request(app, "POST", {"name": "Laptop", "knowledge_base_ids": ["kb-handbook"]}):
        created, _ = _create_token(module.KnowledgeAgentTokensApi(), _context())

    def set_enabled(enabled: bool) -> WorkspaceView:
        with _console_request(app, "PATCH", {"enabled": enabled}):
            changed = _set_workspace(workspace_api, _context())
            return {"agent_access_enabled": changed["agent_access_enabled"], "grants": changed["grants"]}

    # A member may neither look nor switch.
    with _console_request(app, "GET"):
        looked = _refused(lambda: _workspace(workspace_api, _context()))
    assert (looked["status"], looked["code"]) == (403, "permission_denied")
    switched = _refused(lambda: set_enabled(False))
    assert (switched["status"], switched["code"]) == (403, "permission_denied")
    assert isinstance(world.service.authenticate(created["token"]), KnowledgeAgentPrincipal)

    signed_in.as_other(TenantAccountRole.OWNER)
    with _console_request(app, "GET"):
        settings = _workspace(workspace_api, _context())
    assert settings["agent_access_enabled"] is True
    assert [(grant["id"], grant["name"], grant["account"]) for grant in settings["grants"]] == [
        (created["grant"]["id"], "Laptop", {"id": world.member, "name": "Mia", "email": "mia@example.com"})
    ]
    assert "token" not in settings["grants"][0]

    off = set_enabled(False)
    assert off["agent_access_enabled"] is False
    assert [grant["id"] for grant in off["grants"]] == [created["grant"]["id"]]
    assert not isinstance(world.service.authenticate(created["token"]), KnowledgeAgentPrincipal)
    with _console_request(app, "POST", {"name": "Phone", "knowledge_base_ids": ["kb-handbook"]}):
        disabled = _refused(lambda: _create_token(module.KnowledgeAgentTokensApi(), _context()))
    assert (disabled["status"], disabled["code"]) == (403, "agent_access_disabled")

    assert set_enabled(True)["agent_access_enabled"] is True
    assert isinstance(world.service.authenticate(created["token"]), KnowledgeAgentPrincipal)


# spec: knowledge-agent-access/non-admin
def test_an_account_without_a_workspace_role_is_not_a_workspace_admin(
    app: Flask, signed_in: SignedIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    account = console_account(signed_in.world.admin, None)
    monkeypatch.setattr(
        module, "current_account_with_tenant", lambda: AccountWithTenant(account, signed_in.world.tenant)
    )
    with _console_request(app, "GET"):
        refused = _refused(lambda: _workspace(module.KnowledgeAgentWorkspaceApi(), _context()))
    assert (refused["status"], refused["code"]) == (403, "permission_denied")


def _authorization_request(world: World) -> dict[str, str]:
    _, challenge = pkce()
    return {
        "response_type": "code",
        "client_id": register(world),
        "redirect_uri": CALLBACK,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "state-1",
    }


# spec: knowledge-agent-access/approve-chosen-knowledge-bases
def test_approving_sends_the_browser_back_with_a_code_for_the_chosen_bases(app: Flask, signed_in: SignedIn) -> None:
    world = signed_in.world
    verifier, challenge = pkce()
    request = {**_authorization_request(world), "code_challenge": challenge}
    with _console_request(app, "POST", {**request, "approve": True, "knowledge_base_ids": ["kb-finance"]}):
        decided = _decide(module.KnowledgeAgentAuthorizeApi(), _context())
    assert set(decided) == {"redirect_to"}
    redirect = urlsplit(decided["redirect_to"])
    query = parse_qs(redirect.query)
    assert f"{redirect.scheme}://{redirect.netloc}{redirect.path}" == CALLBACK
    assert query["state"] == ["state-1"]
    # The issuer is the public API host of the request, which is what the client verifies.
    assert query["iss"] == ["https://dify.test"]
    assert "error" not in query

    tokens = world.service.exchange_token(
        {
            "grant_type": "authorization_code",
            "code": query["code"][0],
            "client_id": request["client_id"],
            "code_verifier": verifier,
        },
        knowledge_agent_urls("https://dify.test/"),
    )
    principal = world.service.authenticate(tokens["access_token"])
    assert isinstance(principal, KnowledgeAgentPrincipal)
    assert (principal.account_id, principal.control_space_ids) == (world.member, ("kb-finance",))


# spec: knowledge-agent-access/deny
def test_denying_sends_the_browser_back_without_a_code(app: Flask, signed_in: SignedIn) -> None:
    world = signed_in.world
    with _console_request(app, "POST", {**_authorization_request(world), "approve": False}):
        decided = _decide(module.KnowledgeAgentAuthorizeApi(), _context())
    query = parse_qs(urlsplit(decided["redirect_to"]).query)
    assert query["error"] == ["access_denied"]
    assert query["state"] == ["state-1"]
    assert "code" not in query
    assert not [key for key in world.redis.values if key.startswith("authorization_server:code")]


# spec: knowledge-agent-access/a-chosen-knowledge-base-became-unavailable
# spec: knowledge-agent-access/a-chosen-knowledge-base-has-personal-agents-turned-off
def test_a_decision_the_service_refuses_keeps_its_code_and_details(app: Flask, signed_in: SignedIn) -> None:
    world = signed_in.world
    request = _authorization_request(world)
    authorize_api = module.KnowledgeAgentAuthorizeApi()

    def decide(**changes: object) -> dict[str, object]:
        body = {**request, "approve": True, "knowledge_base_ids": ["kb-handbook"], **changes}
        with _console_request(app, "POST", body):
            return _refused(lambda: _decide(authorize_api, _context()))

    blocked = decide(knowledge_base_ids=["kb-handbook", "kb-board"])
    assert (blocked["status"], blocked["code"]) == (422, "knowledge_base_agent_access_blocked")
    assert blocked["details"] == {"knowledge_base_ids": ["kb-board"]}
    nothing = decide(knowledge_base_ids=[])
    assert (nothing["status"], nothing["code"]) == (422, "invalid_knowledge_bases")
    foreign = decide(redirect_uri="https://evil.example/cb")
    assert (foreign["status"], foreign["code"]) == (422, "invalid_redirect_uri")
    assert "details" not in foreign
    assert not [key for key in world.redis.values if key.startswith("authorization_server:code")]

    with app.test_request_context(
        "/console/api/knowledge-fs/agent-access/authorize",
        query_string={**request, "response_type": "token"},
        base_url="https://dify.test",
    ):
        described = _refused(lambda: _describe(authorize_api, _context()))
    assert (described["status"], described["code"]) == (422, "unsupported_response_type")


@pytest.mark.parametrize(
    ("resource", "method", "path"),
    [
        (module.KnowledgeAgentMineApi, "get", ()),
        (module.KnowledgeAgentTokensApi, "post", ()),
        (module.KnowledgeAgentGrantApi, "patch", ("grant-1",)),
        (module.KnowledgeAgentGrantApi, "delete", ("grant-1",)),
        (module.KnowledgeAgentWorkspaceApi, "get", ()),
        (module.KnowledgeAgentWorkspaceApi, "patch", ()),
        (module.KnowledgeAgentAuthorizeApi, "get", ()),
        (module.KnowledgeAgentAuthorizeApi, "post", ()),
    ],
)
# spec: knowledge-agent-access/feature-disabled
@pytest.mark.usefixtures("signed_in")
def test_every_route_is_a_404_while_agent_knowledge_base_is_off(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    resource: type,
    method: str,
    path: tuple[str, ...],
) -> None:
    monkeypatch.setattr(request_checks, "get_knowledge_fs_features", lambda: knowledge_fs_features(enabled=False))
    view = knowledge_fs_enabled(inspect.unwrap(vars(resource)[method]))
    with _console_request(app, method.upper(), {"enabled": False}):
        with pytest.raises(KnowledgeFSDisabledHTTPError) as error:
            view(resource(), _context(), *path)
    assert error.value.code == 404
