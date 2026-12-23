"""Older versions of a standalone Agent, and the shared skills it uses."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import pytest

from controllers.common.errors import PaidPlanRequiredError
from controllers.openapi import roster_agent_skills, roster_agents
from controllers.openapi._errors import OpenApiError, SkillNotFound, VersionNotFound
from controllers.openapi._models import (
    PageQuery,
    RestoredRosterAgentResponse,
    RosterAgentSkillsPayload,
    RosterAgentSkillsResponse,
    RosterAgentVersionListResponse,
)
from controllers.openapi.roster_agent_skills import RosterAgentSkillsApi
from controllers.openapi.roster_agents import RosterAgentVersionRestoreApi, RosterAgentVersionsApi
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.errors import AgentNotFoundError
from services.agent.version_store import (
    AgentVersionPlanRequiredError,
    AgentVersionRestored,
    AgentVersionSummary,
    AgentVersionUnavailableError,
)
from services.skill_management_service import SkillManagementService, SkillManagementServiceError
from tests.unit_tests.controllers.openapi.conftest import openapi_handler

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_VERSION_ID = "11111111-1111-4111-8111-111111111111"
_SKILL_ID = "22222222-2222-4222-8222-222222222222"


@dataclass(frozen=True)
class _Agent:
    agent_id: str = "agent-1"


@dataclass
class _Directory:
    def get(self, context: RequestContext, app_id: str) -> _Agent:
        assert context == _CONTEXT
        if app_id != "app-1":
            raise AgentAppNotFoundError
        return _Agent()


@dataclass
class _AgentApps:
    directory: _Directory = field(default_factory=_Directory)


def _summary(number: int) -> AgentVersionSummary:
    return AgentVersionSummary(
        id=f"version-{number}",
        agent_id="agent-1",
        version=number,
        display_version=number,
        snapshot_version=number + 1,
        summary=None,
        version_note=None,
        created_by="account-1",
        created_at=number,
    )


@dataclass
class _Versions:
    error: Exception | None = None
    restored: list[tuple[str, str]] = field(default_factory=list)

    def list_versions(self, context: RequestContext, agent_id: str) -> list[AgentVersionSummary]:
        assert (context, agent_id) == (_CONTEXT, "agent-1")
        return [_summary(number) for number in (3, 2, 1)]

    def restore_version(self, context: RequestContext, agent_id: str, version_id: str) -> AgentVersionRestored:
        assert context == _CONTEXT
        if self.error is not None:
            raise self.error
        self.restored.append((agent_id, version_id))
        return AgentVersionRestored("success", "live-1", "draft-1", version_id)


@dataclass
class _Services:
    agent_apps: _AgentApps = field(default_factory=_AgentApps)
    agent_versions: _Versions = field(default_factory=_Versions)


@pytest.fixture(autouse=True)
def services(monkeypatch: pytest.MonkeyPatch) -> _Services:
    services = _Services()
    monkeypatch.setattr(roster_agents, "application_services", lambda: services)
    monkeypatch.setattr(roster_agent_skills, "application_services", lambda: services)
    return services


def _call(view: Callable[..., object], api: object, *, app_id: str = "app-1", **kwargs: object) -> object:
    return openapi_handler(view)(api, _CONTEXT, app_id=app_id, **kwargs)


def _restore(version_id: str = _VERSION_ID) -> object:
    return _call(RosterAgentVersionRestoreApi.post, RosterAgentVersionRestoreApi(), version_id=version_id)


def test_versions_come_newest_first_in_pages() -> None:
    page = _call(RosterAgentVersionsApi.get, RosterAgentVersionsApi(), query=PageQuery(page=1, limit=2))

    assert isinstance(page, RosterAgentVersionListResponse)
    assert [row.version for row in page.data] == [4, 3]
    assert (page.total, page.has_more) == (3, True)


def test_restoring_puts_the_version_in_the_draft(services: _Services) -> None:
    restored = _restore()

    assert isinstance(restored, RestoredRosterAgentResponse)
    assert restored.version_id == _VERSION_ID
    assert services.agent_versions.restored == [("agent-1", _VERSION_ID)]


@pytest.mark.parametrize(
    ("raised", "answered"),
    [
        (AgentVersionUnavailableError(), VersionNotFound),
        (AgentVersionPlanRequiredError(), PaidPlanRequiredError),
    ],
)
def test_a_version_that_cannot_be_restored_says_why(
    services: _Services, raised: Exception, answered: type[Exception]
) -> None:
    services.agent_versions.error = raised

    with pytest.raises(answered):
        _restore()


def test_an_id_that_is_no_id_is_not_found(services: _Services) -> None:
    with pytest.raises(VersionNotFound):
        _restore("latest")
    assert services.agent_versions.restored == []


@dataclass
class _Bindings:
    """The service's own store of which skills an Agent uses."""

    skill_ids: list[str] = field(default_factory=list)
    error: SkillManagementServiceError | None = None

    def listed(self, _service: SkillManagementService, *, tenant_id: str, agent_id: str) -> dict[str, object]:
        assert (tenant_id, agent_id) == ("workspace-1", "agent-1")
        return {"data": [_skill(skill_id) for skill_id in self.skill_ids]}

    def replaced(
        self, _service: SkillManagementService, *, tenant_id: str, user_id: str, agent_id: str, skill_ids: list[str]
    ) -> None:
        assert (tenant_id, user_id, agent_id) == ("workspace-1", "account-1", "agent-1")
        if self.error is not None:
            raise self.error
        self.skill_ids = skill_ids


def _skill(skill_id: str) -> dict[str, object]:
    return {
        "id": skill_id,
        "name": "expense-sop",
        "display_name": "Expense SOP",
        "description": "How to file expenses",
        "icon": "",
        "tags": [],
        "updated_at": 1,
        "latest_published_version_id": "ver-1",
        "priority": 0,
        "status": "published",
        "file_count": 1,
    }


@pytest.fixture
def bindings(monkeypatch: pytest.MonkeyPatch) -> _Bindings:
    bindings = _Bindings()
    monkeypatch.setattr(
        SkillManagementService, "list_agent_bindings", lambda service, **kwargs: bindings.listed(service, **kwargs)
    )
    monkeypatch.setattr(
        SkillManagementService, "replace_agent_bindings", lambda service, **kwargs: bindings.replaced(service, **kwargs)
    )
    return bindings


def _choose(*skill_ids: str, app_id: str = "app-1") -> object:
    body = RosterAgentSkillsPayload(skill_ids=list(skill_ids))
    return _call(RosterAgentSkillsApi.put, RosterAgentSkillsApi(), app_id=app_id, body=body)


def test_the_skills_sent_are_the_whole_list(bindings: _Bindings) -> None:
    chosen = _choose(_SKILL_ID)

    assert isinstance(chosen, RosterAgentSkillsResponse)
    assert [skill.id for skill in chosen.data] == [_SKILL_ID]
    assert _call(RosterAgentSkillsApi.get, RosterAgentSkillsApi()) == chosen

    _choose()
    assert bindings.skill_ids == []


def test_a_refused_choice_keeps_the_services_reason(bindings: _Bindings) -> None:
    bindings.error = SkillManagementServiceError("duplicate_skill_binding", "skill binding list contains duplicates")

    with pytest.raises(OpenApiError, match="duplicates"):
        _choose(_SKILL_ID, _SKILL_ID)


@pytest.mark.usefixtures("bindings")
def test_an_unknown_skill_or_agent_is_not_found() -> None:
    with pytest.raises(SkillNotFound):
        _choose("expense-sop")
    with pytest.raises(AgentNotFoundError):
        _choose(_SKILL_ID, app_id="app-2")
