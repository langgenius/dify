"""Redis store for one-shot calls: one key per call, holding the sealed record."""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
from typing import Any, Final, Protocol

_KEY: Final = "one_shot_call:{call_id}"

# KEYS[1]: the call. ARGV[1]: the record it must still hold. ARGV[2]: the new record, left out to delete.
# PTTL and PSETEX rather than KEEPTTL, which needs Redis 6.
_SWAP_LUA: Final = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
if not ARGV[2] then return redis.call('DEL', KEYS[1]) end
local left = redis.call('PTTL', KEYS[1])
if left <= 0 then return 0 end
redis.call('PSETEX', KEYS[1], left, ARGV[2])
return 1
"""


class OneShotCallRedis(Protocol):
    """The Redis calls the store makes; RedisClientWrapper satisfies it."""

    def get(self, name: str) -> Any: ...
    def setex(self, name: str, time: int | timedelta, value: Any) -> Any: ...
    def register_script(self, script: str) -> Callable[..., Any]: ...


class RedisOneShotCallStore:
    """Precondition: ``redis_client`` returns bytes."""

    def __init__(self, *, redis_client: OneShotCallRedis) -> None:
        self._redis = redis_client

    def create(self, call_id: str, sealed: bytes, *, life: timedelta) -> None:
        self._redis.setex(self._name(call_id), life, sealed)

    def get(self, call_id: str) -> bytes | None:
        return self._redis.get(self._name(call_id))

    def replace(self, call_id: str, *, expected: bytes, sealed: bytes) -> bool:
        return self._swap(call_id, expected, sealed)

    def remove(self, call_id: str, *, expected: bytes) -> bool:
        return self._swap(call_id, expected)

    def _swap(self, call_id: str, *records: bytes) -> bool:
        script = self._redis.register_script(_SWAP_LUA)
        return bool(script(keys=[self._name(call_id)], args=list(records)))

    def _name(self, call_id: str) -> str:
        return _KEY.format(call_id=call_id)
