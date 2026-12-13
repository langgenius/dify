"""Console routes of Tidy, checked against the behaviour recorded before the capability rewrite.

``fixtures/tidy_console_baseline.json`` holds, for every case below, the status and body the routes
answered with and what they asked the capability issuer and the remote service for. It was recorded
on the commit this slice started from, so a difference here is a behaviour change.
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from pydantic import JsonValue, ValidationError

from controllers.console import flask_admission, wraps
from controllers.console.knowledge_fs import request_checks, tidy
from enums import DeploymentEdition
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, TenantAccountRole
from services.knowledge_fs.errors import (
    KnowledgeFSFailure,
    KnowledgeFSOperationUnavailableError,
    KnowledgeFSProductRemoteError,
    KnowledgeFSProductRequestRejectedError,
    KnowledgeFSProductResourceNotFoundError,
)
from services.knowledge_fs.feature_service import KnowledgeFSFeatures
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.retrieval_contracts import KnowledgeFSPublicFailureResponse
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from services.knowledge_fs.tidy.adapters import RemoteTidyGateway
from services.knowledge_fs.tidy.application import TidyService
from services.knowledge_fs.tidy.contracts import (
    TidyAction,
    TidyActionName,
    TidyFindingFilter,
    TidyFindingKind,
    TidyFindingStatus,
    TidyFurtherAction,
    TidyFurtherActionName,
    TidyScanFilter,
    TidyScanState,
    TidySettingsChange,
    TidySettingsError,
)
from services.knowledge_fs_capability import KnowledgeFSCapabilityConfigurationError
from tests.helpers.unit.knowledge_fs_console import (
    ACCOUNT_ID,
    WORKSPACE_ID,
    RecordingCapabilityIssuer,
    RecordingRemote,
)

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "tidy_console_baseline.json").read_text()
)


SPACE = "11111111-1111-1111-1111-111111111111"
FINDING = "f" * 64
CURSOR = "a" * 64
SCAN_CURSOR = "0193a5b0-7c1e-7d3a-8f4e-2b6c9d1e0f3a"
BASE = f"/console/api/knowledge-fs/spaces/{SPACE}/tidy"

EVIDENCE: dict[str, JsonValue] = {
    "documentId": "doc-1",
    "revision": 3,
    "title": "A",
    "chunkId": "c1",
    "start": 0,
    "end": 9,
    "text": "same text",
    "ignored": 1,
}
FINDING_REPLY: dict[str, JsonValue] = {
    "id": FINDING,
    "kind": "conflict",
    "left": EVIDENCE,
    "right": {**EVIDENCE, "documentId": "doc-2", "title": "B"},
    "reason": "they disagree",
    "similarity": None,
    "status": "open",
    "revision": 2,
    "actionId": None,
    "createdAt": "2026-01-01T00:00:00Z",
}
SETTINGS_REPLY: dict[str, JsonValue] = {
    "enabled": True,
    "conflicts": False,
    "revision": 4,
    "lastError": "model_unavailable",
    "updatedAt": "2026-01-02T00:00:00Z",
    "extra": "dropped",
}

# name -> (method, path, json body or None, remote reply)
SUCCESS: dict[str, tuple[str, str, JsonValue, JsonValue]] = {
    "get_settings": ("GET", f"{BASE}/settings", None, SETTINGS_REPLY),
    "get_settings_no_error": ("GET", f"{BASE}/settings", None, {**SETTINGS_REPLY, "lastError": None}),
    "patch_settings": (
        "PATCH",
        f"{BASE}/settings",
        {"enabled": True, "conflicts": True, "expectedRevision": 4, "acknowledgeTokenUsage": True},
        SETTINGS_REPLY,
    ),
    "patch_settings_off": ("PATCH", f"{BASE}/settings", {"enabled": False, "expectedRevision": 0}, SETTINGS_REPLY),
    "summary": (
        "GET",
        f"{BASE}/summary",
        None,
        {
            "findings": [{"status": "open", "kind": "duplicate", "count": 2}],
            "documents": {"pending": 1, "scanning": 1, "complete": 5, "failed": 0},
            "modelCalls": 12,
            "current": {"documentId": "doc-1", "title": "A", "passagesDone": 3, "passagesTotal": 10},
        },
    ),
    "summary_idle": (
        "GET",
        f"{BASE}/summary",
        None,
        {"findings": [], "documents": {"pending": 0, "scanning": 0, "complete": 0, "failed": 0}, "modelCalls": 0},
    ),
    "findings": (
        "GET",
        f"{BASE}/findings?status=open&kind=conflict&cursor={CURSOR}",
        None,
        {
            "items": [
                FINDING_REPLY,
                {**FINDING_REPLY, "similarity": 0.93, "actionId": "act-1", "stale": True, "kind": "similar"},
            ],
            "nextCursor": CURSOR,
            "documents": {
                "doc-1": {
                    "title": "A",
                    "mimeType": "text/plain",
                    "sizeBytes": 10,
                    "publishedAt": "2026-01-01T00:00:00Z",
                    "enabled": True,
                }
            },
        },
    ),
    "findings_plain": ("GET", f"{BASE}/findings", None, {"items": [], "nextCursor": None}),
    "scans": (
        "GET",
        f"{BASE}/scans?state=failed&cursor={SCAN_CURSOR}",
        None,
        {
            "items": [
                {"documentId": "doc-1", "title": "A", "state": "failed", "windows": 2, "modelCalls": 1, "error": "boom"}
            ],
            "nextCursor": None,
        },
    ),
    "scans_plain": (
        "GET",
        f"{BASE}/scans",
        None,
        {
            "items": [
                {"documentId": "d", "title": "t", "state": "complete", "windows": 0, "modelCalls": 0, "error": None}
            ],
            "nextCursor": SCAN_CURSOR,
        },
    ),
    "act_dismiss": (
        "POST",
        f"{BASE}/findings/{FINDING}/actions",
        {"expectedRevision": 2, "action": "dismiss"},
        FINDING_REPLY,
    ),
    "act_adopt": (
        "POST",
        f"{BASE}/findings/{FINDING}/actions",
        {"expectedRevision": 2, "action": "adopt", "documentId": "doc-1", "replacement": "new words"},
        FINDING_REPLY,
    ),
    "act_disable_with_also": (
        "POST",
        f"{BASE}/findings/{FINDING}/actions",
        {
            "expectedRevision": 2,
            "action": "disable_document",
            "documentId": "doc-2",
            "also": [
                {"findingId": "b" * 64, "expectedRevision": 1, "action": "disable_document", "documentId": "doc-3"},
                {"findingId": "c" * 64, "expectedRevision": 5, "action": "review"},
            ],
        },
        FINDING_REPLY,
    ),
    "retry": ("POST", f"{BASE}/retry", None, {"resumed": 3}),
}

# name -> (method, path, json body)
INVALID_INPUT: dict[str, tuple[str, str, JsonValue]] = {
    "findings_unknown_key": ("GET", f"{BASE}/findings?nope=1", None),
    "findings_bad_cursor": ("GET", f"{BASE}/findings?cursor=zz", None),
    "findings_bad_status": ("GET", f"{BASE}/findings?status=nope", None),
    "scans_bad_cursor": ("GET", f"{BASE}/scans?cursor=abc", None),
    "scans_unknown_key": ("GET", f"{BASE}/scans?kind=similar", None),
    "patch_missing_ack": ("PATCH", f"{BASE}/settings", {"enabled": True, "expectedRevision": 1}),
    "patch_empty": ("PATCH", f"{BASE}/settings", None),
    "patch_extra_key": ("PATCH", f"{BASE}/settings", {"enabled": False, "expectedRevision": 1, "x": 1}),
    "act_no_document": (
        "POST",
        f"{BASE}/findings/{FINDING}/actions",
        {"expectedRevision": 2, "action": "disable_document"},
    ),
    "act_replacement_without_adopt": (
        "POST",
        f"{BASE}/findings/{FINDING}/actions",
        {"expectedRevision": 2, "action": "dismiss", "replacement": "x"},
    ),
    "act_undo_with_also": (
        "POST",
        f"{BASE}/findings/{FINDING}/actions",
        {
            "expectedRevision": 2,
            "action": "undo",
            "also": [{"findingId": "b" * 64, "expectedRevision": 1, "action": "review"}],
        },
    ),
    "act_bad_revision": ("POST", f"{BASE}/findings/{FINDING}/actions", {"expectedRevision": 0, "action": "dismiss"}),
}

# Remote replies Dify cannot parse.
BAD_REPLY: dict[str, tuple[str, str, JsonValue, JsonValue]] = {
    "settings_missing_field": ("GET", f"{BASE}/settings", None, {"enabled": True}),
    "settings_not_object": ("GET", f"{BASE}/settings", None, ["x"]),
    "findings_bad_kind": (
        "GET",
        f"{BASE}/findings",
        None,
        {"items": [{**FINDING_REPLY, "kind": "other"}], "nextCursor": None},
    ),
    "retry_null": ("POST", f"{BASE}/retry", None, None),
}

FAILURE: dict[str, JsonValue] = {
    "code": "KNOWLEDGE_SPACE_SETTINGS_REVISION_CONFLICT",
    "category": "conflict",
    "message": "Knowledge space settings have changed.",
    "retryPolicy": "manual",
}
REJECTED_STATUSES = (400, 403, 409, 413, 422, 429, 503, 504)
# Every route, for failures that do not depend on the route.
ROUTES: dict[str, tuple[str, str, JsonValue]] = {
    "get_settings": ("GET", f"{BASE}/settings", None),
    "patch_settings": ("PATCH", f"{BASE}/settings", {"enabled": False, "expectedRevision": 1}),
    "summary": ("GET", f"{BASE}/summary", None),
    "findings": ("GET", f"{BASE}/findings", None),
    "scans": ("GET", f"{BASE}/scans", None),
    "act": ("POST", f"{BASE}/findings/{FINDING}/actions", {"expectedRevision": 2, "action": "dismiss"}),
    "retry": ("POST", f"{BASE}/retry", None),
}


def _failure() -> KnowledgeFSFailure:
    return KnowledgeFSPublicFailureResponse.model_validate(FAILURE).as_failure()


def _rejected(status: int, *, with_failure: bool) -> Callable[[], Exception]:
    return lambda: KnowledgeFSProductRequestRejectedError(
        status_code=status,  # type: ignore[arg-type]
        failure=_failure() if with_failure else None,
    )


ISSUER_ERRORS: dict[str, Callable[[], Exception]] = {
    "space_not_found": lambda: KnowledgeFSProductNotFoundError("missing"),
    "permission": lambda: PermissionError("KnowledgeFS operation is not allowed"),
    "unavailable": lambda: KnowledgeFSOperationUnavailableError("KnowledgeFS control-space is not registered"),
    "capability_config": lambda: KnowledgeFSCapabilityConfigurationError("no key"),
    "rejected_403": _rejected(403, with_failure=False),
}
REMOTE_ERRORS: dict[str, Callable[[], Exception]] = {
    "remote_error": lambda: KnowledgeFSProductRemoteError("down"),
    "remote_error_failure": lambda: KnowledgeFSProductRemoteError("down", failure=_failure()),
    "resource_not_found": lambda: KnowledgeFSProductResourceNotFoundError("gone"),
    "resource_not_found_failure": lambda: KnowledgeFSProductResourceNotFoundError("gone", failure=_failure()),
    "unavailable": lambda: KnowledgeFSOperationUnavailableError("KnowledgeFS product remote is not configured"),
    **{f"rejected_{status}": _rejected(status, with_failure=False) for status in REJECTED_STATUSES},
    **{f"rejected_{status}_failure": _rejected(status, with_failure=True) for status in REJECTED_STATUSES},
}


@dataclass(frozen=True)
class Case:
    method: str
    path: str
    body: JsonValue = None
    reply: JsonValue = None
    issuer_error: Callable[[], Exception] | None = None
    remote_error: Callable[[], Exception] | None = None
    enabled: bool = True


def _cases() -> Iterator[tuple[str, Case]]:
    for name, (method, path, body, reply) in SUCCESS.items():
        yield f"success/{name}", Case(method, path, body, reply)
    for name, (method, path, body) in INVALID_INPUT.items():
        yield f"invalid_input/{name}", Case(method, path, body, {})
    for name, (method, path, body, reply) in BAD_REPLY.items():
        yield f"bad_reply/{name}", Case(method, path, body, reply)
    for route, (method, path, body) in ROUTES.items():
        for name, issuer_error in ISSUER_ERRORS.items():
            yield f"issuer_error/{route}/{name}", Case(method, path, body, issuer_error=issuer_error)
        for name, remote_error in REMOTE_ERRORS.items():
            yield f"remote_error/{route}/{name}", Case(method, path, body, remote_error=remote_error)
        yield f"feature_off/{route}", Case(method, path, body, {}, enabled=False)
    method, path, body = INVALID_INPUT["findings_unknown_key"]
    yield "feature_off/invalid_input", Case(method, path, body, {}, enabled=False)


CASES = dict(_cases())


@dataclass(frozen=True)
class TidyConsole:
    client: FlaskClient
    issuer: RecordingCapabilityIssuer
    remote: RecordingRemote
    set_enabled: Callable[[bool], None]


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    tidy: TidyService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> TidyConsole:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, LOGIN_DISABLED=True, RBAC_ENABLED=False)
    account = Account(name="Owner", email="owner@example.com", status=AccountStatus.ACTIVE)
    account.id = ACCOUNT_ID
    account.role = TenantAccountRole.OWNER

    def current_account() -> AccountWithTenant:
        return AccountWithTenant(account, WORKSPACE_ID)

    monkeypatch.setattr(flask_admission, "current_account_with_tenant", current_account)
    monkeypatch.setattr(wraps, "current_account_with_tenant", current_account)
    issuer, remote = RecordingCapabilityIssuer(), RecordingRemote()
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            tidy=TidyService(
                space_access=CapabilitySpaceAccess(load_issuer=lambda: issuer),
                gateway=RemoteTidyGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)),
            )
        )
    )
    monkeypatch.setattr(tidy, "application_services", lambda: services)
    enabled = [True]
    monkeypatch.setattr(
        request_checks,
        "get_knowledge_fs_features",
        lambda: KnowledgeFSFeatures(enabled=enabled[0], upload_enabled=enabled[0], agent_enabled=False),
    )
    app = Flask(__name__)
    app.config["RESTX_ERROR_404_HELP"] = False
    blueprint = Blueprint("console", __name__, url_prefix="/console/api")
    api = ExternalApi(blueprint)
    for resource, path in (
        (tidy.KnowledgeFSTidySettingsApi, "settings"),
        (tidy.KnowledgeFSTidySummaryApi, "summary"),
        (tidy.KnowledgeFSTidyFindingsApi, "findings"),
        (tidy.KnowledgeFSTidyScansApi, "scans"),
        (tidy.KnowledgeFSTidyActionApi, "findings/<string:finding_id>/actions"),
        (tidy.KnowledgeFSTidyRetryApi, "retry"),
    ):
        api.add_resource(resource, f"/knowledge-fs/spaces/<string:control_space_id>/tidy/{path}")
    app.register_blueprint(blueprint)

    def set_enabled(on: bool) -> None:
        enabled[0] = on

    return TidyConsole(client=app.test_client(), issuer=issuer, remote=remote, set_enabled=set_enabled)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


# spec: knowledge-tidy/conflict-detection-requested-without-acknowledgment
# spec: knowledge-tidy/decisions-and-the-status-they-give
# spec: knowledge-tidy/enable-duplicate-detection-only
# spec: knowledge-tidy/feature-off
# spec: knowledge-tidy/finding-outside-the-addressed-knowledge-base
# spec: knowledge-tidy/scan-progress-list
# spec: knowledge-tidy/two-reviewers-act-on-the-same-finding
# spec: knowledge-tidy/unknown-query-parameter
@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: TidyConsole, name: str) -> None:
    case = CASES[name]
    console.set_enabled(case.enabled)
    console.issuer.error = case.issuer_error() if case.issuer_error else None
    console.remote.error = case.remote_error() if case.remote_error else None
    console.remote.reply = case.reply

    response = console.client.open(case.path, method=case.method, json=case.body or None)

    assert {
        "status": response.status_code,
        "body": response.get_json(silent=True),
        "issued": console.issuer.calls,
        "forwarded": console.remote.requests,
    } == BASELINE[name]


# -- Request and response models ---------------------------------------------------------------------


def test_every_tidy_endpoint_says_what_it_does() -> None:
    """Regression: all seven handlers shared one sentence, which is what the API reference showed."""
    handlers = [
        tidy.KnowledgeFSTidySettingsApi.get,
        tidy.KnowledgeFSTidySettingsApi.patch,
        tidy.KnowledgeFSTidySummaryApi.get,
        tidy.KnowledgeFSTidyFindingsApi.get,
        tidy.KnowledgeFSTidyScansApi.get,
        tidy.KnowledgeFSTidyActionApi.post,
        tidy.KnowledgeFSTidyRetryApi.post,
    ]
    summaries = [(inspect.getdoc(handler) or "").splitlines()[0] for handler in handlers]
    assert all(summaries)
    assert len(set(summaries)) == len(handlers)


# spec: knowledge-tidy/conflict-detection-requested-without-acknowledgment
# spec: knowledge-tidy/turn-a-switch-off
def test_conflict_detection_requires_cost_acknowledgment_but_text_only_and_disabling_do_not() -> None:
    with pytest.raises(ValidationError, match="token usage"):
        tidy.KnowledgeFSTidySettingsPayload(enabled=True, expectedRevision=0)
    with pytest.raises(ValidationError, match="token usage"):
        tidy.KnowledgeFSTidySettingsPayload(enabled=True, conflicts=True, expectedRevision=0)
    text_only = tidy.KnowledgeFSTidySettingsPayload(enabled=True, conflicts=False, expectedRevision=0)
    assert text_only.to_change() == TidySettingsChange(
        enabled=True, conflicts=False, expected_revision=0, acknowledge_token_usage=False
    )
    assert not tidy.KnowledgeFSTidySettingsPayload(enabled=False, expectedRevision=1).enabled
    with pytest.raises(ValidationError, match="Extra inputs"):
        tidy.KnowledgeFSTidySettingsPayload.model_validate(
            {"enabled": True, "expectedRevision": 0, "acknowledgeTokenUsage": True, "tokenLimit": 1000}
        )


def test_document_action_requires_an_explicit_side_and_revision() -> None:
    revision_zero: dict[str, JsonValue] = {"action": "undo", "expectedRevision": 0}
    with pytest.raises(ValidationError, match="document to disable"):
        tidy.KnowledgeFSTidyActionPayload(action=TidyActionName.DISABLE_DOCUMENT, expectedRevision=1)
    with pytest.raises(ValidationError):
        tidy.KnowledgeFSTidyActionPayload.model_validate(revision_zero)
    undo = tidy.KnowledgeFSTidyActionPayload(action=TidyActionName.UNDO, expectedRevision=2)
    assert undo.to_action() == TidyAction(expected_revision=2, action=TidyActionName.UNDO)


# spec: knowledge-tidy/action-and-replacement-bounds
# spec: knowledge-tidy/blank-or-over-long-replacement
def test_adopting_a_side_requires_the_kept_document_and_the_new_wording() -> None:
    for incomplete in (
        {"documentId": "doc"},
        {"documentId": "doc", "replacement": "  "},
        {"replacement": "30 days"},
    ):
        with pytest.raises(ValidationError, match="new wording"):
            tidy.KnowledgeFSTidyActionPayload.model_validate({"action": "adopt", "expectedRevision": 1, **incomplete})
    with pytest.raises(ValidationError, match="rewrites a passage"):
        tidy.KnowledgeFSTidyActionPayload.model_validate(
            {"action": "review", "expectedRevision": 1, "replacement": "30 days"}
        )
    payload = tidy.KnowledgeFSTidyActionPayload.model_validate(
        {"action": "adopt", "expectedRevision": 1, "documentId": "doc", "replacement": "30 days"}
    )
    assert payload.to_action() == TidyAction(
        expected_revision=1, action=TidyActionName.ADOPT, document_id="doc", replacement="30 days"
    )


# spec: knowledge-tidy/undo-combined-with-other-actions
def test_further_actions_settle_other_findings_but_never_undo_or_adopt() -> None:
    further: dict[str, object] = {
        "findingId": "e" * 64,
        "expectedRevision": 1,
        "action": "disable_document",
        "documentId": "doc",
    }
    payload = tidy.KnowledgeFSTidyActionPayload.model_validate(
        {"action": "review", "expectedRevision": 1, "also": [further]}
    )
    assert payload.to_action().also == (
        TidyFurtherAction(
            finding_id="e" * 64,
            expected_revision=1,
            action=TidyFurtherActionName.DISABLE_DOCUMENT,
            document_id="doc",
        ),
    )
    for invalid in (
        {**further, "documentId": None},
        {**further, "action": "undo"},
        {**further, "action": "adopt"},
        {**further, "action": "DISMISS"},
        {**further, "findingId": "not-a-finding"},
    ):
        with pytest.raises(ValidationError):
            tidy.KnowledgeFSTidyActionPayload.model_validate(
                {"action": "review", "expectedRevision": 1, "also": [invalid]}
            )
    for single in (
        {"action": "undo"},
        {"action": "adopt", "documentId": "doc", "replacement": "x"},
    ):
        with pytest.raises(ValidationError, match="one finding at a time"):
            tidy.KnowledgeFSTidyActionPayload.model_validate({**single, "expectedRevision": 1, "also": [further]})
    with pytest.raises(ValidationError):
        tidy.KnowledgeFSTidyActionPayload.model_validate({"action": "review", "expectedRevision": 1, "also": []})


# spec: knowledge-tidy/unknown-query-parameter
def test_list_queries_refuse_unknown_keys_and_cursors_knowledge_fs_would_refuse() -> None:
    """The scan cursor is the UUID KnowledgeFS accepts (`format: uuid`); the finding cursor a 64-hex id."""
    scan_query = tidy.KnowledgeFSTidyScanQuery.model_validate({"cursor": SCAN_CURSOR, "state": "failed"})
    assert scan_query.to_filter() == TidyScanFilter(cursor=SCAN_CURSOR, state=TidyScanState.FAILED)
    assert tidy.KnowledgeFSTidyScanQuery.model_validate({"cursor": SCAN_CURSOR.upper()}).cursor == SCAN_CURSOR.upper()
    assert tidy.KnowledgeFSTidyScanQuery.model_validate({}).to_filter() == TidyScanFilter()
    for cursor in ("", "abc", "e" * 64, SCAN_CURSOR + "0", SCAN_CURSOR.replace("-", ""), f" {SCAN_CURSOR}", "x" * 5000):
        with pytest.raises(ValidationError):
            tidy.KnowledgeFSTidyScanQuery.model_validate({"cursor": cursor})
    finding_query = tidy.KnowledgeFSTidyFindingQuery.model_validate({"cursor": "e" * 64, "status": "open"})
    assert finding_query.to_filter() == TidyFindingFilter(cursor="e" * 64, status=TidyFindingStatus.OPEN)
    for model, extra in (
        (tidy.KnowledgeFSTidyScanQuery, {"limit": "50"}),
        (tidy.KnowledgeFSTidyScanQuery, {"status": "open"}),
        (tidy.KnowledgeFSTidyFindingQuery, {"limit": "50"}),
        (tidy.KnowledgeFSTidyFindingQuery, {"state": "failed"}),
    ):
        with pytest.raises(ValidationError, match="Extra inputs"):
            model.model_validate(extra)
    scan_schema = tidy.KnowledgeFSTidyScanQuery.model_json_schema()
    assert scan_schema["additionalProperties"] is False
    assert tidy.KnowledgeFSTidyFindingQuery.model_json_schema()["additionalProperties"] is False
    assert scan_schema["properties"]["cursor"]["anyOf"][0]["maxLength"] == 36


def test_the_enumerated_values_stay_plain_strings_in_the_schema() -> None:
    # The generated contract lists exactly these strings, each set under its own name.
    schema = tidy.KnowledgeFSTidyFindingResponse.model_json_schema(mode="serialization")
    assert schema["$defs"]["TidyFindingStatus"]["enum"] == ["open", "dismissed", "reviewed", "disabled", "outdated"]
    assert [kind.value for kind in TidyFindingKind] == ["duplicate", "similar", "conflict"]
    assert [state.value for state in TidyScanState] == ["pending", "scanning", "complete", "failed"]
    assert [error.value for error in TidySettingsError] == ["scan_failed", "authorization_failed", "model_unavailable"]
    assert [name.value for name in TidyActionName] == ["dismiss", "review", "disable_document", "undo", "adopt"]
    # A further action is one of the first three: it can never undo or adopt.
    assert [name.value for name in TidyFurtherActionName] == ["dismiss", "review", "disable_document"]


def test_response_schemas_publish_the_wire_names_only() -> None:
    """The records are snake_case; the published contract must not grow a second spelling."""
    properties = tidy.KnowledgeFSTidySettingsResponse.model_json_schema(mode="serialization")["properties"]
    assert list(properties) == ["enabled", "conflicts", "revision", "lastError", "updatedAt"]
