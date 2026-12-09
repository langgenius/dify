"""Console routes of Uploads, checked against the behaviour recorded before the capability rewrite.

``fixtures/uploads_console_baseline.json`` holds, for every case of ``uploads_cases``, the status
and body the routes answered with and everything they changed or asked for: grants, forwarded
requests, scans, stored files, upload-file rows and staged-upload rows. It was recorded on the
commit this slice started from, so a difference here is a behaviour change.

Scan refusals answer with the scan's own error code, which the operation does not document, as
before the rewrite; the error contract check is off for those cases only.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from pydantic import BaseModel, ValidationError
from sqlalchemy.orm import Session, sessionmaker

from controllers.console import flask_admission, wraps
from controllers.console.knowledge_fs import request_checks, uploads
from enums import DeploymentEdition
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, TenantAccountRole
from repositories.knowledge_fs.staged_upload_repository import SQLAlchemyStagedUploadRepository
from services.knowledge_fs.buffered_upload_admission import KnowledgeFSBufferedUploadAdmission
from services.knowledge_fs.documents.adapters import RemoteDocumentsGateway, StorageDocumentFileStore
from services.knowledge_fs.documents.application import DocumentsService
from services.knowledge_fs.download_service import KnowledgeFSDownloadService
from services.knowledge_fs.errors import KnowledgeFSOperationUnavailableError
from services.knowledge_fs.feature_service import KnowledgeFSFeatures
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.remote_calls import KnowledgeFSFileRemoteCalls, KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from services.knowledge_fs.uploads.adapters import (
    AdoptingKnowledgeObjectStore,
    FeatureServiceUploadSizeLimits,
    FileScanUploadScanner,
    FileServiceStagedFileStore,
    RemoteUploadsGateway,
    RuntimeKnowledgeFSReadiness,
)
from services.knowledge_fs.uploads.application import UploadsService
from tests.helpers.unit.knowledge_fs_console import ACCOUNT_ID, WORKSPACE_ID
from tests.unit_tests.controllers.console.knowledge_fs.uploads_cases import CASES, UploadsWorld, run_upload_case

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "uploads_console_baseline.json").read_text()
)
SPACE_ROUTE = "/knowledge-fs/spaces/<string:control_space_id>"
SESSION_ROUTE = SPACE_ROUTE + "/upload-sessions/<string:upload_session_id>"
# The cases whose answer is a scan refusal, served with the scan's undocumented error code.
SCAN_REFUSALS = frozenset(name for name, recorded in BASELINE.items() if str(recorded["body"]).count("file_scan_"))


@dataclass(frozen=True)
class _KnowledgeFS:
    """The use-case groups these routes reach in the composition root."""

    documents: DocumentsService
    uploads: UploadsService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass
class _Deployment:
    """Whether KnowledgeFS is configured, as the runtime loader would find it."""

    configured: bool = True

    def load_runtime(self) -> object:
        if not self.configured:
            raise KnowledgeFSOperationUnavailableError("KnowledgeFS integration is not configured")
        return self


@dataclass(frozen=True)
class UploadsConsole:
    client: FlaskClient
    world: UploadsWorld
    deployment: _Deployment


def _utc_now() -> datetime:
    return datetime.now(UTC)


@pytest.fixture
def console(
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    sqlite_session_factory: sessionmaker[Session],
) -> UploadsConsole:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, LOGIN_DISABLED=True, RBAC_ENABLED=False, CONSOLE_API_URL=""
    )
    account = Account(name="Owner", email="owner@example.com", status=AccountStatus.ACTIVE)
    account.id = ACCOUNT_ID
    account.role = TenantAccountRole.OWNER

    def current_account() -> AccountWithTenant:
        return AccountWithTenant(account, WORKSPACE_ID)

    for module in (flask_admission, wraps):
        monkeypatch.setattr(module, "current_account_with_tenant", current_account)
    world = UploadsWorld.create(sqlite_session_factory)
    space_access = CapabilitySpaceAccess(load_issuer=lambda: world.issuer)
    remote = KnowledgeFSRemoteCalls(load_remote=lambda: world.remote)
    object_storage = KnowledgeFSObjectStorageService(backend=world.storage)
    deployment = _Deployment()
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            documents=DocumentsService(
                space_access=space_access,
                gateway=RemoteDocumentsGateway(remote=remote),
                files=StorageDocumentFileStore(downloads=KnowledgeFSDownloadService(object_storage=object_storage)),
            ),
            uploads=UploadsService(
                space_access=space_access,
                gateway=RemoteUploadsGateway(
                    remote=remote, files=KnowledgeFSFileRemoteCalls(load_remote=lambda: world.remote)
                ),
                staged_uploads=SQLAlchemyStagedUploadRepository(
                    session_maker=sqlite_session_factory, storage=world.storage
                ),
                files=FileServiceStagedFileStore(files=world.files),
                scanner=FileScanUploadScanner(load_scans=lambda: world.scans),
                objects=AdoptingKnowledgeObjectStore(object_storage=object_storage),
                admission=KnowledgeFSBufferedUploadAdmission(max_concurrency=2, max_reserved_bytes=30 * 1024 * 1024),
                size_limits=FeatureServiceUploadSizeLimits(knowledge_file_size_limit=world.knowledge_file_size_limit),
                readiness=RuntimeKnowledgeFSReadiness(load_runtime=deployment.load_runtime),
                clock=_utc_now,
            ),
        )
    )
    monkeypatch.setattr(uploads, "application_services", lambda: services)

    def features() -> KnowledgeFSFeatures:
        enabled = world.state["enabled"] is True
        return KnowledgeFSFeatures(enabled=enabled, upload_enabled=True, agent_enabled=False)

    monkeypatch.setattr(request_checks, "get_knowledge_fs_features", features)

    def rate_limit() -> None:
        if world.state["rate_limited"]:
            wraps.abort(403, "Sorry, you have reached the knowledge base request rate limit of your subscription.")

    monkeypatch.setattr(wraps, "check_knowledge_rate_limit", rate_limit)
    app = Flask(__name__)
    app.config["RESTX_ERROR_404_HELP"] = False
    blueprint = Blueprint("console", __name__, url_prefix="/console/api")
    api = ExternalApi(blueprint)
    for resource, path in (
        (uploads.KnowledgeFSStagedUploadsApi, "/knowledge-fs/uploads"),
        (uploads.KnowledgeFSStagedUploadApi, "/knowledge-fs/uploads/<string:upload_id>"),
        (uploads.KnowledgeFSSpaceDocumentsApi, SPACE_ROUTE + "/documents"),
        (uploads.KnowledgeFSSpaceUploadSessionsApi, SPACE_ROUTE + "/upload-sessions"),
        (uploads.KnowledgeFSSpaceUploadSessionPartPresignApi, SESSION_ROUTE + "/parts/<int:part_number>/presign"),
        (uploads.KnowledgeFSSpaceUploadSessionCompleteApi, SESSION_ROUTE + "/complete"),
        (uploads.KnowledgeFSSpaceUploadSessionAbortApi, SESSION_ROUTE + "/abort"),
        (uploads.KnowledgeFSSpaceSmallFileUploadApi, SESSION_ROUTE + "/small-file"),
    ):
        api.add_resource(resource, path)
    app.register_blueprint(blueprint)
    return UploadsConsole(client=app.test_client(), world=world, deployment=deployment)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(set(CASES) - SCAN_REFUSALS))
def test_route_behaves_as_recorded(console: UploadsConsole, name: str) -> None:
    assert run_upload_case(console.client, console.world, CASES[name]) == BASELINE[name]


@pytest.mark.allow_error_contract_violations
@pytest.mark.parametrize("name", sorted(SCAN_REFUSALS))
def test_scan_refusal_behaves_as_recorded(console: UploadsConsole, name: str) -> None:
    assert run_upload_case(console.client, console.world, CASES[name]) == BASELINE[name]


def test_upload_session_request_models_accept_the_wire_shape() -> None:
    create = uploads.KnowledgeFSUploadSessionCreatePayload.model_validate(
        {
            "checksumSha256Base64": "whole-checksum",
            "contentType": "application/pdf",
            "expectedSizeBytes": 12,
            "fileName": "guide.pdf",
        }
    )
    presign = uploads.KnowledgeFSUploadPartPresignPayload.model_validate(
        {
            "checksumSha256Base64": "part-checksum",
            "contentLength": 12,
        }
    )
    complete = uploads.KnowledgeFSUploadSessionCompletePayload.model_validate(
        {
            "parts": [
                {
                    "checksumSha256Base64": "part-checksum",
                    "etag": "etag-1",
                    "partNumber": 1,
                }
            ]
        }
    )

    assert create.model_dump(mode="json", by_alias=True) == {
        "checksumSha256Base64": "whole-checksum",
        "contentType": "application/pdf",
        "expectedSizeBytes": 12,
        "fileName": "guide.pdf",
    }
    assert presign.model_dump(mode="json", by_alias=True)["contentLength"] == 12
    assert complete.model_dump(mode="json", by_alias=True)["parts"][0]["partNumber"] == 1


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (
            uploads.KnowledgeFSUploadSessionCreatePayload,
            {
                "checksumSha256Base64": "checksum",
                "contentType": "application/pdf",
                "expectedSizeBytes": 0,
                "fileName": "guide.pdf",
            },
        ),
        (
            uploads.KnowledgeFSUploadPartPresignPayload,
            {"checksumSha256Base64": "checksum", "contentLength": 0},
        ),
        (
            uploads.KnowledgeFSUploadSessionCompletePayload,
            {"parts": [{"etag": "etag", "partNumber": 0}]},
        ),
    ],
)
def test_upload_session_request_models_reject_invalid_sizes_and_part_numbers(
    model: type[BaseModel],
    payload: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(payload)


_UNAVAILABLE_BODY = {
    "code": "knowledge_fs_operation_unavailable",
    "message": "Agent Knowledge Base operation is not available.",
    "status": 503,
}


def test_staging_without_knowledge_fs_configured_answers_503_and_stores_nothing(console: UploadsConsole) -> None:
    """Main built the KnowledgeFS runtime before staging, so an unconfigured deployment stored nothing."""
    console.deployment.configured = False

    result = run_upload_case(console.client, console.world, CASES["stage/pdf"])

    assert (result["status"], result["body"]) == (503, _UNAVAILABLE_BODY)
    assert result["staged_uploads"] == []
    assert result["upload_files"] == []
    assert result["stored"] == {}


@pytest.mark.parametrize("name", ["abort/uploaded", "claim/flow"])
def test_discarding_or_claiming_without_knowledge_fs_configured_answers_503_and_leaves_the_row(
    console: UploadsConsole, name: str
) -> None:
    """Main built the KnowledgeFS runtime before reading the staged row, so the row stays as it was."""
    console.deployment.configured = False

    result = run_upload_case(console.client, console.world, CASES[name])

    assert (result["status"], result["body"]) == (503, _UNAVAILABLE_BODY)
    rows = result["staged_uploads"]
    assert isinstance(rows, list)
    assert [(row["status"], row["last_error_code"], row["row_version"]) for row in rows] == [("uploaded", None, 0)]
    assert result["issued"] == []
    assert result["forwarded"] == []
