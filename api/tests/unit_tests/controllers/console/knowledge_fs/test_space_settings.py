"""Console routes of Space settings, checked against the behaviour recorded before the capability rewrite.

``fixtures/space_settings_console_baseline.json`` holds, for every case of ``space_settings_cases``,
the status and body the routes answered with and what they asked the capability issuer and the
remote service for. It was recorded on the commit this slice started from, so a difference here is
a behaviour change.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from flask import Blueprint, Flask
from flask.testing import FlaskClient
from pydantic import ValidationError

from controllers.console import flask_admission, wraps
from controllers.console.knowledge_fs import request_checks, space_settings
from enums import DeploymentEdition
from enums.knowledge_fs import KnowledgeFSRetrievalMode
from libs.external_api import ExternalApi
from libs.login import AccountWithTenant
from models.account import Account, AccountStatus, TenantAccountRole
from services.knowledge_fs.feature_service import KnowledgeFSFeatures
from services.knowledge_fs.remote_calls import KnowledgeFSRemoteCalls
from services.knowledge_fs.space_access.adapters import CapabilitySpaceAccess
from services.knowledge_fs.space_settings.adapters import RemoteSpaceSettingsGateway
from services.knowledge_fs.space_settings.application import SpaceSettingsService
from services.knowledge_fs.space_settings.contracts import (
    KnowledgeFSScoreThresholdStage,
    ModelSelection,
    RerankProfile,
    RetrievalProfile,
    ScoreThreshold,
    SpaceSettingsChange,
)
from tests.helpers.unit.knowledge_fs_console import (
    ACCOUNT_ID,
    WORKSPACE_ID,
    ConsoleCase,
    RecordingCapabilityIssuer,
    RecordingRemote,
    run_console_case,
)
from tests.unit_tests.controllers.console.knowledge_fs.space_settings_cases import (
    CASES,
    CHANGE_EMBEDDING,
    CHANGE_RETRIEVAL,
)

BASELINE: dict[str, dict[str, object]] = json.loads(
    (Path(__file__).parent / "fixtures" / "space_settings_console_baseline.json").read_text()
)


@dataclass(frozen=True)
class _KnowledgeFS:
    """The one use-case group these routes reach in the composition root."""

    space_settings: SpaceSettingsService


@dataclass(frozen=True)
class _Services:
    knowledge_fs: _KnowledgeFS


@dataclass(frozen=True)
class SettingsConsole:
    client: FlaskClient
    issuer: RecordingCapabilityIssuer
    remote: RecordingRemote
    prepare: Callable[[ConsoleCase], None]


@pytest.fixture
def console(monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]) -> SettingsConsole:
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
            space_settings=SpaceSettingsService(
                space_access=CapabilitySpaceAccess(load_issuer=lambda: issuer),
                gateway=RemoteSpaceSettingsGateway(remote=KnowledgeFSRemoteCalls(load_remote=lambda: remote)),
            )
        )
    )
    monkeypatch.setattr(space_settings, "application_services", lambda: services)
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
    api.add_resource(
        space_settings.KnowledgeFSSpaceSettingsApi, "/knowledge-fs/spaces/<string:control_space_id>/settings"
    )
    api.add_resource(
        space_settings.KnowledgeFSSpaceSettingsMigrationApi,
        "/knowledge-fs/spaces/<string:control_space_id>/settings/migrations/<string:migration_id>",
    )
    app.register_blueprint(blueprint)

    def prepare(case: ConsoleCase) -> None:
        state["enabled"], state["rate_limited"] = case.enabled, case.rate_limited

    return SettingsConsole(client=app.test_client(), issuer=issuer, remote=remote, prepare=prepare)


def test_baseline_covers_exactly_the_cases() -> None:
    assert set(BASELINE) == set(CASES)


@pytest.mark.parametrize("name", sorted(CASES))
def test_route_behaves_as_recorded(console: SettingsConsole, name: str) -> None:
    case = CASES[name]
    console.prepare(case)

    assert run_console_case(console.client, console.issuer, console.remote, case) == BASELINE[name]


def test_change_payload_becomes_the_change_the_use_case_takes() -> None:
    embedding = space_settings.KnowledgeFSSettingsPayload.model_validate(CHANGE_EMBEDDING).to_change()
    retrieval = space_settings.KnowledgeFSSettingsPayload.model_validate(CHANGE_RETRIEVAL).to_change()

    assert embedding == SpaceSettingsChange(
        expected_revision=5,
        embedding=ModelSelection(model="text-embedding-3-small", plugin_id="p", provider="openai"),
        retrieval=None,
    )
    assert retrieval == SpaceSettingsChange(
        expected_revision=5,
        embedding=None,
        retrieval=RetrievalProfile(
            default_mode=KnowledgeFSRetrievalMode.DEEP,
            reasoning_model=ModelSelection(model="gpt-5", plugin_id="langgenius/openai", provider="openai"),
            rerank=RerankProfile(
                enabled=True,
                model=ModelSelection(model="rerank-3", plugin_id="langgenius/cohere", provider="cohere"),
            ),
            score_threshold=ScoreThreshold(enabled=False, stage=KnowledgeFSScoreThresholdStage.MODE_FINAL, value=None),
            top_k=20,
        ),
    )


@pytest.mark.parametrize(
    "body",
    [
        {"expectedRevision": 1},
        {"expectedRevision": 0, "embedding": {"model": "m", "pluginId": "p", "provider": "v"}},
        {"expectedRevision": 1, "embedding": {"model": "m", "pluginId": "p", "provider": "v"}, "extra": True},
    ],
)
def test_change_payload_refuses_what_cannot_be_applied(body: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        space_settings.KnowledgeFSSettingsPayload.model_validate(body)
