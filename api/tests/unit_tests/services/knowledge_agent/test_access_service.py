"""Knowledge-agent connections: OAuth 2.1 (PKCE, codes, rotation), personal tokens, permissions."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from constants.oauth_bearer import TokenType
from libs.oauth_bearer import InvalidBearerError, build_authenticator, sha256_hex
from models.account import TenantAccountJoin
from models.knowledge_agent import KnowledgeAgentWorkspaceSetting
from models.oauth import OAuthAccessToken, OAuthGrant
from repositories.oauth_access_token_repository import SQLAlchemyOAuthAccessTokenRepository
from services.authorization_server.contracts import AccessError, ConsentSection
from services.authorization_server.oauth import OAuthError
from services.knowledge_agent.access_service import (
    KnowledgeAgentAuthFailure,
    KnowledgeAgentPrincipal,
)
from services.knowledge_agent.profile import KNOWLEDGE_RESOURCE
from tests.helpers.unit.knowledge_agent import CALLBACK, MCP_URL, URLS, World, knowledge_agent_world
from tests.helpers.unit.knowledge_agent import authorize as _authorize
from tests.helpers.unit.knowledge_agent import exchange as _exchange
from tests.helpers.unit.knowledge_agent import pkce as _pkce
from tests.helpers.unit.knowledge_agent import register as _register


@pytest.fixture(autouse=True)
def _no_bearer_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("libs.oauth_bearer.enforce_bearer_rate_limit", lambda _hash: None)


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session]) -> Iterator[World]:
    with knowledge_agent_world(sqlite_session_factory) as built:
        yield built


def test_discovery_documents_advertise_pkce_metadata_documents_and_the_resource(world: World) -> None:
    resource = world.authorization.resource_metadata(KNOWLEDGE_RESOURCE.path, URLS)
    assert resource is not None
    assert resource["resource"] == MCP_URL
    assert resource["authorization_servers"] == [URLS.issuer]
    server = world.authorization.server_metadata(URLS)
    assert server is not None
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["client_id_metadata_document_supported"] is True
    assert server["token_endpoint_auth_methods_supported"] == ["none"]
    assert server["authorization_endpoint"] == URLS.authorize


def test_registered_client_signs_in_with_pkce_and_reads_only_its_chosen_bases(world: World) -> None:
    flow = _authorize(world, client_id=_register(world), spaces=["kb-handbook"])
    tokens = _exchange(world, flow)
    assert tokens["access_token"].startswith("dfoa_")
    assert tokens["refresh_token"].startswith("dfor_")
    assert tokens["scope"] == "knowledge:read"

    principal = world.service.authenticate(tokens["access_token"])
    assert isinstance(principal, KnowledgeAgentPrincipal)
    assert principal.control_space_ids == ("kb-handbook",)
    assert principal.client_name == "Claude Code"
    assert world.service.knowledge_bases_for(principal) == {"kb-handbook"}
    # Every permission check runs for the member in the connection's workspace, never wider.
    assert {tenant for tenant, _ in world.spaces.checks} == {world.tenant}
    assert (world.tenant, world.member) in world.spaces.checks

    # Only SHA-256 digests are stored; the row sits in the account's token table.
    with world.sessions() as session:
        row = session.scalar(select(OAuthAccessToken).where(OAuthAccessToken.prefix == "dfoa_"))
        assert row is not None
        assert row.token_hash == sha256_hex(tokens["access_token"])
        assert row.account_id == world.member
        assert row.grant_id == principal.grant_id


def test_knowledge_agent_bearers_and_account_bearers_never_cross(
    world: World, sqlite_session_factory: sessionmaker[Session]
) -> None:
    tokens = _exchange(world, _authorize(world, client_id=_register(world), spaces=["kb-handbook"]))
    # The openapi authenticator (difyctl, dfoa_) does not resolve knowledge-agent bearers at all.
    general = build_authenticator(sqlite_session_factory, world.redis)
    with pytest.raises(InvalidBearerError):
        general.authenticate(tokens["access_token"])
    # And the knowledge MCP endpoint does not accept device-flow account tokens.
    assert world.service.authenticate("dfoa_" + secrets.token_urlsafe(32)) == KnowledgeAgentAuthFailure(
        401, "invalid_token"
    )
    assert TokenType.for_token(tokens["access_token"]) is TokenType.OAUTH_ACCOUNT
    assert TokenType.for_token("dfoa_x") is TokenType.OAUTH_ACCOUNT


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
    with pytest.raises(AccessError) as foreign:
        _authorize(world, client_id=client_id, spaces=["kb-handbook"], redirect_uri="https://evil.example/cb")
    assert foreign.value.code == "invalid_redirect_uri"
    _, challenge = _pkce()
    with pytest.raises(AccessError) as plain:
        world.authorization.describe(
            account_id=world.member,
            tenant_id=world.tenant,
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": CALLBACK,
                "code_challenge": challenge,
                "code_challenge_method": "plain",
            },
            urls=URLS,
        )
    assert plain.value.code == "invalid_request"
    with pytest.raises(AccessError) as target:
        world.authorization.describe(
            account_id=world.member,
            tenant_id=world.tenant,
            params={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": CALLBACK,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "resource": "https://other.example/mcp",
            },
            urls=URLS,
        )
    assert target.value.code == "invalid_target"


def test_a_replayed_code_revokes_what_the_first_exchange_issued(world: World) -> None:
    flow = _authorize(world, client_id=_register(world), spaces=["kb-handbook"])
    tokens = _exchange(world, flow)
    with pytest.raises(OAuthError, match="already used"):
        _exchange(world, flow)
    assert world.service.authenticate(tokens["access_token"]) == KnowledgeAgentAuthFailure(401, "invalid_token")


def test_refresh_tokens_rotate_and_reuse_ends_the_connection(world: World) -> None:
    client_id = _register(world)
    tokens = _exchange(world, _authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    rotated = world.authorization.exchange_token(
        {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id}, URLS
    )
    assert rotated["refresh_token"] != tokens["refresh_token"]
    # The bearer row rotates in place: the previous access token stops working.
    assert world.service.authenticate(tokens["access_token"]) == KnowledgeAgentAuthFailure(401, "invalid_token")
    assert isinstance(world.service.authenticate(rotated["access_token"]), KnowledgeAgentPrincipal)
    with pytest.raises(OAuthError, match="already used"):
        world.authorization.exchange_token(
            {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id}, URLS
        )
    assert world.service.authenticate(rotated["access_token"]) == KnowledgeAgentAuthFailure(401, "invalid_token")


def test_revocation_endpoint_ends_the_connection(world: World) -> None:
    tokens = _exchange(world, _authorize(world, client_id=_register(world), spaces=["kb-handbook"]))
    world.authorization.revoke_token({"token": tokens["refresh_token"]})
    assert world.service.authenticate(tokens["access_token"]) == KnowledgeAgentAuthFailure(401, "invalid_token")
    world.authorization.revoke_token({"token": "unknown"})  # unknown tokens are fine (RFC 7009)


def test_revoking_the_row_from_the_account_session_list_ends_the_connection(
    world: World, sqlite_session_factory: sessionmaker[Session]
) -> None:
    client_id = _register(world)
    tokens = _exchange(world, _authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    repository = SQLAlchemyOAuthAccessTokenRepository(session_factory=sqlite_session_factory)
    total, sessions = repository.list_active(account_id=world.member, active_at=datetime.now(UTC), offset=0, limit=20)
    assert total == 1
    assert sessions[0].prefix == "dfoa_"
    revoked = repository.revoke(account_id=world.member, token_id=sessions[0].id, revoked_at=datetime.now(UTC))
    assert revoked.owned
    with pytest.raises(OAuthError):
        world.authorization.exchange_token(
            {"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"], "client_id": client_id}, URLS
        )


def test_client_metadata_documents_are_fetched_and_validated(world: World) -> None:
    client_id = "https://agent.example/oauth/client.json"
    world.documents[client_id] = {
        "client_id": client_id,
        "client_name": "Example Agent",
        "redirect_uris": ["http://localhost/callback"],
    }
    _, challenge = _pkce()
    base = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": "http://localhost:61000/callback",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    described = world.authorization.describe(account_id=world.member, tenant_id=world.tenant, params=base, urls=URLS)
    assert described["client"] == {"kind": "cimd", "name": "Example Agent", "redirect_host": "localhost:61000"}
    assert described["sections"][ConsentSection.KNOWLEDGE_BASES]["blocked_knowledge_base_ids"] == ["kb-board"]
    liar = "https://agent.example/liar.json"
    world.documents[liar] = {"client_id": "https://agent.example/other.json", "redirect_uris": [CALLBACK]}
    with pytest.raises(AccessError) as error:
        world.authorization.describe(
            account_id=world.member, tenant_id=world.tenant, params={**base, "client_id": liar}, urls=URLS
        )
    assert error.value.code == "invalid_client"
    with pytest.raises(OAuthError) as bad:
        world.authorization.register_client({"redirect_uris": ["http://evil.example/cb"]}, ip_address="10.0.0.9")
    assert bad.value.error == "invalid_redirect_uri"


def test_personal_tokens_follow_sharing_both_switches_and_membership(world: World) -> None:
    service = world.service
    member = world.member_account
    with pytest.raises(AccessError) as unshared:
        world.grants.create_personal_token(
            account_id=member.id,
            tenant_id=world.tenant,
            body={"name": "CI", "knowledge_base_ids": ["kb-handbook", "kb-secret"]},
        )
    assert unshared.value.code == "invalid_knowledge_bases"
    assert unshared.value.details == {"knowledge_base_ids": ["kb-secret"]}
    with pytest.raises(AccessError) as blocked:
        world.grants.create_personal_token(
            account_id=member.id, tenant_id=world.tenant, body={"name": "CI", "knowledge_base_ids": ["kb-board"]}
        )
    assert blocked.value.code == "knowledge_base_agent_access_blocked"

    created = world.grants.create_personal_token(
        account_id=member.id,
        tenant_id=world.tenant,
        body={"name": "CI", "knowledge_base_ids": ["kb-handbook", "kb-finance"], "expires_in_days": 7},
    )
    token = created["token"]
    assert token.startswith("dfoa_")
    assert created["grant"]["kind"] == "personal"
    principal = service.authenticate(token)
    assert isinstance(principal, KnowledgeAgentPrincipal)

    # A manager blocks a base later: the connection loses it at once.
    world.spaces.blocked_ids.add("kb-finance")
    assert service.knowledge_bases_for(principal) == {"kb-handbook"}
    # Sharing revoked later: same.
    world.spaces.readable_ids.discard("kb-handbook")
    assert service.knowledge_bases_for(principal) == set()
    world.spaces.readable_ids.add("kb-handbook")

    # Only admins switch the workspace; then every connection gets 403.
    with pytest.raises(AccessError):
        world.grants.update_workspace_settings(
            account_id=member.id, tenant_id=world.tenant, role="normal", body={"enabled": False}
        )
    world.grants.update_workspace_settings(
        account_id=world.admin, tenant_id=world.tenant, role="owner", body={"enabled": False}
    )
    assert service.authenticate(token) == KnowledgeAgentAuthFailure(403, "agent_access_disabled")
    with world.sessions.begin() as session:
        setting = session.get(KnowledgeAgentWorkspaceSetting, world.tenant)
        assert setting is not None
        setting.enabled = True
    assert isinstance(service.authenticate(token), KnowledgeAgentPrincipal)

    # Admins see members' connections and can disconnect them.
    listing = world.grants.workspace_settings(tenant_id=world.tenant, role="owner")
    assert [grant["account"]["email"] for grant in listing["grants"]] == ["mia@example.com"]
    world.grants.revoke_grant(account_id=world.admin, tenant_id=world.tenant, role="owner", grant_id=principal.grant_id)
    assert service.authenticate(token) == KnowledgeAgentAuthFailure(401, "invalid_token")


def test_leaving_the_workspace_ends_connections_on_the_next_request(world: World) -> None:
    service = world.service
    created = world.grants.create_personal_token(
        account_id=world.member,
        tenant_id=world.tenant,
        body={"name": "Laptop", "knowledge_base_ids": ["kb-handbook"]},
    )
    with world.sessions.begin() as session:
        session.query(TenantAccountJoin).filter_by(account_id=world.member).delete()
    assert service.authenticate(created["token"]) == KnowledgeAgentAuthFailure(401, "invalid_token")


def test_connections_can_change_their_bases_and_reconnecting_replaces_the_old_one(world: World) -> None:
    service = world.service
    client_id = _register(world)
    first = _exchange(world, _authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    second = _exchange(world, _authorize(world, client_id=client_id, spaces=["kb-finance"]))
    assert service.authenticate(first["access_token"]) == KnowledgeAgentAuthFailure(401, "invalid_token")
    principal = service.authenticate(second["access_token"])
    assert isinstance(principal, KnowledgeAgentPrincipal)
    updated = world.grants.update_grant(
        account_id=world.member,
        tenant_id=world.tenant,
        grant_id=principal.grant_id,
        body={"knowledge_base_ids": ["kb-handbook", "kb-finance"]},
    )
    assert sorted(updated["knowledge_base_ids"]) == ["kb-finance", "kb-handbook"]
    mine = world.grants.list_mine(account_id=world.member, tenant_id=world.tenant, urls=URLS)
    assert mine["mcp_url"] == MCP_URL
    assert [grant["client_name"] for grant in mine["grants"]] == ["Claude Code"]
    with world.sessions() as session:
        assert session.scalar(select(OAuthGrant).where(OAuthGrant.revoked_at.is_(None))) is not None


def test_deny_redirects_with_access_denied_and_no_code(world: World) -> None:
    _, challenge = _pkce()
    decided = world.authorization.decide(
        account_id=world.member,
        tenant_id=world.tenant,
        body={
            "response_type": "code",
            "client_id": _register(world),
            "redirect_uri": CALLBACK,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "approve": False,
        },
        urls=URLS,
    )
    query = parse_qs(urlsplit(decided["redirect_to"]).query)
    assert query["error"] == ["access_denied"]
    assert "code" not in query


def test_expired_personal_tokens_stop_working(world: World) -> None:
    service = world.service
    created = world.grants.create_personal_token(
        account_id=world.member,
        tenant_id=world.tenant,
        body={"name": "Old", "knowledge_base_ids": ["kb-handbook"]},
    )
    with world.sessions.begin() as session:
        grant = session.scalar(select(OAuthGrant).where(OAuthGrant.id == created["grant"]["id"]))
        assert grant is not None
        grant.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    assert service.authenticate(created["token"]) == KnowledgeAgentAuthFailure(401, "invalid_token")


def test_personal_tokens_may_never_expire_or_take_a_custom_lifetime(world: World) -> None:
    service = world.service

    def create(days: object) -> tuple[str, str | None, datetime | None]:
        """The new token, with the hint and the expiry its connection was given."""
        created = world.grants.create_personal_token(
            account_id=world.member,
            tenant_id=world.tenant,
            body={"name": "CI", "knowledge_base_ids": ["kb-handbook"], "expires_in_days": days},
        )
        return created["token"], created["grant"]["token_hint"], created["grant"]["expires_at"]

    never_token, never_hint, never_expires = create(None)
    assert never_expires is None
    # The owner tells tokens apart by their last characters; the token itself is not kept.
    assert never_hint == never_token[-4:]
    assert not isinstance(service.authenticate(never_token), KnowledgeAgentAuthFailure)

    _, _, expires_at = create(45)
    assert expires_at is not None
    remaining = expires_at - datetime.now(UTC)
    assert timedelta(days=44, hours=23) < remaining <= timedelta(days=45)

    for invalid in (0, 366, True, "30"):
        with pytest.raises(AccessError) as error:
            create(invalid)
        assert error.value.code == "invalid_expiry"
