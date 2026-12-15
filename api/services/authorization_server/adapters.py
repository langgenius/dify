"""Runtime adapters of the authorization server's ports: Redis and the SSRF proxy."""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, Protocol, override

from core.helper import ssrf_proxy
from services.authorization_server.clients import CLIENT_METADATA_MAX_BYTES
from services.authorization_server.oauth import AUTHORIZATION_CODE_TTL_SECONDS
from services.authorization_server.ports import AttemptCount, AuthorizationCodeStore, RegistrationRateLimit

CODE_REPLAY_MEMORY_SECONDS = 600
_CODE_KEY = "authorization_server:code:{ref}"
_CODE_USED_KEY = "authorization_server:code_used:{ref}"
_CODE_REPLAYED_KEY = "authorization_server:code_replayed:{ref}"
DCR_RATE_WINDOW_SECONDS = 3600
_DCR_RATE_KEY = "authorization_server:dcr:{ip}"
# Not an address, so no caller's per-address key can collide with it.
_DCR_GLOBAL_RATE_KEY = "authorization_server:dcr-global"


class AuthorizationRedis(Protocol):
    """The Redis commands the authorization server uses: authorization codes and rate counters."""

    def get(self, name: str, /) -> Any: ...

    def set(self, name: str, value: str, /, *, ex: int, nx: bool) -> Any: ...

    def setex(self, name: str, time: int, value: str, /) -> Any: ...

    def delete(self, *names: str | bytes) -> int: ...

    def incr(self, name: str, /) -> int: ...

    def expire(self, name: str, time: int, /) -> Any: ...

    def ttl(self, name: str, /) -> int: ...


class RedisAuthorizationCodeStore(AuthorizationCodeStore):
    def __init__(self, redis_client: AuthorizationRedis) -> None:
        self._redis = redis_client

    @override
    def save(self, code_ref: str, payload: Mapping[str, Any]) -> None:
        self._redis.setex(_CODE_KEY.format(ref=code_ref), AUTHORIZATION_CODE_TTL_SECONDS, json.dumps(payload))

    @override
    def load(self, code_ref: str) -> dict[str, Any] | None:
        raw = self._redis.get(_CODE_KEY.format(ref=code_ref))
        return None if raw is None else json.loads(raw)

    @override
    def discard(self, code_ref: str) -> None:
        self._redis.delete(_CODE_KEY.format(ref=code_ref))

    @override
    def reserve(self, code_ref: str, grant_id: str) -> bool:
        return bool(
            self._redis.set(_CODE_USED_KEY.format(ref=code_ref), grant_id, ex=CODE_REPLAY_MEMORY_SECONDS, nx=True)
        )

    @override
    def release(self, code_ref: str) -> None:
        self._redis.delete(_CODE_USED_KEY.format(ref=code_ref))

    @override
    def redeemed_grant(self, code_ref: str) -> str | None:
        used = self._redis.get(_CODE_USED_KEY.format(ref=code_ref))
        if used is None:
            return None
        return used.decode() if isinstance(used, bytes) else str(used)

    @override
    def mark_replayed(self, code_ref: str) -> None:
        self._redis.setex(_CODE_REPLAYED_KEY.format(ref=code_ref), CODE_REPLAY_MEMORY_SECONDS, "1")

    @override
    def was_replayed(self, code_ref: str) -> bool:
        return self._redis.get(_CODE_REPLAYED_KEY.format(ref=code_ref)) is not None


class RedisRegistrationRateLimit(RegistrationRateLimit):
    def __init__(self, redis_client: AuthorizationRedis) -> None:
        self._redis = redis_client

    @override
    def count_from(self, ip_address: str | None) -> AttemptCount:
        return self._count(_DCR_RATE_KEY.format(ip=ip_address or "unknown"))

    @override
    def count_all(self) -> AttemptCount:
        return self._count(_DCR_GLOBAL_RATE_KEY)

    def _count(self, key: str) -> AttemptCount:
        """Count one attempt in the key's fixed window.

        ``SET NX EX`` creates the counter together with its expiry, so a crash between commands
        cannot leave a counter that blocks its key forever. A counter still found without an
        expiry (it lapsed between the two commands, or predates this scheme) is given one.
        """
        self._redis.set(key, "0", ex=DCR_RATE_WINDOW_SECONDS, nx=True)
        count = self._redis.incr(key)
        remaining = self._redis.ttl(key)
        if remaining < 0:
            self._redis.expire(key, DCR_RATE_WINDOW_SECONDS)
            remaining = DCR_RATE_WINDOW_SECONDS
        return AttemptCount(count=count, retry_after=max(remaining, 1))


def fetch_client_metadata(url: str) -> tuple[int, bytes | None]:
    """Client metadata documents come from arbitrary HTTPS URLs: go through the SSRF proxy.

    The body is streamed and reading stops at the size cap, so an oversized (or endless) document
    is never loaded; its body comes back None, which the registry refuses.
    """
    response = ssrf_proxy.make_request(
        "GET",
        url,
        max_retries=0,
        stream_response=True,
        timeout=5.0,
        follow_redirects=False,
        # The cap is on decoded bytes, which only an identity response lets the reader enforce.
        headers={"Accept": "application/json", "Accept-Encoding": "identity"},
    )
    try:
        buffered = ssrf_proxy.buffer_response(response, max_response_bytes=CLIENT_METADATA_MAX_BYTES)
    except ssrf_proxy.ResponseLimitError:
        return response.status_code, None
    return buffered.status_code, buffered.content
