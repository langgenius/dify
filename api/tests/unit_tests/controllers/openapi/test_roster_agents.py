"""Create, list, describe and publish standalone Agents: what each answers and the next step it names."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime

import pytest

from controllers.openapi import roster_agents
from controllers.openapi._models import (
    RosterAgentDescribeResponse,
)
from controllers.openapi.roster_agents import RosterAgentDescribeApi
from core.app.app_config.common.parameters_mapping import AppParametersDict, get_parameters_from_feature_dict
from enums import DeploymentEdition
from libs.pagination import PaginatedResult
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.app_composer_store import (
    AgentComposerSnapshot,
    AgentPublicationKind,
)
from services.agent.roster_directory import RosterAgentQuery, RosterAgentSummary
from services.entities.app_entities import CreateAppParams
from tests.unit_tests.controllers.openapi.conftest import openapi_handler

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_AGENT = RosterAgentSummary(
    agent_id="agent-1",
    app_id="app-1",
    name="Market watch",
    description="Follows prices",
    role="Analyst",
    published=True,
    draft_is_live=True,
    updated_at=datetime(2026, 12, 21),
    service_api_enabled=True,
)
_PARAMETERS = get_parameters_from_feature_dict(
    features_dict={"opening_statement": "Hello"},
    user_input_form=[{"text-input": {"label": "Market", "variable": "market", "required": True}}],
)


@dataclass
class _Directory:
    agent: RosterAgentSummary = _AGENT
    queries: list[RosterAgentQuery] = field(default_factory=list)

    def list_agents(self, context: RequestContext, query: RosterAgentQuery) -> PaginatedResult[RosterAgentSummary]:
        assert context == _CONTEXT
        self.queries.append(query)
        return PaginatedResult(items=[self.agent], total=3, page=query.page, per_page=query.limit)

    def get(self, context: RequestContext, app_id: str) -> RosterAgentSummary:
        assert context == _CONTEXT
        if app_id != self.agent.app_id:
            raise AgentAppNotFoundError
        return self.agent


@dataclass(frozen=True)
class _App:
    id: str
    name: str


@dataclass(frozen=True)
class _Detail:
    app: _App


@dataclass
class _Collection:
    error: Exception | None = None
    created: list[CreateAppParams] = field(default_factory=list)

    def create(self, context: RequestContext, params: CreateAppParams) -> _Detail:
        assert context == _CONTEXT
        if self.error is not None:
            raise self.error
        self.created.append(params)
        return _Detail(_App("app-1", params.name))


@dataclass(frozen=True)
class _Publication:
    publication_kind: AgentPublicationKind
    active_config_snapshot_id: str
    active_config_snapshot: AgentComposerSnapshot


@dataclass
class _Composer:
    kind: AgentPublicationKind = AgentPublicationKind.FIRST
    error: Exception | None = None
    published: list[tuple[str, str | None]] = field(default_factory=list)

    def publish(self, context: RequestContext, agent_id: str, version_note: str | None) -> _Publication:
        assert context == _CONTEXT
        if self.error is not None:
            raise self.error
        self.published.append((agent_id, version_note))
        return _Publication(self.kind, "version-1", AgentComposerSnapshot("version-1", 1, version_note, None, None))


@dataclass
class _AgentApps:
    directory: _Directory = field(default_factory=_Directory)
    collection: _Collection = field(default_factory=_Collection)
    composer: _Composer = field(default_factory=_Composer)


@dataclass
class _Definitions:
    def get_public_parameters(self, app_id: str) -> AppParametersDict:
        assert app_id == _AGENT.app_id
        return _PARAMETERS


@dataclass
class _Services:
    agent_apps: _AgentApps = field(default_factory=_AgentApps)
    app_definitions: _Definitions = field(default_factory=_Definitions)


@pytest.fixture
def agents(monkeypatch: pytest.MonkeyPatch) -> _AgentApps:
    services = _Services()
    monkeypatch.setattr(roster_agents, "application_services", lambda: services)
    return services.agent_apps


def _call(view: Callable[..., object], api: object, **kwargs: object) -> object:
    return openapi_handler(view)(api, _CONTEXT, **kwargs)


def _describe(app_id: str = "app-1") -> RosterAgentDescribeResponse:
    response = _call(RosterAgentDescribeApi.get, RosterAgentDescribeApi(), app_id=app_id)
    assert isinstance(response, RosterAgentDescribeResponse)
    return response


@pytest.mark.usefixtures("agents")
def test_a_published_agent_shows_what_a_run_takes() -> None:
    response = _describe()

    assert response.input_schema is not None
    assert response.input_schema["required"] == ["query", "inputs"]
    assert response.input_schema["properties"]["inputs"]["required"] == ["market"]
    assert response.parameters is not None
    assert response.parameters["opening_statement"] == "Hello"
    assert response.hints[0].op == "run.roster_agent"


@pytest.mark.parametrize(
    ("published", "service_api_enabled", "edition", "next_step"),
    [
        (False, False, DeploymentEdition.ENTERPRISE, "test.roster_agent"),
        (False, False, DeploymentEdition.COMMUNITY, "publish.roster_agent"),
        (True, False, DeploymentEdition.COMMUNITY, "set.service_api.agent"),
        (True, True, DeploymentEdition.COMMUNITY, "run.roster_agent"),
    ],
)
def test_describe_names_the_step_that_gets_the_agent_running(
    agents: _AgentApps,
    config_overrides: Callable[..., None],
    published: bool,
    service_api_enabled: bool,
    edition: DeploymentEdition,
    next_step: str,
) -> None:
    config_overrides(DEPLOYMENT_EDITION=edition)
    agents.directory.agent = replace(_AGENT, published=published, service_api_enabled=service_api_enabled)

    response = _describe()

    assert response.hints[0].op == next_step
    assert (response.input_schema is None) is not published
