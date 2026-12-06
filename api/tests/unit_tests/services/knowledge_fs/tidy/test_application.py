"""Tidy use cases: each asks for exactly its own operation, as the caller, and forwards under that grant."""

from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from machinery.context import RequestContext
from services.knowledge_fs.errors import KnowledgeFSAccessDeniedError
from services.knowledge_fs.operations import KnowledgeFSOperation, KnowledgeFSProductPermission
from services.knowledge_fs.space_access.contracts import SpaceGrant
from services.knowledge_fs.tidy.application import TidyService
from services.knowledge_fs.tidy.contracts import (
    TidyAction,
    TidyActionName,
    TidyDocumentProgress,
    TidyEvidence,
    TidyFinding,
    TidyFindingFilter,
    TidyFindingKind,
    TidyFindingPage,
    TidyFindingStatus,
    TidyRetryResult,
    TidyScanFilter,
    TidyScanPage,
    TidyScanState,
    TidySettings,
    TidySettingsChange,
    TidySummary,
)

CONTEXT = RequestContext(request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="ws-1")
SPACE = "space-1"
SETTINGS = TidySettings(enabled=True, conflicts=False, revision=3, last_error=None, updated_at="2026-11-01")
SUMMARY = TidySummary(
    findings=(),
    documents=TidyDocumentProgress(pending=0, scanning=0, complete=1, failed=0),
    model_calls=0,
    current=None,
)
EVIDENCE = TidyEvidence(document_id="doc-1", revision=1, title="A", chunk_id="c", start=0, end=1, text="x")
FINDING = TidyFinding(
    id="f" * 64,
    kind=TidyFindingKind.DUPLICATE,
    left=EVIDENCE,
    right=EVIDENCE,
    reason="same",
    similarity=1.0,
    status=TidyFindingStatus.DISMISSED,
    revision=2,
    action_id="action-1",
    created_at="2026-11-01",
    stale=False,
)
FINDINGS = TidyFindingPage(items=(FINDING,), next_cursor=None)
SCANS = TidyScanPage(items=(), next_cursor=None)
RETRY = TidyRetryResult(resumed=2)


@dataclass
class RecordingSpaceAccess:
    refusal: Exception | None = None
    asked: list[dict[str, object]] = field(default_factory=list)

    def authorize(
        self,
        *,
        workspace_id: str,
        account_id: str,
        control_space_id: str,
        operation: KnowledgeFSOperation,
        resource_id: str | None = None,
    ) -> SpaceGrant:
        self.asked.append(
            {
                "workspace_id": workspace_id,
                "account_id": account_id,
                "control_space_id": control_space_id,
                "operation": operation,
                "resource_id": resource_id,
            }
        )
        if self.refusal is not None:
            raise self.refusal
        return SpaceGrant(
            operation=operation,
            workspace_id=workspace_id,
            knowledge_space_id="ks-1",
            knowledge_space_revision=1,
            capability_token="token",
            trace_id="trace-1",
            expires_at=datetime(2030, 1, 1, tzinfo=UTC),
        )


@dataclass
class RecordingTidyGateway:
    calls: list[tuple[str, KnowledgeFSOperation, tuple[object, ...]]] = field(default_factory=list)

    def get_settings(self, *, grant: SpaceGrant) -> TidySettings:
        self.calls.append(("get_settings", grant.operation, ()))
        return SETTINGS

    def update_settings(self, *, grant: SpaceGrant, change: TidySettingsChange) -> TidySettings:
        self.calls.append(("update_settings", grant.operation, (change,)))
        return SETTINGS

    def get_summary(self, *, grant: SpaceGrant) -> TidySummary:
        self.calls.append(("get_summary", grant.operation, ()))
        return SUMMARY

    def list_findings(self, *, grant: SpaceGrant, filters: TidyFindingFilter) -> TidyFindingPage:
        self.calls.append(("list_findings", grant.operation, (filters,)))
        return FINDINGS

    def list_scans(self, *, grant: SpaceGrant, filters: TidyScanFilter) -> TidyScanPage:
        self.calls.append(("list_scans", grant.operation, (filters,)))
        return SCANS

    def act_on_finding(self, *, grant: SpaceGrant, finding_id: str, action: TidyAction) -> TidyFinding:
        self.calls.append(("act_on_finding", grant.operation, (finding_id, action)))
        return FINDING

    def retry_scans(self, *, grant: SpaceGrant) -> TidyRetryResult:
        self.calls.append(("retry_scans", grant.operation, ()))
        return RETRY


CHANGE = TidySettingsChange(enabled=True, conflicts=False, expected_revision=3, acknowledge_token_usage=False)
FINDING_FILTER = TidyFindingFilter(status=TidyFindingStatus.OPEN)
SCAN_FILTER = TidyScanFilter(state=TidyScanState.FAILED)
ACTION = TidyAction(expected_revision=1, action=TidyActionName.DISMISS)


def test_each_use_case_runs_under_a_grant_for_its_own_operation_and_returns_the_gateway_result() -> None:
    access, gateway = RecordingSpaceAccess(), RecordingTidyGateway()
    service = TidyService(space_access=access, gateway=gateway)

    assert service.get_settings(context=CONTEXT, control_space_id=SPACE) is SETTINGS
    assert service.update_settings(context=CONTEXT, control_space_id=SPACE, change=CHANGE) is SETTINGS
    assert service.get_summary(context=CONTEXT, control_space_id=SPACE) is SUMMARY
    assert service.list_findings(context=CONTEXT, control_space_id=SPACE, filters=FINDING_FILTER) is FINDINGS
    assert service.list_scans(context=CONTEXT, control_space_id=SPACE, filters=SCAN_FILTER) is SCANS
    assert (
        service.act_on_finding(context=CONTEXT, control_space_id=SPACE, finding_id="f" * 64, action=ACTION) is FINDING
    )
    assert service.retry_scans(context=CONTEXT, control_space_id=SPACE) is RETRY

    assert gateway.calls == [
        ("get_settings", KnowledgeFSOperation.GET_TIDY_SETTINGS, ()),
        ("update_settings", KnowledgeFSOperation.UPDATE_TIDY_SETTINGS, (CHANGE,)),
        ("get_summary", KnowledgeFSOperation.GET_TIDY_SUMMARY, ()),
        ("list_findings", KnowledgeFSOperation.LIST_TIDY_FINDINGS, (FINDING_FILTER,)),
        ("list_scans", KnowledgeFSOperation.LIST_TIDY_SCANS, (SCAN_FILTER,)),
        ("act_on_finding", KnowledgeFSOperation.ACT_ON_TIDY_FINDING, ("f" * 64, ACTION)),
        ("retry_scans", KnowledgeFSOperation.RETRY_TIDY_SCANS, ()),
    ]
    assert access.asked == [
        {
            "workspace_id": "ws-1",
            "account_id": "account-1",
            "control_space_id": SPACE,
            "operation": operation,
            "resource_id": None,
        }
        for _, operation, _ in gateway.calls
    ]


def test_a_refused_grant_stops_the_use_case_before_anything_is_forwarded() -> None:
    access, gateway = RecordingSpaceAccess(refusal=KnowledgeFSAccessDeniedError("no")), RecordingTidyGateway()
    service = TidyService(space_access=access, gateway=gateway)

    with pytest.raises(KnowledgeFSAccessDeniedError):
        service.retry_scans(context=CONTEXT, control_space_id=SPACE)

    assert gateway.calls == []


@pytest.mark.parametrize(
    "operation",
    [
        KnowledgeFSOperation.UPDATE_TIDY_SETTINGS,
        KnowledgeFSOperation.RETRY_TIDY_SCANS,
        KnowledgeFSOperation.ACT_ON_TIDY_FINDING,
    ],
)
def test_tidy_mutations_require_space_edit_permission(operation: KnowledgeFSOperation) -> None:
    assert operation.spec.permission == KnowledgeFSProductPermission.EDIT


@pytest.mark.parametrize(
    "operation",
    [
        KnowledgeFSOperation.GET_TIDY_SETTINGS,
        KnowledgeFSOperation.GET_TIDY_SUMMARY,
        KnowledgeFSOperation.LIST_TIDY_SCANS,
        KnowledgeFSOperation.LIST_TIDY_FINDINGS,
    ],
)
def test_tidy_evidence_requires_space_read_permission(operation: KnowledgeFSOperation) -> None:
    assert operation.spec.permission == KnowledgeFSProductPermission.READ
