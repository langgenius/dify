"""Redis store for one-shot calls: one key per call, sealed."""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final, Protocol

_KEY: Final = "one_shot_call:{call_id}"


class OneShotCallRedis(Protocol):
    """The Redis calls the store makes; RedisClientWrapper satisfies it."""

    def get(self, name: str) -> Any: ...
    def setex(self, name: str, time: int | timedelta, value: Any) -> Any: ...
    def delete(self, *names: str) -> int: ...


class RedisOneShotCallStore:
    """Precondition: ``redis_client`` returns bytes."""

    def __init__(self, *, redis_client: OneShotCallRedis) -> None:
        self._redis = redis_client

    def create(self, call_id: str, sealed: bytes, *, life: timedelta) -> None:
        self._redis.setex(self._name(call_id), life, sealed)

    def get(self, call_id: str) -> bytes | None:
        return self._redis.get(self._name(call_id))

    def remove(self, call_id: str) -> bool:
        return self._redis.delete(self._name(call_id)) > 0

    def _name(self, call_id: str) -> str:
        return _KEY.format(call_id=call_id)
