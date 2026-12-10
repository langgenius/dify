"""Consent on the openapi server: reach (one workspace or all) and the access the member picks."""

from __future__ import annotations

import json

import pytest
from sqlalchemy import select

from models.account import Account, AccountStatus
from models.oauth import OAuthGrant
from services.authorization_server.contracts import AccessError, ConsentSection
from services.authorization_server.oauth import OAuthError
from services.openapi_resource.profile import OPENAPI_RESOURCE
from tests.helpers.unit.knowledge_agent import MCP_URL, URLS, World, authorize, decide, exchange, register
from tests.unit_tests.services.authorization_server.conftest import OPENAPI_URL


def test_reach_all_stores_no_workspace_and_sits_beside_a_workspace_connection(world: World) -> None:
    client_id = register(world)
    one = exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL))
    every = exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL, reach="all"))
    with world.sessions() as session:
        live = session.scalars(select(OAuthGrant.tenant_id).where(OAuthGrant.revoked_at.is_(None))).all()
    assert sorted(live, key=str) == sorted([None, world.tenant], key=str)
    assert one["scope"] == "openapi:read"
    assert every["scope"] == "openapi:read"


def test_a_consent_answer_without_reach_or_scopes_means_this_workspace_and_read_only(world: World) -> None:
    flow = authorize(world, client_id=register(world), resource=OPENAPI_URL, scope="openapi:read openapi:write")
    assert exchange(world, flow)["scope"] == "openapi:read"
    with world.sessions() as session:
        assert session.scalars(select(OAuthGrant.tenant_id)).one() == world.tenant


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        ({"reach": "everything"}, "invalid_request"),
        ({"scopes": ["knowledge:read"]}, "invalid_scope"),
        ({"scopes": []}, "invalid_scope"),
    ],
)
def test_an_unknown_reach_or_scope_is_refused_not_widened(world: World, answer: dict[str, object], code: str) -> None:
    with pytest.raises(AccessError) as refused:
        decide(world, client_id=register(world), resource=OPENAPI_URL, **answer)
    assert (refused.value.status, refused.value.code) == (422, code)


def test_knowledge_offers_one_workspace_only(world: World) -> None:
    with pytest.raises(AccessError) as refused:
        decide(
            world,
            client_id=register(world),
            resource=MCP_URL,
            reach="all",
            sections={ConsentSection.KNOWLEDGE_BASES: {"knowledge_base_ids": ["kb-handbook"]}},
        )
    assert refused.value.code == "invalid_request"


def test_a_reach_all_connection_refreshes_until_the_account_is_banned(world: World) -> None:
    client_id = register(world)
    issued = exchange(world, authorize(world, client_id=client_id, resource=OPENAPI_URL, reach="all"))
    form = {"grant_type": "refresh_token", "client_id": client_id}
    rotated = world.authorization.exchange_token({**form, "refresh_token": issued["refresh_token"]}, URLS)
    with world.sessions.begin() as session:
        account = session.get(Account, world.member)
        assert account is not None
        account.status = AccountStatus.BANNED
    with pytest.raises(OAuthError):
        world.authorization.exchange_token({**form, "refresh_token": rotated["refresh_token"]}, URLS)


def test_openapi_scopes_alone_pick_the_openapi_server(world: World) -> None:
    flow = authorize(world, client_id=register(world), resource=None, scope="openapi:read")
    assert exchange(world, flow)["scope"] == "openapi:read"
    with world.sessions() as session:
        assert session.scalars(select(OAuthGrant.resource)).one() == OPENAPI_RESOURCE.path


def test_a_code_still_names_its_resource_url_for_pods_of_the_previous_release(world: World) -> None:
    authorize(world, client_id=register(world), resource=OPENAPI_URL)
    codes = [value for key, value in world.redis.values.items() if key.startswith("authorization_server:code:")]
    (payload,) = [json.loads(str(value)) for value in codes]
    assert payload["resource"] == OPENAPI_URL
