"""Consent on the openapi server: reach (one workspace or all) and the access the member picks."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from models.account import Account, AccountStatus
from models.oauth import OAuthAccessToken, OAuthGrant, OAuthRefreshToken
from services.authorization_server import authorization as authorization_module
from services.authorization_server.contracts import ConsentSection, Reach
from services.authorization_server.errors import (
    AuthorizationServerError,
    InvalidAuthorizationRequestError,
    OAuthError,
    SignInLimitReachedError,
)
from tests.helpers.unit.knowledge_agent import (
    MCP_URL,
    OPENAPI_URL,
    URLS,
    World,
    authorize,
    consent_answer,
    decide,
    exchange,
    register,
)
from tests.unit_tests.services.authorization_server.conftest import NOTES, NOTES_URL, NotesPolicy


def test_reach_all_stores_no_workspace_and_sits_beside_a_workspace_connection(world: World) -> None:
    client_id = register(world)
    one = exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
    every = exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL, reach=Reach.ALL))
    with world.sessions() as session:
        live = session.scalars(select(OAuthGrant.tenant_id).where(OAuthGrant.revoked_at.is_(None))).all()
    assert sorted(live, key=str) == sorted([None, world.tenant], key=str)
    assert one.scope == "openapi:read"
    assert every.scope == "openapi:read"


def test_a_consent_answer_without_reach_or_scopes_means_this_workspace_and_read_only(world: World) -> None:
    flow = authorize(world, client_id=register(world), resource=OPENAPI_URL, scope="openapi:read openapi:write")
    assert exchange(world, flow).scope == "openapi:read"
    with world.sessions() as session:
        assert session.scalars(select(OAuthGrant.tenant_id)).one() == world.tenant


@pytest.mark.parametrize("scopes", [["knowledge:read"], []])
def test_a_scope_the_server_does_not_offer_is_refused_not_widened(world: World, scopes: list[str]) -> None:
    with pytest.raises(AuthorizationServerError) as refused:
        decide(world, client_id=register(world), resource=OPENAPI_URL, answer=consent_answer(world, scopes=scopes))
    assert (type(refused.value), refused.value.code) == (InvalidAuthorizationRequestError, "invalid_scope")


def test_knowledge_offers_one_workspace_only(world: World) -> None:
    with pytest.raises(AuthorizationServerError) as refused:
        decide(
            world,
            client_id=register(world),
            resource=MCP_URL,
            answer=consent_answer(
                world,
                reach=Reach.ALL,
                sections={ConsentSection.KNOWLEDGE_BASES: {"knowledge_base_ids": ["kb-handbook"]}},
            ),
        )
    assert refused.value.code == "invalid_request"


def test_a_reach_all_connection_refreshes_until_the_account_is_banned(world: World) -> None:
    client_id = register(world)
    issued = exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL, reach=Reach.ALL))
    form = {"grant_type": "refresh_token", "client_id": client_id}
    rotated = world.authorization.exchange_token({**form, "refresh_token": issued.refresh_token}, URLS)
    with world.sessions.begin() as session:
        account = session.get(Account, world.member)
        assert account is not None
        account.status = AccountStatus.BANNED
    with pytest.raises(OAuthError):
        world.authorization.exchange_token({**form, "refresh_token": rotated.refresh_token}, URLS)


# spec: knowledge-agent-access/refresh-token-lapsed-unused
def test_a_sign_in_ends_when_its_refresh_token_does(world: World) -> None:
    exchange(world, authorize(world, client_id=register(world), resource=OPENAPI_URL))
    with world.sessions() as session:
        grant_ends = session.scalars(select(OAuthGrant.expires_at)).one()
        refresh_ends = session.scalars(select(OAuthRefreshToken.expires_at)).one()
    assert grant_ends is not None
    assert grant_ends == refresh_ends


# spec: knowledge-agent-access/authorize-again-with-a-different-choice
def test_connecting_the_same_client_again_at_once_replaces_the_connection(world: World) -> None:
    client_id = register(world)
    first = exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
    second = exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
    assert first.access_token != second.access_token
    with world.sessions() as session:
        rows = session.execute(
            select(OAuthAccessToken.device_label, OAuthGrant.revoked_at).join(
                OAuthGrant, OAuthGrant.id == OAuthAccessToken.grant_id
            )
        ).all()
    # MySQL's uniqueness index also holds revoked rows, so the two labels must differ.
    assert len({label for label, _ in rows}) == 2
    assert sorted(revoked_at is None for _, revoked_at in rows) == [False, True]


def test_a_connection_whose_limits_cannot_be_stored_ends_and_the_earlier_one_stays(
    world: World, notes: NotesPolicy, monkeypatch: pytest.MonkeyPatch
) -> None:
    client_id = register(world)
    exchange(world, authorize(world, client_id=client_id, resource=NOTES_URL))
    (earlier,) = world.connections.list_connections(account_id=world.member, resource_path=NOTES.path)

    def refuse(**_: object) -> None:
        raise RuntimeError("the limits store is down")

    monkeypatch.setattr(notes, "on_grant_created", refuse)
    with pytest.raises(RuntimeError):
        exchange(world, authorize(world, client_id=client_id, resource=NOTES_URL))
    assert [
        live.grant_id for live in world.connections.list_connections(account_id=world.member, resource_path=NOTES.path)
    ] == [earlier.grant_id]
    with world.sessions() as session:
        assert len(session.scalars(select(OAuthGrant.id)).all()) == 2


@pytest.fixture
def two_sign_ins(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(authorization_module, "MAX_SIGN_INS_PER_SERVER", 2)


# spec: knowledge-agent-access/too-many-signed-in-agents
@pytest.mark.usefixtures("two_sign_ins")
def test_a_member_at_the_sign_in_limit_is_refused_a_new_agent(world: World) -> None:
    for name in ("Claude Code", "Cursor"):
        exchange(world, authorize(world, client_id=register(world, name), resource=OPENAPI_URL))
    with pytest.raises(SignInLimitReachedError) as refused:
        decide(world, client_id=register(world, "Codex"), resource=OPENAPI_URL)
    assert refused.value.details == {"limit": 2}


# spec: knowledge-agent-access/agents-approved-together-at-the-limit
@pytest.mark.usefixtures("two_sign_ins")
def test_agents_approved_before_either_signed_in_cannot_pass_the_limit(world: World) -> None:
    exchange(world, authorize(world, client_id=register(world, "Claude Code"), resource=OPENAPI_URL))
    cursor = authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL)
    codex = authorize(world, client_id=register(world, "Codex"), resource=OPENAPI_URL)

    exchange(world, cursor)
    with pytest.raises(OAuthError) as refused:
        exchange(world, codex)

    assert refused.value.code == "invalid_grant"
    with world.sessions() as session:
        names = session.scalars(select(OAuthGrant.name).where(OAuthGrant.revoked_at.is_(None))).all()
    assert sorted(names) == ["Claude Code", "Cursor"]


# spec: knowledge-agent-access/too-many-signed-in-agents
@pytest.mark.usefixtures("two_sign_ins")
def test_signing_in_the_same_agent_again_at_the_limit_replaces_it(world: World) -> None:
    client_id = register(world)
    exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
    exchange(world, authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL))
    exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
    with world.sessions() as session:
        live = session.scalars(select(OAuthGrant.id).where(OAuthGrant.revoked_at.is_(None))).all()
    assert len(live) == 2


@pytest.mark.usefixtures("two_sign_ins")
def test_the_same_agent_with_another_reach_counts_as_another_sign_in(world: World) -> None:
    client_id = register(world)
    exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
    exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL, reach=Reach.ALL))
    with pytest.raises(SignInLimitReachedError):
        decide(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL)


@pytest.mark.usefixtures("two_sign_ins")
def test_sign_ins_on_another_server_do_not_count(world: World) -> None:
    for name in ("Claude Code", "Cursor"):
        exchange(world, authorize(world, client_id=register(world, name), resource=OPENAPI_URL))
    exchange(world, authorize(world, client_id=register(world, "Codex"), spaces=["kb-handbook"]))
