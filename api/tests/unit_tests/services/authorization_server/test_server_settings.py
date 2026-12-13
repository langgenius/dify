"""The deployment's settings for the authorization server, from configuration to what a client sees."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from extensions.application_services.authorization_server import authorization_server_settings
from libs.datetime_utils import ensure_aware_utc
from models.oauth import OAuthRefreshToken
from services.authorization_server.errors import (
    AuthorizationServerError,
    InvalidAuthorizationRequestError,
    OAuthError,
    RegistrationClosedError,
    RegistrationThrottledError,
)
from tests.helpers.unit.knowledge_agent import (
    CALLBACK,
    URLS,
    authorize,
    client_registry,
    exchange,
    knowledge_agent_world,
    register,
)


# spec: knowledge-agent-access/registration-turned-off
def test_with_registration_off_no_client_registers_or_signs_in_by_registration(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    earlier = client_registry(sqlite_session_factory, fetch_client_metadata=None).register(
        {"redirect_uris": [CALLBACK]}, ip_address=None
    )
    config_overrides(OAUTH_DYNAMIC_CLIENT_REGISTRATION_ENABLED=False)
    settings = authorization_server_settings()

    with knowledge_agent_world(sqlite_session_factory, settings=settings) as world:
        with pytest.raises(OAuthError) as refused:
            register(world)
        assert (type(refused.value), refused.value.code) == (RegistrationClosedError, "access_denied")
        with pytest.raises(AuthorizationServerError) as unknown:
            authorize(world, client_id=earlier.client_id, spaces=["kb-handbook"])
        assert (type(unknown.value), unknown.value.code, unknown.value.message) == (
            InvalidAuthorizationRequestError,
            "invalid_client",
            "Unknown client",
        )
        metadata = world.authorization.server_metadata(URLS)
        assert metadata is not None
        assert metadata.registration_enabled is False


# spec: knowledge-agent-access/client-from-a-host-that-is-not-allowed
def test_a_metadata_url_of_an_unlisted_host_is_refused_before_it_is_fetched(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    config_overrides(inner_oauth_client_metadata_allowed_hosts="Agent.example, other.example")
    fetched: list[str] = []

    def fetch(url: str) -> tuple[int, bytes]:
        fetched.append(url)
        return 404, b""

    registry = client_registry(
        sqlite_session_factory, fetch_client_metadata=fetch, settings=authorization_server_settings()
    )
    listed = "https://AGENT.example:8443/client.json"
    for url in ("https://evil.example/client.json", "https://sub.agent.example/client.json", listed):
        with pytest.raises(AuthorizationServerError) as refused:
            registry.resolve(url)
        assert (type(refused.value), refused.value.code) == (InvalidAuthorizationRequestError, "invalid_client")
    assert fetched == [listed]


# spec: knowledge-agent-access/deployment-ceiling
# spec: knowledge-agent-access/per-address-limit
def test_registration_limits_follow_the_configuration(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None]
) -> None:
    config_overrides(
        OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_IP_PER_HOUR=1, OAUTH_CLIENT_REGISTRATION_RATE_LIMIT_PER_HOUR=2
    )
    body = {"redirect_uris": [CALLBACK]}
    with knowledge_agent_world(sqlite_session_factory, settings=authorization_server_settings()) as world:
        world.authorization.register_client(body, ip_address="10.0.0.1")
        with pytest.raises(RegistrationThrottledError, match="Too many client registrations"):
            world.authorization.register_client(body, ip_address="10.0.0.1")
        world.authorization.register_client(body, ip_address="10.0.0.2")
        with pytest.raises(RegistrationThrottledError, match="temporarily unavailable"):
            world.authorization.register_client(body, ip_address="10.0.0.3")


# spec: knowledge-agent-access/token-lifetimes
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
    assert ensure_aware_utc(expires_at) == now + timedelta(days=3)
    config_overrides(OAUTH_TTL_DAYS=9)
    assert authorization_server_settings().refresh_token_ttl == timedelta(days=3)
