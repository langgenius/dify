"""Redis workspace FIFO queue coordinator for serializing heavy log deletions per workspace."""

from __future__ import annotations

from typing import Protocol, override

from services.log_deletion.ports import LogDeletionWorkspaceQueue


class _RedisQueueClient(Protocol):
    def eval(self, script: str, numkeys: int, *keys_and_args: str) -> object: ...

    def delete(self, *names: str) -> object: ...


_QUEUE_KEY_PREFIX = "log_deletion_queue:"
_DISPATCH_KEY_PREFIX = "log_deletion_dispatch:"
_QUEUE_TTL_SECONDS = 7 * 24 * 3600
_DEFAULT_DISPATCH_LEASE_SECONDS = 60

_ENQUEUE_SCRIPT = """
local queue_key = KEYS[1]
local member = ARGV[1]
local ttl = tonumber(ARGV[2])
local items = redis.call("LRANGE", queue_key, 0, -1)
for _, item in ipairs(items) do
    if item == member then
        redis.call("EXPIRE", queue_key, ttl)
        return items[1] == member and 1 or 0
    end
end
redis.call("RPUSH", queue_key, member)
redis.call("EXPIRE", queue_key, ttl)
return redis.call("LINDEX", queue_key, 0) == member and 1 or 0
"""

_RESERVE_HEAD_SCRIPT = """
local queue_key = KEYS[1]
local dispatch_key = KEYS[2]
local lease_seconds = tonumber(ARGV[1])
local head = redis.call("LINDEX", queue_key, 0)
if not head then
    return nil
end
local acquired = redis.call("SET", dispatch_key, head, "NX", "EX", lease_seconds)
if acquired then
    return head
end
return nil
"""

_RELEASE_AND_PEEK_NEXT_SCRIPT = """
local queue_key = KEYS[1]
local dispatch_key = KEYS[2]
local member = ARGV[1]
redis.call("LREM", queue_key, 0, member)
if redis.call("GET", dispatch_key) == member then
    redis.call("DEL", dispatch_key)
end
local next_head = redis.call("LINDEX", queue_key, 0)
if not next_head then
    redis.call("DEL", queue_key)
    return nil
end
return next_head
"""


def _encode_member(app_id: str, task_id: str) -> str:
    return f"{app_id}:{task_id}"


def _decode_member(raw: object) -> tuple[str, str] | None:
    if raw is None:
        return None
    text = raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
    if ":" not in text:
        return None
    app_id, task_id = text.split(":", 1)
    if not app_id or not task_id:
        return None
    return app_id, task_id


class RedisLogDeletionWorkspaceQueue(LogDeletionWorkspaceQueue):
    """Best-effort Redis FIFO queue serializing deletion dispatch per workspace.

    The database remains the durable source of truth: if Redis is flushed or
    temporarily unreachable, ``LogDeletionTaskService.recover_stalled_tasks``
    re-enqueues eligible rows from ``app_log_deletion_tasks``.
    """

    def __init__(
        self,
        *,
        redis: _RedisQueueClient,
        dispatch_lease_seconds: int = _DEFAULT_DISPATCH_LEASE_SECONDS,
    ) -> None:
        self._redis = redis
        self._dispatch_lease_seconds = dispatch_lease_seconds

    @staticmethod
    def _queue_key(tenant_id: str) -> str:
        return f"{_QUEUE_KEY_PREFIX}{tenant_id}"

    @staticmethod
    def _dispatch_key(tenant_id: str) -> str:
        return f"{_DISPATCH_KEY_PREFIX}{tenant_id}"

    @override
    def enqueue(self, *, tenant_id: str, app_id: str, task_id: str) -> bool:
        member = _encode_member(app_id, task_id)
        result = self._redis.eval(
            _ENQUEUE_SCRIPT,
            1,
            self._queue_key(tenant_id),
            member,
            str(_QUEUE_TTL_SECONDS),
        )
        if isinstance(result, (int, bytes, str)):
            return bool(int(result))
        return False

    @override
    def reserve_head(self, *, tenant_id: str) -> tuple[str, str] | None:
        raw = self._redis.eval(
            _RESERVE_HEAD_SCRIPT,
            2,
            self._queue_key(tenant_id),
            self._dispatch_key(tenant_id),
            str(self._dispatch_lease_seconds),
        )
        return _decode_member(raw)

    @override
    def release_and_peek_next(self, *, tenant_id: str, app_id: str, task_id: str) -> tuple[str, str] | None:
        raw = self._redis.eval(
            _RELEASE_AND_PEEK_NEXT_SCRIPT,
            2,
            self._queue_key(tenant_id),
            self._dispatch_key(tenant_id),
            _encode_member(app_id, task_id),
        )
        return _decode_member(raw)

    @override
    def release_dispatch_lease(self, *, tenant_id: str) -> None:
        self._redis.delete(self._dispatch_key(tenant_id))
