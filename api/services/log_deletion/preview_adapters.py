"""Single-use Console deletion previews scoped to one workspace, application and account."""

from typing import Protocol, override
from uuid import uuid4

from pydantic import BaseModel, PositiveInt, ValidationError

from domain.log_deletion import (
    InvalidLogDeletionFilterError,
    LogDeletionFilters,
    LogDeletionKind,
    deserialize_log_deletion_filters,
)
from services.log_deletion.confirmation import LogDeletionPreviews

_PREVIEW_TTL_SECONDS = 10 * 60

# Only the original marker can become a result. Only that exact result can be consumed.
_COMPARE_AND_SWAP = """
if redis.call("GET", KEYS[1]) ~= ARGV[1] then
    return 0
end
if ARGV[2] then
    redis.call("SET", KEYS[1], ARGV[2], "KEEPTTL")
else
    redis.call("DEL", KEYS[1])
end
return 1
"""


class _RedisScript(Protocol):
    def __call__(self, *, keys: list[str], args: list[str | bytes]) -> object: ...


class _RedisPreviewClient(Protocol):
    def set(self, name: str, value: str, *, ex: int) -> object: ...

    def get(self, name: str) -> str | bytes | None: ...

    def register_script(self, script: str) -> _RedisScript: ...


class _CompletedPreview(BaseModel):
    preview_id: str
    app_name: str
    log_kind: LogDeletionKind
    filters: dict[str, object]
    log_count: PositiveInt


def _preview_key(tenant_id: str, app_id: str, account_id: str) -> str:
    """Use one slot per admitted caller and target, shared by all of their browser tabs."""
    return f"gray_log_deletion_preview:{tenant_id}:{app_id}:{account_id}"


class RedisLogDeletionPreviews(LogDeletionPreviews):
    """Expire previews ten minutes after counting starts. Redis failures must prevent submission."""

    def __init__(self, *, redis: _RedisPreviewClient) -> None:
        self._redis = redis

    @override
    def begin(self, *, tenant_id: str, app_id: str, account_id: str) -> str:
        """Replace any previous result before counting, even if this preview never finishes."""
        preview_id = str(uuid4())
        self._redis.set(_preview_key(tenant_id, app_id, account_id), preview_id, ex=_PREVIEW_TTL_SECONDS)
        return preview_id

    @override
    def finish(
        self,
        *,
        tenant_id: str,
        app_id: str,
        account_id: str,
        preview_id: str,
        app_name: str,
        filters: LogDeletionFilters,
        log_count: int,
    ) -> bool:
        """Publish a positive result only if this preview is still pending and current."""
        if log_count <= 0:
            return False

        preview = _CompletedPreview(
            preview_id=preview_id,
            app_name=app_name,
            log_kind=filters.log_kind,
            filters=filters.to_snapshot(),
            log_count=log_count,
        )
        key = _preview_key(tenant_id, app_id, account_id)
        script = self._redis.register_script(_COMPARE_AND_SWAP)
        return script(keys=[key], args=[preview_id, preview.model_dump_json()]) == 1

    @override
    def consume(
        self, *, tenant_id: str, app_id: str, account_id: str, preview_id: str, app_name: str
    ) -> tuple[LogDeletionFilters, int] | None:
        """Return a matching selection once. Missing, pending, invalid or superseded previews yield None."""
        key = _preview_key(tenant_id, app_id, account_id)
        raw = self._redis.get(key)
        if raw is None:
            return None
        try:
            preview = _CompletedPreview.model_validate_json(raw, strict=True)
            if preview.preview_id != preview_id or preview.app_name != app_name:
                return None
            filters = deserialize_log_deletion_filters(preview.log_kind, preview.filters)
        except (ValidationError, InvalidLogDeletionFilterError):
            return None

        script = self._redis.register_script(_COMPARE_AND_SWAP)
        if script(keys=[key], args=[raw]) != 1:
            return None
        return filters, preview.log_count
