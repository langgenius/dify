"""The deployment's settings for the authorization server, from configuration to what a client sees."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from models.oauth import OAuthRefreshToken
from services.authorization_server.clients import ClientRegistry
from services.authorization_server.contracts import AccessError, aware
from services.authorization_server.oauth import OAuthError
from services.knowledge_agent.oauth import DCR_CLIENT_ID_PREFIX
from services.mcp_authorization import authorization_server_settings
from tests.helpers.unit.knowledge_agent import (
    CALLBACK,
    SETTINGS,
    URLS,
    FakeRedis,
    authorize,
    exchange,
    knowledge_agent_world,
    register,
)


def test_with_registration_off_no_client_registers_or_signs_in_by_registration(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    earlier = ClientRegistry(
        settings=SETTINGS,
        session_maker=sqlite_session_factory,
        redis_client=FakeRedis(),
        fetch_client_metadata=None,
        client_id_prefix=DCR_CLIENT_ID_PREFIX,
        clock=lambda: datetime.now(UTC),
    ).register({"redirect_uris": [CALLBACK]}, ip_address=None)
    config_overrides(OAUTH_DYNAMIC_CLIENT_REGISTRATION_ENABLED=False)
    settings = authorization_server_settings()

    with knowledge_agent_world(sqlite_session_factory, settings=settings) as world:
        with pytest.raises(OAuthError) as refused:
            register(world)
        assert (refused.value.status, refused.value.error) == (403, "access_denied")
        with pytest.raises(AccessError) as unknown:
            authorize(world, client_id=earlier["client_id"], spaces=["kb-handbook"])
        assert (unknown.value.status, unknown.value.code, unknown.value.message) == (
            422,
            "invalid_client",
            "Unknown client",
        )
        metadata = world.authorization.server_metadata(URLS)
        assert metadata is not None
        assert "registration_endpoint" not in metadata


def test_a_metadata_url_of_an_unlisted_host_is_refused_before_it_is_fetched(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    config_overrides(inner_oauth_client_metadata_allowed_hosts="Agent.example, other.example")
    fetched: list[str] = []

    def fetch(url: str) -> tuple[int, bytes]:
        fetched.append(url)
        return 404, b""

    registry = ClientRegistry(
        settings=authorization_server_settings(),
        session_maker=sqlite_session_factory,
        redis_client=FakeRedis(),
        fetch_client_metadata=fetch,
        client_id_prefix=DCR_CLIENT_ID_PREFIX,
        clock=lambda: datetime.now(UTC),
    )
    listed = "https://AGENT.example:8443/client.json"
    for url in ("https://evil.example/client.json", "https://sub.agent.example/client.json", listed):
        with pytest.raises(AccessError) as refused:
            registry.resolve(url)
        assert (refused.value.status, refused.value.code) == (422, "invalid_client")
    assert fetched == [listed]


def test_registration_limits_follow_the_configuration(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    config_overrides(
        OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_IP_PER_HOUR=1, OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_HOUR=2
    )
    body = {"redirect_uris": [CALLBACK]}
    with knowledge_agent_world(sqlite_session_factory, settings=authorization_server_settings()) as world:
        world.authorization.register_client(body, ip_address="10.0.0.1")
        with pytest.raises(OAuthError, match="Too many client registrations"):
            world.authorization.register_client(body, ip_address="10.0.0.1")
        world.authorization.register_client(body, ip_address="10.0.0.2")
        with pytest.raises(OAuthError, match="temporarily unavailable"):
            world.authorization.register_client(body, ip_address="10.0.0.3")


def test_a_sign_in_lasts_as_many_days_as_configured(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    config_overrides(OAUTH_REFRESH_TOKEN_IDLE_DAYS=3)
    now = datetime.now(UTC)
    with knowledge_agent_world(
        sqlite_session_factory, clock=lambda: now, settings=authorization_server_settings()
    ) as world:
        exchange(world, authorize(world, client_id=register(world), spaces=["kb-handbook"]))
        with world.sessions() as session:
            expires_at = session.scalars(select(OAuthRefreshToken.expires_at)).one()
    assert aware(expires_at) == now + timedelta(days=3)
    config_overrides(OAUTH_TTL_DAYS=9)
    assert authorization_server_settings().refresh_token_ttl == timedelta(days=3)
