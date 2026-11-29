"""Exercise notification identity and retry behavior against Redis."""

from datetime import timedelta
from uuid import uuid4

import pytest

from enums import DeploymentEdition
from extensions.ext_redis import RedisClientWrapper
from libs.datetime_utils import utc_now
from services.billing_client import saas
from services.entities.conversation_entities import ConsoleConversationLogFilters
from services.retention.log_export_notification import _SELECT_LOG_EXPORT_NOTICE, notify_log_export_ready
from services.retention.log_export_task import ConversationLogExportTask, LogExportKind, LogExportStatus
from services.retention.log_export_task_cache import log_export_delivery_key
from tests.helpers.unit.config_override import config_overrides_context


class _NotificationQueries:
    def read_app_name(self, *, tenant_id: str, app_id: str, export_kind: LogExportKind) -> str:
        assert (tenant_id, app_id, export_kind) == ("tenant", "app", LogExportKind.CONVERSATION)
        return "Example app"

    def read_context(
        self, *, tenant_id: str, app_id: str, export_kind: LogExportKind, sources: tuple[str, ...], requested_by: str
    ) -> tuple[str, list[str], str | None]:
        assert (sources, requested_by) == ((), "owner")
        return self.read_app_name(tenant_id=tenant_id, app_id=app_id, export_kind=export_kind), [], "UTC"


def test_notice_binding_replay_reuses_the_same_notification(
    application_redis: RedisClientWrapper, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = ConversationLogExportTask.pending(
        tenant_id="tenant",
        app_id="app",
        requested_by="owner",
        filters=ConsoleConversationLogFilters(
            keyword=None, start=None, end=None, annotation_status="all", sort_by="-created_at"
        ),
    ).model_copy(
        update={"status": LogExportStatus.READY, "storage_key": "logs.csv", "expires_at": utc_now() + timedelta(days=7)}
    )
    kind = LogExportKind.CONVERSATION
    key = log_export_delivery_key(tenant_id=task.tenant_id, app_id=task.app_id, task_id=task.task_id, export_kind=kind)
    application_redis.hset(key, mapping={"notice": "pending", "email": "pending"})
    application_redis.expire(key, 60)
    notice_id = str(uuid4())
    created_ids: list[str] = []
    linked_pairs: list[tuple[str, str]] = []
    recipients: set[tuple[str, str]] = set()

    def create_notice(*, body: saas.UpsertNotificationReq) -> saas.UpsertNotificationReply:
        assert not body.is_global
        assert body.end_time == task.expires_at
        created_ids.append(notice_id)
        return saas.UpsertNotificationReply(notification_id=notice_id)

    def link_recipient(
        *, notification_id: str, body: saas.BatchAddNotificationAccountsReq
    ) -> saas.BatchAddNotificationAccountsReply:
        assert body.notification_id == notification_id
        assert body.account_ids == [task.requested_by]
        pair = (notification_id, task.requested_by)
        linked_pairs.append(pair)
        if pair not in recipients:
            recipients.add(pair)
            raise saas.SaasNotificationUpstreamUnavailableError("binding response lost")
        return saas.BatchAddNotificationAccountsReply(count=0)

    monkeypatch.setattr(saas, "notification_upsert_notification", create_notice)
    monkeypatch.setattr(saas, "notification_batch_add_notification_accounts", link_recipient)
    queries = _NotificationQueries()
    with config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD):
        with pytest.raises(saas.SaasNotificationUpstreamUnavailableError, match="binding response lost"):
            notify_log_export_ready(task, export_kind=kind, queries=queries, redis=application_redis)
        assert application_redis.hgetall(key) == {b"notice": notice_id.encode(), b"email": b"pending"}
        assert application_redis.pttl(key) > 0

        notify_log_export_ready(task, export_kind=kind, queries=queries, redis=application_redis)
        notify_log_export_ready(task, export_kind=kind, queries=queries, redis=application_redis)

    assert created_ids == [notice_id]
    assert linked_pairs == [(notice_id, task.requested_by)] * 2
    assert recipients == {(notice_id, task.requested_by)}
    assert application_redis.hgetall(key) == {b"email": b"pending"}


def test_notice_selection_replay_retains_the_first_candidate(application_redis: RedisClientWrapper) -> None:
    key = log_export_delivery_key(
        tenant_id="tenant", app_id="app", task_id=str(uuid4()), export_kind=LogExportKind.CONVERSATION
    )
    application_redis.hset(key, "notice", "pending")
    select = application_redis.register_script(_SELECT_LOG_EXPORT_NOTICE)
    assert select(keys=[key]) == b"pending"
    assert select(keys=[key], args=["first-notice"]) == b"first-notice"
    assert select(keys=[key], args=["first-notice"]) == b"first-notice"
    assert select(keys=[key], args=["other-notice"]) == b"first-notice"

    application_redis.hdel(key, "notice")
    assert select(keys=[key], args=["other-notice"]) is None
    assert not application_redis.exists(key)
