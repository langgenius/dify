from __future__ import annotations

import secrets

from sqlalchemy import select

from models.oauth import OAuthRefreshToken
from services.authorization_server.contracts import sha256_hex
from tests.helpers.unit.knowledge_agent import URLS, World, authorize, exchange, register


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
