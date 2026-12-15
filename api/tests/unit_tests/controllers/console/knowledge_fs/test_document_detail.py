"""Console routes of Document detail, checked against the behaviour recorded before the capability rewrite.

``fixtures/document_detail_console_baseline.json`` holds, for every case of ``document_detail_cases``,
the status, body, download headers and bytes the routes answered with and what they asked the
capability issuer, the remote service and the file storage for. It was recorded on the commit this
slice started from, so a difference here is a behaviour change.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient

from controllers.console import flask_admission, wraps
from controllers.console.knowledge_fs import document_detail, request_checks
from enums import DeploymentEdition
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, TenantAccountRole
from services.knowledge_fs.document_detail.adapters import ObjectStorageDocumentAssetStore, RemoteDocumentDetailGateway
from services.knowledge_fs.document_detail.application import DocumentDetailService
from services.knowledge_fs.feature_service import KnowledgeFSFeatures
from services.knowledge_fs.object_storage import KnowledgeFSObjectStorageService
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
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
from tests.unit_tests.controllers.console.knowledge_fs.document_detail_cases import CASES, DOCUMENT, SPACE

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "document_detail_console_baseline.json").read_text()
)
DOCUMENT_ROUTE = "/knowledge-fs/spaces/<string:control_space_id>/documents/<string:document_id>"


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    document_detail: DocumentDetailService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class DocumentDetailConsole:
    client: FlaskClient
    issuer: RecordingCapabilityIssuer
    remote: RecordingRemote
    storage: RecordingStorage
    prepare: Callable[[ConsoleCase], None]


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> DocumentDetailConsole:
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, LOGIN_DISABLED=True, RBAC_ENABLED=False, CONSOLE_API_URL=""
    )
    account = Account(name="Owner", email="owner@example.com", status=AccountStatus.ACTIVE)
    account.id = ACCOUNT_ID
    account.role = TenantAccountRole.OWNER

    def current_account() -> AccountWithTenant:
        return AccountWithTenant(account, WORKSPACE_ID)

    monkeypatch.setattr(flask_admission, "current_account_with_tenant", current_account)
    monkeypatch.setattr(wraps, "current_account_with_tenant", current_account)
    issuer, remote, storage = RecordingCapabilityIssuer(), RecordingRemote(), RecordingStorage()
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            document_detail=DocumentDetailService(
                space_access=CapabilitySpaceAccess(load_issuer=lambda: issuer),
                gateway=RemoteDocumentDetailGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)),
                assets=ObjectStorageDocumentAssetStore(object_storage=KnowledgeFSObjectStorageService(backend=storage)),
            )
        )
    )
    monkeypatch.setattr(document_detail, "application_services", lambda: services)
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
        (document_detail.KnowledgeFSSpaceDocumentOutlineApi, "/outline"),
        (document_detail.KnowledgeFSSpaceDocumentMultimodalManifestApi, "/multimodal"),
        (document_detail.KnowledgeFSSpaceDocumentMultimodalAssetApi, "/multimodal/<path:item_id>/asset"),
        (document_detail.KnowledgeFSSpaceDocumentRevisionsApi, "/revisions"),
        (document_detail.KnowledgeFSSpaceDocumentChunksApi, "/revisions/<int:revision>/chunks"),
        (document_detail.KnowledgeFSSpaceDocumentChunkApi, "/revisions/<int:revision>/chunks/<string:chunk_id>"),
    ):
        api.add_resource(resource, DOCUMENT_ROUTE + path)
    app.register_blueprint(blueprint)

    def prepare(case: ConsoleCase) -> None:
        state["enabled"], state["rate_limited"] = case.enabled, case.rate_limited

    return DocumentDetailConsole(
        client=app.test_client(), issuer=issuer, remote=remote, storage=storage, prepare=prepare
    )


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: DocumentDetailConsole, name: str) -> None:
    case = CASES[name]
    console.prepare(case)

    result = run_console_case(console.client, console.issuer, console.remote, case, storage=console.storage)

    assert result == BASELINE[name]


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        ("", "/console/api"),
        ("https://console.example.com/", "https://console.example.com/console/api"),
        (" https://console.example.com/console/api/ ", "https://console.example.com/console/api"),
    ],
)
def test_manifest_links_follow_the_configured_console_api_url(
    console: DocumentDetailConsole, config_overrides: Callable[..., None], configured: str, expected: str
) -> None:
    config_overrides(CONSOLE_API_URL=configured)
    case = CASES["success/manifest"]
    console.prepare(case)

    result = run_console_case(console.client, console.issuer, console.remote, case, storage=console.storage)

    body = result["body"]
    assert isinstance(body, dict)
    items = {item["id"]: item for item in body["items"]}
    asset = f"{expected}/knowledge-fs/spaces/{SPACE}/documents/{DOCUMENT}/multimodal"
    assert items["figure:1"]["asset_url"] == f"{asset}/figure%3A1/asset"
    assert items["figure:1"]["thumbnail_url"] == f"{asset}/figure%3A1/asset?variant=thumbnail"
    assert items["table/1"]["asset_url"] == f"{asset}/table%2F1/asset"
    assert items["table/1"]["thumbnail_url"] is None
    assert items["thumbnail-only"]["asset_url"] is None
    assert items["thumbnail-only"]["thumbnail_url"] == f"{asset}/thumbnail-only/asset?variant=thumbnail"
    assert items["code-1"]["asset_url"] is None
    # Where the files are stored never leaves the server.
    assert "spaces/ks-1/documents" not in json.dumps(body)
