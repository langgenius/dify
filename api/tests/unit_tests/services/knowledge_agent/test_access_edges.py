"""Knowledge-agent connections at the edges: ownership, expiry, and races with a disconnect."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.account import Tenant
from models.knowledge_agent import KnowledgeAgentGrantSpace
from models.oauth import OAuthGrant
from services.knowledge_agent.contracts import KnowledgeAgentPrincipal
from services.knowledge_agent.errors import (
    GrantNotFoundError,
    KnowledgeAgentError,
)
from tests.helpers.unit.knowledge_agent import (
    World,
    console,
    knowledge_agent_world,
    live_grants,
    token_request,
)


@pytest.fixture
def world(sqlite_session_factory: sessionmaker[Session]) -> Iterator[World]:
    with knowledge_agent_world(sqlite_session_factory) as built:
        yield built


def _personal_token(world: World, name: str = "CI") -> tuple[str, str]:
    """A personal token of the member for the handbook: its grant id and the token."""
    created = world.agent_connections.create_personal_token(console(world), token_request("kb-handbook", name=name))
    return created.grant.id, created.token


# -- Ownership ---------------------------------------------------------------------------------


def test_connections_of_another_workspace_are_not_found(world: World) -> None:
    grant_id, token = _personal_token(world)
    with world.sessions.begin() as session:
        other = Tenant(name="Other")
        session.add(other)
        session.flush()
        other_tenant = other.id
    with pytest.raises(KnowledgeAgentError) as update:
        world.agent_connections.update_grant(
            console(world, tenant_id=other_tenant), grant_id, knowledge_base_ids=("kb-handbook",)
        )
    assert (type(update.value), update.value.code) == (GrantNotFoundError, "agent_grant_not_found")
    with pytest.raises(KnowledgeAgentError) as revoke:
        world.agent_connections.revoke_grant(console(world, world.admin, tenant_id=other_tenant), grant_id)
    assert (type(revoke.value), revoke.value.code) == (GrantNotFoundError, "agent_grant_not_found")
    assert isinstance(world.authentication.authenticate(token), KnowledgeAgentPrincipal)


# -- Expiry ------------------------------------------------------------------------------------


# spec: knowledge-agent-access/connection-ended-while-being-edited
def test_updating_an_expired_connection_is_a_clean_not_found(world: World) -> None:
    """Regression: this unpacked an empty list of views and surfaced as an unhandled error."""
    grant_id, _ = _personal_token(world, "Old")
    with world.sessions.begin() as session:
        grant = session.get(OAuthGrant, grant_id)
        assert grant is not None
        grant.expires_at = datetime.now(UTC) - timedelta(minutes=1)
    with pytest.raises(KnowledgeAgentError) as error:
        world.agent_connections.update_grant(console(world), grant_id, knowledge_base_ids=("kb-handbook", "kb-finance"))
    assert (type(error.value), error.value.code) == (GrantNotFoundError, "agent_grant_not_found")
    assert error.value.message == "Connection not found"
    # Its bases were left alone, and its owner can still clear it away.
    with world.sessions() as session:
        assert session.scalars(
            select(KnowledgeAgentGrantSpace.control_space_id).where(KnowledgeAgentGrantSpace.grant_id == grant_id)
        ).all() == ["kb-handbook"]
    world.agent_connections.revoke_grant(console(world), grant_id)
    assert live_grants(world) == []


# -- Review fixes ------------------------------------------------------------------------------


# spec: knowledge-agent-access/connection-ended-while-being-edited
def test_a_connection_revoked_while_its_bases_are_being_checked_is_not_written_to(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: the ownership check and the write ran in separate transactions, unlocked."""
    grant_id, _ = _personal_token(world)
    check = world.spaces.readable

    def revoke_then_check(*, tenant_id: str, account_id: str, control_space_ids: Iterable[str]) -> set[str]:
        # Lands between the first look at the connection and the transaction that writes.
        world.agent_connections.revoke_grant(console(world, world.admin), grant_id)
        return check(tenant_id=tenant_id, account_id=account_id, control_space_ids=control_space_ids)

    monkeypatch.setattr(world.spaces, "readable", revoke_then_check)
    with pytest.raises(KnowledgeAgentError) as error:
        world.agent_connections.update_grant(console(world), grant_id, knowledge_base_ids=("kb-finance",))
    assert (type(error.value), error.value.code) == (GrantNotFoundError, "agent_grant_not_found")
    with world.sessions() as session:
        assert session.scalars(
            select(KnowledgeAgentGrantSpace.control_space_id).where(KnowledgeAgentGrantSpace.grant_id == grant_id)
        ).all() == ["kb-handbook"]
