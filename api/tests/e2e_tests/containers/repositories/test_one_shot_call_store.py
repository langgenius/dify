"""The one-shot call store on a real Redis."""

from __future__ import annotations

import uuid
from datetime import timedelta

from extensions.ext_redis import RedisClientWrapper
from repositories.one_shot_call_store import RedisOneShotCallStore


def test_a_call_ends_by_itself_and_is_removed_by_one_caller_only(application_redis: RedisClientWrapper) -> None:
    store = RedisOneShotCallStore(redis_client=application_redis)
    call_id = uuid.uuid4().hex
    store.create(call_id, b"\x00\xffone", life=timedelta(seconds=20))

    assert store.get(call_id) == b"\x00\xffone"
    assert 0 < application_redis.ttl(f"one_shot_call:{call_id}") <= 20
    assert store.remove(call_id)
    assert not store.remove(call_id)
    assert store.get(call_id) is None
