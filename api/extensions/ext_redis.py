import functools
import logging
import socket
import ssl
import sys
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator
from datetime import timedelta
from types import TracebackType
from typing import Any, Protocol, Self, override, runtime_checkable

import redis
from pydantic import TypeAdapter
from redis import RedisError
from redis.backoff import ExponentialWithJitterBackoff  # type: ignore
from redis.cache import CacheConfig
from redis.client import Pipeline, PubSub
from redis.cluster import ClusterNode, ClusterPipeline, RedisCluster
from redis.connection import Connection, SSLConnection
from redis.exceptions import ConnectionError, TimeoutError
from redis.retry import Retry
from redis.sentinel import Sentinel
from redis.typing import EncodableT
from typing_extensions import TypedDict

from configs import dify_config
from dify_app import DifyApp
from extensions.redis_names import (
    RedisKeyArg,
    deserialize_redis_name_arg,
    get_redis_key_prefix,
    normalize_redis_key_prefix,
    serialize_redis_match_pattern,
    serialize_redis_name,
    serialize_redis_name_arg,
    serialize_redis_name_args,
)
from libs.broadcast_channel.channel import BroadcastChannel as BroadcastChannelProtocol
from libs.broadcast_channel.redis.pubsub_channel import BroadcastChannel as RedisBroadcastChannel
from libs.broadcast_channel.redis.sharded_channel import ShardedRedisBroadcastChannel
from libs.broadcast_channel.redis.streams_channel import StreamsBroadcastChannel

logger = logging.getLogger(__name__)

_sorted_set_entries = TypeAdapter(list[tuple[bytes, float]])


_normalize_redis_key_prefix = normalize_redis_key_prefix
_serialize_redis_name = serialize_redis_name
_serialize_redis_name_arg = serialize_redis_name_arg
_serialize_redis_name_args = serialize_redis_name_args

_PREFIX_EXEMPT_CLIENT_ATTRIBUTES = frozenset(
    ("close", "connection_pool", "dbsize", "echo", "flushall", "flushdb", "get_default_node", "get_encoder")
    + ("get_nodes", "get_primaries", "get_replicas", "info", "ping", "publish", "response_callbacks", "time")
)


@runtime_checkable
class _ScriptRegistrar(Protocol):
    def register_script(self, script: str) -> Callable[..., Any]: ...


_INCR_IF_EXISTS_LUA = """
-- Exactly 1 key and no arguments.
-- KEYS[1]: Existing integer counter key, including the deployment prefix.
-- Returns the incremented integer, or nil (Lua false) if the key is missing.
-- INCR preserves TTL; checking existence atomically avoids recreating an
-- expired/deleted counter without an expiry.
if redis.call('EXISTS', KEYS[1]) == 0 then return false end
return redis.call('INCR', KEYS[1])
"""


class _PrefixedRedisCommands(ABC):
    """Translate logical keys for an initialized client or pipeline using a normalized prefix.

    Redis-py handles options, fields, members and values unchanged. Results also pass
    through, except for self-returning commands on a wrapped pipeline.
    """

    __slots__ = ()

    @abstractmethod
    def _command_target(self) -> Any: ...

    @abstractmethod
    def _command_prefix(self) -> str: ...

    def _wrap_command_result(self, result: Any) -> Any:
        return result

    def _key(self, name: RedisKeyArg) -> RedisKeyArg:
        return _serialize_redis_name_arg(name, self._command_prefix())

    def get(self, name: str | bytes) -> Any:
        return self._wrap_command_result(self._command_target().get(self._key(name)))

    def set(self, name: RedisKeyArg, value: Any, *args: Any, **kwargs: Any) -> Any:
        return self._wrap_command_result(self._command_target().set(self._key(name), value, *args, **kwargs))

    def setex(self, name: str | bytes, time: int | timedelta, value: Any) -> Any:
        return self._wrap_command_result(self._command_target().setex(self._key(name), time, value))

    def setnx(self, name: RedisKeyArg, value: Any) -> Any:
        return self._wrap_command_result(self._command_target().setnx(self._key(name), value))

    def mget(self, keys: RedisKeyArg | Iterable[RedisKeyArg], *args: RedisKeyArg) -> Any:
        """Read or queue a read of scalar or iterable keys in input order."""
        target = self._command_target()
        prefix = self._command_prefix()
        if not prefix:
            return self._wrap_command_result(target.mget(keys, *args))
        if isinstance(keys, memoryview):
            keys = keys.tobytes()
        physical_keys = (
            _serialize_redis_name_arg(keys, prefix)
            if isinstance(keys, (str, bytes, bytearray))
            else (_serialize_redis_name_arg(key, prefix) for key in keys)
        )
        return self._wrap_command_result(target.mget(physical_keys, *_serialize_redis_name_args(args, prefix)))

    def delete(self, *names: RedisKeyArg) -> Any:
        keys = _serialize_redis_name_args(names, self._command_prefix())
        return self._wrap_command_result(self._command_target().delete(*keys))

    def unlink(self, *names: RedisKeyArg) -> Any:
        keys = _serialize_redis_name_args(names, self._command_prefix())
        return self._wrap_command_result(self._command_target().unlink(*keys))

    def incr(self, name: RedisKeyArg, amount: int = 1) -> Any:
        return self._wrap_command_result(self._command_target().incr(self._key(name), amount))

    def incrby(self, name: RedisKeyArg, amount: int = 1) -> Any:
        return self._wrap_command_result(self._command_target().incrby(self._key(name), amount))

    def decr(self, name: RedisKeyArg, amount: int = 1) -> Any:
        return self._wrap_command_result(self._command_target().decr(self._key(name), amount))

    def decrby(self, name: RedisKeyArg, amount: int = 1) -> Any:
        return self._wrap_command_result(self._command_target().decrby(self._key(name), amount))

    def expire(self, name: RedisKeyArg, time: int | timedelta, *args: bool, **kwargs: bool) -> Any:
        return self._wrap_command_result(self._command_target().expire(self._key(name), time, *args, **kwargs))

    def pexpire(self, name: RedisKeyArg, time: int | timedelta, *args: bool, **kwargs: bool) -> Any:
        return self._wrap_command_result(self._command_target().pexpire(self._key(name), time, *args, **kwargs))

    def exists(self, *names: RedisKeyArg) -> Any:
        keys = _serialize_redis_name_args(names, self._command_prefix())
        return self._wrap_command_result(self._command_target().exists(*keys))

    def ttl(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().ttl(self._key(name)))

    def pttl(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().pttl(self._key(name)))

    def getdel(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().getdel(self._key(name)))

    def hset(self, name: RedisKeyArg, *args: Any, **kwargs: Any) -> Any:
        return self._wrap_command_result(self._command_target().hset(self._key(name), *args, **kwargs))

    def hget(self, name: RedisKeyArg, key: EncodableT) -> Any:
        return self._wrap_command_result(self._command_target().hget(self._key(name), key))

    def hmget(self, name: RedisKeyArg, keys: EncodableT | Iterable[EncodableT], *args: EncodableT) -> Any:
        return self._wrap_command_result(self._command_target().hmget(self._key(name), keys, *args))

    def hgetall(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().hgetall(self._key(name)))

    def hkeys(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().hkeys(self._key(name)))

    def hexists(self, name: RedisKeyArg, key: str | bytes) -> Any:
        return self._wrap_command_result(self._command_target().hexists(self._key(name), key))

    def hsetnx(self, name: RedisKeyArg, key: str | bytes, value: str | bytes) -> Any:
        return self._wrap_command_result(self._command_target().hsetnx(self._key(name), key, value))

    def hincrby(self, name: RedisKeyArg, key: EncodableT, amount: int = 1) -> Any:
        return self._wrap_command_result(self._command_target().hincrby(self._key(name), key, amount))

    def hdel(self, name: RedisKeyArg, *keys: str | bytes) -> Any:
        return self._wrap_command_result(self._command_target().hdel(self._key(name), *keys))

    def hlen(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().hlen(self._key(name)))

    def sadd(self, name: RedisKeyArg, *values: EncodableT) -> Any:
        return self._wrap_command_result(self._command_target().sadd(self._key(name), *values))

    def srem(self, name: RedisKeyArg, *values: EncodableT) -> Any:
        return self._wrap_command_result(self._command_target().srem(self._key(name), *values))

    def smembers(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().smembers(self._key(name)))

    def scard(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().scard(self._key(name)))

    def sismember(self, name: RedisKeyArg, value: EncodableT) -> Any:
        return self._wrap_command_result(self._command_target().sismember(self._key(name), value))

    def lpush(self, name: RedisKeyArg, *values: EncodableT) -> Any:
        return self._wrap_command_result(self._command_target().lpush(self._key(name), *values))

    def rpush(self, name: RedisKeyArg, *values: EncodableT) -> Any:
        return self._wrap_command_result(self._command_target().rpush(self._key(name), *values))

    def lpop(self, name: RedisKeyArg, count: int | None = None) -> Any:
        return self._wrap_command_result(self._command_target().lpop(self._key(name), count=count))

    def rpop(self, name: RedisKeyArg, count: int | None = None) -> Any:
        return self._wrap_command_result(self._command_target().rpop(self._key(name), count=count))

    def lrange(self, name: RedisKeyArg, start: int, end: int) -> Any:
        return self._wrap_command_result(self._command_target().lrange(self._key(name), start, end))

    def llen(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().llen(self._key(name)))

    def zadd(
        self,
        name: RedisKeyArg,
        mapping: Any,
        nx: bool = False,
        xx: bool = False,
        ch: bool = False,
        incr: bool = False,
        gt: bool = False,
        lt: bool = False,
    ) -> Any:
        result = self._command_target().zadd(self._key(name), mapping, nx=nx, xx=xx, ch=ch, incr=incr, gt=gt, lt=lt)
        return self._wrap_command_result(result)

    def zrange(self, name: RedisKeyArg, *args: Any, **kwargs: Any) -> Any:
        return self._wrap_command_result(self._command_target().zrange(self._key(name), *args, **kwargs))

    def zrem(self, name: RedisKeyArg, *values: str | bytes | int | float) -> Any:
        return self._wrap_command_result(self._command_target().zrem(self._key(name), *values))

    def zremrangebyscore(self, name: RedisKeyArg, min: float | str, max: float | str) -> Any:
        return self._wrap_command_result(self._command_target().zremrangebyscore(self._key(name), min, max))

    def zcard(self, name: RedisKeyArg) -> Any:
        return self._wrap_command_result(self._command_target().zcard(self._key(name)))

    def zscore(self, name: RedisKeyArg, value: EncodableT) -> Any:
        return self._wrap_command_result(self._command_target().zscore(self._key(name), value))

    def zincrby(self, name: RedisKeyArg, amount: float, value: EncodableT) -> Any:
        return self._wrap_command_result(self._command_target().zincrby(self._key(name), amount, value))


class _PrefixedPipelineWrapper(_PrefixedRedisCommands):
    """Bind an SDK pipeline to a fixed nonempty prefix without exposing it through chaining.

    Preserve the SDK's context, queue, and error semantics; block exceptions propagate.
    """

    __slots__ = ("_pipeline", "_prefix")

    def __init__(self, pipeline: Pipeline | ClusterPipeline, prefix: str) -> None:
        self._pipeline = pipeline
        self._prefix = prefix

    @override
    def _command_target(self) -> Any:
        return self._pipeline

    @override
    def _command_prefix(self) -> str:
        return self._prefix

    @override
    def _wrap_command_result(self, result: Any) -> Any:
        return self if result is self._pipeline else result

    def __bool__(self) -> bool:
        return True

    def __enter__(self) -> Self:
        self._pipeline.__enter__()
        return self

    def __exit__(
        self, exc_type: type[BaseException] | None, exc_value: BaseException | None, traceback: TracebackType | None
    ) -> None:
        self._pipeline.__exit__(exc_type, exc_value, traceback)

    def __len__(self) -> int:
        return len(self._pipeline)

    def execute(self, raise_on_error: bool = True) -> list[Any]:
        return self._pipeline.execute(raise_on_error=raise_on_error)

    def reset(self) -> None:
        self._pipeline.reset()


class RedisClientWrapper(_PrefixedRedisCommands):
    """Dispatch only after initialization, applying the current prefix to logical keys.

    An empty prefix preserves raw pipelines and delegated commands. A nonempty
    prefix restricts delegation to commands that do not translate keys.
    """

    _client: redis.Redis | RedisCluster | None

    def __init__(self) -> None:
        self._client = None

    def initialize(self, client: redis.Redis | RedisCluster) -> None:
        if self._client is None:
            self._client = client

    def _require_client(self) -> redis.Redis | RedisCluster:
        if self._client is None:
            raise RuntimeError("Redis client is not initialized. Call init_app first.")
        return self._client

    def _get_prefix(self) -> str:
        return get_redis_key_prefix()

    @override
    def _command_target(self) -> Any:
        return self._require_client()

    @override
    def _command_prefix(self) -> str:
        return self._get_prefix()

    def lock(
        self,
        name: str,
        timeout: float | None = None,
        sleep: float = 0.1,
        blocking: bool = True,
        blocking_timeout: float | None = None,
        thread_local: bool = True,
    ) -> Any:
        return self._require_client().lock(
            _serialize_redis_name(name, self._get_prefix()),
            timeout=timeout,
            sleep=sleep,
            blocking=blocking,
            blocking_timeout=blocking_timeout,
            thread_local=thread_local,
        )

    def incr_if_exists(self, name: str) -> int | None:
        """Increment an existing integer counter, preserving TTL; return None if absent."""
        count = self.eval(_INCR_IF_EXISTS_LUA, 1, _serialize_redis_name(name, self._get_prefix()))
        if count is not None and not isinstance(count, int):
            raise ValueError("Invalid Redis counter response")
        return count

    def zrangebyscore_withscores(self, name: str, minimum: str, maximum: str) -> list[tuple[bytes, float]]:
        """Read the scored entries in the given range from a logical Redis key."""
        entries = self._require_client().zrangebyscore(
            _serialize_redis_name(name, self._get_prefix()), minimum, maximum, withscores=True
        )
        return _sorted_set_entries.validate_python(entries)

    def pubsub(self) -> PubSub:
        return self._require_client().pubsub()

    def eval(self, script: str, numkeys: int, *args: str | int) -> Any:
        # Lua callers supply physical names, matching the historically delegated API.
        # Redis script responses are dynamically shaped at this SDK boundary.
        return self._require_client().execute_command("EVAL", script, numkeys, *args)

    def pipeline(self, transaction: bool = True, shard_hint: str | None = None) -> Any:
        """Create a pipeline on the initialized client, wrapping it only for a configured namespace."""
        raw_pipeline = self._require_client().pipeline(transaction=transaction, shard_hint=shard_hint)
        prefix = self._get_prefix()
        return _PrefixedPipelineWrapper(raw_pipeline, prefix) if prefix else raw_pipeline

    def scan_iter(
        self, match: RedisKeyArg | None = None, count: int | None = None, _type: str | None = None, **kwargs: Any
    ) -> Iterator[Any]:
        """Return an iterator from the initialized client, scoped to logical keys if prefixed.

        A None match scans the entire namespace. The namespace is captured before
        iteration, and result keys retain the SDK's str or bytes representation.
        """
        client = self._command_target()
        prefix = self._get_prefix()
        pattern = serialize_redis_match_pattern(match, prefix) if prefix else match
        keys = client.scan_iter(match=pattern, count=count, _type=_type, **kwargs)
        if not prefix:
            return keys
        return (deserialize_redis_name_arg(key, prefix) for key in keys)

    def keys(self, pattern: RedisKeyArg = "*", **kwargs: Any) -> list[Any]:
        """List logical keys matching a pattern on the initialized client.

        RedisCluster defaults to a single primary for KEYS. Use scan_iter for
        cluster-wide iteration.
        """
        client = self._command_target()
        prefix = self._get_prefix()
        if not prefix:
            return client.keys(pattern, **kwargs)
        keys = client.keys(serialize_redis_match_pattern(pattern, prefix), **kwargs)
        return [deserialize_redis_name_arg(key, prefix) for key in keys]

    def register_script(self, script: str) -> Callable[..., Any]:
        """Register a script on the initialized client; execution takes logical Redis keys."""
        client = self._require_client()
        if not isinstance(client, _ScriptRegistrar):
            raise RuntimeError("Redis client does not support Lua script registration")
        registered_script = client.register_script(script)

        def execute(
            keys: list[RedisKeyArg] | tuple[RedisKeyArg, ...] | None = None,
            args: list[Any] | tuple[Any, ...] | None = None,
            client: RedisClientWrapper | redis.Redis | RedisCluster | _PrefixedPipelineWrapper | None = None,
        ) -> Any:
            """Run against the chosen client and namespace, rejecting prefixed pipelines."""
            if isinstance(client, _PrefixedPipelineWrapper):
                raise NotImplementedError("Registered Lua scripts are not supported on prefixed pipelines")
            if isinstance(client, RedisClientWrapper):
                prefix = client._get_prefix()
                execution_client = client._require_client()
            else:
                prefix = self._get_prefix()
                execution_client = client if client is not None else self._require_client()
            redis_keys = _serialize_redis_name_args(tuple(keys or ()), prefix)
            return registered_script(keys=redis_keys, args=args, client=execution_client)

        return execute

    def __getattr__(self, item: str) -> Any:
        """Delegate permitted attributes to the initialized client; reject unsafe fallbacks."""
        if item.startswith("__") and item.endswith("__"):
            raise AttributeError(item)
        if self._get_prefix() and item not in _PREFIX_EXEMPT_CLIENT_ATTRIBUTES:
            raise NotImplementedError(f"Redis attribute {item!r} is not supported with REDIS_KEY_PREFIX")
        return getattr(self._require_client(), item)


redis_client: RedisClientWrapper = RedisClientWrapper()
_pubsub_redis_client: redis.Redis | RedisCluster | None = None


class RedisSSLParamsDict(TypedDict):
    ssl_cert_reqs: int
    ssl_ca_certs: str | None
    ssl_certfile: str | None
    ssl_keyfile: str | None


class RedisHealthParamsDict(TypedDict):
    retry: Retry
    socket_timeout: float | None
    socket_connect_timeout: float | None
    health_check_interval: int | None
    socket_keepalive: bool
    socket_keepalive_options: dict[int, int]


class RedisClusterHealthParamsDict(TypedDict):
    retry: Retry
    socket_timeout: float | None
    socket_connect_timeout: float | None
    socket_keepalive: bool
    socket_keepalive_options: dict[int, int]


class RedisBaseParamsDict(TypedDict):
    username: str | None
    password: str | None
    db: int
    encoding: str
    encoding_errors: str
    decode_responses: bool
    protocol: int
    cache_config: CacheConfig | None
    retry: Retry
    socket_timeout: float | None
    socket_connect_timeout: float | None
    health_check_interval: int | None
    socket_keepalive: bool
    socket_keepalive_options: dict[int, int]


def _get_ssl_configuration() -> tuple[type[Connection | SSLConnection], dict[str, Any]]:
    """Get SSL configuration for Redis connection."""
    if not dify_config.REDIS_USE_SSL:
        return Connection, {}

    cert_reqs_map = {
        "CERT_NONE": ssl.CERT_NONE,
        "CERT_OPTIONAL": ssl.CERT_OPTIONAL,
        "CERT_REQUIRED": ssl.CERT_REQUIRED,
    }
    ssl_cert_reqs = cert_reqs_map.get(dify_config.REDIS_SSL_CERT_REQS, ssl.CERT_NONE)

    ssl_kwargs = {
        "ssl_cert_reqs": ssl_cert_reqs,
        "ssl_ca_certs": dify_config.REDIS_SSL_CA_CERTS,
        "ssl_certfile": dify_config.REDIS_SSL_CERTFILE,
        "ssl_keyfile": dify_config.REDIS_SSL_KEYFILE,
    }

    return SSLConnection, ssl_kwargs


def _get_cache_configuration() -> CacheConfig | None:
    """Get client-side cache configuration if enabled."""
    if not dify_config.REDIS_ENABLE_CLIENT_SIDE_CACHE:
        return None

    resp_protocol = dify_config.REDIS_SERIALIZATION_PROTOCOL
    if resp_protocol < 3:
        raise ValueError("Client side cache is only supported in RESP3")

    return CacheConfig()


def _get_retry_policy() -> Retry:
    """Build the shared retry policy for Redis connections."""
    return Retry(
        backoff=ExponentialWithJitterBackoff(
            base=dify_config.REDIS_RETRY_BACKOFF_BASE,
            cap=dify_config.REDIS_RETRY_BACKOFF_CAP,
        ),
        retries=dify_config.REDIS_RETRY_RETRIES,
        supported_errors=(
            ConnectionError,
            TimeoutError,
            BrokenPipeError,
            OSError,
        ),
    )


def _get_connection_health_params() -> RedisHealthParamsDict:
    """Get connection health and retry parameters for standalone and Sentinel Redis clients."""
    socket_keepalive_options: dict[int, int] = {}
    if sys.platform == "linux":
        socket_keepalive_options[socket.TCP_KEEPIDLE] = dify_config.REDIS_KEEPALIVE_IDLE
        socket_keepalive_options[socket.TCP_KEEPINTVL] = dify_config.REDIS_KEEPALIVE_INTERVAL
        socket_keepalive_options[socket.TCP_KEEPCNT] = dify_config.REDIS_KEEPALIVE_COUNT
    elif sys.platform == "darwin":
        socket_keepalive_options[socket.TCP_KEEPALIVE] = dify_config.REDIS_KEEPALIVE_IDLE

    return RedisHealthParamsDict(
        retry=_get_retry_policy(),
        socket_timeout=dify_config.REDIS_SOCKET_TIMEOUT,
        socket_connect_timeout=dify_config.REDIS_SOCKET_CONNECT_TIMEOUT,
        health_check_interval=dify_config.REDIS_HEALTH_CHECK_INTERVAL,
        socket_keepalive=dify_config.REDIS_KEEPALIVE,
        socket_keepalive_options=socket_keepalive_options,
    )


def _get_cluster_connection_health_params() -> RedisClusterHealthParamsDict:
    """Get retry and timeout parameters for Redis Cluster clients.

    RedisCluster does not support ``health_check_interval`` as a constructor
    keyword (it is silently stripped by ``cleanup_kwargs``), so it is excluded
    here. Only ``retry``, ``socket_timeout``, and ``socket_connect_timeout``
    are passed through.
    """
    health_params = _get_connection_health_params()
    result: RedisClusterHealthParamsDict = {
        "retry": health_params["retry"],
        "socket_timeout": health_params["socket_timeout"],
        "socket_connect_timeout": health_params["socket_connect_timeout"],
        "socket_keepalive": health_params["socket_keepalive"],
        "socket_keepalive_options": health_params["socket_keepalive_options"],
    }
    return result


def _get_base_redis_params() -> RedisBaseParamsDict:
    """Get base Redis connection parameters including retry and health policy."""
    return RedisBaseParamsDict(
        username=dify_config.REDIS_USERNAME,
        password=dify_config.REDIS_PASSWORD or None,
        db=dify_config.REDIS_DB,
        encoding="utf-8",
        encoding_errors="strict",
        decode_responses=False,
        protocol=dify_config.REDIS_SERIALIZATION_PROTOCOL,
        cache_config=_get_cache_configuration(),
        **_get_connection_health_params(),
    )


def _parse_redis_nodes(value: str) -> list[tuple[str, int]]:
    nodes = []
    for raw_node in value.split(","):
        host, separator, port = raw_node.strip().rpartition(":")
        if not separator or not host or not port:
            raise ValueError(f"Invalid Redis node: {raw_node}")
        if host.startswith("[") and host.endswith("]"):
            host = host[1:-1]
        nodes.append((host, int(port)))
    return nodes


def _create_sentinel_client(redis_params: RedisBaseParamsDict) -> redis.Redis | RedisCluster:
    """Create Redis client using Sentinel configuration."""
    if not dify_config.REDIS_SENTINELS:
        raise ValueError("REDIS_SENTINELS must be set when REDIS_USE_SENTINEL is True")

    if not dify_config.REDIS_SENTINEL_SERVICE_NAME:
        raise ValueError("REDIS_SENTINEL_SERVICE_NAME must be set when REDIS_USE_SENTINEL is True")

    sentinel_hosts = _parse_redis_nodes(dify_config.REDIS_SENTINELS)

    health_params = _get_connection_health_params()

    sentinel_kwargs = {
        "socket_timeout": dify_config.REDIS_SENTINEL_SOCKET_TIMEOUT,
        "username": dify_config.REDIS_SENTINEL_USERNAME,
        "password": dify_config.REDIS_SENTINEL_PASSWORD,
        "socket_keepalive": health_params["socket_keepalive"],
        "socket_keepalive_options": health_params["socket_keepalive_options"],
    }

    if dify_config.REDIS_MAX_CONNECTIONS:
        sentinel_kwargs["max_connections"] = dify_config.REDIS_MAX_CONNECTIONS

    sentinel = Sentinel(
        sentinel_hosts,
        sentinel_kwargs=sentinel_kwargs,
    )

    params: dict[str, Any] = {**redis_params}
    master: redis.Redis = sentinel.master_for(dify_config.REDIS_SENTINEL_SERVICE_NAME, **params)
    return master


def _create_cluster_client() -> redis.Redis | RedisCluster:
    """Create Redis cluster client."""
    if not dify_config.REDIS_CLUSTERS:
        raise ValueError("REDIS_CLUSTERS must be set when REDIS_USE_CLUSTERS is True")

    nodes = [ClusterNode(host=host, port=port) for host, port in _parse_redis_nodes(dify_config.REDIS_CLUSTERS)]

    cluster_kwargs: dict[str, Any] = {
        "startup_nodes": nodes,
        "password": dify_config.REDIS_CLUSTERS_PASSWORD,
        "protocol": dify_config.REDIS_SERIALIZATION_PROTOCOL,
        "cache_config": _get_cache_configuration(),
        **_get_cluster_connection_health_params(),
    }
    if dify_config.REDIS_MAX_CONNECTIONS:
        cluster_kwargs["max_connections"] = dify_config.REDIS_MAX_CONNECTIONS
    cluster: RedisCluster = RedisCluster(**cluster_kwargs)
    return cluster


def _create_standalone_client(redis_params: RedisBaseParamsDict) -> redis.Redis | RedisCluster:
    """Create standalone Redis client."""
    connection_class, ssl_kwargs = _get_ssl_configuration()

    params: dict[str, Any] = {
        **redis_params,
        "host": dify_config.REDIS_HOST,
        "port": dify_config.REDIS_PORT,
        "connection_class": connection_class,
    }

    if dify_config.REDIS_MAX_CONNECTIONS:
        params["max_connections"] = dify_config.REDIS_MAX_CONNECTIONS

    if ssl_kwargs:
        params.update(ssl_kwargs)

    pool = redis.ConnectionPool(**params)
    client: redis.Redis = redis.Redis(connection_pool=pool)
    return client


def _create_pubsub_client(pubsub_url: str, use_clusters: bool) -> redis.Redis | RedisCluster:
    max_conns = dify_config.REDIS_MAX_CONNECTIONS

    if use_clusters:
        health_params = _get_cluster_connection_health_params()
        kwargs: dict[str, Any] = {**health_params}
        if max_conns:
            kwargs["max_connections"] = max_conns
        return RedisCluster.from_url(pubsub_url, **kwargs)

    standalone_health_params: dict[str, Any] = dict(_get_connection_health_params())
    kwargs = {**standalone_health_params}
    if max_conns:
        kwargs["max_connections"] = max_conns
    return redis.Redis.from_url(pubsub_url, **kwargs)


def init_app(app: DifyApp) -> None:
    """Attach the cache client and select the global event-transport client.

    Requires valid settings for the selected cache topology. Explicit PubSub
    URLs take precedence; otherwise Sentinel is reused without requiring
    standalone Redis host settings.
    """
    global redis_client

    # Determine Redis mode and create appropriate client
    if dify_config.REDIS_USE_SENTINEL:
        redis_params = _get_base_redis_params()
        client = _create_sentinel_client(redis_params)
    elif dify_config.REDIS_USE_CLUSTERS:
        client = _create_cluster_client()
    else:
        redis_params = _get_base_redis_params()
        client = _create_standalone_client(redis_params)

    # Initialize the wrapper and attach to app
    redis_client.initialize(client)
    app.extensions["redis"] = redis_client

    global _pubsub_redis_client
    _pubsub_redis_client = client
    pubsub_redis_url = (dify_config.PUBSUB_REDIS_URL or "").strip()
    if pubsub_redis_url or not dify_config.REDIS_USE_SENTINEL:
        _pubsub_redis_client = _create_pubsub_client(
            dify_config.normalized_pubsub_redis_url, dify_config.PUBSUB_REDIS_USE_CLUSTERS
        )


def get_pubsub_broadcast_channel() -> BroadcastChannelProtocol:
    assert _pubsub_redis_client is not None, "PubSub redis Client should be initialized here."
    if dify_config.PUBSUB_REDIS_CHANNEL_TYPE == "sharded":
        return ShardedRedisBroadcastChannel(_pubsub_redis_client)
    if dify_config.PUBSUB_REDIS_CHANNEL_TYPE == "streams":
        return StreamsBroadcastChannel(
            _pubsub_redis_client,
            retention_seconds=dify_config.PUBSUB_STREAMS_RETENTION_SECONDS,
        )
    return RedisBroadcastChannel(_pubsub_redis_client)


def redis_fallback[T](default_return: T | None = None):  # type: ignore
    """
    decorator to handle Redis operation exceptions and return a default value when Redis is unavailable.

    Args:
        default_return: The value to return when a Redis operation fails. Defaults to None.
    """

    def decorator[**P, R](func: Callable[P, R]) -> Callable[P, R | T | None]:
        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R | T | None:
            try:
                return func(*args, **kwargs)
            except RedisError as e:
                func_name = getattr(func, "__name__", "Unknown")
                logger.warning("Redis operation failed in %s: %s", func_name, str(e), exc_info=True)
                return default_return

        return wrapper

    return decorator
