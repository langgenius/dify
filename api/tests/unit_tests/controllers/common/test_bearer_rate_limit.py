"""Unit tests for the per-token bearer rate limit."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from unittest.mock import patch

import pytest
from redis import Redis

from controllers.common import bearer_rate_limit
from controllers.common.bearer_rate_limit import LIMIT_BEARER_PER_TOKEN, _BearerRateLimited, enforce_bearer_rate_limit
from extensions.ext_redis import RedisClientWrapper
from libs.hashing import sha256_hex
from libs.helper import RateLimiter
from libs.rate_limit import RateLimit, RateLimitScope
from tests.helpers.unit.config_override import apply_config_overrides

TOKEN = "dfoa_token"
BUCKET = f"rl:token_id:token:{sha256_hex(TOKEN)}"


@pytest.fixture
def redis_client(monkeypatch: pytest.MonkeyPatch) -> Iterator[Redis[bytes]]:
    """A real client whose execute_command each test replaces; the limiter reaches it through dify's wrapper."""
    apply_config_overrides(monkeypatch, REDIS_KEY_PREFIX="")
    with Redis() as client:
        yield client


def _wrapped(client: Redis[bytes]) -> RedisClientWrapper:
    wrapper = RedisClientWrapper()
    wrapper.initialize(client)
    return wrapper


def _use_limiter(monkeypatch: pytest.MonkeyPatch, limiter: RateLimiter) -> None:
    monkeypatch.setattr(bearer_rate_limit, "build_limiter", lambda _spec: limiter)


def test_limit_bearer_per_token_uses_500_per_minute_default() -> None:
    assert LIMIT_BEARER_PER_TOKEN.limit == 500
    assert LIMIT_BEARER_PER_TOKEN.window == timedelta(minutes=1)


def test_enforce_bearer_rate_limit_counts_the_token_hash_under_limit(
    redis_client: Redis[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[tuple[object, ...]] = []

    def execute_command(*args: object, **_kwargs: object) -> int:
        commands.append(args)
        return 0

    monkeypatch.setattr(redis_client, "execute_command", execute_command)
    _use_limiter(
        monkeypatch,
        RateLimiter(
            "rl:token_id",
            max_attempts=60,
            time_window=60,
            member_factory=lambda: "member-1",
            redis_client=_wrapped(redis_client),
        ),
    )
    with patch("libs.helper.time.time", return_value=100):
        enforce_bearer_rate_limit(TOKEN)
    assert commands == [
        ("ZREMRANGEBYSCORE", BUCKET, "-inf", 40),
        ("ZCARD", BUCKET),
        ("ZADD", BUCKET, 100, "member-1"),
        ("EXPIRE", BUCKET, 120),
    ]


def test_enforce_bearer_rate_limit_raises_429_with_retry_after(
    redis_client: Redis[bytes], monkeypatch: pytest.MonkeyPatch
) -> None:
    commands: list[tuple[object, ...]] = []

    def execute_command(*args: object, **_kwargs: object) -> list[tuple[bytes, float]] | int:
        commands.append(args)
        if args[0] == "ZRANGE":
            return [(b"member-1", 63.0)]
        return 60 if args[0] == "ZCARD" else 0

    monkeypatch.setattr(redis_client, "execute_command", execute_command)
    _use_limiter(
        monkeypatch, RateLimiter("rl:token_id", max_attempts=60, time_window=60, redis_client=_wrapped(redis_client))
    )
    with patch("libs.helper.time.time", return_value=100), pytest.raises(_BearerRateLimited) as exc:
        enforce_bearer_rate_limit(TOKEN)
    assert [command[0] for command in commands] == ["ZREMRANGEBYSCORE", "ZCARD", "ZRANGE"]
    # Header-only TooManyRequests: the canonical ErrorBody (code "too_many_requests") is built
    # later by the openapi formatter; here we only assert the advisory header rides along.
    assert dict(exc.value.headers).get("Retry-After") == "23"


def test_enforce_bearer_rate_limit_disabled_when_limit_is_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[RateLimit] = []
    monkeypatch.setattr(bearer_rate_limit, "build_limiter", built.append)
    # 0 disables the limit — short-circuit before building/consulting a limiter.
    monkeypatch.setattr(
        bearer_rate_limit,
        "LIMIT_BEARER_PER_TOKEN",
        RateLimit(limit=0, window=timedelta(minutes=1), scopes=(RateLimitScope.TOKEN_ID,)),
    )
    enforce_bearer_rate_limit(TOKEN)
    assert built == []
