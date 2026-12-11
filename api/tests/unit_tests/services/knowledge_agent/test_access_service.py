"""Knowledge-agent connections: what a sign-in grants, personal tokens, permissions."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from constants.oauth_bearer import TokenType
from libs.hashing import sha256_hex
from models.account import TenantAccountJoin
from models.knowledge_agent import KnowledgeAgentWorkspaceSetting
from models.oauth import OAuthAccessToken, OAuthGrant
from services.knowledge_agent.contracts import GrantAccount, KnowledgeAgentPrincipal
from services.knowledge_agent.errors import AgentAccessDisabledError, InvalidBearerError, KnowledgeAgentError
from tests.helpers.unit.knowledge_agent import (
    MCP_URL,
    URLS,
    World,
    bearer_refusal,
    console,
    knowledge_agent_world,
    token_request,
)
from tests.helpers.unit.knowledge_agent import authorize as _authorize
from tests.helpers.unit.knowledge_agent import exchange as _exchange
from tests.helpers.unit.knowledge_agent import register as _register


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session]) -> Iterator[World]:
    with knowledge_agent_world(sqlite_session_factory) as built:
        yield built


def test_registered_client_signs_in_with_pkce_and_reads_only_its_chosen_bases(world: World) -> None:
    flow = _authorize(world, client_id=_register(world), spaces=["kb-handbook"])
    tokens = _exchange(world, flow)
    assert tokens.access_token.startswith("dfoa_")
    assert tokens.refresh_token.startswith("dfor_")
    assert tokens.scope == "knowledge:read"

    principal = world.authentication.authenticate(tokens.access_token)
    assert isinstance(principal, KnowledgeAgentPrincipal)
    assert principal.control_space_ids == ("kb-handbook",)
    assert principal.client_name == "Claude Code"
    assert world.policy.knowledge_bases_for(principal) == {"kb-handbook"}
    # Every permission check runs for the member in the connection's workspace, never wider.
    assert {tenant for tenant, _ in world.spaces.checks} == {world.tenant}
    assert (world.tenant, world.member) in world.spaces.checks

    # Only SHA-256 digests are stored; the row sits in the account's token table.
    with world.sessions() as session:
        row = session.scalar(select(OAuthAccessToken).where(OAuthAccessToken.prefix == "dfoa_"))
        assert row is not None
        assert row.token_hash == sha256_hex(tokens.access_token)
        assert row.account_id == world.member
        assert row.grant_id == principal.grant_id


def test_knowledge_agent_bearers_and_account_bearers_never_cross(world: World) -> None:
    """Openapi refusing knowledge bearers is pinned by the openapi admission tests (`test_grant_access`)."""
    tokens = _exchange(world, _authorize(world, client_id=_register(world), spaces=["kb-handbook"]))
    # The knowledge MCP endpoint does not accept device-flow account tokens.
    assert bearer_refusal(world, "dfoa_" + secrets.token_urlsafe(32)) is InvalidBearerError
    assert TokenType.for_token(tokens.access_token) is TokenType.OAUTH_ACCOUNT
    assert TokenType.for_token("dfoa_x") is TokenType.OAUTH_ACCOUNT


def test_personal_tokens_follow_sharing_both_switches_and_membership(world: World) -> None:
    member = world.member_account
    with pytest.raises(KnowledgeAgentError) as unshared:
        world.agent_connections.create_personal_token(
            console(world, member.id), token_request("kb-handbook", "kb-secret", name="CI")
        )
    assert unshared.value.code == "invalid_knowledge_bases"
    assert unshared.value.details == {"knowledge_base_ids": ["kb-secret"]}
    with pytest.raises(KnowledgeAgentError) as blocked:
        world.agent_connections.create_personal_token(console(world, member.id), token_request("kb-board", name="CI"))
    assert blocked.value.code == "knowledge_base_agent_access_blocked"

    created = world.agent_connections.create_personal_token(
        console(world, member.id), token_request("kb-handbook", "kb-finance", name="CI", expires_in_days=7)
    )
    token = created.token
    assert token.startswith("dfoa_")
    assert created.grant.kind == "personal"
    principal = world.authentication.authenticate(token)
    assert isinstance(principal, KnowledgeAgentPrincipal)

    # A manager blocks a base later: the connection loses it at once.
    world.spaces.blocked_ids.add("kb-finance")
    assert world.policy.knowledge_bases_for(principal) == {"kb-handbook"}
    # Sharing revoked later: same.
    world.spaces.readable_ids.discard("kb-handbook")
    assert world.policy.knowledge_bases_for(principal) == set()
    world.spaces.readable_ids.add("kb-handbook")

    # Only admins switch the workspace; then every connection gets 403.
    with pytest.raises(KnowledgeAgentError):
        world.agent_connections.update_workspace_settings(console(world, member.id), enabled=False)
    world.agent_connections.update_workspace_settings(console(world, world.admin), enabled=False)
    assert bearer_refusal(world, token) is AgentAccessDisabledError
    with world.sessions.begin() as session:
        setting = session.get(KnowledgeAgentWorkspaceSetting, world.tenant)
        assert setting is not None
        setting.enabled = True
    assert isinstance(world.authentication.authenticate(token), KnowledgeAgentPrincipal)

    # Admins see members' connections and can disconnect them.
    listing = world.agent_connections.workspace_settings(console(world, world.admin))
    assert [grant.account for grant in listing.grants] == [
        GrantAccount(id=world.member, name="Mia", email="mia@example.com")
    ]
    world.agent_connections.revoke_grant(console(world, world.admin), principal.grant_id)
    assert bearer_refusal(world, token) is InvalidBearerError


def test_leaving_the_workspace_ends_connections_on_the_next_request(world: World) -> None:
    created = world.agent_connections.create_personal_token(console(world), token_request("kb-handbook", name="Laptop"))
    with world.sessions.begin() as session:
        session.query(TenantAccountJoin).filter_by(account_id=world.member).delete()
    assert bearer_refusal(world, created.token) is InvalidBearerError


def test_connections_can_change_their_bases_and_reconnecting_replaces_the_old_one(world: World) -> None:
    client_id = _register(world)
    first = _exchange(world, _authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    second = _exchange(world, _authorize(world, client_id=client_id, spaces=["kb-finance"]))
    assert bearer_refusal(world, first.access_token) is InvalidBearerError
    principal = world.authentication.authenticate(second.access_token)
    assert isinstance(principal, KnowledgeAgentPrincipal)
    updated = world.agent_connections.update_grant(
        console(world), principal.grant_id, knowledge_base_ids=("kb-handbook", "kb-finance")
    )
    assert sorted(updated.knowledge_base_ids) == ["kb-finance", "kb-handbook"]
    mine = world.agent_connections.list_mine(console(world), urls=URLS)
    assert mine.mcp_url == MCP_URL
    assert [grant.client_name for grant in mine.grants] == ["Claude Code"]
    with world.sessions() as session:
        assert session.scalar(select(OAuthGrant).where(OAuthGrant.revoked_at.is_(None))) is not None


def test_expired_personal_tokens_stop_working(world: World) -> None:
    created = world.agent_connections.create_personal_token(console(world), token_request("kb-handbook", name="Old"))
    with world.sessions.begin() as session:
        grant = session.scalar(select(OAuthGrant).where(OAuthGrant.id == created.grant.id))
        assert grant is not None
        grant.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    assert bearer_refusal(world, created.token) is InvalidBearerError


def test_personal_tokens_may_never_expire_or_take_a_custom_lifetime(world: World) -> None:
    def create(days: int | None) -> tuple[str, str | None, datetime | None]:
        """The new token, with the hint and the expiry its connection was given."""
        created = world.agent_connections.create_personal_token(
            console(world), token_request("kb-handbook", name="CI", expires_in_days=days)
        )
        return created.token, created.grant.token_hint, created.grant.expires_at

    never_token, never_hint, never_expires = create(None)
    assert never_expires is None
    # The owner tells tokens apart by their last characters; the token itself is not kept.
    assert never_hint == never_token[-4:]
    assert bearer_refusal(world, never_token) is None

    _, _, expires_at = create(45)
    assert expires_at is not None
    remaining = expires_at - datetime.now(UTC)
    assert timedelta(days=44, hours=23) < remaining <= timedelta(days=45)

    for invalid in (0, 366):
        with pytest.raises(KnowledgeAgentError) as error:
            create(invalid)
        assert error.value.code == "invalid_expiry"
