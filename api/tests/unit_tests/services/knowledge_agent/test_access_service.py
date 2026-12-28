"""Knowledge-agent connections: what a sign-in grants, personal tokens, permissions."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from libs.hashing import sha256_hex
from models.account import TenantAccountJoin
from models.oauth import OAuthAccessToken, OAuthGrant
from services.knowledge_agent.contracts import KnowledgeAgentPrincipal
from services.knowledge_agent.errors import InvalidBearerError, KnowledgeAgentError
from tests.helpers.unit.knowledge_agent import (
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


# spec: knowledge-agent-access/approve-chosen-knowledge-bases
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


# spec: knowledge-agent-access/member-leaves-the-workspace
def test_leaving_the_workspace_ends_connections_on_the_next_request(world: World) -> None:
    created = world.agent_connections.create_personal_token(console(world), token_request("kb-handbook", name="Laptop"))
    with world.sessions.begin() as session:
        session.query(TenantAccountJoin).filter_by(account_id=world.member).delete()
    assert bearer_refusal(world, created.token) is InvalidBearerError


# spec: knowledge-agent-access/expired-token
def test_expired_personal_tokens_stop_working(world: World) -> None:
    created = world.agent_connections.create_personal_token(console(world), token_request("kb-handbook", name="Old"))
    with world.sessions.begin() as session:
        grant = session.scalar(select(OAuthGrant).where(OAuthGrant.id == created.grant.id))
        assert grant is not None
        grant.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    assert bearer_refusal(world, created.token) is InvalidBearerError


# spec: knowledge-agent-access/never-expiring-token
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
