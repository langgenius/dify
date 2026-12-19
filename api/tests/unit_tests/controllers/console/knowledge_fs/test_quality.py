"""Console routes of Quality, checked against the behaviour recorded before the capability rewrite.

``fixtures/quality_console_baseline.json`` holds, for every case of ``quality_cases``, the status
and body the routes answered with and what they asked the capability issuer, the remote service
and the query-image previews for. It was recorded on the commit this slice started from, so a
difference here is a behaviour change.
"""

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient

from controllers.console import flask_admission, wraps
from controllers.console.knowledge_fs import quality, request_checks
from enums import DeploymentEdition
from enums.knowledge_fs import KnowledgeFSRetrievalMode
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, TenantAccountRole
from services.knowledge_fs.feature_service import KnowledgeFSFeatures
from services.knowledge_fs.quality.adapters import RemoteQualityGateway
from services.knowledge_fs.quality.application import QualityService
from services.knowledge_fs.quality.contracts import (
    BadCaseChange,
    BadCaseReport,
    EvidenceNodeLookup,
    EvidenceTextLookup,
    GoldenQuestionDraft,
    GoldenQuestionEdit,
    GoldenQuestionImport,
    GoldenQuestionImportRow,
    KnowledgeFSBadCaseStatus,
    KnowledgeFSGoldenQuestionMatchPolicy,
    QualityReplayRequest,
)
from services.knowledge_fs.query_image_previews.contracts import QueryImagePreview
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from tests.helpers.unit.knowledge_fs_console import (
    ACCOUNT_ID,
    WORKSPACE_ID,
    ConsoleCase,
    RecordingCapabilityIssuer,
    RecordingRemote,
    run_console_case,
)
from tests.unit_tests.controllers.console.knowledge_fs.quality_cases import (
    BAD_CASE_CREATE,
    BAD_CASE_UPDATE,
    BAD_CASE_UPDATE_MINIMAL,
    CASES,
    IMPORT_BODY,
    PREVIEWS,
    QUESTION_BODY,
    QUESTION_BODY_MINIMAL,
    REPLAY_ALL_ACTIVE,
    REPLAY_BY_IDS,
)

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "quality_console_baseline.json").read_text()
)
SPACE_ROUTE = "/knowledge-fs/spaces/<string:control_space_id>"


@dataclass
class RecordingQueryImagePreviews:
    """Previews of the files in ``quality_cases.PREVIEWS``; records what was asked for."""

    requests: list[dict[str, object]] = field(default_factory=list)

    def load(
        self, *, workspace_id: str, account_id: str, upload_file_ids: Sequence[str]
    ) -> Mapping[str, QueryImagePreview]:
        self.requests.append(
            {"workspace_id": workspace_id, "account_id": account_id, "upload_file_ids": list(upload_file_ids)}
        )
        return {
            upload_file_id: QueryImagePreview(**PREVIEWS[upload_file_id])  # type: ignore[arg-type]
            for upload_file_id in upload_file_ids
            if upload_file_id in PREVIEWS
        }


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    quality: QualityService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class QualityConsole:
    client: FlaskClient
    issuer: RecordingCapabilityIssuer
    remote: RecordingRemote
    previews: RecordingQueryImagePreviews
    prepare: Callable[[ConsoleCase], None]


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> QualityConsole:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, LOGIN_DISABLED=True, RBAC_ENABLED=False)
    account = Account(name="Owner", email="owner@example.com", status=AccountStatus.ACTIVE)
    account.id = ACCOUNT_ID
    account.role = TenantAccountRole.OWNER

    def current_account() -> AccountWithTenant:
        return AccountWithTenant(account, WORKSPACE_ID)

    monkeypatch.setattr(flask_admission, "current_account_with_tenant", current_account)
    monkeypatch.setattr(wraps, "current_account_with_tenant", current_account)
    issuer, remote, previews = RecordingCapabilityIssuer(), RecordingRemote(), RecordingQueryImagePreviews()
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            quality=QualityService(
                space_access=CapabilitySpaceAccess(load_issuer=lambda: issuer),
                gateway=RemoteQualityGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)),
                query_image_previews=previews,
            )
        )
    )
    monkeypatch.setattr(quality, "application_services", lambda: services)
    state = {"enabled": True, "rate_limited": False}
    monkeypatch.setattr(
        request_checks,
        "get_knowledge_fs_features",
        lambda: KnowledgeFSFeatures(enabled=state["enabled"], upload_enabled=state["enabled"], agent_enabled=False),
    )

    def rate_limit() -> None:
        if state["rate_limited"]:
            wraps.abort(403, "Sorry, you have reached the knowledge base request rate limit of your subscription.")

    monkeypatch.setattr(wraps, "check_knowledge_rate_limit", rate_limit)
    app = Flask(__name__)
    app.config["RESTX_ERROR_404_HELP"] = False
    blueprint = Blueprint("console", __name__, url_prefix="/console/api")
    api = ExternalApi(blueprint)
    for resource, path in (
        (quality.KnowledgeFSSpaceTracesApi, "/traces"),
        (quality.KnowledgeFSSpaceTraceApi, "/traces/<string:trace_id>"),
        (quality.KnowledgeFSSpaceTraceEvidenceApi, "/traces/<string:trace_id>/evidence"),
        (quality.KnowledgeFSSpaceTraceConflictsApi, "/traces/<string:trace_id>/conflicts"),
        (quality.KnowledgeFSSpaceTraceMissingApi, "/traces/<string:trace_id>/missing"),
        (quality.KnowledgeFSSpaceGoldenQuestionsApi, "/golden-questions"),
        (quality.KnowledgeFSSpaceGoldenQuestionEvidenceMatchesApi, "/golden-questions/evidence-matches"),
        (quality.KnowledgeFSSpaceGoldenQuestionBulkImportApi, "/golden-questions/bulk-import"),
        (quality.KnowledgeFSSpaceGoldenQuestionApi, "/golden-questions/<string:question_id>"),
        (quality.KnowledgeFSSpaceBadCasesApi, "/quality/bad-cases"),
        (quality.KnowledgeFSSpaceBadCaseApi, "/quality/bad-cases/<string:bad_case_id>"),
        (
            quality.KnowledgeFSSpaceBadCaseTraceReferenceApi,
            "/quality/bad-cases/<string:bad_case_id>/trace-reference",
        ),
        (quality.KnowledgeFSSpaceQualityReplayApi, "/quality/replay-runs"),
        (quality.KnowledgeFSSpaceQualityReplayDetailApi, "/quality/replay-runs/<string:run_id>"),
    ):
        api.add_resource(resource, SPACE_ROUTE + path)
    app.register_blueprint(blueprint)

    def prepare(case: ConsoleCase) -> None:
        state["enabled"], state["rate_limited"] = case.enabled, case.rate_limited

    return QualityConsole(client=app.test_client(), issuer=issuer, remote=remote, previews=previews, prepare=prepare)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: QualityConsole, name: str) -> None:
    case = CASES[name]
    console.prepare(case)

    result = run_console_case(
        console.client, console.issuer, console.remote, case, preview_requests=console.previews.requests
    )

    assert result == BASELINE[name]


def test_golden_question_payload_becomes_a_draft_or_an_edit_of_the_named_fields() -> None:
    full = quality.KnowledgeFSGoldenQuestionPayload.model_validate(QUESTION_BODY)
    minimal = quality.KnowledgeFSGoldenQuestionPayload.model_validate(QUESTION_BODY_MINIMAL)

    assert full.to_draft() == GoldenQuestionDraft(
        question="What is the refund policy?",
        annotation="Check the policy page",
        evidence_text="Refunds within 30 days",
        expected_evidence_ids=("node-1", "node-2"),
        match_policy=KnowledgeFSGoldenQuestionMatchPolicy.ANY,
        source_bad_case_id="bad-case-1",
        tags=("billing",),
    )
    assert minimal.to_draft() == GoldenQuestionDraft(
        question="Only a question",
        annotation="",
        evidence_text="",
        expected_evidence_ids=(),
        match_policy=KnowledgeFSGoldenQuestionMatchPolicy.ALL,
        source_bad_case_id=None,
        tags=(),
    )
    assert minimal.to_edit() == GoldenQuestionEdit(
        question="Only a question",
        annotation="",
        tags=(),
        source_bad_case_id=None,
        evidence_text=None,
        match_policy=None,
        expected_evidence_ids=None,
    )
    assert full.to_edit() == GoldenQuestionEdit(
        question="What is the refund policy?",
        annotation="Check the policy page",
        tags=("billing",),
        source_bad_case_id="bad-case-1",
        evidence_text="Refunds within 30 days",
        match_policy=KnowledgeFSGoldenQuestionMatchPolicy.ANY,
        expected_evidence_ids=("node-1", "node-2"),
    )


def test_evidence_payload_becomes_the_lookup_it_names() -> None:
    by_text = quality.KnowledgeFSGoldenQuestionEvidenceMatchPayload.model_validate({"evidence": " e "})
    by_nodes = quality.KnowledgeFSGoldenQuestionEvidenceMatchPayload.model_validate(
        {"node_ids": ["n", " n "], "top_k": 2, "minimum_similarity": 0}
    )

    assert by_text.to_lookup() == EvidenceTextLookup(evidence="e", minimum_similarity=0.7, top_k=5)
    assert by_nodes.to_lookup() == EvidenceNodeLookup(node_ids=("n",), minimum_similarity=0.0, top_k=2)


def test_remaining_payloads_become_the_commands_the_use_cases_take() -> None:
    rows = quality.KnowledgeFSGoldenQuestionBulkImportPayload.model_validate(IMPORT_BODY).to_import()
    report = quality.KnowledgeFSBadCaseCreatePayload.model_validate(BAD_CASE_CREATE).to_report()
    change = quality.KnowledgeFSBadCaseUpdatePayload.model_validate(BAD_CASE_UPDATE).to_change()
    minimal_change = quality.KnowledgeFSBadCaseUpdatePayload.model_validate(BAD_CASE_UPDATE_MINIMAL).to_change()
    by_ids = quality.KnowledgeFSQualityReplayPayload.model_validate(REPLAY_BY_IDS).to_request()
    all_active = quality.KnowledgeFSQualityReplayPayload.model_validate(REPLAY_ALL_ACTIVE).to_request()

    assert rows == GoldenQuestionImport(
        match_policy=KnowledgeFSGoldenQuestionMatchPolicy.ANY,
        minimum_similarity=1.0,
        rows=(
            GoldenQuestionImportRow(evidence="Refunds within 30 days", question="Refund policy?", tags=("a",)),
            GoldenQuestionImportRow(evidence="e", question="q", tags=()),
        ),
    )
    assert report == BadCaseReport(reason="Wrong passage", tags=("a",), trace_id="trace-9")
    assert change == BadCaseChange(
        expected_revision=2,
        reason="Fixed by reindex",
        replay_run_id="run-1",
        status=KnowledgeFSBadCaseStatus.FIXED,
        tags=(" kept as sent ", ""),
    )
    assert minimal_change == BadCaseChange(
        expected_revision=1, reason=None, replay_run_id=None, status=KnowledgeFSBadCaseStatus.DISMISSED, tags=None
    )
    assert by_ids == QualityReplayRequest(
        golden_question_ids=("question-1", "question-2"), mode=KnowledgeFSRetrievalMode.FAST
    )
    assert all_active == QualityReplayRequest(golden_question_ids=None, mode=None)
