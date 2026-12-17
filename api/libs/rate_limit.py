"""Typed rate-limit decorator over ``libs.helper.RateLimiter`` (sliding-
window Redis ZSET). The decorator keys IP and session scopes from the request;
use :func:`enforce` when the bucket key is computed in-handler (account and
token scopes). The limits themselves live next to the routes they guard.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from functools import wraps
from typing import ParamSpec, TypeVar

from flask import request, session
from werkzeug.exceptions import TooManyRequests

from libs.helper import RateLimiter, extract_remote_ip


class RateLimitScope(StrEnum):
    IP = "ip"
    SESSION = "session"
    ACCOUNT = "account"
    TOKEN_ID = "token_id"


@dataclass(frozen=True, slots=True)
class RateLimit:
    """One sliding-window limit.

    ``bucket`` names the independent Redis budget the limit guards. Limits that
    read the same scope keys can be independent (for example a public lookup and
    a login-start endpoint both keyed by client IP), so each decorated limit
    names its bucket; limits that intentionally count toward one budget share a
    bucket name. Without a bucket, the scopes alone form the prefix, which keeps
    imperative ``enforce`` callers compatible.
    """

    limit: int
    window: timedelta
    scopes: tuple[RateLimitScope, ...]
    bucket: str | None = None


def _one_key(scope: RateLimitScope) -> str:
    match scope:
        case RateLimitScope.IP:
            return f"ip:{extract_remote_ip(request) or 'unknown'}"
        case RateLimitScope.SESSION:
            return f"session:{session.get('_id', 'anon')}"
        case RateLimitScope.ACCOUNT | RateLimitScope.TOKEN_ID:
            raise ValueError(f"the {scope} rate-limit key is composed by the caller; use enforce()")


def _composite_key(scopes: tuple[RateLimitScope, ...]) -> str:
    return "|".join(_one_key(s) for s in scopes)


def _limiter_prefix(spec: RateLimit) -> str:
    prefix = "rl:" + "+".join(s.value for s in spec.scopes)
    return f"{prefix}:{spec.bucket}" if spec.bucket else prefix


def build_limiter(spec: RateLimit) -> RateLimiter:
    return RateLimiter(
        prefix=_limiter_prefix(spec),
        max_attempts=spec.limit,
        time_window=int(spec.window.total_seconds()),
    )


_P = ParamSpec("_P")
_R = TypeVar("_R")


def rate_limit(spec: RateLimit) -> Callable[[Callable[_P, _R]], Callable[_P, _R]]:
    """Apply after auth decorators that the scopes read from."""
    limiter = build_limiter(spec)

    def wrap(fn: Callable[_P, _R]) -> Callable[_P, _R]:
        @wraps(fn)
        def inner(*args: _P.args, **kwargs: _P.kwargs) -> _R:
            key = _composite_key(spec.scopes)
            if limiter.is_rate_limited(key):
                raise TooManyRequests("rate_limited")
            limiter.increment_rate_limit(key)
            return fn(*args, **kwargs)

        return inner

    return wrap


def enforce(spec: RateLimit, *, key: str) -> None:
    """Imperative form — caller composes the bucket key to match scope
    semantics (the key is opaque here).
    """
    limiter = build_limiter(spec)
    if limiter.is_rate_limited(key):
        raise TooManyRequests("rate_limited")
    limiter.increment_rate_limit(key)
