"""Signing an agent in over OAuth 2.1: denial, refresh rotation and ending a connection from the session list."""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from libs.hashing import sha256_hex
from models.oauth import OAuthRefreshToken
from repositories.oauth.access_token_repository import SQLAlchemyOAuthAccessTokenRepository
from services.authorization_server.errors import OAuthError
from services.knowledge_agent.contracts import KnowledgeAgentPrincipal
from services.knowledge_agent.errors import InvalidBearerError
from tests.helpers.unit.knowledge_agent import (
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


# spec: knowledge-agent-access/refresh-rotates-both-tokens
# spec: knowledge-agent-access/refresh-token-used-twice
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


def test_a_legacy_refresh_token_is_upgraded_to_the_new_pair(world: World) -> None:
    client_id = _register(world)
    issued = _exchange(world, _authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    legacy = "dfokr_" + secrets.token_urlsafe(32)
    with world.sessions.begin() as session:
        row = session.scalars(select(OAuthRefreshToken)).one()
        row.token_hash = sha256_hex(legacy)
    rotated = world.authorization.exchange_token(
        {"grant_type": "refresh_token", "refresh_token": legacy, "client_id": client_id}, URLS
    )
    assert rotated.access_token.startswith("dfoa_")
    assert rotated.refresh_token.startswith("dfor_")
    assert issued.access_token.startswith("dfoa_")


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


# spec: knowledge-agent-access/deny
def test_deny_redirects_with_access_denied_and_no_code(world: World) -> None:
    decided = world.authorization.decide(
        console(world), sign_in_request(_register(world)), consent_answer(world, approve=False), urls=URLS
    )
    query = parse_qs(urlsplit(decided).query)
    assert query["error"] == ["access_denied"]
    assert "code" not in query
