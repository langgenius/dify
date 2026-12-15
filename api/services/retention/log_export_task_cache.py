"""Persist exports and serialize CSV generation through a FIFO per workspace."""

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

from redis.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ClusterError,
    ConnectionError,
    ReadOnlyError,
    SlotNotCoveredError,
    TimeoutError,
    TryAgainError,
)

from libs.datetime_utils import utc_now
from services.retention.log_export_task import (
    AgentLogExportTask,
    ConversationLogExportTask,
    LogExportKind,
    LogExportLeaseBusyError,
    LogExportLimitReachedError,
    LogExportProgress,
    LogExportResult,
    LogExportResultPage,
    LogExportStage,
    LogExportStatus,
    LogExportTask,
    LogExportTaskNotCancelableError,
    LogExportTaskNotFoundError,
    WorkflowLogExportTask,
)
from services.workflow_app_log_contracts import WorkflowLogExportFilters

if TYPE_CHECKING:
    from extensions.ext_redis import RedisClientWrapper

_MAX_EXPORT_ATTEMPTS = 3
_LEASE_SECONDS = 120
_DISPATCH_LEASE_SECONDS = 600
_READY_TASK_TTL = timedelta(days=7)
_TERMINAL_TASK_TTL = timedelta(days=1)
_LOG_EXPORT_QUEUE_KEY_PREFIX = "log_export_queue:"
_LOG_EXPORT_QUEUED_TENANTS_KEY = "log_export_queued_tenants"
_QUEUED_TENANT_PRUNE_GRACE_MS = 60_000
_QUEUED_TENANT_SCAN_COUNT = 500
_RESULT_PAGE_SIZE = 20
_RESULT_RETENTION_MS = int(_READY_TASK_TTL.total_seconds() * 1000)

# A requester index contains logical task keys, +inf for active tasks and the
# completion time for undismissed results. It lives no longer than the latest
# possible READY expiry once all its tasks are terminal.
_RESULT_INDEX_EXPIRY = f"""
local function expire_result_index(key)
    local newest = redis.call("ZREVRANGE", key, 0, 0, "WITHSCORES")
    if #newest > 0 and newest[2] ~= "inf" then
        redis.call("PEXPIREAT", key, tonumber(newest[2]) + {_RESULT_RETENTION_MS})
    end
end
"""

_RECORD_LOG_EXPORT_QUEUE_TENANT = """
local clock = redis.call("TIME")
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
local current = redis.call("ZSCORE", KEYS[1], ARGV[1])
if current and tonumber(current) >= now then
    now = tonumber(current) + 1
end
redis.call("ZADD", KEYS[1], now, ARGV[1])
return now
"""

_SCAN_LOG_EXPORT_QUEUE_TENANTS = """
local clock = redis.call("TIME")
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
local page = redis.call("ZSCAN", KEYS[1], ARGV[1], "COUNT", ARGV[2])
return {now, page[1], page[2]}
"""

_PRUNE_LOG_EXPORT_QUEUE_TENANT = """
local score = redis.call("ZSCORE", KEYS[1], ARGV[1])
if score and tonumber(score) <= tonumber(ARGV[2]) then
    return redis.call("ZREM", KEYS[1], ARGV[1])
end
return 0
"""

_SAVE_LOG_EXPORT_TASK = f"""
-- The task key identifies a previously admitted submission after a lost Redis response.
if redis.call("EXISTS", KEYS[1]) == 1 then
    return redis.call("LINDEX", KEYS[4], 0) == ARGV[4] and 1 or 2
end
local clock = redis.call("TIME")
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
redis.call("ZREMRANGEBYSCORE", KEYS[3], "-inf", now)
if redis.call("ZSCORE", KEYS[3], ARGV[1]) then
    return 0
end
if ARGV[5] ~= "" then
    local original = redis.call("GET", KEYS[6])
    if not original or cjson.decode(original).status ~= "failed" then
        return -1
    end
    if cjson.decode(original).requested_by ~= cjson.decode(ARGV[2]).requested_by then
        return -1
    end
    redis.call("ZREM", KEYS[5], ARGV[5])
end
redis.call("SET", KEYS[1], ARGV[2])
redis.call("SET", KEYS[2], ARGV[3])
redis.call("ZADD", KEYS[3], "+inf", ARGV[1])
redis.call("PERSIST", KEYS[3])
redis.call("ZREMRANGEBYSCORE", KEYS[5], "-inf", now - {_RESULT_RETENTION_MS})
redis.call("ZADD", KEYS[5], "+inf", ARGV[6])
redis.call("PERSIST", KEYS[5])
return redis.call("RPUSH", KEYS[4], ARGV[4]) == 1 and 1 or 2
"""

_READ_LOG_EXPORT_HEAD = 'return redis.call("LINDEX", KEYS[1], 0)'

_RESERVE_LOG_EXPORT_DISPATCH = (
    _RESULT_INDEX_EXPIRY
    + """
if redis.call("LINDEX", KEYS[1], 0) ~= ARGV[1] then
    return 0
end
if redis.call("EXISTS", KEYS[2]) == 0 then
    redis.call("LPOP", KEYS[1])
    redis.call("ZREM", KEYS[5], ARGV[2])
    redis.call("ZREM", KEYS[6], ARGV[5])
    expire_result_index(KEYS[6])
    return -1
end
local clock = redis.call("TIME")
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
redis.call("ZREMRANGEBYSCORE", KEYS[5], "-inf", now)
-- Finite scores belong to pre-queue tasks already sent to Celery.
if redis.call("ZCARD", KEYS[5]) > redis.call("LLEN", KEYS[1]) or redis.call("EXISTS", KEYS[3]) == 1 then
    return 0
end
local reservation = redis.call("GET", KEYS[4])
if reservation then
    -- Redis may replay the reservation after it wrote the key but lost the reply.
    return reservation == ARGV[4] and 1 or 0
end
redis.call("SET", KEYS[4], ARGV[4], "EX", ARGV[3])
return 1
"""
)

_CLAIM_LOG_EXPORT_TASK = (
    _RESULT_INDEX_EXPIRY
    + """
local raw = redis.call("GET", KEYS[1])
if not raw then
    return 0
end
local current = cjson.decode(raw)
if current.status ~= "pending" and current.status ~= "processing" then
    return 0
end
if ARGV[9] == "queued" and redis.call("LINDEX", KEYS[4], 0) ~= ARGV[8] then
    return 0
end
local owner = redis.call("GET", KEYS[2])
if owner then
    return owner == ARGV[7] and 1 or -1
end
local attempt = tonumber(ARGV[2])
if current.status ~= ARGV[1] or (current.attempt or 0) ~= attempt then
    return -1
end
local can_claim = attempt < tonumber(ARGV[4])
if can_claim then
    redis.call("SET", KEYS[2], ARGV[7], "EX", ARGV[5])
    redis.call("SET", KEYS[1], ARGV[3], "KEEPTTL")
else
    redis.call("SET", KEYS[1], ARGV[3], "PXAT", ARGV[10])
    if redis.call("GET", KEYS[5]) == current.task_id then
        redis.call("PEXPIREAT", KEYS[5], ARGV[10])
    end
    redis.call("DEL", KEYS[6])
    redis.call("ZREM", KEYS[3], ARGV[6])
    redis.call("LREM", KEYS[4], 1, ARGV[8])
    redis.call("ZADD", KEYS[7], "XX", ARGV[11], ARGV[12])
    expire_result_index(KEYS[7])
end
return can_claim and 1 or 0
"""
)

_RENEW_LOG_EXPORT_TASK = """
if redis.call("GET", KEYS[2]) ~= ARGV[1] then
    return 0
end
local raw = redis.call("GET", KEYS[1])
if not raw then
    return 0
end
if ARGV[3] then
    local previous = cjson.decode(raw).progress
    local snapshot = cjson.decode(ARGV[3]).progress
    -- A heartbeat can arrive after the worker starts uploading.
    if not previous or previous == cjson.null or (
        previous.stage ~= "uploading" and snapshot.rows_written >= previous.rows_written and
        (snapshot.stage == "uploading" or snapshot.rows_written > previous.rows_written)
    ) then
        redis.call("SET", KEYS[1], ARGV[3], "KEEPTTL")
    end
end
return redis.call("EXPIRE", KEYS[2], ARGV[2])
"""

_FINISH_LOG_EXPORT_TASK = (
    _RESULT_INDEX_EXPIRY
    + """
local raw = redis.call("GET", KEYS[1])
if not raw then
    return 0
end
local current = cjson.decode(raw)
if current.status == "canceled" and ARGV[8] == "canceled" then
    return 2
end
if current.status ~= ARGV[1] or (current.attempt or 0) ~= tonumber(ARGV[2]) then
    return 0
end
if current.status == "processing" and redis.call("GET", KEYS[2]) ~= ARGV[5] then
    return 0
end
if ARGV[8] == "ready" and current.status ~= "processing" then
    return 0
end
local expires = ARGV[6]
redis.call("SET", KEYS[1], ARGV[3], "PXAT", expires)
if ARGV[8] == "ready" then
    redis.call("PEXPIREAT", KEYS[5], expires)
else
    redis.call("DEL", KEYS[5])
end
if redis.call("GET", KEYS[4]) == current.task_id then
    redis.call("PEXPIREAT", KEYS[4], expires)
end
redis.call("DEL", KEYS[2])
redis.call("ZREM", KEYS[3], ARGV[4])
redis.call("LREM", KEYS[6], 1, ARGV[7])
if ARGV[8] == "canceled" then
    redis.call("ZREM", KEYS[7], ARGV[10])
else
    redis.call("ZADD", KEYS[7], "XX", ARGV[9], ARGV[10])
end
expire_result_index(KEYS[7])
return 1
"""
)

_READ_ACTIVE_LOG_EXPORT_RESULTS = """
return redis.call("ZRANGEBYSCORE", KEYS[1], "+inf", "+inf", "LIMIT", 0, ARGV[1])
"""

_READ_LOG_EXPORT_RESULT_TASKS = 'return redis.call("MGET", unpack(KEYS))'

_READ_LOG_EXPORT_RESULTS = f"""
local clock = redis.call("TIME")
local now = tonumber(clock[1]) * 1000 + math.floor(tonumber(clock[2]) / 1000)
redis.call("ZREMRANGEBYSCORE", KEYS[1], "-inf", now - {_RESULT_RETENTION_MS})
local active = redis.call("ZCOUNT", KEYS[1], "+inf", "+inf")
local first = active + tonumber(ARGV[1])
return {{
    active,
    redis.call("ZREVRANGE", KEYS[1], first, first + tonumber(ARGV[2]) - 1)
}}
"""

_RECONCILE_LOG_EXPORT_RESULT = (
    _RESULT_INDEX_EXPIRY
    + """
-- Repair stale references, including completions by a worker from an older release,
-- without recreating a concurrently dismissed result or racing a newer task state.
local raw = redis.call("GET", KEYS[2]) or ""
if raw ~= ARGV[2] then
    return 0
end
if ARGV[3] == "" then
    local removed = redis.call("ZREM", KEYS[1], ARGV[1])
    expire_result_index(KEYS[1])
    return removed
end
if redis.call("ZSCORE", KEYS[1], ARGV[1]) == "inf" then
    redis.call("ZADD", KEYS[1], "XX", ARGV[3], ARGV[1])
    expire_result_index(KEYS[1])
end
return 0
"""
)

_DISMISS_LOG_EXPORT_RESULT = (
    _RESULT_INDEX_EXPIRY
    + """
local raw = redis.call("GET", KEYS[2])
if raw then
    local task = cjson.decode(raw)
    if task.requested_by ~= ARGV[2] or (task.status ~= "ready" and task.status ~= "failed") then
        return 0
    end
end
redis.call("ZREM", KEYS[1], ARGV[1])
expire_result_index(KEYS[1])
return 1
"""
)


def _task_key_prefix(export_kind: LogExportKind) -> str:
    return f"{export_kind.value}_log_export"


_EXPORT_KINDS_BY_PREFIX = {_task_key_prefix(kind): kind for kind in LogExportKind}


def log_export_task_key(*, tenant_id: str, app_id: str, task_id: str, export_kind: LogExportKind) -> str:
    """Build the persisted task key, hash-tagged to the workspace's Redis Cluster slot."""
    return f"{_task_key_prefix(export_kind)}:{{{tenant_id}}}:{app_id}:{task_id}"


def log_export_email_key(task_key: str) -> str:
    """Derive the email preference key in the same cluster slot as its task."""
    return f"{task_key}:email"


def _queue_key(tenant_id: str) -> str:
    """Use the same cluster hash tag as the task, lease, and active requester index."""
    return f"{_LOG_EXPORT_QUEUE_KEY_PREFIX}{{{tenant_id}}}"


def _active_key(tenant_id: str) -> str:
    """Share the workspace's requester/app deduplication index across export families."""
    return f"log_export_active:{{{tenant_id}}}"


def _result_index_key(tenant_id: str, requested_by: str) -> str:
    """Index each requester's export results in the workspace's task hash slot."""
    return f"log_export_results:{{{tenant_id}}}:{requested_by}"


@dataclass(frozen=True, slots=True)
class QueuedLogExportTenant:
    """Snapshot of a workspace tracked in the recovery index alongside Redis server time."""

    tenant_id: str
    recorded_at_ms: int
    observed_at_ms: int


def iter_log_export_queue_tenants(redis: "RedisClientWrapper") -> Generator[QueuedLogExportTenant]:
    """Iterate workspaces registered in the active export index without scanning the full Redis keyspace."""
    scan = redis.register_script(_SCAN_LOG_EXPORT_QUEUE_TENANTS)
    cursor = "0"
    seen: set[str] = set()
    while True:
        now_ms, raw_cursor, entries = scan(
            keys=[_LOG_EXPORT_QUEUED_TENANTS_KEY], args=[cursor, _QUEUED_TENANT_SCAN_COUNT]
        )
        observed_at_ms = int(now_ms)
        for index in range(0, len(entries), 2):
            raw_tenant = entries[index]
            raw_score = entries[index + 1]
            tenant_id = raw_tenant.decode() if isinstance(raw_tenant, bytes) else str(raw_tenant)
            if tenant_id in seen:
                continue
            seen.add(tenant_id)
            score_text = raw_score.decode() if isinstance(raw_score, bytes) else str(raw_score)
            yield QueuedLogExportTenant(
                tenant_id=tenant_id,
                recorded_at_ms=int(float(score_text)),
                observed_at_ms=observed_at_ms,
            )
        cursor = raw_cursor.decode() if isinstance(raw_cursor, bytes) else str(raw_cursor)
        if cursor == "0":
            break


def prune_empty_log_export_queue_tenant(redis: "RedisClientWrapper", tenant: QueuedLogExportTenant) -> bool:
    """Remove an empty workspace from the recovery index once its grace window passes and no newer save bumped it."""
    if tenant.observed_at_ms - tenant.recorded_at_ms < _QUEUED_TENANT_PRUNE_GRACE_MS:
        return False
    head = redis.register_script(_READ_LOG_EXPORT_HEAD)
    if head(keys=[_queue_key(tenant.tenant_id)]):
        return False
    prune = redis.register_script(_PRUNE_LOG_EXPORT_QUEUE_TENANT)
    return bool(prune(keys=[_LOG_EXPORT_QUEUED_TENANTS_KEY], args=[tenant.tenant_id, tenant.recorded_at_ms]))


def reserve_log_export_dispatch(redis: "RedisClientWrapper", tenant_id: str) -> tuple[LogExportKind, str, str] | None:
    """Reserve delivery for the queue head with a token stable across Redis command retries."""
    queue = _queue_key(tenant_id)
    head = redis.register_script(_READ_LOG_EXPORT_HEAD)
    reserve = redis.register_script(_RESERVE_LOG_EXPORT_DISPATCH)
    while raw := head(keys=[queue]):
        entry = raw.decode() if isinstance(raw, bytes) else raw
        task_key, requester = entry.rsplit(":", 1)
        prefix, _, app_id, task_id = task_key.split(":", 3)
        kind = _EXPORT_KINDS_BY_PREFIX[prefix]
        result = reserve(
            keys=[
                queue,
                task_key,
                f"{task_key}:lease",
                f"{task_key}:dispatch",
                _active_key(tenant_id),
                _result_index_key(tenant_id, requester),
            ],
            args=[entry, f"{app_id}:{requester}", _DISPATCH_LEASE_SECONDS, uuid4().hex, task_key],
        )
        if result >= 0:
            return (kind, app_id, task_id) if result else None
    return None


@contextmanager
def _translate_transient_redis_errors() -> Generator[None]:
    """Translate temporary Redis I/O failures into the export worker's retry signal."""
    try:
        yield
    except (AuthenticationError, AuthorizationError):
        # redis-py subclasses ConnectionError for credential failures.
        raise
    except (
        ConnectionError,
        TimeoutError,
        OSError,
        ClusterError,
        SlotNotCoveredError,
        ReadOnlyError,
        TryAgainError,
    ) as exc:
        raise LogExportLeaseBusyError("Redis is temporarily unavailable for log export.") from exc


class RedisLogExportTasks[FiltersT]:
    """Scope temporary export tasks to their application family, workspace and app."""

    def __init__(
        self, *, redis: "RedisClientWrapper", task_type: type[LogExportTask[FiltersT]], export_kind: LogExportKind
    ) -> None:
        """Bind the Redis client and task model for one export kind."""
        self._redis = redis
        self._task_type = task_type
        self._export_kind = export_kind

    def _key(self, *, tenant_id: str, app_id: str, task_id: str) -> str:
        """Keep task and capacity keys for one workspace in the same Redis Cluster slot."""
        return log_export_task_key(tenant_id=tenant_id, app_id=app_id, task_id=task_id, export_kind=self._export_kind)

    def _latest_key(self, *, tenant_id: str, app_id: str, requested_by: str) -> str:
        """Locate the latest task ID for one requester in the app."""
        return f"{_task_key_prefix(self._export_kind)}_latest:{{{tenant_id}}}:{app_id}:{requested_by}"

    def _execution_keys(self, task: LogExportTask[FiltersT]) -> tuple[str, str, str, str]:
        """Locate task state and concurrency keys in the same cluster slot."""
        key = self._key(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id)
        return key, f"{key}:lease", _active_key(task.tenant_id), _queue_key(task.tenant_id)

    def save(self, task: LogExportTask[FiltersT], *, retry_of: str | None = None) -> bool:
        """Append once to the workspace FIFO unless the requester already has an active export in this app."""
        key, _, active, queue = self._execution_keys(task)
        latest_key = self._latest_key(tenant_id=task.tenant_id, app_id=task.app_id, requested_by=task.requested_by)
        index = _result_index_key(task.tenant_id, task.requested_by)
        original_key = self._key(tenant_id=task.tenant_id, app_id=task.app_id, task_id=retry_of) if retry_of else key
        record_tenant = self._redis.register_script(_RECORD_LOG_EXPORT_QUEUE_TENANT)
        record_tenant(keys=[_LOG_EXPORT_QUEUED_TENANTS_KEY], args=[task.tenant_id])
        save = self._redis.register_script(_SAVE_LOG_EXPORT_TASK)
        result = save(
            keys=[key, latest_key, active, queue, index, original_key],
            args=[
                f"{task.app_id}:{task.requested_by}",
                task.model_dump_json(),
                task.task_id,
                f"{key}:{task.requested_by}",
                original_key if retry_of else "",
                key,
            ],
        )
        if result == -1:
            raise LogExportTaskNotFoundError()
        if result == 0:
            raise LogExportLimitReachedError()
        return result == 1

    def cancel(self, task: LogExportTask[FiltersT]) -> LogExportTask[FiltersT]:
        """Cancel a queued task while leaving an already-claimed task with its worker."""
        if task.status is LogExportStatus.CANCELED:
            return task
        if task.status is LogExportStatus.PENDING and (canceled := self.finish(task, status=LogExportStatus.CANCELED)):
            return canceled
        raise LogExportTaskNotCancelableError()

    def get(self, *, tenant_id: str, app_id: str, task_id: str) -> LogExportTask[FiltersT] | None:
        """Load the matching live task, signaling a retry when Redis is temporarily unavailable."""
        key = self._key(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
        with _translate_transient_redis_errors():
            raw = self._redis.get(key)
        if raw is None:
            return None
        task = self._task_type.model_validate_json(raw)
        if (task.tenant_id, task.app_id, task.task_id) != (tenant_id, app_id, task_id) or (
            task.expires_at is not None and task.expires_at <= utc_now()
        ):
            return None
        return task

    def get_latest(self, *, tenant_id: str, app_id: str, requested_by: str) -> LogExportTask[FiltersT] | None:
        """Follow the latest ID to a live task for the exact requester, app and workspace."""
        raw = self._redis.get(self._latest_key(tenant_id=tenant_id, app_id=app_id, requested_by=requested_by))
        if raw is None:
            return None
        task_id = raw.decode() if isinstance(raw, bytes) else raw
        task = self.get(tenant_id=tenant_id, app_id=app_id, task_id=task_id)
        return task if task is not None and task.requested_by == requested_by else None

    def claim(self, task: LogExportTask[FiltersT]) -> LogExportTask[FiltersT] | None:
        """Claim the head or fail an exhausted task, fencing attempts with a replay-safe token."""
        if task.status not in (LogExportStatus.PENDING, LogExportStatus.PROCESSING):
            return None
        # Generate the lease token once per claim, outside the Redis client's retries.
        token = uuid4().hex
        failed_expires_at = utc_now() + _TERMINAL_TASK_TTL
        if task.attempt >= _MAX_EXPORT_ATTEMPTS:
            updated = task.model_copy(
                update={"status": LogExportStatus.FAILED, "progress": None, "expires_at": failed_expires_at}
            )
        else:
            updated = task.model_copy(
                update={
                    "status": LogExportStatus.PROCESSING,
                    "attempt": task.attempt + 1,
                    "claim_token": token,
                    "progress": LogExportProgress(stage=LogExportStage.PREPARING, rows_written=0),
                }
            )
        key, lease, active, queue = self._execution_keys(task)
        latest = self._latest_key(tenant_id=task.tenant_id, app_id=task.app_id, requested_by=task.requested_by)
        args = [
            task.status.value,
            task.attempt,
            updated.model_dump_json(),
            _MAX_EXPORT_ATTEMPTS,
            _LEASE_SECONDS,
            f"{task.app_id}:{task.requested_by}",
            token,
            f"{key}:{task.requested_by}",
            "queued" if task.expires_at is None else "legacy",
            int(failed_expires_at.timestamp() * 1000),
            int((failed_expires_at - _TERMINAL_TASK_TTL).timestamp() * 1000),
            key,
        ]
        with _translate_transient_redis_errors():
            claim = self._redis.register_script(_CLAIM_LOG_EXPORT_TASK)
            result = claim(
                keys=(
                    key,
                    lease,
                    active,
                    queue,
                    latest,
                    log_export_email_key(key),
                    _result_index_key(task.tenant_id, task.requested_by),
                ),
                args=args,
            )
        if result == -1:
            raise LogExportLeaseBusyError("The log export claim is busy or has changed.")
        return updated if result else None

    def renew(self, task: LogExportTask[FiltersT], *, progress: LogExportProgress | None = None) -> bool:
        """Extend an owned lease and advance its progress without extending the task's lifetime."""
        if task.claim_token is None:
            return False
        task_key, lease_key, _, _ = self._execution_keys(task)
        args: list[str | int] = [task.claim_token, _LEASE_SECONDS]
        if progress is not None:
            args.append(task.model_copy(update={"progress": progress}).model_dump_json())
        with _translate_transient_redis_errors():
            renew = self._redis.register_script(_RENEW_LOG_EXPORT_TASK)
            return bool(renew(keys=[task_key, lease_key], args=args))

    def finish(
        self, task: LogExportTask[FiltersT], *, status: LogExportStatus, storage_key: str | None = None
    ) -> LogExportTask[FiltersT] | None:
        """Publish terminal state and remove the task from the FIFO in one conditional write."""
        ready = status is LogExportStatus.READY
        expires_at = utc_now() + (_READY_TASK_TTL if ready else _TERMINAL_TASK_TTL)
        updated = task.model_copy(
            update={
                "status": status,
                "storage_key": storage_key,
                "progress": task.progress if ready else None,
                "expires_at": expires_at,
                "claim_token": None,
            }
        )
        task_key, lease_key, active_key, queue = self._execution_keys(task)
        args = [
            task.status.value,
            task.attempt,
            updated.model_dump_json(),
            f"{task.app_id}:{task.requested_by}",
            task.claim_token or "",
            int(expires_at.timestamp() * 1000),
            f"{task_key}:{task.requested_by}",
            status.value,
            int((expires_at - (_READY_TASK_TTL if ready else _TERMINAL_TASK_TTL)).timestamp() * 1000),
            task_key,
        ]
        latest_key = self._latest_key(tenant_id=task.tenant_id, app_id=task.app_id, requested_by=task.requested_by)
        with _translate_transient_redis_errors():
            finish = self._redis.register_script(_FINISH_LOG_EXPORT_TASK)
            result = finish(
                keys=(
                    task_key,
                    lease_key,
                    active_key,
                    latest_key,
                    log_export_email_key(task_key),
                    queue,
                    _result_index_key(task.tenant_id, task.requested_by),
                ),
                args=args,
            )
        if result == 2:
            return self.get(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id)
        return updated if result else None


type _ExportTask = ConversationLogExportTask | WorkflowLogExportTask | AgentLogExportTask


def _result_for_task(kind: LogExportKind, task: _ExportTask) -> LogExportResult | None:
    now = utc_now()
    if task.expires_at is None or task.expires_at <= now:
        return None
    if task.status not in (LogExportStatus.READY, LogExportStatus.FAILED):
        return None
    if task.status is LogExportStatus.READY and (not task.storage_key or task.expires_at - now < timedelta(seconds=1)):
        return None

    filters = task.filters
    if isinstance(filters, WorkflowLogExportFilters):
        start, end = filters.created_at_after, filters.created_at_before
    else:
        start, end = filters.start, filters.end

    def utc_bound(value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value

    return LogExportResult(
        kind=kind,
        app_id=task.app_id,
        task_id=task.task_id,
        status=task.status,
        expires_at=task.expires_at,
        start=utc_bound(start),
        end=utc_bound(end),
    )


class RedisLogExportResults:
    """Read and consume the requester's result index across all three export kinds."""

    def __init__(self, *, redis: "RedisClientWrapper") -> None:
        self._redis = redis

    def _read_tasks(self, members: list[str | bytes]) -> list[tuple[str, str | bytes | None]]:
        keys = [member.decode() if isinstance(member, bytes) else member for member in members]
        if not keys:
            return []
        read = self._redis.register_script(_READ_LOG_EXPORT_RESULT_TASKS)
        return list(zip(keys, read(keys=keys), strict=True))

    def _load(
        self, key: str, raw: str | bytes | None, *, tenant_id: str, requested_by: str
    ) -> tuple[LogExportKind, _ExportTask | None]:
        kind = _EXPORT_KINDS_BY_PREFIX[key.split(":", 1)[0]]
        if raw is None:
            return kind, None
        match kind:
            case LogExportKind.CONVERSATION:
                task: _ExportTask = ConversationLogExportTask.model_validate_json(raw)
            case LogExportKind.WORKFLOW:
                task = WorkflowLogExportTask.model_validate_json(raw)
            case LogExportKind.AGENT:
                task = AgentLogExportTask.model_validate_json(raw)
        if (
            task.tenant_id != tenant_id
            or task.requested_by != requested_by
            or key
            != log_export_task_key(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id, export_kind=kind)
        ):
            return kind, None
        return kind, task

    def _repair_active(self, index: str, *, tenant_id: str, requested_by: str) -> None:
        active = self._redis.register_script(_READ_ACTIVE_LOG_EXPORT_RESULTS)
        repair = self._redis.register_script(_RECONCILE_LOG_EXPORT_RESULT)
        for key, raw in self._read_tasks(active(keys=[index], args=[_RESULT_PAGE_SIZE])):
            kind, task = self._load(key, raw, tenant_id=tenant_id, requested_by=requested_by)
            if task is not None and task.status in (LogExportStatus.PENDING, LogExportStatus.PROCESSING):
                continue
            result = _result_for_task(kind, task) if task is not None else None
            completed = (
                int(
                    (
                        result.expires_at
                        - (_READY_TASK_TTL if result.status is LogExportStatus.READY else _TERMINAL_TASK_TTL)
                    ).timestamp()
                    * 1000
                )
                if result is not None
                else ""
            )
            repair(keys=[index, key], args=[key, raw or "", completed])

    def list_page(self, *, tenant_id: str, requested_by: str, offset: int) -> LogExportResultPage:
        """Return a bounded candidate page; repair stale references before polling again."""
        index = _result_index_key(tenant_id, requested_by)
        results: list[LogExportResult] = []
        removed = 0
        with _translate_transient_redis_errors():
            if offset == 0:
                self._repair_active(index, tenant_id=tenant_id, requested_by=requested_by)
            read = self._redis.register_script(_READ_LOG_EXPORT_RESULTS)
            active, members = read(keys=[index], args=[offset, _RESULT_PAGE_SIZE + 1])
            repair = self._redis.register_script(_RECONCILE_LOG_EXPORT_RESULT)
            for key, raw in self._read_tasks(members[:_RESULT_PAGE_SIZE]):
                kind, task = self._load(key, raw, tenant_id=tenant_id, requested_by=requested_by)
                if task is not None and task.status in (LogExportStatus.PENDING, LogExportStatus.PROCESSING):
                    continue
                result = _result_for_task(kind, task) if task is not None else None
                if result is not None:
                    results.append(result)
                else:
                    removed += int(repair(keys=[index, key], args=[key, raw or "", ""]))
        return LogExportResultPage(
            results=tuple(results),
            has_active=bool(active),
            next_offset=offset + _RESULT_PAGE_SIZE - removed if len(members) > _RESULT_PAGE_SIZE else None,
        )

    def dismiss(self, *, tenant_id: str, requested_by: str, kind: LogExportKind, app_id: str, task_id: str) -> None:
        """Remove only this requester's terminal result, leaving the export itself live."""
        key = log_export_task_key(tenant_id=tenant_id, app_id=app_id, task_id=task_id, export_kind=kind)
        with _translate_transient_redis_errors():
            dismiss = self._redis.register_script(_DISMISS_LOG_EXPORT_RESULT)
            dismiss(keys=[_result_index_key(tenant_id, requested_by), key], args=[key, requested_by])
