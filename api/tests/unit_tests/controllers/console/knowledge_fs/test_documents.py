"""Console routes of Documents, checked against the behaviour recorded before the capability rewrite.

``fixtures/documents_console_baseline.json`` holds, for every case of ``documents_cases``, the
status, body, download headers and bytes the routes answered with and what they asked the
capability issuer, the remote service and the file storage for. It was recorded on the commit this
slice started from, so a difference here is a behaviour change.

The document list stays with the upload routes, which share its path; it is replayed here too, so
the table covers every route the recording did.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from pydantic import JsonValue, ValidationError

from controllers.console import flask_admission, wraps
from controllers.console.knowledge_fs import documents, request_checks, resources
from controllers.console.wraps import RBACPermission
from enums import DeploymentEdition
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, TenantAccountRole
from services.knowledge_fs.capability_broker import KnowledgeFSIssuedProductCapability
from services.knowledge_fs.data_facade import KnowledgeFSDataFacade
from services.knowledge_fs.documents.adapters import RemoteDocumentsGateway, StorageDocumentFileStore
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.documents.contracts import KnowledgeFSDocumentDisplayStatus
from services.knowledge_fs.download_service import KnowledgeFSDownloadService
from services.knowledge_fs.feature_service import KnowledgeFSFeatures
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.product_dto import KnowledgeFSTechnicalSummary
from services.knowledge_fs.product_remote import (
    KnowledgeFSRemoteBinaryRequest,
    KnowledgeFSRemoteMultipartRequest,
    KnowledgeFSRemoteSSERequest,
    KnowledgeFSRemoteSSEResponse,
)
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.service_api_authorization import KnowledgeFSServiceApiProfile
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from tests.helpers.unit.knowledge_fs_console import (
    ACCOUNT_ID,
    WORKSPACE_ID,
    ConsoleCase,
    RecordingCapabilityIssuer,
    RecordingRemote,
    RecordingStorage,
    run_console_case,
)
from tests.unit_tests.controllers.console.knowledge_fs.documents_cases import CASES, DOWNLOAD, DOWNLOAD_ZIP, comparable

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "documents_console_baseline.json").read_text()
)
SPACE_ROUTE = "/knowledge-fs/spaces/<string:control_space_id>"


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    documents: DocumentsService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


class _DocumentListIssuer(RecordingCapabilityIssuer):
    """The recording issuer, typed for the facade the document list still reads.

    The list asks only for interactive capabilities, so any other kind of grant fails the test.
    """

    def issue_namespace_interactive(
        self, *, tenant_id: str, account_id: str, operation_id: str, trace_id: str | None = None
    ) -> KnowledgeFSIssuedProductCapability:
        _ = (tenant_id, account_id, trace_id)
        raise AssertionError(f"unexpected namespace grant for {operation_id}")

    def issue_service(
        self,
        *,
        profile: KnowledgeFSServiceApiProfile,
        operation_id: str,
        resource_id: str | None = None,
        trace_id: str | None = None,
    ) -> KnowledgeFSIssuedProductCapability:
        _ = (profile, resource_id, trace_id)
        raise AssertionError(f"unexpected service grant for {operation_id}")


class _DocumentListRemote(RecordingRemote):
    """The recording remote, typed for the facade the document list still reads.

    The list sends only JSON requests, so any other kind of request fails the test.
    """

    def batch_space_summaries(
        self, *, namespace_id: str, knowledge_space_ids: tuple[str, ...], capability_token: str, trace_id: str
    ) -> dict[str, KnowledgeFSTechnicalSummary]:
        _ = (namespace_id, knowledge_space_ids, capability_token, trace_id)
        raise AssertionError("unexpected space summary request")

    def execute_binary(self, request: KnowledgeFSRemoteBinaryRequest) -> JsonValue:
        raise AssertionError(f"unexpected binary request to {request.path}")

    def execute_multipart(self, request: KnowledgeFSRemoteMultipartRequest) -> JsonValue:
        raise AssertionError(f"unexpected multipart request to {request.path}")

    def execute_sse(self, request: KnowledgeFSRemoteSSERequest) -> KnowledgeFSRemoteSSEResponse:
        raise AssertionError(f"unexpected event stream request to {request.path}")


@dataclass(frozen=True)
class _Runtime:
    """What the document list, which stays with the upload routes, still reads."""

    facade: KnowledgeFSDataFacade


@dataclass(frozen=True)
class DocumentsConsole:
    client: FlaskClient
    issuer: RecordingCapabilityIssuer
    remote: RecordingRemote
    storage: RecordingStorage
    prepare: Callable[[ConsoleCase], None]


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> DocumentsConsole:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, LOGIN_DISABLED=True, RBAC_ENABLED=False, CONSOLE_API_URL=""
    )
    account = Account(name="Owner", email="owner@example.com", status=AccountStatus.ACTIVE)
    account.id = ACCOUNT_ID
    account.role = TenantAccountRole.OWNER

    def current_account() -> AccountWithTenant:
        return AccountWithTenant(account, WORKSPACE_ID)

    for module in (flask_admission, wraps, resources):
        monkeypatch.setattr(module, "current_account_with_tenant", current_account)
    issuer, remote, storage = _DocumentListIssuer(), _DocumentListRemote(), RecordingStorage()
    object_storage = KnowledgeFSObjectStorageService(backend=storage)
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            documents=DocumentsService(
                space_access=CapabilitySpaceAccess(load_issuer=lambda: issuer),
                gateway=RemoteDocumentsGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)),
                files=StorageDocumentFileStore(downloads=KnowledgeFSDownloadService(object_storage=object_storage)),
            )
        )
    )
    monkeypatch.setattr(documents, "application_services", lambda: services)
    runtime = _Runtime(facade=KnowledgeFSDataFacade(broker=issuer, remote=remote, query_image_previews=lambda **_: {}))
    monkeypatch.setattr(resources, "get_knowledge_fs_runtime", lambda _session_maker: runtime)
    state = {"enabled": True, "rate_limited": False}

    def features() -> KnowledgeFSFeatures:
        return KnowledgeFSFeatures(enabled=state["enabled"], upload_enabled=state["enabled"], agent_enabled=False)

    monkeypatch.setattr(request_checks, "get_knowledge_fs_features", features)
    monkeypatch.setattr(resources, "get_knowledge_fs_features", features)

    def rate_limit() -> None:
        if state["rate_limited"]:
            wraps.abort(403, "Sorry, you have reached the knowledge base request rate limit of your subscription.")

    monkeypatch.setattr(wraps, "check_knowledge_rate_limit", rate_limit)
    app = Flask(__name__)
    app.config["RESTX_ERROR_404_HELP"] = False
    blueprint = Blueprint("console", __name__, url_prefix="/console/api")
    api = ExternalApi(blueprint)
    for resource, path in (
        (documents.KnowledgeFSSpaceLogicalDocumentsApi, "/logical-documents"),
        (documents.KnowledgeFSSpaceDocumentReferenceApi, "/document-references/resolve"),
        (documents.KnowledgeFSSpaceBulkLogicalDocumentsApi, "/logical-documents/bulk"),
        (documents.KnowledgeFSSpaceLogicalDocumentsDownloadApi, "/logical-documents/download-zip"),
        (documents.KnowledgeFSSpaceLogicalDocumentDownloadApi, "/logical-documents/<string:document_id>/download"),
        (documents.KnowledgeFSSpaceLogicalDocumentApi, "/logical-documents/<string:document_id>"),
        (resources.KnowledgeFSSpaceDocumentsApi, "/documents"),
        (documents.KnowledgeFSSpaceMetadataApi, "/metadata"),
        (documents.KnowledgeFSSpaceMetadataFieldApi, "/metadata/<string:field_id>"),
        (documents.KnowledgeFSSpaceBulkDocumentsApi, "/documents/bulk"),
        (documents.KnowledgeFSSpaceDocumentReindexApi, "/documents/reindex"),
        (documents.KnowledgeFSSpaceDocumentApi, "/documents/<string:document_id>"),
        (documents.KnowledgeFSSpaceCompilationJobApi, "/jobs/<string:job_id>"),
        (documents.KnowledgeFSSpaceCompilationJobRetryApi, "/jobs/<string:job_id>/retry"),
        (documents.KnowledgeFSSpaceBulkJobApi, "/bulk-jobs/<string:job_id>"),
        (documents.KnowledgeFSSpaceBackgroundTasksApi, "/background-tasks"),
        (
            documents.KnowledgeFSSpaceBackgroundTaskCancelApi,
            "/background-tasks/<string:task_kind>/<string:task_id>/cancel",
        ),
        (
            documents.KnowledgeFSSpaceBackgroundTaskRetryApi,
            "/background-tasks/<string:task_kind>/<string:task_id>/retry",
        ),
    ):
        api.add_resource(resource, SPACE_ROUTE + path)
    app.register_blueprint(blueprint)

    def prepare(case: ConsoleCase) -> None:
        state["enabled"], state["rate_limited"] = case.enabled, case.rate_limited

    return DocumentsConsole(client=app.test_client(), issuer=issuer, remote=remote, storage=storage, prepare=prepare)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: DocumentsConsole, name: str) -> None:
    case = CASES[name]
    console.prepare(case)

    result = run_console_case(console.client, console.issuer, console.remote, case, storage=console.storage)

    assert comparable(result) == BASELINE[name]


def test_logical_document_search_query_normalizes_and_validates_filters() -> None:
    query = documents.KnowledgeFSLogicalDocumentListQuery.model_validate(
        {"query": "  report  ", "status": "processing", "cursor": "next", "limit": "25"}
    )
    assert query.query == "report"
    assert query.status is KnowledgeFSDocumentDisplayStatus.PROCESSING
    assert query.limit == 25
    assert documents.KnowledgeFSLogicalDocumentListQuery(query="  ").query is None
    for payload in ({"status": "running"}, {"query": "x" * 201}, {"limit": 101}):
        with pytest.raises(ValidationError):
            documents.KnowledgeFSLogicalDocumentListQuery.model_validate(payload)


@pytest.mark.parametrize(
    ("method", "path", "body"), [("GET", DOWNLOAD, None), ("POST", DOWNLOAD_ZIP, {"documentIds": ["ldoc-1"]})]
)
def test_download_routes_refuse_callers_without_the_download_permission_before_any_knowledge_fs_call(
    console: DocumentsConsole,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    method: str,
    path: str,
    body: JsonValue,
) -> None:
    config_overrides(RBAC_ENABLED=True)
    asked: list[tuple[str, str, object, object, object]] = []

    def check(tenant_id: str, account_id: str, *, scene: object, resource_type: object, resource_id: object) -> bool:
        asked.append((tenant_id, account_id, scene, resource_type, resource_id))
        return False

    monkeypatch.setattr("controllers.common.rbac.checks.RBACService.CheckAccess.check", check)

    response = console.client.open(path, method=method, json=body)

    assert response.status_code == 403
    assert asked == [(WORKSPACE_ID, ACCOUNT_ID, RBACPermission.DATASET_DOCUMENT_DOWNLOAD, None, None)]
    assert console.issuer.calls == []
    assert console.remote.requests == []


@pytest.mark.parametrize(
    "name",
    [
        "success/download_active",
        "not_downloadable/download_object_missing",
        "success/zip_one",
        "not_downloadable/zip_too_large",
    ],
)
def test_download_routes_behave_as_recorded_once_the_download_permission_allows(
    console: DocumentsConsole, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None], name: str
) -> None:
    config_overrides(RBAC_ENABLED=True)
    asked: list[object] = []

    def check(tenant_id: str, account_id: str, *, scene: object, resource_type: object, resource_id: object) -> bool:
        asked.append((tenant_id, account_id, scene, resource_type, resource_id))
        return True

    monkeypatch.setattr("controllers.common.rbac.checks.RBACService.CheckAccess.check", check)
    case = CASES[name]
    console.prepare(case)

    result = run_console_case(console.client, console.issuer, console.remote, case, storage=console.storage)

    assert comparable(result) == BASELINE[name]
    assert asked == [(WORKSPACE_ID, ACCOUNT_ID, RBACPermission.DATASET_DOCUMENT_DOWNLOAD, None, None)]
