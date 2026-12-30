"""Check key translation using redis-py command builders without Redis I/O."""

from collections.abc import Callable, Iterable, Iterator
from datetime import timedelta
from operator import methodcaller
from unittest.mock import MagicMock

import pytest
from redis import Redis
from redis.client import PubSub
from redis.commands.helpers import list_or_args

from extensions.ext_redis import RedisClientWrapper, _PrefixedPipelineWrapper
from extensions.redis_names import (
    RedisKeyArg,
    deserialize_redis_name_arg,
    serialize_redis_match_pattern,
    serialize_redis_name_arg,
)
from repositories.trigger.subscription_repository import RedisTriggerSubscriptionRefreshReservations
from services.trigger.subscription_refresh_service import TriggerSubscriptionRefreshJob, TriggerSubscriptionRefreshRef
from tests.helpers.unit.config_override import config_overrides_context

type _Transport = tuple[RedisClientWrapper, MagicMock]
type _MgetArgs = tuple[RedisKeyArg | Iterable[RedisKeyArg], *tuple[RedisKeyArg, ...]]


@pytest.mark.parametrize(
    ("transform", "value", "expected"),
    [
        (serialize_redis_name_arg, "item", "app[1]*?:item"),
        (serialize_redis_name_arg, b"\xff", b"app[1]*?:\xff"),
        (serialize_redis_name_arg, bytearray(b"item"), b"app[1]*?:item"),
        (serialize_redis_name_arg, memoryview(b"item"), b"app[1]*?:item"),
        (deserialize_redis_name_arg, b"app[1]*?:app[1]*?:one", b"app[1]*?:one"),
        (deserialize_redis_name_arg, "app[1]*?:one", "one"),
        (deserialize_redis_name_arg, b"other:one", b"other:one"),
        (serialize_redis_match_pattern, None, r"app\[1\]\*\?:*"),
        (serialize_redis_match_pattern, "item[ab]*", r"app\[1\]\*\?:item[ab]*"),
        (serialize_redis_match_pattern, b"item*", rb"app\[1\]\*\?:item*"),
        (serialize_redis_match_pattern, memoryview(b"item?"), rb"app\[1\]\*\?:item?"),
        (serialize_redis_match_pattern, bytearray(b"item?"), rb"app\[1\]\*\?:item?"),
    ],
)
def test_redis_names(transform: Callable[..., object], value: RedisKeyArg | None, expected: str | bytes) -> None:
    with config_overrides_context(REDIS_KEY_PREFIX=" app[1]*? "):
        result = transform(value)
        assert result == expected
        assert isinstance(result, type(expected))
        assert transform(value, "app[1]*?") == expected
        assert transform(value, "") is value
        assert transform(value, " \t ") is value


@pytest.mark.parametrize(
    ("invoke", "wire"),
    [
        (methodcaller("get", "key"), ("GET", "app:key")),
        (methodcaller("set", "key", b"v", timedelta(seconds=2), nx=True), ("SET", "app:key", b"v", "NX", "EX", 2)),
        (
            methodcaller("set", "key", b"v", ifeq=b"old", px=timedelta(milliseconds=500)),
            ("SET", "app:key", b"v", "IFEQ", b"old", "PX", 500),
        ),
        (methodcaller("mget", ["key", b"other"]), ("MGET", "app:key", b"app:other")),
        (methodcaller("unlink", "key", b"other"), ("UNLINK", "app:key", b"app:other")),
        (methodcaller("incrby", "key", 3), ("INCRBY", "app:key", 3)),
        (methodcaller("decr", "key"), ("DECRBY", "app:key", 1)),
        (methodcaller("decrby", "key", 2), ("DECRBY", "app:key", 2)),
        (methodcaller("expire", "key", timedelta(seconds=3), True), ("EXPIRE", "app:key", 3, "NX")),
        (methodcaller("pexpire", "key", 600, gt=True), ("PEXPIRE", "app:key", 600, "GT")),
        (methodcaller("hget", "key", b"field"), ("HGET", "app:key", b"field")),
        (methodcaller("hmget", "key", [b"field"], "other"), ("HMGET", "app:key", b"field", "other")),
        (methodcaller("hincrby", "key", b"field", -3), ("HINCRBY", "app:key", b"field", -3)),
        (methodcaller("sadd", "key", "value"), ("SADD", "app:key", "value")),
        (methodcaller("srem", "key", "value"), ("SREM", "app:key", "value")),
        (methodcaller("smembers", "key"), ("SMEMBERS", "app:key")),
        (methodcaller("scard", "key"), ("SCARD", "app:key")),
        (methodcaller("sismember", "key", "value"), ("SISMEMBER", "app:key", "value")),
        (methodcaller("lpush", "key", "value"), ("LPUSH", "app:key", "value")),
        (methodcaller("rpush", "key", "value"), ("RPUSH", "app:key", "value")),
        (methodcaller("lpop", "key"), ("LPOP", "app:key")),
        (methodcaller("lpop", "key", count=2), ("LPOP", "app:key", 2)),
        (methodcaller("rpop", "key"), ("RPOP", "app:key")),
        (methodcaller("rpop", "key", count=0), ("RPOP", "app:key", 0)),
        (methodcaller("lrange", "key", 0, -1), ("LRANGE", "app:key", 0, -1)),
        (methodcaller("llen", "key"), ("LLEN", "app:key")),
        (methodcaller("zrange", "key", 0, 1, withscores=True), ("ZRANGE", "app:key", 0, 1, "WITHSCORES")),
        (methodcaller("zscore", "key", "member"), ("ZSCORE", "app:key", "member")),
        (methodcaller("zincrby", "key", 0.5, "member"), ("ZINCRBY", "app:key", 0.5, "member")),
        (methodcaller("delete", b"api_token:\xff"), ("DEL", b"app:api_token:\xff")),
    ],
)
def test_wire_keys(redis_transport: _Transport, invoke: methodcaller, wire: tuple[object, ...]) -> None:
    client, sent = redis_transport
    sdk = client._require_client()
    assert isinstance(sdk, Redis)
    with config_overrides_context(REDIS_KEY_PREFIX="app"), sdk.pipeline() as raw:
        invoke(client)
        invoke(_PrefixedPipelineWrapper(raw, "app"))
        assert [args for args, _ in raw.command_stack] == [wire]
    assert sent.call_args.args == wire


@pytest.mark.parametrize("prefix", ["", " \t ", "app"], ids=["blank", "whitespace", "prefixed"])
@pytest.mark.parametrize(
    ("make_args", "logical"),
    [
        pytest.param(lambda: (["a", b"b"],), ("a", b"b"), id="list"),
        pytest.param(lambda: ("a", b"b"), ("a", b"b"), id="varargs"),
        pytest.param(lambda: (iter(("a", "b")),), ("a", "b"), id="generator"),
        pytest.param(lambda: (b"a",), (b"a",), id="bytes"),
        pytest.param(lambda: (bytearray(b"a"),), (b"a",), id="bytearray"),
        pytest.param(lambda: (memoryview(b"a"),), (b"a",), id="memoryview"),
        pytest.param(lambda: ([],), (), id="empty"),
    ],
)
def test_mget_forms(
    redis_transport: _Transport,
    monkeypatch: pytest.MonkeyPatch,
    prefix: str,
    make_args: Callable[[], _MgetArgs],
    logical: tuple[str | bytes, ...],
) -> None:
    client, _ = redis_transport
    args, prefixed = make_args(), bool(prefix.strip())

    def receive(first: object, *extra: object) -> list[object]:
        if not prefixed:
            assert first is args[0]
            assert extra == args[1:]
        return list_or_args(first, extra)

    monkeypatch.setattr(client._require_client(), "mget", receive)
    expected = [f"app:{k}" if isinstance(k, str) else b"app:" + k for k in logical] if prefixed else list(logical)
    with config_overrides_context(REDIS_KEY_PREFIX=prefix):
        assert client.mget(*args) == expected


@pytest.mark.parametrize(("match", "wire"), [(None, r"app\[1\]\*\?:*"), (memoryview(b"*"), rb"app\[1\]\*\?:*")])
def test_prefixed_discovery(redis_transport: _Transport, match: RedisKeyArg | None, wire: str | bytes) -> None:
    client, sent = redis_transport
    physical, logical = [b"app[1]*?:item", "app[1]*?:app[1]*?:item"], [b"item", "app[1]*?:item"]
    with config_overrides_context(REDIS_KEY_PREFIX="app[1]*?"):
        sent.return_value = physical
        assert (client.keys() if match is None else client.keys(match)) == logical
        sent.assert_called_once_with("KEYS", wire)
        sent.return_value = (0, physical)
        iterator = client.scan_iter(match=match, count=7, _type="string")
    with config_overrides_context(REDIS_KEY_PREFIX="other"):
        assert list(iterator) == logical
    assert sent.call_args.args[2:] == (b"MATCH", wire, b"COUNT", 7, b"TYPE", "string")


@pytest.mark.parametrize("prefix", ["", " \t "])
def test_raw_discovery(redis_transport: _Transport, monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    client, sent = redis_transport
    names, pattern = [b"other:one", "app:two"], memoryview(b"*")
    iterator = iter(names)

    def scan(*, match: object, **_options: object) -> Iterator[bytes | str]:
        assert match is pattern
        return iterator

    monkeypatch.setattr(client._require_client(), "scan_iter", scan)
    sent.return_value = names
    with config_overrides_context(REDIS_KEY_PREFIX=prefix):
        assert client.scan_iter(match=pattern) is iterator
        assert client.keys(pattern) is names
    assert sent.call_args.args[1] is pattern


@pytest.mark.parametrize("invoke", [RedisClientWrapper.scan_iter, RedisClientWrapper.keys])
def test_discovery_requires_a_client(invoke: Callable[[RedisClientWrapper], object]) -> None:
    with pytest.raises(RuntimeError, match="not initialized"):
        invoke(RedisClientWrapper())


@pytest.mark.parametrize(
    ("name", "args"),
    [("append", ("key", "v")), ("mset", ({"key": "v"},)), ("touch", ("key",)), ("setbit", ("key", 0, 1)), ("scan", ())],
)
def test_unwrapped_commands(redis_transport: _Transport, name: str, args: tuple[object, ...]) -> None:
    client, sent = redis_transport
    invoke = methodcaller(name, *args)
    with config_overrides_context(REDIS_KEY_PREFIX="app"):
        with pytest.raises(NotImplementedError, match="REDIS_KEY_PREFIX"):
            invoke(client)
        with pytest.raises(AttributeError):
            invoke(client.pipeline())
    sent.assert_not_called()
    invoke(client)
    assert sent.call_args.args[0] == name.upper()


@pytest.mark.parametrize("prefix", ["", "app"])
def test_allowed_attributes(redis_transport: _Transport, prefix: str) -> None:
    client, sent = redis_transport
    with config_overrides_context(REDIS_KEY_PREFIX=prefix):
        client.ping()
        client.publish("channel", "message")
        assert client.get_encoder().encode("value") == b"value"
        with client.pubsub() as channel:
            assert isinstance(channel, PubSub)
        with pytest.raises(AttributeError):
            _ = client.__unknown_redis_attribute__
        client.close()
    assert [call.args for call in sent.call_args_list] == [("PING",), ("PUBLISH", "channel", "message")]


@pytest.mark.parametrize("prefix", ["", " \t ", "app"])
def test_pipeline_lifecycle(redis_transport: _Transport, monkeypatch: pytest.MonkeyPatch, prefix: str) -> None:
    client, _ = redis_transport
    sdk = client._require_client()
    assert isinstance(sdk, Redis)
    raw = sdk.pipeline()

    def pipeline(**options: object) -> object:
        assert options == {"transaction": False, "shard_hint": "hint"}
        return raw

    def execute(*, raise_on_error: bool) -> list[bool]:
        assert not raise_on_error
        assert [args for args, _ in raw.command_stack] == [("SET", "app:key", "value"), ("EXPIRE", "app:key", 3)]
        raw.reset()
        return [True, True]

    monkeypatch.setattr(sdk, "pipeline", pipeline)
    with config_overrides_context(REDIS_KEY_PREFIX=prefix):
        pipe = client.pipeline(transaction=False, shard_hint="hint")
    assert bool(pipe) is True
    if not prefix.strip():
        assert pipe is raw
        return
    monkeypatch.setattr(raw, "execute", execute)
    with config_overrides_context(REDIS_KEY_PREFIX="other"), pipe as active:
        assert len(active) == 0
        assert active.set("key", "value").expire("key", 3).execute(raise_on_error=False) == [True, True]
        active.get("discarded")
        assert len(active) == 1
        active.reset()
        assert len(active) == 0
    pipe.get("unexecuted")
    with pytest.raises(ValueError, match="abort"), pipe:
        raise ValueError("abort")
    assert len(pipe) == 0
    for result in (None, 1):
        monkeypatch.setattr(raw, "delete", lambda _key, result=result: result)
        assert pipe.delete("key") is result


def test_script_execution_target(redis_transport: _Transport, monkeypatch: pytest.MonkeyPatch) -> None:
    client, sent = redis_transport
    target = RedisClientWrapper()
    target.initialize(client._require_client())
    monkeypatch.setattr(target, "_get_prefix", lambda: "target")
    with config_overrides_context(REDIS_KEY_PREFIX="app"):
        script = client.register_script("return KEYS[1]")
        with pytest.raises(NotImplementedError, match="prefixed pipelines"):
            script(keys=["key"], client=client.pipeline())
        sent.assert_not_called()
        script(keys=[b"key"], client=target)
    assert sent.call_args.args[0] == "EVALSHA"
    assert sent.call_args.args[2:] == (1, b"target:key")


def test_reservation_release_evals_physical_key(redis_transport: _Transport) -> None:
    client, sent = redis_transport
    store = RedisTriggerSubscriptionRefreshReservations(redis=client)
    with config_overrides_context(REDIS_KEY_PREFIX="app"):
        store.release(TriggerSubscriptionRefreshJob(TriggerSubscriptionRefreshRef("tenant", "sub"), "owner"))
    assert sent.call_args.args[0] == "EVAL"
    assert sent.call_args.args[2:] == (1, "app:trigger_provider_refresh_lock:tenant_sub", "owner")
