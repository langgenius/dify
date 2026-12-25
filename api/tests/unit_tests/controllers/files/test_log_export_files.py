"""Verify HMAC signing and cookie-free streaming delivery for self-hosted log exports."""

from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import pytest
from flask import Flask

from controllers.files import bp as files_bp
from libs.datetime_utils import utc_now
from services.agent.observability_contracts import AgentLogExportFilters
from services.entities.conversation_entities import ConsoleConversationLogFilters
from services.retention import log_export_storage
from services.retention.log_export_storage import (
    open_log_export_csv_stream,
    sign_log_export_file_url,
    verify_log_export_file_signature,
)
from services.retention.log_export_task import (
    AgentLogExportTask,
    ConversationLogExportTask,
    LogExportKind,
    LogExportStatus,
    LogExportTaskService,
    WorkflowLogExportTask,
)
from services.retention.log_export_task_cache import RedisLogExportTasks
from services.workflow_app_log_contracts import WorkflowLogExportFilters
from tests.helpers.unit.log_export_fixtures import LogExportRedisIo, LogExportStorageIo

_SECRET = "log-export-signing-test-secret-at-least-32-bytes"


@dataclass(frozen=True)
class _FileServices:
    conversation_log_exports: LogExportTaskService[ConsoleConversationLogFilters]
    workflow_log_exports: LogExportTaskService[WorkflowLogExportFilters]
    agent_log_exports: LogExportTaskService[AgentLogExportFilters]


def _unused_write(*_args: object, **_kwargs: object) -> int:
    raise AssertionError("File delivery tests must not generate CSVs.")


def _build_files_app(redis: LogExportRedisIo) -> Flask:
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.register_blueprint(files_bp)
    app.extensions["application_services"] = _FileServices(
        conversation_log_exports=LogExportTaskService(
            task_type=ConversationLogExportTask,
            export_kind=LogExportKind.CONVERSATION,
            tasks=RedisLogExportTasks(
                redis=redis.client, task_type=ConversationLogExportTask, export_kind=LogExportKind.CONVERSATION
            ),
            dispatch=lambda _tenant: None,
            storage_prefix="conversation-log-exports",
            store_csv=lambda _key, _writer: 0,
            write_csv=_unused_write,
            issue_download_url=log_export_storage.issue_log_export_download_url,
            open_csv=open_log_export_csv_stream,
        ),
        workflow_log_exports=LogExportTaskService(
            task_type=WorkflowLogExportTask,
            export_kind=LogExportKind.WORKFLOW,
            tasks=RedisLogExportTasks(
                redis=redis.client, task_type=WorkflowLogExportTask, export_kind=LogExportKind.WORKFLOW
            ),
            dispatch=lambda _tenant: None,
            storage_prefix="workflow-log-exports",
            store_csv=lambda _key, _writer: 0,
            write_csv=_unused_write,
            issue_download_url=log_export_storage.issue_log_export_download_url,
            open_csv=open_log_export_csv_stream,
        ),
        agent_log_exports=LogExportTaskService(
            task_type=AgentLogExportTask,
            export_kind=LogExportKind.AGENT,
            tasks=RedisLogExportTasks(
                redis=redis.client, task_type=AgentLogExportTask, export_kind=LogExportKind.AGENT
            ),
            dispatch=lambda _tenant: None,
            storage_prefix="agent-log-exports",
            store_csv=lambda _key, _writer: 0,
            write_csv=_unused_write,
            issue_download_url=log_export_storage.issue_log_export_download_url,
            open_csv=open_log_export_csv_stream,
        ),
    )
    return app


def _store_ready_task(
    redis: LogExportRedisIo,
    *,
    kind: LogExportKind,
    workspace_id: str,
    app_id: str,
    storage_key: str,
    status: LogExportStatus = LogExportStatus.READY,
    expires_at: datetime | None = None,
) -> str:
    effective_expires = expires_at if expires_at is not None else utc_now() + timedelta(hours=1)
    if kind is LogExportKind.CONVERSATION:
        task = ConversationLogExportTask.pending(
            tenant_id=workspace_id,
            app_id=app_id,
            requested_by=str(uuid4()),
            filters=ConsoleConversationLogFilters(
                keyword=None, start=None, end=None, annotation_status="all", sort_by="-updated_at"
            ),
        )
        prefix = "conversation_log_export"
    elif kind is LogExportKind.WORKFLOW:
        task = WorkflowLogExportTask.pending(
            tenant_id=workspace_id,
            app_id=app_id,
            requested_by=str(uuid4()),
            filters=WorkflowLogExportFilters(),
        )
        prefix = "workflow_log_export"
    else:
        task = AgentLogExportTask.pending(
            tenant_id=workspace_id,
            app_id=app_id,
            requested_by=str(uuid4()),
            filters=AgentLogExportFilters(sources=(), end_user_ids=(), start=None, end=None),
        )
        prefix = "agent_log_export"

    stored = task.model_copy(
        update={
            "status": status,
            "storage_key": storage_key if status is LogExportStatus.READY else None,
            "expires_at": effective_expires,
        }
    )
    redis.cache[f"{prefix}:{{{workspace_id}}}:{app_id}:{task.task_id}"] = stored.model_dump_json()
    return task.task_id


@pytest.mark.parametrize(
    ("files_url", "expected_prefix"),
    [
        ("", "/files/log-exports/conversation/"),
        ("https://files.example.test/", "https://files.example.test/files/log-exports/conversation/"),
        ("https://files.example.test/subpath", "https://files.example.test/subpath/files/log-exports/conversation/"),
    ],
)
def test_sign_and_verify_log_export_file_url_prefix_and_tamper_checks(
    config_overrides: Callable[..., None],
    files_url: str,
    expected_prefix: str,
) -> None:
    config_overrides(SECRET_KEY=_SECRET, FILES_URL=files_url)
    workspace_id, app_id, task_id = str(uuid4()), str(uuid4()), str(uuid4())

    link = sign_log_export_file_url(
        workspace_id=workspace_id,
        export_kind=LogExportKind.CONVERSATION,
        app_id=app_id,
        task_id=task_id,
        expires_in=60,
    )

    assert link.download_url.startswith(f"{expected_prefix}{task_id}?")
    params = {key: values[0] for key, values in parse_qs(urlsplit(link.download_url).query).items()}
    assert (params["workspace_id"], params["app_id"]) == (workspace_id, app_id)
    assert link.expires_at == datetime.fromtimestamp(int(params["expires"]), tz=UTC)

    def check(
        *,
        ws: str = workspace_id,
        kind: LogExportKind = LogExportKind.CONVERSATION,
        app: str = app_id,
        task: str = task_id,
        expires: str = params["expires"],
        nonce: str = params["nonce"],
        sign: str = params["sign"],
    ) -> bool:
        return verify_log_export_file_signature(
            workspace_id=ws,
            export_kind=kind,
            app_id=app,
            task_id=task,
            expires=expires,
            nonce=nonce,
            sign=sign,
        )

    assert check() is True
    assert check(ws=str(uuid4())) is False
    assert check(kind=LogExportKind.WORKFLOW) is False
    assert check(app=str(uuid4())) is False
    assert check(task=str(uuid4())) is False
    assert check(expires=str(int(params["expires"]) + 1)) is False
    assert check(expires=f"0{params['expires']}") is False
    assert check(expires="not-a-number") is False
    assert check(nonce="tampered") is False
    assert check(sign="tampered") is False

    # Domain isolation: a signature generated with another endpoint's prefix must fail.
    other_domain_sign = log_export_storage._compute_log_export_signature(
        f"file-preview|{workspace_id}|conversation|{app_id}|{task_id}|{params['expires']}|{params['nonce']}",
        _SECRET,
    )
    assert check(sign=other_domain_sign) is False


def test_verify_rejects_expired_signature_and_empty_secret(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config_overrides(SECRET_KEY=_SECRET, FILES_URL="")
    workspace_id, app_id, task_id = str(uuid4()), str(uuid4()), str(uuid4())
    issued_at = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(log_export_storage, "utc_now", lambda: issued_at)

    link = sign_log_export_file_url(
        workspace_id=workspace_id,
        export_kind=LogExportKind.WORKFLOW,
        app_id=app_id,
        task_id=task_id,
        expires_in=60,
    )
    params = {key: values[0] for key, values in parse_qs(urlsplit(link.download_url).query).items()}

    def check() -> bool:
        return verify_log_export_file_signature(
            workspace_id=workspace_id,
            export_kind=LogExportKind.WORKFLOW,
            app_id=app_id,
            task_id=task_id,
            expires=params["expires"],
            nonce=params["nonce"],
            sign=params["sign"],
        )

    monkeypatch.setattr(log_export_storage, "utc_now", lambda: issued_at + timedelta(seconds=60))
    assert check() is True

    monkeypatch.setattr(log_export_storage, "utc_now", lambda: issued_at + timedelta(seconds=61))
    assert check() is False

    monkeypatch.setattr(log_export_storage, "utc_now", lambda: issued_at)
    config_overrides(SECRET_KEY="")
    assert check() is False


@pytest.mark.parametrize("kind", [LogExportKind.CONVERSATION, LogExportKind.WORKFLOW, LogExportKind.AGENT])
def test_signed_file_endpoint_streams_csv_and_allows_retries_within_ttl(
    config_overrides: Callable[..., None],
    log_export_redis: LogExportRedisIo,
    log_export_storage: LogExportStorageIo,
    kind: LogExportKind,
) -> None:
    config_overrides(SECRET_KEY=_SECRET, FILES_URL="")
    workspace_id, app_id = str(uuid4()), str(uuid4())
    storage_key = f"{kind.value}-log-exports/{workspace_id}/{app_id}/1.csv"
    task_id = _store_ready_task(
        log_export_redis, kind=kind, workspace_id=workspace_id, app_id=app_id, storage_key=storage_key
    )
    link = sign_log_export_file_url(
        workspace_id=workspace_id, export_kind=kind, app_id=app_id, task_id=task_id, expires_in=60
    )
    payload = b"\xef\xbb\xbfid,value\r\n1,hello\r\n"
    closed_count = 0

    def chunks() -> Generator[bytes]:
        nonlocal closed_count
        try:
            yield payload[:10]
            yield payload[10:]
        finally:
            closed_count += 1

    log_export_storage.load.side_effect = lambda _key, **_kwargs: chunks()
    client = _build_files_app(log_export_redis).test_client()

    # Reusable within TTL (e.g. Safari preflight or download manager retry).
    for attempt in (1, 2):
        with client.get(link.download_url) as response:
            assert response.status_code == 200
            assert response.headers["Content-Type"] == "text/csv; charset=utf-8"
            assert response.headers["Content-Disposition"] == f"attachment; filename={kind.value}-logs-{task_id}.csv"
            assert response.headers["Cache-Control"] == "no-store"
            assert response.headers["X-Content-Type-Options"] == "nosniff"
            assert response.headers["Referrer-Policy"] == "no-referrer"
            assert response.data == payload
        assert closed_count == attempt


def test_signed_file_endpoint_rejects_invalid_kind_signature_and_deleted_or_unready_tasks(
    config_overrides: Callable[..., None],
    log_export_redis: LogExportRedisIo,
    log_export_storage: LogExportStorageIo,
) -> None:
    config_overrides(SECRET_KEY=_SECRET, FILES_URL="")
    workspace_id, app_id = str(uuid4()), str(uuid4())
    storage_key = f"workflow-log-exports/{workspace_id}/{app_id}/1.csv"
    task_id = _store_ready_task(
        log_export_redis, kind=LogExportKind.WORKFLOW, workspace_id=workspace_id, app_id=app_id, storage_key=storage_key
    )
    link = sign_log_export_file_url(
        workspace_id=workspace_id,
        export_kind=LogExportKind.WORKFLOW,
        app_id=app_id,
        task_id=task_id,
        expires_in=60,
    )
    client = _build_files_app(log_export_redis).test_client()

    # Unknown export kind -> 404
    unknown_kind_url = link.download_url.replace("/workflow/", "/unknown/")
    assert client.get(unknown_kind_url).status_code == 404

    # Tampered signature -> 403
    parsed = urlsplit(link.download_url)
    tampered_query = urlencode(
        {key: ("bad-sign" if key == "sign" else values[0]) for key, values in parse_qs(parsed.query).items()}
    )
    assert client.get(f"{parsed.path}?{tampered_query}").status_code == 403

    # Missing file in storage -> 404
    log_export_storage.load.side_effect = FileNotFoundError
    assert client.get(link.download_url).status_code == 404
    log_export_storage.load.side_effect = None

    # Task removed from Redis while signature is still valid -> 404
    log_export_redis.cache.clear()
    assert client.get(link.download_url).status_code == 404

    # Task present but not READY -> 404
    pending_task_id = _store_ready_task(
        log_export_redis,
        kind=LogExportKind.WORKFLOW,
        workspace_id=workspace_id,
        app_id=app_id,
        storage_key=storage_key,
        status=LogExportStatus.PENDING,
    )
    pending_link = sign_log_export_file_url(
        workspace_id=workspace_id,
        export_kind=LogExportKind.WORKFLOW,
        app_id=app_id,
        task_id=pending_task_id,
        expires_in=60,
    )
    assert client.get(pending_link.download_url).status_code == 404
