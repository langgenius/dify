"""The compare-and-replace script of the one-shot call store, on a real Redis."""

from __future__ import annotations

import uuid
from datetime import timedelta

from extensions.ext_redis import RedisClientWrapper
from repositories.one_shot_call_store import RedisOneShotCallStore

_LIFE = timedelta(seconds=60)


def test_a_record_changes_only_from_the_one_that_was_read_and_keeps_its_end(
    application_redis: RedisClientWrapper,
) -> None:
    store = RedisOneShotCallStore(redis_client=application_redis)
    call_id = uuid.uuid4().hex
    store.create(call_id, b"\x00one", life=_LIFE)
    key = f"one_shot_call:{call_id}"
    application_redis.expire(key, 20)

    assert not store.replace(call_id, expected=b"other", sealed=b"two")
    assert store.replace(call_id, expected=b"\x00one", sealed=b"\xfftwo")
    assert not store.replace(call_id, expected=b"\x00one", sealed=b"three")

    assert store.get(call_id) == b"\xfftwo"
    assert 0 < application_redis.ttl(key) <= 20


def test_a_record_is_removed_only_when_it_is_the_one_that_was_read_and_never_comes_back(
    application_redis: RedisClientWrapper,
) -> None:
    store = RedisOneShotCallStore(redis_client=application_redis)
    call_id = uuid.uuid4().hex
    store.create(call_id, b"one", life=_LIFE)

    assert not store.remove(call_id, expected=b"other")
    assert store.remove(call_id, expected=b"one")
    assert not store.remove(call_id, expected=b"one")
    assert not store.replace(call_id, expected=b"one", sealed=b"two")
    assert store.get(call_id) is None
