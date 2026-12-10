from __future__ import annotations

import secrets
from collections.abc import Sequence

from sqlalchemy import select, update

from models.account import Tenant
from models.oauth import OAuthAccessToken, OAuthRefreshToken
from services.authorization_server.contracts import sha256_hex
from services.authorization_server.tokens import TOKEN_ROW_LABEL_INDEXED
from tests.helpers.unit.knowledge_agent import OPENAPI_URL, URLS, World, authorize, exchange, register


def _labels(world: World) -> Sequence[tuple[str, str | None]]:
    with world.sessions() as session:
        return session.execute(select(OAuthAccessToken.device_label, OAuthAccessToken.grant_id)).tuples().all()


def test_a_legacy_refresh_token_is_upgraded_to_the_new_pair(world: World) -> None:
    client_id = register(world)
    issued = exchange(world, authorize(world, client_id=client_id, spaces=["kb-handbook"]))
    legacy = "dfokr_" + secrets.token_urlsafe(32)
    with world.sessions.begin() as session:
        row = session.scalars(select(OAuthRefreshToken)).one()
        row.token_hash = sha256_hex(legacy)
    rotated = world.authorization.exchange_token(
        {"grant_type": "refresh_token", "refresh_token": legacy, "client_id": client_id}, URLS
    )
    assert rotated["access_token"].startswith("dfoa_")
    assert rotated["refresh_token"].startswith("dfor_")
    assert issued["access_token"].startswith("dfoa_")


def test_two_grants_with_one_name_and_workspace_get_different_labels(world: World) -> None:
    for _ in range(2):
        exchange(world, authorize(world, client_id=register(world, "Cursor"), resource=OPENAPI_URL))
    labels = _labels(world)
    assert len({label for label, _ in labels}) == 2
    assert all(label.endswith(f" · {grant_id}") for label, grant_id in labels)


def test_a_long_workspace_name_keeps_the_grant_id_inside_the_indexed_label(world: World) -> None:
    with world.sessions.begin() as session:
        session.execute(update(Tenant).where(Tenant.id == world.tenant).values(name="w" * 255))
    exchange(world, authorize(world, client_id=register(world), resource=OPENAPI_URL))
    ((label, grant_id),) = _labels(world)
    assert label.endswith(f" · {grant_id}")
    assert len(label) == TOKEN_ROW_LABEL_INDEXED
