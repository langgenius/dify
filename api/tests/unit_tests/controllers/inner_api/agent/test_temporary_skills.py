"""Real durable attempt gates and sealed skill selection behind the private Flask transport.

Only the final signing gateway and admission policy are local fixtures. Call
ownership, lifecycle, dispatch tokens and encrypted capture opening are actual.
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from uuid import uuid4

import pytest
from dify_agent.layers.config import DifyConfigSkillConfig
from dify_agent.layers.shell import DifyShellLayerConfig
from flask import Flask
from flask.testing import FlaskClient
from pydantic import JsonValue
from sqlalchemy.orm import Session, sessionmaker
from werkzeug.test import TestResponse

from adapters.agent_call_temporary_plan import TemporaryExecutionPlan, TemporarySkillAsset, seal_temporary_configuration
from clients.agent_backend import AgentBackendModelConfig
from controllers.inner_api import bp
from controllers.inner_api.agent import temporary_skills as module
from core.app.entities.app_invoke_entities import InvokeFrom
from libs.datetime_utils import naive_utc_now
from models.agent_call import AgentCallContext, AgentCallParentRun
from repositories.agent_calls.repository import SqlAlchemyAgentCallRepository
from repositories.agent_calls.runtime_registration import AgentCallRuntimeRegistration
from services.agent.config_service import ConfigDownloadRequest
from services.agent_calls.contracts import (
    AdmissionRequest,
    CallStatus,
    ParentCallConfig,
    ParentRegistration,
    ParentScope,
    ParentSurface,
    PolicyDecision,
    PrincipalKind,
    QueuedCall,
    Target,
    TargetKind,
    TemporaryCallConfiguration,
    TerminalResult,
)
from services.agent_calls.service import AgentCallService
from tests.helpers.unit.config_override import config_overrides_context

_SECRET = b"temporary-test-seal"
_HEADERS = {"X-Inner-Api-Key": "temporary-key"}
_PATH = "/inner/api/agent-call/temporary-skill-download"


def _id() -> str:
    return str(uuid4())


class _Policy:
    def check_admission(
        self, scope: ParentScope, request: AdmissionRequest, pinned_snapshot_id: str | None
    ) -> PolicyDecision:
        return PolicyDecision(
            True, pinned_snapshot_id or (scope.parent_run_id if request.target.kind == TargetKind.TEMPORARY else None)
        )

    def check_dispatch(self, scope: ParentScope, queued: QueuedCall) -> PolicyDecision:
        assert scope.parent_run_id
        return PolicyDecision(True, queued.pinned_snapshot_id or "native-snapshot")


@dataclass
class _Downloads:
    requested: list[dict[str, str]] = field(default_factory=list)

    def request_captured_skill_download(self, *, tenant_id: str, archive_id: str, name: str) -> ConfigDownloadRequest:
        self.requested.append({"tenant_id": tenant_id, "archive_id": archive_id, "name": name})
        return ConfigDownloadRequest("research.zip", "application/zip", 42, "/files/tools/fixed.zip?sign=fixed")


@dataclass(frozen=True)
class _AgentApps:
    config_assets: _Downloads


@dataclass(frozen=True)
class _Services:
    native_call_work: AgentCallRuntimeRegistration
    agent_calls: AgentCallService
    agent_apps: _AgentApps


@dataclass
class _Route:
    client: FlaskClient
    sessions: sessionmaker[Session]
    services: _Services
    scope: ParentScope
    archive: str
    capture: TemporaryCallConfiguration
    body: dict[str, str] = field(default_factory=dict)

    @property
    def downloaded(self) -> list[dict[str, str]]:
        return self.services.agent_apps.config_assets.requested

    def start(self, kind: TargetKind) -> None:
        calls = self.services.agent_calls
        receipt = calls.admit(self.scope, AdmissionRequest(_id(), Target(kind, _id()), None))
        permit = calls.dispatch(self.scope, receipt.call_id)
        assert permit is not None
        run = _id()
        calls.record_started(self.scope, permit.call_id, permit.dispatch_token, run)
        self.body = {
            "call_id": permit.call_id,
            "dispatch_token": permit.dispatch_token,
            "run_id": run,
            "name": "research",
        }


@pytest.fixture
def route(sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch) -> Iterator[_Route]:
    scope = ParentScope(
        _id(), _id(), _id(), _id(), _id(), PrincipalKind.ACCOUNT, _id(), ParentSurface.AGENT_APP, conversation_id=_id()
    )
    archive, configuration_id = _id(), _id()
    plan = TemporaryExecutionPlan(
        model=AgentBackendModelConfig(plugin_id="openai", model_provider="openai", model="fixture"),
        source_model_provider="openai",
        invoke_from=InvokeFrom.DEBUGGER,
        agent_mode="agent_app",
        connection_context=None,
        workflow_id=None,
        node_id=None,
        tools=(),
        knowledge=None,
        knowledge_fs=None,
        knowledge_spaces=(),
        shell=DifyShellLayerConfig(),
        skills=(TemporarySkillAsset(name="research", archive_id=archive),),
        skill_descriptions=(DifyConfigSkillConfig(name="research"),),
    )
    raw = TemporaryCallConfiguration(configuration_id, "snapshot", plan.model_dump(mode="json"))
    sealed = seal_temporary_configuration(
        raw, secret=_SECRET, tenant_id=scope.tenant_id, source_run_id=scope.parent_run_id
    )
    assert sealed is not None
    calls = AgentCallService(SqlAlchemyAgentCallRepository(sqlite_session_factory), _Policy())
    calls.register_parent(
        ParentRegistration(
            scope,
            naive_utc_now() + timedelta(minutes=5),
            ParentCallConfig(configuration_id, frozenset(), True, temporary_configuration=sealed),
        )
    )
    services = _Services(AgentCallRuntimeRegistration(sqlite_session_factory), calls, _AgentApps(_Downloads()))
    monkeypatch.setattr(module, "application_services", lambda: services)
    app = Flask(__name__)
    app.config.update(TESTING=True, RESTX_ERROR_404_HELP=False)
    app.register_blueprint(bp)
    fixture = _Route(app.test_client(), sqlite_session_factory, services, scope, archive, raw)
    fixture.start(TargetKind.TEMPORARY)
    with config_overrides_context(
        PLUGIN_DAEMON_KEY="enabled", INNER_API_KEY_FOR_PLUGIN=_HEADERS["X-Inner-Api-Key"], SECRET_KEY=_SECRET.decode()
    ):
        yield fixture


def post(route: _Route, **updates: str) -> TestResponse:
    return route.client.post(_PATH, headers=_HEADERS, json=route.body | updates)


def test_exact_captured_skill_downloads_without_parent_config_authority(route: _Route) -> None:
    result = post(route)
    assert result.status_code == 200
    assert result.get_json() == {
        "filename": "research.zip",
        "mime_type": "application/zip",
        "size": 42,
        "download_uri": "/files/tools/fixed.zip?sign=fixed",
    }
    assert route.downloaded == [{"tenant_id": route.scope.tenant_id, "archive_id": route.archive, "name": "research"}]


@pytest.mark.parametrize("field", ["call_id", "dispatch_token", "run_id"])
def test_wrong_attempt_identity_is_opaque(route: _Route, field: str) -> None:
    assert post(route, **{field: _id()}).status_code == 404
    assert not route.downloaded


@pytest.mark.parametrize(
    "changes", [{"name": "uncaptured"}, {"name": "../private"}, {"archive_id": _id()}, {"tenant_id": "foreign"}]
)
def test_arbitrary_archive_name_or_scope_cannot_be_selected(route: _Route, changes: dict[str, str]) -> None:
    assert post(route, **changes).status_code in {400, 404}
    assert not route.downloaded


@pytest.mark.parametrize("reason", ["finished", "closed", "native", "stale"])
def test_inactive_or_non_temporary_attempt_cannot_sign(route: _Route, reason: str) -> None:
    calls, body = route.services.agent_calls, route.body
    if reason == "finished":
        calls.finish_call(
            route.scope, body["call_id"], body["dispatch_token"], TerminalResult("done", CallStatus.SUCCEEDED)
        )
    elif reason == "closed":
        calls.close_parent(route.scope)
    elif reason == "native":
        route.start(TargetKind.DIFY)
    else:
        context_id = calls.get_call(route.scope, body["call_id"]).context_id
        assert context_id is not None
        with route.sessions.begin() as session:
            session.get_one(AgentCallContext, context_id).generation += 1
    assert post(route).status_code == 404
    assert not route.downloaded


def test_inner_auth_is_required(route: _Route) -> None:
    response = route.client.post(_PATH, json=route.body)
    assert response.status_code == 404
    assert not route.downloaded


@pytest.mark.parametrize("changed", ["tenant", "source", "payload"])
def test_invalid_tenant_or_source_seal_is_opaque(route: _Route, changed: str) -> None:
    invalid = seal_temporary_configuration(
        route.capture,
        secret=_SECRET,
        tenant_id=_id() if changed == "tenant" else route.scope.tenant_id,
        source_run_id=_id() if changed == "source" else route.scope.parent_run_id,
    )
    assert invalid is not None
    with route.sessions.begin() as session:
        parent = session.get_one(AgentCallParentRun, route.scope.parent_run_id)
        payload = dict(parent.config or {})
        original = payload["temporary_configuration"]
        assert isinstance(original, dict)
        capture: dict[str, JsonValue] = dict(original)
        capture["data"] = {"sealed": "invalid-ciphertext"} if changed == "payload" else invalid.data
        payload["temporary_configuration"] = capture
        parent.config = payload
    assert post(route).status_code == 404
    assert not route.downloaded
