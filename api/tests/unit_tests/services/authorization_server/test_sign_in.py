"""Signing an agent in over OAuth 2.1: discovery, PKCE, codes, rotation, revocation and client metadata."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy.orm import Session, sessionmaker

from repositories.oauth.access_token_repository import SQLAlchemyOAuthAccessTokenRepository
from services.authorization_server.contracts import ClientKind, ConsentClient
from services.authorization_server.errors import AuthorizationServerError, OAuthError
from services.knowledge_agent.contracts import KnowledgeAgentPrincipal
from services.knowledge_agent.errors import InvalidBearerError
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE
from tests.helpers.unit.knowledge_agent import (
    CALLBACK,
    MCP_URL,
    URLS,
    World,
    bearer_refusal,
    consent_answer,
    console,
    knowledge_agent_world,
    sign_in_request,
)
from tests.helpers.unit.knowledge_agent import authorize as _authorize
from tests.helpers.unit.knowledge_agent import exchange as _exchange
from tests.helpers.unit.knowledge_agent import register as _register


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session]) -> Iterator[World]:
    with knowledge_agent_world(sqlite_session_factory) as built:
        yield built


def test_discovery_documents_advertise_pkce_metadata_documents_and_the_resource(world: World) -> None:
    resource = world.authorization.resource_metadata(KNOWLEDGE_RESOURCE.path, URLS)
    assert resource is not None
    assert (resource.resource, resource.issuer) == (MCP_URL, URLS.issuer)
    assert resource.scopes == ("knowledge:read",)
    server = world.authorization.server_metadata(URLS)
    assert server is not None
    assert server.urls == URLS
    assert server.registration_enabled is True
    assert server.scopes == ("knowledge:read",)


def test_pkce_resource_and_redirect_are_enforced(world: World) -> None:
    client_id = _register(world)
    flow = _authorize(world, client_id=client_id, spaces=["kb-handbook"])
    with pytest.raises(OAuthError, match="PKCE"):
        world.authorization.exchange_token(
            {
                **{"grant_type": "authorization_code", "client_id": client_id, "code": flow["code"]},
                "code_verifier": "x" * 43,
            },
            URLS,
        )
    # Loopback redirects may change port (RFC 8252); other hosts may not.
    _authorize(world, client_id=client_id, spaces=["kb-handbook"], redirect_uri="http://127.0.0.1:55555/callback")
    with pytest.raises(AuthorizationServerError) as foreign:
        _authorize(world, client_id=client_id, spaces=["kb-handbook"], redirect_uri="https://evil.example/cb")
    assert foreign.value.code == "invalid_redirect_uri"
    with pytest.raises(AuthorizationServerError) as plain:
        world.authorization.describe(
            console(world), sign_in_request(client_id, code_challenge_method="plain"), urls=URLS
        )
    assert plain.value.code == "invalid_request"
    with pytest.raises(AuthorizationServerError) as target:
        world.authorization.describe(
            console(world), sign_in_request(client_id, resource="https://other.example/mcp"), urls=URLS
        )
    assert target.value.code == "invalid_target"


def test_a_replayed_code_revokes_what_the_first_exchange_issued(world: World) -> None:
    flow = _authorize(world, client_id=_register(world), spaces=["kb-handbook"])
    tokens = _exchange(world, flow)
    with pytest.raises(OAuthError, match="already used"):
        _exchange(world, flow)
    assert bearer_refusal(world, tokens.access_token) is InvalidBearerError


def test_refresh_tokens_rotate_and_reuse_ends_the_connection(world: World) -> None:
    client_id = _register(world)
    tokens = _exchange(world, _authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    rotated = world.authorization.exchange_token(
        {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "client_id": client_id}, URLS
    )
    assert rotated.refresh_token != tokens.refresh_token
    # The bearer row rotates in place: the previous access token stops working.
    assert bearer_refusal(world, tokens.access_token) is InvalidBearerError
    assert isinstance(world.authentication.authenticate(rotated.access_token), KnowledgeAgentPrincipal)
    with pytest.raises(OAuthError, match="already used"):
        world.authorization.exchange_token(
            {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "client_id": client_id}, URLS
        )
    assert bearer_refusal(world, rotated.access_token) is InvalidBearerError


def test_revocation_endpoint_ends_the_connection(world: World) -> None:
    tokens = _exchange(world, _authorize(world, client_id=_register(world), spaces=["kb-handbook"]))
    world.authorization.revoke_token({"token": tokens.refresh_token})
    assert bearer_refusal(world, tokens.access_token) is InvalidBearerError
    world.authorization.revoke_token({"token": "unknown"})  # unknown tokens are fine (RFC 7009)


def test_revoking_the_row_from_the_account_session_list_ends_the_connection(
    world: World, sqlite_session_factory: sessionmaker[Session]
) -> None:
    client_id = _register(world)
    tokens = _exchange(world, _authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    repository = SQLAlchemyOAuthAccessTokenRepository(session_factory=sqlite_session_factory, redis_client=world.redis)
    total, sessions = repository.list_active(account_id=world.member, active_at=datetime.now(UTC), offset=0, limit=20)
    assert total == 1
    assert sessions[0].prefix == "dfoa_"
    revoked = repository.revoke(account_id=world.member, token_id=sessions[0].id, revoked_at=datetime.now(UTC))
    assert revoked.owned
    with pytest.raises(OAuthError):
        world.authorization.exchange_token(
            {"grant_type": "refresh_token", "refresh_token": tokens.refresh_token, "client_id": client_id}, URLS
        )


def test_client_metadata_documents_are_fetched_and_validated(world: World) -> None:
    client_id = "https://agent.example/oauth/client.json"
    world.documents[client_id] = {
        "client_id": client_id,
        "client_name": "Example Agent",
        "redirect_uris": ["http://localhost/callback"],
    }
    described = world.authorization.describe(
        console(world), sign_in_request(client_id, redirect_uri="http://localhost:61000/callback"), urls=URLS
    )
    assert described.client == ConsentClient(
        kind=ClientKind.CIMD, name="Example Agent", redirect_host="localhost:61000"
    )
    liar = "https://agent.example/liar.json"
    world.documents[liar] = {"client_id": "https://agent.example/other.json", "redirect_uris": [CALLBACK]}
    with pytest.raises(AuthorizationServerError) as error:
        world.authorization.describe(console(world), sign_in_request(liar), urls=URLS)
    assert error.value.code == "invalid_client"
    with pytest.raises(OAuthError) as bad:
        world.authorization.register_client({"redirect_uris": ["http://evil.example/cb"]}, ip_address="10.0.0.9")
    assert bad.value.code == "invalid_redirect_uri"


def test_deny_redirects_with_access_denied_and_no_code(world: World) -> None:
    decided = world.authorization.decide(
        console(world), sign_in_request(_register(world)), consent_answer(approve=False), urls=URLS
    )
    query = parse_qs(urlsplit(decided.redirect_to).query)
    assert query["error"] == ["access_denied"]
    assert "code" not in query
