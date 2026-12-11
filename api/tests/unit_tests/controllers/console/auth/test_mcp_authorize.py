"""The consent API every MCP server's sign-in shares: GET describes the request, POST records the answer."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from urllib.parse import parse_qs, urlsplit

import pytest
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy.orm import Session, sessionmaker

import controllers.console.auth.mcp_authorize as module
from controllers.console import bp, flask_admission, wraps
from libs.login import AccountWithTenant
from services.knowledge_agent.access_service import KnowledgeAgentPrincipal
from tests.helpers.unit.knowledge_agent import (
    CALLBACK,
    MCP_URL,
    OPENAPI_URL,
    URLS,
    DeploymentSwitch,
    FakeKnowledgeFacade,
    FakeRedis,
    World,
    knowledge_agent_world,
    openapi_server,
    pkce,
    register,
    world_application_services,
)

AUTHORIZE = "/console/api/mcp/authorize"


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session]) -> Iterator[World]:
    """Both MCP servers; ``world.deployment`` switches only the knowledge server."""
    redis = FakeRedis()
    with knowledge_agent_world(
        sqlite_session_factory, redis, other_resources=[openapi_server(redis, switch=DeploymentSwitch())]
    ) as world:
        yield world


@pytest.fixture
def console(world: World, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> FlaskClient:
    """A Console session of the world's member, in the world's workspace."""
    config_overrides(LOGIN_DISABLED=True)
    signed_in = AccountWithTenant(world.member_account, world.tenant)
    monkeypatch.setattr(wraps, "_is_setup_completed", lambda: True)
    monkeypatch.setattr(wraps, "current_account_with_tenant", lambda: signed_in)
    monkeypatch.setattr(flask_admission, "current_account_with_tenant", lambda: signed_in)
    services = world_application_services(world, FakeKnowledgeFacade())
    monkeypatch.setattr(module, "application_services", lambda: services)
    app = Flask(__name__)
    app.register_blueprint(bp)
    return app.test_client()


def authorization_query(world: World, *, resource: str, code_challenge: str | None = None) -> dict[str, str]:
    """The authorization request a freshly registered client opens the consent page with."""
    return {
        "response_type": "code",
        "client_id": register(world),
        "redirect_uri": CALLBACK,
        "code_challenge": code_challenge or pkce()[1],
        "code_challenge_method": "S256",
        "state": "state-1",
        "resource": resource,
    }


def test_consent_for_the_openapi_server_works_with_knowledge_off(console: FlaskClient, world: World) -> None:
    world.deployment.on = False
    query = authorization_query(world, resource=OPENAPI_URL)
    described = console.get("/console/api/mcp/authorize", query_string=query).get_json()
    assert described["resource"] == {
        "path": "/openapi/v1/mcp",
        "name": "Dify",
        "scopes": ["openapi:read", "openapi:write"],
    }
    assert described["form"] == {"reaches": ["workspace", "all"], "sections": []}
    assert described["sections"] == {}
    decided = console.post("/console/api/mcp/authorize", json={**query, "approve": True, "reach": "all"}).get_json()
    assert "code=" in decided["redirect_to"]


def test_a_disabled_server_is_refused_like_the_authorize_endpoint(console: FlaskClient, world: World) -> None:
    world.deployment.on = False
    query = authorization_query(world, resource=MCP_URL)
    described = console.get(AUTHORIZE, query_string=query)
    decided = console.post(AUTHORIZE, json={**query, "approve": False})
    for response in (described, decided):
        assert response.status_code == 404
        assert response.get_json()["code"] == "agent_access_unavailable"


def test_the_knowledge_section_names_only_blocked_bases_the_member_can_read(console: FlaskClient, world: World) -> None:
    world.spaces.blocked_ids.add("kb-secret")
    response = console.get(AUTHORIZE, query_string=authorization_query(world, resource=MCP_URL))
    described = response.get_json()
    assert described["form"] == {"reaches": ["workspace"], "sections": ["knowledge_bases"]}
    assert described["sections"] == {
        "knowledge_bases": {"agent_access_enabled": True, "blocked_knowledge_base_ids": ["kb-board"]}
    }
    assert described["client"] == {"kind": "dcr", "name": "Claude Code", "redirect_host": "127.0.0.1:33418"}
    assert described["workspace"] == {"id": world.tenant, "name": "Acme"}
    assert (world.tenant, world.member) in world.spaces.checks


def test_approving_sends_the_browser_back_with_a_code_for_the_chosen_bases(
    console: FlaskClient, world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("services.knowledge_agent.authentication.enforce_bearer_rate_limit", lambda _hash: None)
    verifier, challenge = pkce()
    query = authorization_query(world, resource=MCP_URL, code_challenge=challenge)
    sections = {"knowledge_bases": {"knowledge_base_ids": ["kb-finance"]}}
    decided = console.post(AUTHORIZE, json={**query, "approve": True, "sections": sections}).get_json()
    assert set(decided) == {"redirect_to"}
    redirect = urlsplit(decided["redirect_to"])
    returned = parse_qs(redirect.query)
    assert f"{redirect.scheme}://{redirect.netloc}{redirect.path}" == CALLBACK
    assert returned["state"] == ["state-1"]
    # The issuer is the public API host, which is what the client verifies.
    assert returned["iss"] == [URLS.issuer]
    assert "error" not in returned

    tokens = world.authorization.exchange_token(
        {
            "grant_type": "authorization_code",
            "code": returned["code"][0],
            "client_id": query["client_id"],
            "code_verifier": verifier,
        },
        URLS,
    )
    principal = world.service.authenticate(tokens["access_token"])
    assert isinstance(principal, KnowledgeAgentPrincipal)
    assert (principal.account_id, principal.control_space_ids) == (world.member, ("kb-finance",))


def test_denying_sends_the_browser_back_without_a_code(console: FlaskClient, world: World) -> None:
    query = authorization_query(world, resource=MCP_URL)
    decided = console.post(AUTHORIZE, json={**query, "approve": False}).get_json()
    returned = parse_qs(urlsplit(decided["redirect_to"]).query)
    assert returned["error"] == ["access_denied"]
    assert returned["state"] == ["state-1"]
    assert "code" not in returned
    assert not [key for key in world.redis.values if key.startswith("authorization_server:code")]


def test_a_refused_request_keeps_its_code_and_details(console: FlaskClient, world: World) -> None:
    query = authorization_query(world, resource=MCP_URL)

    def decide(knowledge_base_ids: list[str], **changes: object) -> dict[str, object]:
        sections = {"knowledge_bases": {"knowledge_base_ids": knowledge_base_ids}}
        response = console.post(AUTHORIZE, json={**query, "approve": True, "sections": sections, **changes})
        return {**response.get_json(), "status": response.status_code}

    blocked = decide(["kb-handbook", "kb-board"])
    assert (blocked["status"], blocked["code"]) == (422, "knowledge_base_agent_access_blocked")
    assert blocked["details"] == {"knowledge_base_ids": ["kb-board"]}
    nothing = decide([])
    assert (nothing["status"], nothing["code"]) == (422, "invalid_knowledge_bases")
    foreign = decide(["kb-handbook"], redirect_uri="https://evil.example/cb")
    assert (foreign["status"], foreign["code"]) == (422, "invalid_redirect_uri")
    assert "details" not in foreign
    assert not [key for key in world.redis.values if key.startswith("authorization_server:code")]

    described = console.get(AUTHORIZE, query_string={**query, "response_type": "token"})
    assert (described.status_code, described.get_json()["code"]) == (422, "unsupported_response_type")
