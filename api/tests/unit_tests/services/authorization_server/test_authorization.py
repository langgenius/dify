"""Consent on the openapi server: reach (one workspace or all) and the access the member picks."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from models.account import Account, AccountStatus
from models.oauth import OAuthAccessToken, OAuthGrant
from services.authorization_server.contracts import ConsentSection, Reach
from services.authorization_server.errors import AuthorizationServerError, InvalidAuthorizationRequestError, OAuthError
from services.openapi_resource.profile import OPENAPI_RESOURCE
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
from tests.unit_tests.services.authorization_server.conftest import NOTES_URL, NotesPolicy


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
        decide(world, client_id=register(world), resource=OPENAPI_URL, answer=consent_answer(scopes=scopes))
    assert (type(refused.value), refused.value.code) == (InvalidAuthorizationRequestError, "invalid_scope")


def test_knowledge_offers_one_workspace_only(world: World) -> None:
    with pytest.raises(AuthorizationServerError) as refused:
        decide(
            world,
            client_id=register(world),
            resource=MCP_URL,
            answer=consent_answer(
                reach=Reach.ALL, sections={ConsentSection.KNOWLEDGE_BASES: {"knowledge_base_ids": ["kb-handbook"]}}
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


def test_openapi_scopes_alone_pick_the_openapi_server(world: World) -> None:
    flow = authorize(world, client_id=register(world), resource=None, scope="openapi:read")
    assert exchange(world, flow).scope == "openapi:read"
    with world.sessions() as session:
        assert session.scalars(select(OAuthGrant.resource)).one() == OPENAPI_RESOURCE.path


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
    (earlier,) = world.connections.list_connections(account_id=world.member)

    def refuse(**_: object) -> None:
        raise RuntimeError("the limits store is down")

    monkeypatch.setattr(notes, "on_grant_created", refuse)
    with pytest.raises(RuntimeError):
        exchange(world, authorize(world, client_id=client_id, resource=NOTES_URL))
    assert [live.grant_id for live in world.connections.list_connections(account_id=world.member)] == [earlier.grant_id]
    with world.sessions() as session:
        assert len(session.scalars(select(OAuthGrant.id)).all()) == 2
