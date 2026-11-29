"""Track opt-in and one delivery attempt for a completed CSV export."""

import logging
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Protocol
from uuid import uuid4

from services.retention.log_export_task import LogExportKind, LogExportTaskNotFoundError
from services.retention.log_export_task_cache import log_export_delivery_key, log_export_email_key, log_export_task_key

if TYPE_CHECKING:
    from extensions.ext_redis import RedisClientWrapper

logger = logging.getLogger(__name__)

_EMAIL_DISPATCH_LEASE_MS = 60_000


class LogExportEmailState(StrEnum):
    """The public opt-in state for a task with a live download."""

    OFF = "off"
    WAITING = "waiting"
    QUEUED = "queued"


class DispatchLogExportEmail(Protocol):
    def __call__(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        export_kind: LogExportKind,
        requested_by: str,
        expires_at: datetime,
    ) -> None: ...


_CHANGE_EMAIL_STATE = """
local raw = redis.call("GET", KEYS[1])
if not raw then
    return {}
end
local task = cjson.decode(raw)
local operation = ARGV[1]
if operation ~= "get" and task.requested_by ~= ARGV[2] then
    return {}
end
if task.status == "failed" or task.status == "canceled" then
    return {"off"}
end
local state = redis.call("GET", KEYS[2]) or "off"
if state ~= "off" and state ~= "waiting" then
    return {"queued"}
end
local reservation = redis.call("GET", KEYS[4])
if operation == "get" then
    return {reservation and "queued" or state}
end
if operation == "disable" then
    if reservation then
        return {"queued"}
    end
    redis.call("DEL", KEYS[2])
    redis.call("HDEL", KEYS[3], "email")
    return {"off"}
end
if operation == "queue" and state == "off" then
    return {"off"}
end
local ttl = redis.call("PTTL", KEYS[1])
if task.status == "ready" then
    if ttl <= 0 then
        return {}
    end
    if reservation then
        -- Redis may replay the command after it reserved the enqueue but lost the reply.
        if reservation == ARGV[3] then
            return {"queued", task.expires_at}
        end
        return {"queued"}
    end
    redis.call("SET", KEYS[2], "waiting", "PX", ttl)
    redis.call("HSET", KEYS[3], "email", "pending")
    redis.call("PEXPIRE", KEYS[3], ttl)
    redis.call("SET", KEYS[4], ARGV[3], "PX", math.min(ttl, tonumber(ARGV[4])))
    return {"queued", task.expires_at}
end
if ttl == -1 then
    redis.call("SET", KEYS[2], "waiting")
elseif ttl > 0 then
    redis.call("SET", KEYS[2], "waiting", "PX", ttl)
else
    return {}
end
return {"waiting"}
"""

_RELEASE_EMAIL_DISPATCH = """
if redis.call("GET", KEYS[1]) == ARGV[1] then
    redis.call("DEL", KEYS[1])
end
return 1
"""

_MARK_EMAIL_PUBLISHED = """
if redis.call("GET", KEYS[3]) ~= ARGV[1] or redis.call("GET", KEYS[1]) ~= "waiting" then
    return 0
end
redis.call("SET", KEYS[1], "queued:" .. ARGV[1], "KEEPTTL")
redis.call("HDEL", KEYS[2], "email")
redis.call("DEL", KEYS[3])
return 1
"""

_CLAIM_EMAIL_DELIVERY = """
local raw = redis.call("GET", KEYS[1])
if not raw then
    return 0
end
local task = cjson.decode(raw)
if task.status ~= "ready" or task.requested_by ~= ARGV[1] then
    return 0
end
local state = redis.call("GET", KEYS[2]) or ""
local claim = "claimed:" .. ARGV[2]
if state == claim then
    return 1
end
if string.sub(state, 1, 7) ~= "queued:" and not (state == "waiting" and redis.call("GET", KEYS[4])) then
    return 0
end
redis.call("SET", KEYS[2], claim, "KEEPTTL")
redis.call("HDEL", KEYS[3], "email")
redis.call("DEL", KEYS[4])
return 1
"""


class LogExportEmailNotifications:
    """Keep preferences separate from the export worker's persisted task snapshots."""

    def __init__(self, *, redis: "RedisClientWrapper", dispatch: DispatchLogExportEmail) -> None:
        """Bind the task's Redis store and the mail queue publisher."""
        self._redis = redis
        self._dispatch = dispatch

    @staticmethod
    def _keys(tenant_id: str, app_id: str, task_id: str, export_kind: LogExportKind) -> tuple[str, str, str, str]:
        """Locate the export, preference, durable delivery intent, and short enqueue lease in one slot."""
        task_key = log_export_task_key(tenant_id=tenant_id, app_id=app_id, task_id=task_id, export_kind=export_kind)
        delivery_key = log_export_delivery_key(
            tenant_id=tenant_id, app_id=app_id, task_id=task_id, export_kind=export_kind
        )
        return task_key, log_export_email_key(task_key), delivery_key, f"{task_key}:email_dispatch"

    def get_state(
        self, *, tenant_id: str, app_id: str, task_id: str, export_kind: LogExportKind
    ) -> LogExportEmailState:
        """Read the email preference for an already admitted task, or OFF if unavailable."""
        change = self._redis.register_script(_CHANGE_EMAIL_STATE)
        result = change(keys=self._keys(tenant_id, app_id, task_id, export_kind), args=["get", "", ""])
        return LogExportEmailState(_text(result[0])) if result else LogExportEmailState.OFF

    def set_enabled(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        export_kind: LogExportKind,
        requested_by: str,
        enabled: bool,
    ) -> LogExportEmailState:
        """Set the requester's preference, publishing it if the CSV is already ready."""
        return self._change_and_dispatch(
            tenant_id=tenant_id,
            app_id=app_id,
            task_id=task_id,
            export_kind=export_kind,
            requested_by=requested_by,
            operation="enable" if enabled else "disable",
        )

    def queue_if_requested(
        self, *, tenant_id: str, app_id: str, task_id: str, export_kind: LogExportKind, requested_by: str
    ) -> LogExportEmailState:
        """Publish an existing opt-in after the export worker persisted the ready CSV."""
        return self._change_and_dispatch(
            tenant_id=tenant_id,
            app_id=app_id,
            task_id=task_id,
            export_kind=export_kind,
            requested_by=requested_by,
            operation="queue",
        )

    def _change_and_dispatch(
        self,
        *,
        tenant_id: str,
        app_id: str,
        task_id: str,
        export_kind: LogExportKind,
        requested_by: str,
        operation: str,
    ) -> LogExportEmailState:
        """Publish a durable email intent under a fenced lease, leaving it pending if enqueue fails."""
        keys = self._keys(tenant_id, app_id, task_id, export_kind)
        token = uuid4().hex
        change = self._redis.register_script(_CHANGE_EMAIL_STATE)
        result = change(keys=keys, args=[operation, requested_by, token, _EMAIL_DISPATCH_LEASE_MS])
        if not result:
            if operation == "queue":
                return LogExportEmailState.OFF
            raise LogExportTaskNotFoundError()
        state = LogExportEmailState(_text(result[0]))
        if len(result) == 2:
            try:
                self._dispatch(
                    tenant_id=tenant_id,
                    app_id=app_id,
                    task_id=task_id,
                    export_kind=export_kind,
                    requested_by=requested_by,
                    expires_at=datetime.fromisoformat(_text(result[1])),
                )
            except Exception:
                # The durable intent remains pending unless the mail worker already claimed it.
                try:
                    release = self._redis.register_script(_RELEASE_EMAIL_DISPATCH)
                    release(keys=[keys[3]], args=[token])
                except Exception:
                    logger.exception("Could not release the log export email dispatch lease for task %s", task_id)
                raise
            mark_published = self._redis.register_script(_MARK_EMAIL_PUBLISHED)
            mark_published(keys=keys[1:], args=[token])
        return state

    def claim_delivery(
        self, *, tenant_id: str, app_id: str, task_id: str, export_kind: LogExportKind, requested_by: str
    ) -> bool:
        """Give one mail worker the right to attempt delivery for a live ready export."""
        claim = self._redis.register_script(_CLAIM_EMAIL_DELIVERY)
        return bool(
            claim(
                keys=self._keys(tenant_id, app_id, task_id, export_kind),
                args=[requested_by, uuid4().hex],
            )
        )


def _text(value: str | bytes) -> str:
    return value.decode() if isinstance(value, bytes) else value
