"""Unit tests for workspace log-export result recovery across quota-disabled targets."""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from flask import Flask

from controllers.console.workspace import log_export_results
from domain.app_quota import ResourceKind
from enums.account import TenantAccountRole
from libs.datetime_utils import utc_now
from libs.login import AccountWithTenant
from machinery.context import RequestContext
from services.app.console_service import ConsoleDisabledResourceIdentity, ConsoleResourceQuotaDisabledError
from services.retention.log_export_task import LogExportKind, LogExportResult, LogExportResultPage, LogExportStatus
from tests.helpers.unit.model_factories import make_account


@dataclass
class _FakeResultIndex:
    page: LogExportResultPage
    reads: list[tuple[str, str, int]] = field(default_factory=list)
    dismissed: list[tuple[str, str, LogExportKind, str, str]] = field(default_factory=list)

    def list_page(self, *, tenant_id: str, requested_by: str, offset: int) -> LogExportResultPage:
        self.reads.append((tenant_id, requested_by, offset))
        return self.page

    def dismiss(self, *, tenant_id: str, requested_by: str, kind: LogExportKind, app_id: str, task_id: str) -> None:
        self.dismissed.append((tenant_id, requested_by, kind, app_id, task_id))


def _make_result(kind: LogExportKind, app_id: str) -> LogExportResult:
    return LogExportResult(
        kind=kind,
        app_id=app_id,
        task_id=str(uuid4()),
        status=LogExportStatus.READY,
        expires_at=utc_now() + timedelta(days=7),
        start=datetime(2026, 1, 1, tzinfo=UTC),
        end=datetime(2026, 1, 2, tzinfo=UTC),
    )


def _setup_owner_context(monkeypatch: pytest.MonkeyPatch, *, tenant_id: str, account_id: str) -> RequestContext:
    account = make_account(name="Owner", email="owner@example.com", role=TenantAccountRole.OWNER)
    account.id = account_id
    monkeypatch.setattr(
        log_export_results,
        "current_account_with_tenant",
        lambda: AccountWithTenant(account=account, tenant_id=tenant_id),
    )
    monkeypatch.setattr(log_export_results, "_has_paid_access", lambda _context: True)
    return RequestContext("test-request", None, account_id, tenant_id)


def test_list_skips_quota_disabled_apps_and_agents_while_returning_active_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = str(uuid4())
    account_id = str(uuid4())
    context = _setup_owner_context(monkeypatch, tenant_id=tenant_id, account_id=account_id)

    active_workflow_id = str(uuid4())
    disabled_workflow_id = str(uuid4())
    disabled_chat_id = str(uuid4())
    disabled_agent_id = str(uuid4())
    active_agent_id = str(uuid4())

    results_page = LogExportResultPage(
        results=(
            _make_result(LogExportKind.WORKFLOW, disabled_workflow_id),
            _make_result(LogExportKind.CONVERSATION, disabled_chat_id),
            _make_result(LogExportKind.AGENT, disabled_agent_id),
            _make_result(LogExportKind.WORKFLOW, active_workflow_id),
            _make_result(LogExportKind.AGENT, active_agent_id),
        ),
        has_active=True,
        next_offset=None,
    )
    index = _FakeResultIndex(page=results_page)
    monkeypatch.setattr(
        log_export_results,
        "application_services",
        lambda: SimpleNamespace(log_export_results=index),
    )

    def fake_target_name(_context: RequestContext, kind: LogExportKind, app_id: UUID) -> str:
        target_id = str(app_id)
        if target_id == active_workflow_id and kind is LogExportKind.WORKFLOW:
            return "Active Workflow"
        if target_id == active_agent_id and kind is LogExportKind.AGENT:
            return "Active Agent"
        if target_id == disabled_agent_id and kind is LogExportKind.AGENT:
            raise ConsoleResourceQuotaDisabledError(
                ResourceKind.ROSTER_AGENT,
                resource=ConsoleDisabledResourceIdentity(id=target_id, name="Disabled Agent"),
            )
        raise ConsoleResourceQuotaDisabledError(
            ResourceKind.APP,
            resource=ConsoleDisabledResourceIdentity(id=target_id, name="Disabled App"),
        )

    monkeypatch.setattr(log_export_results, "_target_name", fake_target_name)

    app = Flask(__name__)
    with app.test_request_context(
        f"/workspaces/current/log-exports/results?workspace_id={tenant_id}&account_id={account_id}"
    ):
        payload, status, headers = inspect.unwrap(log_export_results.LogExportResultsApi.get)(
            log_export_results.LogExportResultsApi(), context
        )

    assert status == HTTPStatus.OK
    assert headers == {"Cache-Control": "no-store"}
    assert index.reads == [(tenant_id, account_id, 0)]
    assert payload["has_active"] is True
    assert [(item["kind"], item["app_id"], item["app_name"]) for item in payload["results"]] == [
        ("workflow", active_workflow_id, "Active Workflow"),
        ("agent", active_agent_id, "Active Agent"),
    ]


@pytest.mark.parametrize(
    ("export_kind", "resource_kind"),
    [
        (LogExportKind.WORKFLOW, ResourceKind.APP),
        (LogExportKind.CONVERSATION, ResourceKind.APP),
        (LogExportKind.AGENT, ResourceKind.ROSTER_AGENT),
    ],
)
@pytest.mark.parametrize("action", ["delete", "post"])
def test_direct_result_actions_still_reject_quota_disabled_targets(
    monkeypatch: pytest.MonkeyPatch,
    export_kind: LogExportKind,
    resource_kind: ResourceKind,
    action: str,
) -> None:
    tenant_id = str(uuid4())
    account_id = str(uuid4())
    target_id = uuid4()
    task_id = uuid4()
    context = _setup_owner_context(monkeypatch, tenant_id=tenant_id, account_id=account_id)

    def raise_disabled(_context: RequestContext, _kind: LogExportKind, _app_id: UUID) -> str:
        raise ConsoleResourceQuotaDisabledError(
            resource_kind,
            resource=ConsoleDisabledResourceIdentity(id=str(target_id), name="Disabled Target"),
        )

    monkeypatch.setattr(log_export_results, "_target_name", raise_disabled)

    resource = log_export_results.LogExportResultApi()
    handler = inspect.unwrap(getattr(log_export_results.LogExportResultApi, action))
    app = Flask(__name__)
    with app.test_request_context(
        f"/workspaces/current/log-exports/results/{export_kind.value}/{target_id}/{task_id}"
        f"?workspace_id={tenant_id}&account_id={account_id}"
    ):
        with pytest.raises(ConsoleResourceQuotaDisabledError):
            handler(resource, context, export_kind.value, target_id, task_id)
