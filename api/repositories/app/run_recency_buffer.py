"""Redis-backed run start buffer keeping tenant snapshots and dirty index co-located per slot.

Invariants:
- All keys for one shard share the hash tag ``{recency-<shard>}``, keeping
  multi-key Lua scripts in a single Redis Cluster slot even with ``REDIS_KEY_PREFIX``.
- Timestamps are stored as integer UTC microseconds since the Unix epoch so
  Redis and SQL retain identical microsecond precision across flushes.
- Writes are monotonic; acknowledgements remove an entry only when the buffered
  value is absent or ``<=`` the committed batch timestamp, never erasing a newer start.
"""

from collections import defaultdict
from collections.abc import Iterator, Sequence
from datetime import datetime, timedelta
from zlib import crc32

from redis.exceptions import RedisError

from domain.app.run_recency import ResourceKey, ResourceKind, RunStart
from extensions.ext_redis import RedisClientWrapper
from services.app.run_recency import RunRecencyUnavailableError

_SHARDS = 32
_BATCH_SIZE = 200
_BATCHES_PER_SHARD = 8
_EPOCH = datetime(1970, 1, 1)
_MICROSECOND = timedelta(microseconds=1)

_RECORD = """
local current = redis.call('HGET', KEYS[2], ARGV[2])
if not current or tonumber(current) < tonumber(ARGV[3]) then
    redis.call('HSET', KEYS[2], ARGV[2], ARGV[3])
    redis.call('ZADD', KEYS[1], ARGV[3], ARGV[1])
end
"""

_ACK = """
for i = 1, #ARGV, 4 do
    local tenant_key = KEYS[tonumber(ARGV[i])]
    local current = redis.call('HGET', tenant_key, ARGV[i+2])
    if not current then
        redis.call('ZREM', KEYS[1], ARGV[i+1])
    elseif tonumber(current) <= tonumber(ARGV[i+3]) then
        redis.call('HDEL', tenant_key, ARGV[i+2])
        redis.call('ZREM', KEYS[1], ARGV[i+1])
    end
end
"""


def _shard(tenant_id: str) -> int:
    return crc32(tenant_id.encode()) % _SHARDS


def _prefix(shard: int) -> str:
    return f"app_recency:{{recency-{shard}}}:"


def _decode(raw: bytes | str) -> str:
    return raw.decode() if isinstance(raw, bytes) else raw


def _key(field: str) -> ResourceKey:
    kind, resource_id = field.split(":", 1)
    return ResourceKey(ResourceKind(kind), resource_id)


def _to_micros(value: datetime) -> int:
    return (value - _EPOCH) // _MICROSECOND


def _from_micros(micros: int) -> datetime:
    return _EPOCH + micros * _MICROSECOND


class RedisRunStartBuffer:
    """Redis implementation of ``RunStartBuffer`` honoring ``REDIS_KEY_PREFIX``."""

    def __init__(self, redis: RedisClientWrapper) -> None:
        self._redis = redis

    def record(self, start: RunStart) -> None:
        """Atomically advance the pending timestamp and dirty index for one resource.

        Precondition: ``start.started_at`` is naive UTC.
        Postcondition: Both the tenant hash and shard dirty ZSET hold at least
        ``start.started_at``; an older start leaves both unchanged.
        """
        prefix = _prefix(_shard(start.tenant_id))
        field = f"{start.resource.kind}:{start.resource.id}"
        self._redis.register_script(_RECORD)(
            keys=[prefix + "dirty", prefix + start.tenant_id],
            args=[
                f"{start.tenant_id}:{field}",
                field,
                _to_micros(start.started_at),
            ],
        )

    def pending(self, tenant_id: str) -> dict[ResourceKey, datetime]:
        """Read one atomic pending snapshot for ``tenant_id``.

        Precondition: ``tenant_id`` is a workspace identifier.
        Postcondition: Returns all unacknowledged pending starts for ``tenant_id``
        as naive UTC datetimes. Raises ``RunRecencyUnavailableError`` on any Redis
        failure so callers never mistake an outage for an empty buffer.
        """
        try:
            entries = self._redis.hgetall(_prefix(_shard(tenant_id)) + tenant_id)
        except (RedisError, RuntimeError) as exc:
            raise RunRecencyUnavailableError from exc
        return {_key(_decode(field)): _from_micros(int(value)) for field, value in entries.items()}

    def batches(self) -> Iterator[list[RunStart]]:
        """Yield bounded, oldest-first batches across all shards without deleting them.

        Postcondition: Each yielded batch contains at most ``_BATCH_SIZE`` entries
        from a single shard, and each shard yields at most ``_BATCHES_PER_SHARD``
        batches per sweep.
        """
        for shard in range(_SHARDS):
            remaining = _BATCHES_PER_SHARD
            while remaining and (batch := self._read_batch(shard)):
                yield batch
                remaining = remaining - 1 if len(batch) == _BATCH_SIZE else 0

    def _read_batch(self, shard: int) -> list[RunStart]:
        entries = self._redis.zrange_withscores(_prefix(shard) + "dirty", 0, _BATCH_SIZE - 1)
        batch: list[RunStart] = []
        for member, score in entries:
            tenant_id, field = _decode(member).split(":", 1)
            batch.append(RunStart(tenant_id, _key(field), _from_micros(int(score))))
        return batch

    def acknowledge(self, batch: Sequence[RunStart]) -> None:
        """Compare-and-remove committed entries per shard without clobbering newer starts.

        Precondition: Every entry in ``batch`` has already been committed to SQL.
        Postcondition: For each entry whose buffered timestamp is ``<=`` the
        committed timestamp (or missing from the tenant hash), both hash field and
        dirty ZSET member are removed; any newer buffered start remains intact.
        """
        if not batch:
            return
        by_shard: dict[int, list[RunStart]] = defaultdict(list)
        for start in batch:
            by_shard[_shard(start.tenant_id)].append(start)
        ack_script = self._redis.register_script(_ACK)
        for shard, shard_batch in by_shard.items():
            prefix = _prefix(shard)
            tenants = {tenant: i for i, tenant in enumerate(dict.fromkeys(r.tenant_id for r in shard_batch), start=2)}
            args: list[str | int] = []
            for start in shard_batch:
                field = f"{start.resource.kind}:{start.resource.id}"
                args.extend(
                    (
                        tenants[start.tenant_id],
                        f"{start.tenant_id}:{field}",
                        field,
                        _to_micros(start.started_at),
                    )
                )
            ack_script(keys=[prefix + "dirty", *(prefix + tenant for tenant in tenants)], args=args)
