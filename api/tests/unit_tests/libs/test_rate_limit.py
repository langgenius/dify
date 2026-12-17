"""Unit tests for the sliding-window limiter's retry hint."""

from __future__ import annotations

from typing import cast
from unittest.mock import patch

import pytest
from redis import Redis

from libs.helper import RateLimiter, _RateLimiterRedisClient


@pytest.fixture
def redis_client() -> _RateLimiterRedisClient:
    # A real client whose execute_command each test replaces. RateLimiter's protocol follows dify's
    # RedisClientWrapper, whose zadd accepts a wider mapping than redis-py's stubs.
    return cast(_RateLimiterRedisClient, Redis())


def test_seconds_until_available_returns_remaining_window(
    redis_client: _RateLimiterRedisClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ZSET oldest entry score = 100; window = 60s; now = 130s → remaining = 30s."""
    rl = RateLimiter("rl:bearer:token", max_attempts=60, time_window=60, redis_client=redis_client)
    monkeypatch.setattr(redis_client, "execute_command", lambda *_args, **_kwargs: [(b"member-1", 100.0)])
    with patch("libs.helper.time.time", return_value=130):
        assert rl.seconds_until_available("k1") == 30


def test_seconds_until_available_floor_one_second(
    redis_client: _RateLimiterRedisClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even when math says <1s remaining, return at least 1 so client backs off measurably."""
    rl = RateLimiter("rl:bearer:token", max_attempts=60, time_window=60, redis_client=redis_client)
    monkeypatch.setattr(redis_client, "execute_command", lambda *_args, **_kwargs: [(b"member-1", 119.5)])
    with patch("libs.helper.time.time", return_value=180):
        # window expired (180 > 119.5+60=179.5 by 0.5s) — bucket is actually free now
        # but this method only called when is_rate_limited() == True; defensive floor.
        assert rl.seconds_until_available("k1") >= 1


def test_seconds_until_available_empty_bucket(
    redis_client: _RateLimiterRedisClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No entries → 1s sentinel (defensive; should not be reached when limited)."""
    rl = RateLimiter("rl:bearer:token", max_attempts=60, time_window=60, redis_client=redis_client)
    monkeypatch.setattr(redis_client, "execute_command", lambda *_args, **_kwargs: [])
    assert rl.seconds_until_available("k1") == 1
