"""Console routes of Sources, checked against the behaviour recorded before the capability rewrite.

``fixtures/sources_console_baseline.json`` holds, for every case of ``sources_cases``, the status
and body the routes answered with, what they asked the capability issuer and the remote service
for, and which import they handed to the background task. It was recorded on the commit this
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
from controllers.console.knowledge_fs import request_checks, sources
from enums import DeploymentEdition
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, TenantAccountRole
from services.knowledge_fs.feature_service import KnowledgeFSFeatures
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.source_imports.adapters import CeleryImportFinisher, RemoteSourceImportsGateway
from services.knowledge_fs.source_imports.application import SourceImportsService
from services.knowledge_fs.sources.adapters import (
    RemoteSourcesGateway,
    RemoteSyncPolicyRevisions,
    SourceImportReimports,
)
from services.knowledge_fs.sources.application import SourcesService
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from tasks.knowledge_fs_source_import_tasks import finalize_source_import
from tests.helpers.unit.knowledge_fs_console import (
    ACCOUNT_ID,
    WORKSPACE_ID,
    ConsoleCase,
    RecordingCapabilityIssuer,
    RecordingRemote,
)
from tests.unit_tests.controllers.console.knowledge_fs.sources_cases import CASES, record_finalize, run_sources_case

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "sources_console_baseline.json").read_text()
)
# The list routes never documented KnowledgeFS's 404, which they pass on as main always did.
UNDOCUMENTED_NOT_FOUND = frozenset(
    f"remote_error/{route}/{error}"
    for route in ("providers", "connections")
    for error in ("resource_not_found", "resource_not_found_failure")
)
SPACE_ROUTE = "/knowledge-fs/spaces/<string:control_space_id>"
SOURCE_ROUTE = f"{SPACE_ROUTE}/sources/<string:source_id>"


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    sources: SourcesService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class SourcesConsole:
    client: FlaskClient
    issuer: RecordingCapabilityIssuer
    remote: RecordingRemote
    prepare: Callable[[ConsoleCase], None]


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> SourcesConsole:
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
    issuer, remote = RecordingCapabilityIssuer(), RecordingRemote()
    space_access = CapabilitySpaceAccess(load_issuer=lambda: issuer)
    calls = KnowledgeFSRemoteCalls(load_remote=lambda: remote)
    policy_revisions = RemoteSyncPolicyRevisions(remote=calls)
    source_imports = SourceImportsService(
        space_access=space_access,
        gateway=RemoteSourceImportsGateway(remote=calls),
        policy_revisions=policy_revisions,
        finisher=CeleryImportFinisher(),
    )
    services = _Services(
        knowledge_fs=_KnowledgeFS(
            sources=SourcesService(
                space_access=space_access,
                gateway=RemoteSourcesGateway(remote=calls),
                policy_revisions=policy_revisions,
                reimports=SourceImportReimports(source_imports=source_imports),
            )
        )
    )
    monkeypatch.setattr(sources, "application_services", lambda: services)
    monkeypatch.setattr(finalize_source_import, "delay", record_finalize)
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
        (sources.KnowledgeFSSourceProvidersApi, f"{SPACE_ROUTE}/source-providers"),
        (sources.KnowledgeFSSourceConnectionsApi, f"{SPACE_ROUTE}/source-connections"),
        (
            sources.KnowledgeFSSourceConnectionRefreshApi,
            f"{SPACE_ROUTE}/source-connections/<string:connection_id>/refresh",
        ),
        (sources.KnowledgeFSSpaceSourcesApi, f"{SPACE_ROUTE}/sources"),
        (sources.KnowledgeFSSpaceSourceApi, SOURCE_ROUTE),
        (sources.KnowledgeFSSpaceSourceTestApi, f"{SOURCE_ROUTE}/test"),
        (sources.KnowledgeFSSpaceSourceSyncApi, f"{SOURCE_ROUTE}/sync"),
        (sources.KnowledgeFSSpaceSourceSyncPolicyApi, f"{SOURCE_ROUTE}/sync-policy"),
    ):
        api.add_resource(resource, path)
    app.register_blueprint(blueprint)

    def prepare(case: ConsoleCase) -> None:
        state["enabled"], state["rate_limited"] = case.enabled, case.rate_limited

    return SourcesConsole(client=app.test_client(), issuer=issuer, remote=remote, prepare=prepare)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(set(CASES) - UNDOCUMENTED_NOT_FOUND))
def test_route_behaves_as_recorded(console: SourcesConsole, name: str) -> None:
    case = CASES[name]
    console.prepare(case)

    result = run_sources_case(console.client, console.issuer, console.remote, case)

    assert result == BASELINE[name]


@pytest.mark.allow_error_contract_violations
@pytest.mark.parametrize("name", sorted(UNDOCUMENTED_NOT_FOUND))
def test_undocumented_not_found_behaves_as_recorded(console: SourcesConsole, name: str) -> None:
    case = CASES[name]
    console.prepare(case)

    result = run_sources_case(console.client, console.issuer, console.remote, case)

    assert result == BASELINE[name]
