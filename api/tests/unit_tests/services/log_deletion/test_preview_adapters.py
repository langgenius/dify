from datetime import datetime
from uuid import UUID

import pytest

from domain.log_deletion import (
    AgentLogDeletionFilters,
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    LogDeletionFilters,
    WorkflowLogDeletionFilters,
    WorkflowTerminalStatus,
)
from services.log_deletion.preview_adapters import RedisLogDeletionPreviews
from tests.helpers.unit.log_deletion import PreviewRedis

_SCOPE = {"tenant_id": "workspace", "app_id": "app", "account_id": "owner"}
_NAME = '测试 "App"'
_START = datetime(2026, 1, 1)
_END = datetime(2026, 2, 1)
_USER_ID = "77031ee3-b5fa-4efa-892f-6e410a81875b"
_FILTERS = AgentLogDeletionFilters(start=_START, end=_END, account_ids=(_USER_ID,))


def _ready(previews: RedisLogDeletionPreviews, filters: LogDeletionFilters = _FILTERS) -> str:
    preview_id = previews.begin(**_SCOPE)
    assert previews.finish(**_SCOPE, preview_id=preview_id, app_name=_NAME, filters=filters, log_count=12)
    return preview_id


@pytest.mark.parametrize(
    "filters",
    [
        ConversationLogDeletionFilters(
            start=_START, end=_END, annotation_status=ConversationAnnotationFilter.ANNOTATED, end_user_ids=(_USER_ID,)
        ),
        WorkflowLogDeletionFilters(
            created_at_after=_START, created_at_before=_END, status=WorkflowTerminalStatus.FAILED
        ),
        _FILTERS,
    ],
)
# spec: app-log-deletion/confirm-a-specific-application-and-selection
def test_only_matching_owner_target_and_name_can_consume_the_original_selection_once(
    filters: LogDeletionFilters,
) -> None:
    previews = RedisLogDeletionPreviews(redis=PreviewRedis())
    preview_id = _ready(previews, filters)
    assert UUID(preview_id).version == 4
    for field in _SCOPE:
        assert previews.consume(**{**_SCOPE, field: "other"}, preview_id=preview_id, app_name=_NAME) is None
    assert previews.consume(**_SCOPE, preview_id=preview_id, app_name="renamed") is None
    assert previews.consume(**_SCOPE, preview_id="another-preview", app_name=_NAME) is None
    assert previews.consume(**_SCOPE, preview_id=preview_id, app_name=_NAME) == (filters, 12)
    assert previews.consume(**_SCOPE, preview_id=preview_id, app_name=_NAME) is None


# spec: app-log-deletion/require-a-new-preview-after-a-timeout
def test_starting_an_unfinished_preview_immediately_invalidates_the_old_result() -> None:
    previews = RedisLogDeletionPreviews(redis=PreviewRedis())
    old = _ready(previews)
    pending = previews.begin(**_SCOPE)
    assert previews.consume(**_SCOPE, preview_id=old, app_name=_NAME) is None
    assert previews.consume(**_SCOPE, preview_id=pending, app_name=_NAME) is None
    assert not previews.finish(**_SCOPE, preview_id=pending, app_name=_NAME, filters=_FILTERS, log_count=0)
    assert previews.consume(**_SCOPE, preview_id=pending, app_name=_NAME) is None


def test_late_or_repeated_completion_cannot_overwrite_a_newer_result() -> None:
    previews = RedisLogDeletionPreviews(redis=PreviewRedis())
    slow = previews.begin(**_SCOPE)
    latest = _ready(previews)
    for preview_id in (slow, latest):
        assert not previews.finish(**_SCOPE, preview_id=preview_id, app_name=_NAME, filters=_FILTERS, log_count=99)
    assert previews.consume(**_SCOPE, preview_id=latest, app_name=_NAME) == (_FILTERS, 12)


def test_expiry_applies_to_both_pending_counts_and_confirmations() -> None:
    redis = PreviewRedis()
    previews = RedisLogDeletionPreviews(redis=redis)
    expired = previews.begin(**_SCOPE)
    redis.now += 601
    assert not previews.finish(**_SCOPE, preview_id=expired, app_name=_NAME, filters=_FILTERS, log_count=5)
    ready = previews.begin(**_SCOPE)
    redis.now += 10
    assert previews.finish(**_SCOPE, preview_id=ready, app_name=_NAME, filters=_FILTERS, log_count=5)
    redis.now += 591
    assert previews.consume(**_SCOPE, preview_id=ready, app_name=_NAME) is None


def test_a_stale_read_cannot_consume_a_replacement_preview(monkeypatch: pytest.MonkeyPatch) -> None:
    redis = PreviewRedis()
    previews = RedisLogDeletionPreviews(redis=redis)
    old = _ready(previews)
    original_get = redis.get
    replacement: list[str] = []

    def read_then_replace(name: str) -> bytes | None:
        raw = original_get(name)
        monkeypatch.setattr(redis, "get", original_get)
        replacement.append(_ready(previews))
        return raw

    monkeypatch.setattr(redis, "get", read_then_replace)
    assert previews.consume(**_SCOPE, preview_id=old, app_name=_NAME) is None
    assert previews.consume(**_SCOPE, preview_id=replacement[0], app_name=_NAME) == (_FILTERS, 12)


def test_gray_preview_does_not_replace_or_consume_the_production_preview() -> None:
    redis = PreviewRedis()
    key = "log_deletion_preview:workspace:app:owner"
    redis.set(key, "production", ex=600)
    previews = RedisLogDeletionPreviews(redis=redis)

    preview_id = _ready(previews)
    assert previews.consume(**_SCOPE, preview_id=preview_id, app_name=_NAME) == (_FILTERS, 12)
    assert redis.get(key) == b"production"
