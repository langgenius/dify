"""Create, prepare, poll, and download Workflow CSV exports through the Console API."""

import csv
import json
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import pytest
from botocore.exceptions import NoCredentialsError
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from constants import COOKIE_NAME_CSRF_TOKEN, HEADER_NAME_CSRF_TOKEN
from controllers.console.app import workflow_app_log, workflow_log_export
from controllers.console.workspace import log_export_results
from controllers.files.log_export_files import LogExportFileDownloadApi
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from extensions.application_services.rbac import RBACServices
from extensions.ext_application_services import ApplicationServices
from extensions.ext_database import db
from extensions.ext_login import DifyLoginManager, unauthorized_handler
from extensions.storage.storage_type import StorageType
from graphon.enums import WorkflowExecutionStatus
from libs.datetime_utils import utc_now
from libs.external_api import ExternalApi
from libs.token import generate_csrf_token
from models import Account, Tenant, TenantAccountJoin, WorkflowAppLog, WorkflowRun
from models.enums import CreatorUserRole, WorkflowRunTriggeredFrom
from models.model import AppMode, DifySetup
from models.workflow import WorkflowAppLogCreatedFrom, WorkflowType
from repositories.workflow_app_log_query_repository import WorkflowAppLogQueryRepository
from services.retention import log_export_storage as log_export_storage_module
from services.retention.log_export_email import LogExportEmailNotifications
from services.retention.log_export_storage import (
    issue_log_export_download_url,
    open_log_export_csv_stream,
    store_console_log_export_csv,
)
from services.retention.log_export_task import (
    LogExportKind,
    LogExportResult,
    LogExportResultPage,
    LogExportStatus,
    LogExportTaskService,
    WorkflowLogExportTask,
)
from services.retention.log_export_task_cache import RedisLogExportTasks
from services.retention.workflow_run.log_export_csv import WorkflowLogCsvWriter
from services.setup_service import SetupService
from services.workflow_app_log_contracts import WorkflowLogExportFilters
from services.workflow_app_log_query_service import WorkflowAppLogQueryService
from tasks.log_export_tasks import dispatch_log_export_head, prepare_log_export_task
from tasks.mail_log_export_task import dispatch_log_export_email
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.log_export_fixtures import LogExportArchiveStorageIo, LogExportRedisIo, LogExportStorageIo
from tests.helpers.unit.model_factories import make_account, make_app
from tests.helpers.unit.rbac_fakes import RBACDomain


@dataclass
class _ResultIndex:
    """Script the result read port; the Redis lifecycle is exercised separately."""

    page: LogExportResultPage = field(default_factory=lambda: LogExportResultPage((), False, None))
    reads: list[tuple[str, str, int]] = field(default_factory=list)
    dismissed: list[tuple[str, str, LogExportKind, str, str]] = field(default_factory=list)

    def list_page(self, *, tenant_id: str, requested_by: str, offset: int) -> LogExportResultPage:
        self.reads.append((tenant_id, requested_by, offset))
        return self.page

    def dismiss(self, *, tenant_id: str, requested_by: str, kind: LogExportKind, app_id: str, task_id: str) -> None:
        self.dismissed.append((tenant_id, requested_by, kind, app_id, task_id))


@dataclass(frozen=True)
class _Services:
    setup: SetupService
    workflow_app_logs: WorkflowAppLogQueryService
    workflow_log_exports: LogExportTaskService[WorkflowLogExportFilters]
    log_export_email_notifications: LogExportEmailNotifications
    log_export_results: _ResultIndex
    rbac: RBACServices | None = None


@dataclass(frozen=True)
class _ExportClient:
    client: FlaskClient
    headers: dict[str, str]
    path: str
    tenant_id: str
    app_id: str
    account_id: str
    redis: LogExportRedisIo
    paid: MagicMock
    publish: MagicMock
    storage: LogExportStorageIo
    archive_storage: LogExportArchiveStorageIo
    files: dict[str, str]
    run_id: str
    results: _ResultIndex

    def task_key(self, task_id: str) -> str:
        """Locate the task state for this Workflow app."""
        return f"workflow_log_export:{{{self.tenant_id}}}:{self.app_id}:{task_id}"

    def get_status(self, task_id: str) -> TestResponse:
        """Poll the identified task under the admitted app."""
        return self.client.get(f"{self.path}/{task_id}", headers=self.headers)

    def get_latest(self) -> TestResponse:
        """Read this account's last task under the admitted app."""
        return self.client.get(f"{self.path}/latest", headers=self.headers)

    def cancel(self, task_id: str) -> TestResponse:
        """Cancel a queued task in the admitted app."""
        return self.client.post(f"{self.path}/{task_id}/cancel", headers=self.headers)

    def issue_download_url(self, task_id: str, *, authenticated: bool = True, csrf: bool = True) -> TestResponse:
        """Issue a short-lived download URL through the authenticated Console POST endpoint."""
        client = self.client if authenticated else self.client.application.test_client()
        headers = self.headers if (authenticated and csrf) else {}
        return client.post(f"/console/api{self.path}/{task_id}/download-url", headers=headers)


@pytest.fixture
def export_client(
    sqlite_engine: Engine,
    account_application_services: ApplicationServices,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    log_export_redis: LogExportRedisIo,
    log_export_publish: MagicMock,
    log_export_storage: LogExportStorageIo,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[_ExportClient]:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        STORAGE_TYPE=StorageType.LOCAL,
        LOGIN_DISABLED=False,
        RBAC_ENABLED=False,
        SECRET_KEY="workflow-export-http-tests-key-at-least-32-bytes",
        CONSOLE_WEB_URL="http://localhost",
        CONSOLE_API_URL="http://localhost",
        COOKIE_DOMAIN="",
    )
    tenant = Tenant(name="Workflow workspace")
    account = make_account(account_id=str(uuid4()))
    target = make_app(app_id=str(uuid4()), tenant_id=tenant.id, mode=AppMode.WORKFLOW)
    run = WorkflowRun(
        tenant_id=tenant.id,
        app_id=target.id,
        workflow_id=str(uuid4()),
        type=WorkflowType.WORKFLOW,
        triggered_from=WorkflowRunTriggeredFrom.SCHEDULE,
        status=WorkflowExecutionStatus.SUCCEEDED,
        version="2026-01-02",
        inputs='{"query":"report"}',
        outputs='{"result":"ready"}',
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=account.id,
    )
    run.created_at = datetime(2026, 1, 1, 23, 59, 59)
    log = WorkflowAppLog(
        tenant_id=tenant.id,
        app_id=target.id,
        workflow_id=run.workflow_id,
        workflow_run_id=run.id,
        created_from=WorkflowAppLogCreatedFrom.SERVICE_API,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by=account.id,
    )
    log.created_at = datetime(2026, 1, 2, 0, 0, 1)
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                account,
                tenant,
                target,
                run,
                log,
                DifySetup(version="test"),
                TenantAccountJoin(tenant_id=tenant.id, account_id=account.id, role=TenantAccountRole.OWNER),
            ]
        )

    app = Flask(__name__)
    app.config.update(
        TESTING=True, SECRET_KEY="workflow-export-test-session", SQLALCHEMY_DATABASE_URI=str(sqlite_engine.url)
    )
    db.init_app(app)
    login_manager = DifyLoginManager()
    login_manager.init_app(app)
    login_manager.unauthorized_handler(unauthorized_handler)

    @login_manager.user_loader
    def load_account(account_id: str) -> Account | None:
        with sqlite_session_factory() as session:
            loaded = session.get(Account, account_id)
            if loaded is not None:
                loaded.set_tenant_id_with_session(tenant.id, session=session)
            return loaded

    redis = log_export_redis
    publish = log_export_publish
    files: dict[str, str] = {}
    storage = log_export_storage
    archive_storage = LogExportArchiveStorageIo(files=files)
    monkeypatch.setattr(log_export_storage_module, "get_export_storage", lambda: archive_storage)

    def save_from_path(key: str, path: Path) -> None:
        """Read the completed file while it is available for upload."""
        files[key] = path.read_text(encoding="utf-8-sig")

    storage.save_from_path.side_effect = save_from_path
    logs = WorkflowAppLogQueryService(logs=WorkflowAppLogQueryRepository(session_factory=sqlite_session_factory))
    result_index = _ResultIndex()
    app.extensions["application_services"] = _Services(
        setup=account_application_services.setup,
        workflow_app_logs=logs,
        log_export_results=result_index,
        log_export_email_notifications=LogExportEmailNotifications(
            redis=redis.client, dispatch=dispatch_log_export_email
        ),
        workflow_log_exports=LogExportTaskService(
            task_type=WorkflowLogExportTask,
            export_kind=LogExportKind.WORKFLOW,
            tasks=RedisLogExportTasks(
                redis=redis.client, task_type=WorkflowLogExportTask, export_kind=LogExportKind.WORKFLOW
            ),
            dispatch=partial(dispatch_log_export_head, redis=redis.client),
            storage_prefix="workflow-log-exports",
            store_csv=store_console_log_export_csv,
            write_csv=WorkflowLogCsvWriter(logs=logs).write_csv,
            issue_download_url=issue_log_export_download_url,
            open_csv=open_log_export_csv_stream,
        ),
    )
    api = ExternalApi(app)
    path = "/apps/<uuid:app_id>/workflow-log-exports"
    logs_path = "/apps/<uuid:app_id>/workflow-app-logs"
    api.add_resource(workflow_app_log.WorkflowAppLogApi, logs_path)
    api.add_resource(workflow_app_log.WorkflowAppLogIdentityOptionsApi, f"{logs_path}/identity-options")
    api.add_resource(workflow_log_export.WorkflowLogExportApi, path)
    api.add_resource(workflow_log_export.WorkflowLogExportPreviewApi, f"{path}/preview")
    api.add_resource(workflow_log_export.WorkflowLogExportLatestApi, f"{path}/latest")
    api.add_resource(workflow_log_export.WorkflowLogExportTaskApi, f"{path}/<uuid:task_id>")
    api.add_resource(workflow_log_export.WorkflowLogExportCancelApi, f"{path}/<uuid:task_id>/cancel")
    api.add_resource(
        workflow_log_export.WorkflowLogExportDownloadUrlApi, f"/console/api{path}/<uuid:task_id>/download-url"
    )
    api.add_resource(LogExportFileDownloadApi, "/files/log-exports/<string:export_kind>/<uuid:task_id>")
    api.add_resource(log_export_results.LogExportResultsApi, "/workspaces/current/log-exports/results")
    api.add_resource(
        log_export_results.LogExportResultApi,
        "/workspaces/current/log-exports/results/<string:export_kind>/<uuid:target_id>/<uuid:task_id>",
    )

    client = app.test_client()
    with client.session_transaction() as session:
        session["_user_id"] = account.id
        session["_fresh"] = True
    token = generate_csrf_token(account.id)
    client.set_cookie(COOKIE_NAME_CSRF_TOKEN, token)
    with (
        patch.object(workflow_log_export, "is_cloud_edition_billing_paid_plan", return_value=True) as paid,
        patch.object(log_export_results, "is_cloud_edition_billing_paid_plan", paid),
    ):
        yield _ExportClient(
            client,
            {HEADER_NAME_CSRF_TOKEN: token},
            f"/apps/{target.id}/workflow-log-exports",
            tenant.id,
            target.id,
            account.id,
            redis,
            paid,
            publish,
            storage,
            archive_storage,
            files,
            run.id,
            result_index,
        )
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


_RESULTS_PATH = "/workspaces/current/log-exports/results"


def _result_scope(harness: _ExportClient) -> dict[str, str]:
    return {"workspace_id": harness.tenant_id, "account_id": harness.account_id}


def _result(harness: _ExportClient) -> LogExportResult:
    return LogExportResult(
        kind=LogExportKind.WORKFLOW,
        app_id=harness.app_id,
        task_id=str(uuid4()),
        status=LogExportStatus.READY,
        expires_at=utc_now() + timedelta(days=7),
        start=datetime(2026, 1, 1, tzinfo=UTC),
        end=datetime(2026, 1, 2, tzinfo=UTC),
    )


def test_result_list_admits_current_identity_and_only_live_app_targets(export_client: _ExportClient) -> None:
    harness = export_client
    scope = _result_scope(harness)
    empty = harness.client.get(_RESULTS_PATH, query_string=scope, headers=harness.headers)
    assert (empty.status_code, empty.json) == (200, {"results": [], "has_active": False, "next_offset": None})
    harness.paid.assert_not_called()
    result = _result(harness)
    harness.results.page = LogExportResultPage((result, replace(result, app_id=str(uuid4()))), True, 20)
    response = harness.client.get(_RESULTS_PATH, query_string=scope, headers=harness.headers)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.json == {
        "has_active": True,
        "next_offset": 20,
        "results": [
            {
                "kind": "workflow",
                "app_id": harness.app_id,
                "app_name": "Test App",
                "task_id": result.task_id,
                "status": "ready",
                "expires_at": result.expires_at.isoformat().replace("+00:00", "Z"),
                "start": "2026-01-01T00:00:00Z",
                "end": "2026-01-02T00:00:00Z",
            }
        ],
    }
    assert harness.results.reads[-1] == (harness.tenant_id, harness.account_id, 0)
    for field_name in ("account_id", "workspace_id"):
        response = harness.client.get(
            _RESULTS_PATH, query_string=scope | {field_name: str(uuid4())}, headers=harness.headers
        )
        assert response.status_code == 403
    assert len(harness.results.reads) == 2


def test_result_access_reconciles_role_plan_and_rbac(
    export_client: _ExportClient,
    sqlite_session_factory: sessionmaker[Session],
    config_overrides: Callable[..., None],
    rbac_domain: RBACDomain,
) -> None:
    harness = export_client
    scope = _result_scope(harness)
    result = _result(harness)
    harness.results.page = LogExportResultPage((result,), False, None)
    path = f"{_RESULTS_PATH}/workflow/{result.app_id}/{result.task_id}"

    def get_results() -> list[dict[str, object]]:
        response = harness.client.get(_RESULTS_PATH, query_string=scope, headers=harness.headers)
        assert response.status_code == 200
        body = response.get_json()
        assert body is not None
        return body["results"]

    harness.paid.return_value = False
    assert get_results() == []
    assert harness.client.delete(path, query_string=scope, headers=harness.headers).status_code == 403
    harness.paid.return_value = True
    with sqlite_session_factory.begin() as session:
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account_id))
        assert membership is not None
        membership.role = TenantAccountRole.EDITOR
    assert get_results() == []
    assert harness.client.post(path, query_string=scope, headers=harness.headers).status_code == 403
    with sqlite_session_factory.begin() as session:
        membership = session.scalar(select(TenantAccountJoin).where(TenantAccountJoin.account_id == harness.account_id))
        assert membership is not None
        membership.role = TenantAccountRole.OWNER

    services = harness.client.application.extensions["application_services"]
    harness.client.application.extensions["application_services"] = replace(services, rbac=rbac_domain.rbac)
    config_overrides(RBAC_ENABLED=True)
    rbac_domain.transport.response = {"allowed": False}
    assert get_results() == []
    assert harness.client.delete(path, query_string=scope, headers=harness.headers).status_code == 403
    assert harness.results.dismissed == []
    rbac_domain.transport.response = {"allowed": True}
    assert get_results()[0]["task_id"] == result.task_id
    assert harness.client.delete(path, query_string=scope, headers=harness.headers).status_code == 204
    assert harness.results.dismissed == [
        (harness.tenant_id, harness.account_id, LogExportKind.WORKFLOW, result.app_id, result.task_id)
    ]


def test_result_retry_uses_the_saved_filters_and_acknowledges_the_same_attempt(export_client: _ExportClient) -> None:
    harness = export_client
    response = harness.client.post(
        harness.path,
        headers=harness.headers,
        json={
            "keyword": "original query",
            "status": "failed",
            "created_at__after": "2026-01-02T12:00:00+08:00",
            "created_at__before": "2026-01-02T16:00:00+08:00",
            "account_ids": [str(uuid4())],
            "end_user_ids": [str(uuid4())],
            "estimated_rows": 12,
        },
    )
    assert response.status_code == 202
    body = response.get_json()
    assert body is not None
    task_id = body["task_id"]
    tasks = RedisLogExportTasks(
        redis=harness.redis.client, task_type=WorkflowLogExportTask, export_kind=LogExportKind.WORKFLOW
    )
    original = tasks.get(tenant_id=harness.tenant_id, app_id=harness.app_id, task_id=task_id)
    assert original is not None
    claimed = tasks.claim(original)
    assert claimed is not None
    assert tasks.finish(claimed, status=LogExportStatus.FAILED) is not None
    path = f"{_RESULTS_PATH}/workflow/{harness.app_id}/{task_id}"
    retried = harness.client.post(path, query_string=_result_scope(harness), headers=harness.headers)
    repeated = harness.client.post(path, query_string=_result_scope(harness), headers=harness.headers)
    assert retried.status_code == repeated.status_code == 202
    assert retried.json == repeated.json
    retry_body = retried.get_json()
    assert retry_body is not None
    retry_id = retry_body["task_id"]
    assert retry_id != task_id
    task = tasks.get(tenant_id=harness.tenant_id, app_id=harness.app_id, task_id=retry_id)
    assert task is not None
    assert task.filters == original.filters
    assert task.estimated_rows == 12
    denied = harness.client.post(
        f"{_RESULTS_PATH}/workflow/{harness.app_id}/{retry_id}",
        query_string=_result_scope(harness),
        headers=harness.headers,
    )
    assert denied.status_code == 404


def test_create_workflow_log_export_saves_the_admitted_scope_and_filters(export_client: _ExportClient) -> None:
    end_user_id = str(uuid4())
    response = export_client.client.post(
        export_client.path,
        headers=export_client.headers,
        json={
            "status": "failed",
            "created_at__after": "2026-01-02T12:00:00+08:00",
            "end_user_ids": [end_user_id],
            "estimated_rows": 0,
        },
    )

    assert response.status_code == 202
    task_id = response.get_json()["task_id"]
    assert str(UUID(task_id)) == task_id
    assert response.json == {"task_id": task_id, "status": "pending", "estimated_rows": 0}
    key = export_client.task_key(task_id)
    ttl, raw = export_client.redis.client.ttl(key), export_client.redis.get(key)
    task = WorkflowLogExportTask.model_validate_json(raw)
    assert task.estimated_rows == 0
    assert (task.task_id, task.tenant_id, task.app_id, task.requested_by) == (
        task_id,
        export_client.tenant_id,
        export_client.app_id,
        export_client.account_id,
    )
    assert task.filters == WorkflowLogExportFilters(
        status=WorkflowExecutionStatus.FAILED, created_at_after=datetime(2026, 1, 2, 4), end_user_ids=(end_user_id,)
    )
    assert task.expires_at is None
    assert ttl == -1
    latest_key = (
        f"workflow_log_export_latest:{{{export_client.tenant_id}}}:{export_client.app_id}:{export_client.account_id}"
    )
    assert export_client.redis.get(latest_key) == task_id
    assert export_client.redis.client.ttl(latest_key) == ttl
    export_client.redis.reject_submission = True
    blocked = export_client.client.post(export_client.path, headers=export_client.headers, json={})
    assert (blocked.status_code, blocked.get_json()["code"]) == (429, "log_export_limit_reached")
    export_client.publish.assert_called_once_with(
        kwargs={
            "tenant_id": export_client.tenant_id,
            "app_id": export_client.app_id,
            "task_id": task_id,
            "export_kind": "workflow",
        },
        task_id=task_id,
    )


@pytest.mark.parametrize(
    ("payload", "expected_status"),
    [
        ({"page": 1}, 422),
        ({"created_at__after": "2026-01-02", "created_at__before": "2026-01-01"}, 400),
        ({"estimated_rows": -1}, 422),
        ({"estimated_rows": 1.5}, 422),
        ({"estimated_rows": True}, 422),
    ],
)
def test_create_workflow_log_export_rejects_invalid_filters(
    export_client: _ExportClient, payload: object, expected_status: int
) -> None:
    response = export_client.client.post(export_client.path, headers=export_client.headers, json=payload)

    assert response.status_code == expected_status
    assert not export_client.redis.cache


def test_workflow_log_export_requires_cloud_entitlement(export_client: _ExportClient) -> None:
    export_client.paid.return_value = False

    response = export_client.client.post(export_client.path, headers=export_client.headers, json={})

    assert response.status_code == 403
    assert export_client.get_status(str(uuid4())).status_code == 403
    assert export_client.get_latest().status_code == 403
    assert export_client.issue_download_url(str(uuid4())).status_code == 403
    assert not export_client.redis.cache
    export_client.redis.get.assert_not_called()


def test_workflow_list_accepts_multiple_identities_without_requiring_export_entitlement(
    export_client: _ExportClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    former = make_account(account_id=str(uuid4()), name="Former Operator", email="former@example.test")
    with sqlite_session_factory.begin() as session:
        session.add(former)
        session.get_one(WorkflowRun, export_client.run_id).created_by = former.id
        log = session.scalars(
            select(WorkflowAppLog).where(WorkflowAppLog.workflow_run_id == export_client.run_id)
        ).one()
        log.created_by = former.id

    export_client.paid.return_value = False
    logs_path = f"/apps/{export_client.app_id}/workflow-app-logs"
    query = {"keyword": "former ope"}

    identities = export_client.client.get(
        f"{logs_path}/identity-options", query_string=query, headers=export_client.headers
    )
    assert identities.status_code == 200
    assert [(item["id"], item["source"]) for item in identities.get_json()["data"]] == [
        (former.id, "account"),
    ]
    logs = export_client.client.get(
        logs_path,
        query_string=[
            ("account_ids", str(uuid4())),
            ("account_ids", former.id),
            ("end_user_ids", str(uuid4())),
        ],
        headers=export_client.headers,
    )
    assert logs.status_code == 200
    assert [item["workflow_run"]["id"] for item in logs.get_json()["data"]] == [export_client.run_id]


def test_workflow_log_filters_include_the_last_microsecond_of_the_selected_day(
    export_client: _ExportClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    """The list, preview and CSV agree on the inclusive end before the following midnight."""
    with sqlite_session_factory.begin() as session:
        last_log = session.scalars(
            select(WorkflowAppLog).where(WorkflowAppLog.workflow_run_id == export_client.run_id)
        ).one()
        last_log.created_at = datetime(2026, 1, 2, 23, 59, 59, 999999)
        next_run = WorkflowRun(
            tenant_id=last_log.tenant_id,
            app_id=last_log.app_id,
            workflow_id=last_log.workflow_id,
            type=WorkflowType.WORKFLOW,
            triggered_from=WorkflowRunTriggeredFrom.SCHEDULE,
            version="2026-01-02",
            status=WorkflowExecutionStatus.SUCCEEDED,
            created_by_role=last_log.created_by_role,
            created_by=last_log.created_by,
        )
        next_run.created_at = datetime(2026, 1, 3)
        next_log = WorkflowAppLog(
            tenant_id=last_log.tenant_id,
            app_id=last_log.app_id,
            workflow_id=last_log.workflow_id,
            workflow_run_id=next_run.id,
            created_from=last_log.created_from,
            created_by_role=last_log.created_by_role,
            created_by=last_log.created_by,
        )
        next_log.created_at = next_run.created_at
        session.add_all([next_run, next_log])

    filters = {"created_at__after": "2026-01-02T00:00:00Z", "created_at__before": "2026-01-02T23:59:59.999999Z"}
    logs = export_client.client.get(
        f"/apps/{export_client.app_id}/workflow-app-logs", headers=export_client.headers, query_string=filters
    )
    assert logs.status_code == 200
    assert [item["workflow_run"]["id"] for item in logs.get_json()["data"]] == [export_client.run_id]
    preview = export_client.client.get(
        f"{export_client.path}/preview", headers=export_client.headers, query_string=filters
    )
    assert (preview.status_code, preview.json) == (200, {"row_count": 1})

    submitted = export_client.client.post(export_client.path, headers=export_client.headers, json=filters)
    assert submitted.status_code == 202
    with (
        export_client.client.application.app_context(),
        config_overrides_context(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY),
    ):
        prepare_log_export_task.run(**export_client.publish.call_args.kwargs["kwargs"])
    (contents,) = export_client.files.values()
    (row,) = csv.DictReader(StringIO(contents.removeprefix("\ufeff")))
    assert (row["run_id"], row["created_at"]) == (export_client.run_id, "2026-01-02T23:59:59.999999+00:00")


def test_workflow_export_worker_uploads_once_and_marks_task_ready(export_client: _ExportClient) -> None:
    response = export_client.client.post(
        export_client.path,
        headers=export_client.headers,
        json={
            "status": "succeeded",
            "account_ids": [export_client.account_id],
            "keyword": export_client.run_id,
            "created_at__after": "2026-01-02T00:00:00Z",
            "estimated_rows": 3,
        },
    )
    assert response.status_code == 202
    task_id = response.get_json()["task_id"]
    pending = export_client.get_status(task_id)
    assert (pending.status_code, pending.json) == (
        200,
        {"task_id": task_id, "status": "pending", "estimated_rows": 3, "progress": None},
    )
    arguments = export_client.publish.call_args.kwargs["kwargs"]
    with export_client.client.application.app_context():
        prepare_log_export_task.run(**arguments)
        prepare_log_export_task.run(**arguments)

    key = export_client.task_key(task_id)
    task = WorkflowLogExportTask.model_validate_json(export_client.redis.get(key))
    assert task.status is LogExportStatus.READY
    assert (
        task.storage_key
        == f"workflow-log-exports/{export_client.tenant_id}/{export_client.app_id}/{task.task_id}/1.csv"
    )
    reader = csv.DictReader(StringIO(export_client.files[task.storage_key].removeprefix("\ufeff")))
    assert reader.fieldnames == [
        "app_id",
        "app_type",
        "end_user_id",
        "account_id",
        "account_name",
        "run_id",
        "created_at",
        "user_input",
        "app_response",
        "status",
        "trigger_by",
    ]
    (row,) = reader
    assert (row["app_type"], row["run_id"], row["status"], row["trigger_by"]) == (
        "Workflow",
        export_client.run_id,
        "succeeded",
        "schedule",
    )
    assert row["account_id"] == export_client.account_id
    assert row["created_at"] == "2026-01-02T00:00:01+00:00"
    assert json.loads(row["app_response"]) == {"result": "ready"}
    assert export_client.archive_storage.uploads == [task.storage_key]
    export_client.storage.save_from_path.assert_not_called()
    ready = export_client.get_status(task_id)
    assert (ready.status_code, ready.json) == (
        200,
        {
            "task_id": task_id,
            "status": "ready",
            "estimated_rows": 3,
            "progress": {"stage": "uploading", "rows_written": 1},
        },
    )
    assert ready.headers["Cache-Control"] == "no-store"
    latest = export_client.get_latest().get_json()["task"]
    assert latest["status"] == "ready"
    assert latest["estimated_rows"] == 3
    assert latest["progress"] == ready.get_json()["progress"]
    assert task.expires_at is not None
    assert latest["expires_at"] == task.expires_at.isoformat().replace("+00:00", "Z")


def test_workflow_export_stays_queued_if_publication_fails(export_client: _ExportClient) -> None:
    export_client.publish.side_effect = RuntimeError("broker unavailable")

    response = export_client.client.post(export_client.path, headers=export_client.headers, json={})

    assert response.status_code == 202
    key = export_client.task_key(export_client.publish.call_args.kwargs["task_id"])
    task = WorkflowLogExportTask.model_validate_json(export_client.redis.get(key))
    assert task.status is LogExportStatus.PENDING
    assert task.expires_at is None
    export_client.storage.save_from_path.assert_not_called()
    assert export_client.get_status(task.task_id).json == {
        "task_id": task.task_id,
        "status": "pending",
        "estimated_rows": None,
        "progress": None,
    }


def test_latest_workflow_export_returns_saved_filters_in_utc(export_client: _ExportClient) -> None:
    empty = export_client.get_latest()
    assert (empty.status_code, empty.json) == (200, {"task": None})
    missing = export_client.get_status(str(uuid4()))
    assert missing.status_code == 404
    assert missing.get_json()["code"] == "workflow_log_export_task_not_found"

    end_user_id = str(uuid4())
    labels = [{"id": end_user_id, "source": "end-user", "label": "customer-042"}]
    submitted = export_client.client.post(
        export_client.path,
        headers=export_client.headers,
        json={
            "keyword": "report",
            "status": "succeeded",
            "created_at__after": "2026-01-02T12:00:00+08:00",
            "created_at__before": "2026-01-03T00:00:00+08:00",
            "end_user_ids": [end_user_id],
            "account_ids": [export_client.account_id],
            "identity_labels": labels,
        },
    )
    assert submitted.status_code == 202
    task_id = submitted.get_json()["task_id"]
    latest = export_client.get_latest()
    assert latest.status_code == 200
    assert latest.headers["Cache-Control"] == "no-store"
    assert latest.json == {
        "task": {
            "task_id": task_id,
            "status": "pending",
            "estimated_rows": None,
            "progress": None,
            "identity_labels": labels,
            "expires_at": None,
            "filters": {
                "keyword": "report",
                "status": "succeeded",
                "created_at__after": "2026-01-02T04:00:00Z",
                "created_at__before": "2026-01-02T16:00:00Z",
                "end_user_ids": [end_user_id],
                "account_ids": [export_client.account_id],
            },
        },
    }


@pytest.mark.parametrize(
    ("changes", "task_status"),
    [
        pytest.param({"expires_at": datetime(2000, 1, 1, tzinfo=UTC)}, 404, id="expired"),
        pytest.param({"tenant_id": str(uuid4())}, 404, id="other-workspace"),
        pytest.param({"app_id": str(uuid4())}, 404, id="other-app"),
        pytest.param({"requested_by": str(uuid4())}, 200, id="other-requester"),
    ],
)
def test_workflow_export_status_and_latest_respect_their_scope(
    export_client: _ExportClient, changes: dict[str, object], task_status: int
) -> None:
    response = export_client.client.post(export_client.path, headers=export_client.headers, json={})
    assert response.status_code == 202
    key = export_client.task_key(response.get_json()["task_id"])
    ttl, raw = export_client.redis.client.ttl(key), export_client.redis.get(key)
    task = WorkflowLogExportTask.model_validate_json(raw).model_copy(update=changes)
    export_client.redis.client.setex(key, ttl, task.model_dump_json())

    assert export_client.get_status(task.task_id).status_code == task_status
    assert export_client.get_latest().json == {"task": None}
    email = export_client.client.put(
        f"{export_client.path}/{task.task_id}", headers=export_client.headers, json={"enabled": True}
    )
    assert email.status_code == 404
    assert email.get_json()["code"] == "workflow_log_export_task_not_found"
    canceled = export_client.cancel(task.task_id)
    assert (canceled.status_code, canceled.get_json()["code"]) == (404, "workflow_log_export_task_not_found")


def test_cancel_workflow_export_frees_the_app_for_a_new_submission(export_client: _ExportClient) -> None:
    submitted = export_client.client.post(export_client.path, headers=export_client.headers, json={})
    assert submitted.status_code == 202
    task_id = submitted.get_json()["task_id"]

    canceled = export_client.cancel(task_id)

    assert (canceled.status_code, canceled.get_json()["status"]) == (200, "canceled")
    assert canceled.cache_control.no_store
    assert export_client.get_latest().get_json()["task"]["status"] == "canceled"
    assert export_client.client.post(export_client.path, headers=export_client.headers, json={}).status_code == 202


def _prepare_export(export_client: _ExportClient) -> WorkflowLogExportTask:
    """Create an export and run the worker so the file and task are available for download."""
    submitted = export_client.client.post(export_client.path, headers=export_client.headers, json={})
    assert submitted.status_code == 202
    with export_client.client.application.app_context():
        prepare_log_export_task.run(**export_client.publish.call_args.kwargs["kwargs"])
    task_key = export_client.task_key(submitted.get_json()["task_id"])
    task = WorkflowLogExportTask.model_validate_json(export_client.redis.get(task_key))
    assert task.status is LogExportStatus.READY
    return task


@pytest.fixture
def ready_export(export_client: _ExportClient) -> WorkflowLogExportTask:
    return _prepare_export(export_client)


def test_cancel_workflow_export_conflicts_after_completion(
    export_client: _ExportClient, ready_export: WorkflowLogExportTask
) -> None:
    canceled = export_client.cancel(ready_export.task_id)

    assert (canceled.status_code, canceled.get_json()["code"]) == (409, "log_export_task_not_cancelable")


def test_workflow_export_download_signs_cloud_archive_file(
    export_client: _ExportClient,
    ready_export: WorkflowLogExportTask,
) -> None:
    key = export_client.task_key(ready_export.task_id)
    ttl = export_client.redis.client.ttl(key)
    task = ready_export.model_copy(update={"expires_at": utc_now() + timedelta(minutes=2)})
    export_client.redis.client.setex(key, ttl, task.model_dump_json())

    response = export_client.issue_download_url(task.task_id)

    assert response.status_code == 200
    body = response.get_json()
    assert body is not None
    assert body["download_url"] == (f"https://storage.example.test/archive-exports/{task.storage_key}?signature=signed")
    expires_at = datetime.fromisoformat(body["expires_at"])
    assert utc_now() <= expires_at <= utc_now() + timedelta(seconds=121)
    assert response.cache_control.no_store
    assert len(export_client.archive_storage.signing_requests) == 1
    signed_key, expires_in, filename, content_type = export_client.archive_storage.signing_requests[0]
    assert 0 < expires_in <= 120
    assert (signed_key, filename, content_type) == (
        task.storage_key,
        f"workflow-logs-{task.task_id}.csv",
        "text/csv; charset=utf-8",
    )
    export_client.storage.load.assert_not_called()
    export_client.storage.generate_presigned_url.assert_not_called()


def test_workflow_export_download_streams_for_self_hosted_s3(
    export_client: _ExportClient,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, STORAGE_TYPE=StorageType.S3, FILES_URL="")
    ready_export = _prepare_export(export_client)
    assert ready_export.storage_key is not None
    payload = export_client.files[ready_export.storage_key].encode("utf-8-sig")
    closed = False

    def chunks() -> Generator[bytes]:
        """Leave data unread so closing the response must release the open stream."""
        nonlocal closed
        try:
            yield payload[:16]
            yield payload[16:]
        finally:
            closed = True

    export_client.storage.load.return_value = chunks()

    issued = export_client.issue_download_url(ready_export.task_id)
    assert issued.status_code == 200
    assert issued.cache_control.no_store
    download_url = issued.get_json()["download_url"]
    assert download_url.startswith(f"/files/log-exports/workflow/{ready_export.task_id}?")
    assert ready_export.storage_key not in download_url
    export_client.storage.exists_for_read.assert_called_once_with(ready_export.storage_key)

    anonymous_client = export_client.client.application.test_client()
    with anonymous_client.get(download_url) as response:
        assert response.status_code == 200
        assert response.mimetype == "text/csv"
        assert (
            response.headers["Content-Disposition"] == f"attachment; filename=workflow-logs-{ready_export.task_id}.csv"
        )
        assert response.cache_control.no_store
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["Referrer-Policy"] == "no-referrer"
        assert next(iter(response.response)) == payload[:16]
        assert not closed

    assert closed
    export_client.storage.load.assert_called_once_with(ready_export.storage_key, stream=True)
    export_client.storage.save_from_path.assert_called_once()
    export_client.storage.generate_presigned_url.assert_not_called()
    assert not export_client.archive_storage.uploads
    assert not export_client.archive_storage.signing_requests


def test_workflow_export_download_requires_login_csrf_and_ready_task(export_client: _ExportClient) -> None:
    submitted = export_client.client.post(export_client.path, headers=export_client.headers, json={})
    assert submitted.status_code == 202
    task_id = submitted.get_json()["task_id"]

    assert export_client.issue_download_url(task_id, authenticated=False).status_code == 401
    assert export_client.issue_download_url(task_id, csrf=False).status_code == 401
    export_client.redis.get.assert_not_called()
    response = export_client.issue_download_url(task_id)
    assert (response.status_code, response.get_json()["code"]) == (409, "workflow_log_export_task_not_ready")
    assert not export_client.archive_storage.signing_requests
    export_client.storage.load.assert_not_called()


def test_workflow_export_download_reports_missing_file(
    export_client: _ExportClient,
    ready_export: WorkflowLogExportTask,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY, STORAGE_TYPE=StorageType.S3)
    export_client.storage.exists_for_read.return_value = False

    response = export_client.issue_download_url(ready_export.task_id)

    assert (response.status_code, response.get_json()["code"]) == (404, "workflow_log_export_file_not_found")
    export_client.storage.generate_presigned_url.assert_not_called()


def test_workflow_export_download_reports_missing_cloud_archive_file(
    export_client: _ExportClient,
    ready_export: WorkflowLogExportTask,
) -> None:
    assert ready_export.storage_key is not None
    export_client.archive_storage.files.pop(ready_export.storage_key, None)

    response = export_client.issue_download_url(ready_export.task_id)

    assert (response.status_code, response.get_json()["code"]) == (404, "workflow_log_export_file_not_found")
    assert export_client.archive_storage.exists_checks == [ready_export.storage_key]
    assert not export_client.archive_storage.signing_requests


def test_workflow_export_download_propagates_cloud_existence_check_failure(
    export_client: _ExportClient,
    ready_export: WorkflowLogExportTask,
) -> None:
    export_client.archive_storage.exists_error = NoCredentialsError()

    response = export_client.issue_download_url(ready_export.task_id)

    assert response.status_code == 500
    assert not export_client.archive_storage.signing_requests


def test_workflow_export_download_propagates_signing_failure(
    export_client: _ExportClient,
    ready_export: WorkflowLogExportTask,
) -> None:
    export_client.archive_storage.signing_error = NoCredentialsError()

    response = export_client.issue_download_url(ready_export.task_id)

    assert response.status_code == 500
    assert len(export_client.archive_storage.signing_requests) == 1
    export_client.storage.load.assert_not_called()
