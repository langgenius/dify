"""Create, list, describe and publish standalone Agents: what each answers and the next step it names."""

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime

import pytest

from controllers.common import call_agent_publication
from controllers.common.call_agent_publication import (
    CallAgentPublicationIncompleteHTTPError,
    CallAgentPublicationInvalidHTTPError,
)
from controllers.openapi import roster_agents
from controllers.openapi._models import (
    CreatedRosterAgentResponse,
    CreateRosterAgentPayload,
    PublishRosterAgentPayload,
    PublishRosterAgentResponse,
    RosterAgentDescribeResponse,
    RosterAgentListQuery,
    RosterAgentListResponse,
)
from controllers.openapi.roster_agents import RosterAgentDescribeApi, RosterAgentPublishApi, RosterAgentsApi
from core.app.app_config.common.parameters_mapping import AppParametersDict, get_parameters_from_feature_dict
from enums import DeploymentEdition
from libs.pagination import PaginatedResult
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNameConflictError, AgentAppNotFoundError
from services.agent.app_composer_store import (
    AgentComposerAgentMissingError,
    AgentComposerSnapshot,
    AgentComposerSnapshotMissingError,
    AgentPublicationChangedError,
    AgentPublicationHomeUnavailableError,
    AgentPublicationKind,
    AgentPublicationModelMissingError,
)
from services.agent.errors import (
    AgentModelNotConfiguredError,
    AgentNameConflictError,
    AgentNotFoundError,
    AgentVersionConflictError,
    AgentVersionNotFoundError,
    InvalidComposerConfigError,
)
from services.agent.roster_directory import RosterAgentQuery, RosterAgentSummary
from services.agent_call_publication import (
    CallAgentPublicationError,
    PublicationCheckResult,
    PublicationCheckStatus,
    incomplete_publication_check,
)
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


@pytest.mark.usefixtures("agents")
def test_an_unknown_agent_is_not_found() -> None:
    with pytest.raises(AgentNotFoundError):
        _describe("app-2")


def test_the_list_passes_every_filter_on_and_keeps_the_page(agents: _AgentApps) -> None:
    query = RosterAgentListQuery(page=2, limit=1, name="market", published=True)

    response = _call(RosterAgentsApi.get, RosterAgentsApi(), workspace_id="workspace-1", query=query)

    assert isinstance(response, RosterAgentListResponse)
    assert agents.directory.queries == [RosterAgentQuery(page=2, limit=1, name="market", published=True)]
    assert (response.page, response.total, response.has_more) == (2, 3, True)
    assert [row.app_id for row in response.data] == ["app-1"]


def _create(body: CreateRosterAgentPayload) -> object:
    return _call(RosterAgentsApi.post, RosterAgentsApi(), workspace_id="workspace-1", body=body)


def test_create_makes_an_agent_and_points_at_its_folder(agents: _AgentApps) -> None:
    answer = _create(CreateRosterAgentPayload(name="Market watch", role=" Analyst "))

    assert isinstance(answer, tuple)
    response, status = answer
    assert isinstance(response, CreatedRosterAgentResponse)
    assert (response.app_id, status) == ("app-1", 201)
    assert [hint.op for hint in response.hints or []] == ["export.roster_agent.package"]
    (params,) = agents.collection.created
    assert (params.mode, params.name, params.agent_role) == ("agent", "Market watch", "Analyst")


def test_create_says_when_the_name_is_taken(agents: _AgentApps) -> None:
    agents.collection.error = AgentAppNameConflictError()

    with pytest.raises(AgentNameConflictError):
        _create(CreateRosterAgentPayload(name="Market watch"))


def _publish() -> object:
    body = PublishRosterAgentPayload(version_note="Shorter")
    return _call(RosterAgentPublishApi.post, RosterAgentPublishApi(), app_id="app-1", body=body)


@pytest.mark.parametrize("kind", AgentPublicationKind)
def test_publish_says_whether_it_was_the_first(agents: _AgentApps, kind: AgentPublicationKind) -> None:
    agents.composer.kind = kind

    response = _publish()

    assert isinstance(response, PublishRosterAgentResponse)
    assert (response.version_id, response.version, response.first_publication) == (
        "version-1",
        1,
        kind is AgentPublicationKind.FIRST,
    )
    assert agents.composer.published == [("agent-1", "Shorter")]


@pytest.mark.parametrize(
    ("error", "answer"),
    [
        (AgentComposerAgentMissingError(), AgentNotFoundError),
        (AgentComposerSnapshotMissingError(), AgentVersionNotFoundError),
        (AgentPublicationModelMissingError(), AgentModelNotConfiguredError),
        (AgentPublicationChangedError(), AgentVersionConflictError),
        (AgentPublicationHomeUnavailableError(), InvalidComposerConfigError),
    ],
)
def test_each_refused_publication_has_its_own_answer(
    agents: _AgentApps, error: Exception, answer: type[Exception]
) -> None:
    agents.composer.error = error

    with pytest.raises(answer):
        _publish()


@pytest.mark.parametrize(
    ("report", "answer"),
    [
        (PublicationCheckResult(PublicationCheckStatus.INVALID), CallAgentPublicationInvalidHTTPError),
        (incomplete_publication_check(), CallAgentPublicationIncompleteHTTPError),
    ],
)
def test_an_agent_it_calls_that_is_unavailable_stops_the_publication(
    agents: _AgentApps,
    monkeypatch: pytest.MonkeyPatch,
    report: PublicationCheckResult,
    answer: type[Exception],
) -> None:
    def render(
        context: RequestContext, found: PublicationCheckResult, *, inline_edit_allowed: bool
    ) -> dict[str, object]:
        assert (context, found, inline_edit_allowed) == (_CONTEXT, report, False)
        return {"status": found.status.value}

    monkeypatch.setattr(call_agent_publication, "render_call_agent_check", render)
    agents.composer.error = CallAgentPublicationError(report)

    with pytest.raises(answer):
        _publish()
