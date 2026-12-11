"""The per-token rate limit every bearer-authenticated surface (openapi and the knowledge MCP server) shares."""

from __future__ import annotations

from datetime import timedelta

from werkzeug.exceptions import TooManyRequests

from configs import dify_config
from libs.hashing import sha256_hex
from libs.rate_limit import RateLimit, RateLimitScope, build_limiter

LIMIT_BEARER_PER_TOKEN = RateLimit(
    limit=dify_config.OPENAPI_RATE_LIMIT_PER_TOKEN,
    window=timedelta(minutes=1),
    scopes=(RateLimitScope.TOKEN_ID,),
)


# Surfaces without a body formatter (the MCP routes) answer with the class name as ``code``; keep it.
class _BearerRateLimited(TooManyRequests):
    """Per-token 429 with an explicit Retry-After header and no pre-built response,
    so the formatter still renders the canonical ErrorBody ("too_many_requests").
    """

    headers: dict[str, str]

    def __init__(self, retry_after_seconds: int) -> None:
        super().__init__()
        self.headers = {"Retry-After": str(retry_after_seconds)}


def enforce_bearer_rate_limit(token: str) -> None:
    """Count one request of ``token`` and raise a 429 with ``Retry-After`` above the per-token limit.

    The bucket is ``token:<sha256 of the token>``, so one token shares it across api replicas.
    """
    # 0 (or less) disables the per-token limit. Short-circuit here: a limiter built with
    # max_attempts=0 would otherwise treat every request as already over the limit.
    if LIMIT_BEARER_PER_TOKEN.limit <= 0:
        return
    limiter = build_limiter(LIMIT_BEARER_PER_TOKEN)
    key = f"token:{sha256_hex(token)}"
    if limiter.is_rate_limited(key):
        raise _BearerRateLimited(limiter.seconds_until_available(key))
    limiter.increment_rate_limit(key)
