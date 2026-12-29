"""The shared skills of a standalone Agent: the whole list is read and replaced for the Agent behind the App."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime

import pytest

from controllers.openapi import roster_agent_skills
from controllers.openapi._errors import SkillNotFound
from controllers.openapi._models import RosterAgentSkillsPayload, RosterAgentSkillsResponse
from controllers.openapi.roster_agent_skills import RosterAgentSkillsApi
from machinery.context import RequestContext
from services.agent.agent_app_contracts import AgentAppNotFoundError
from services.agent.errors import AgentNotFoundError
from services.agent.roster_directory import RosterAgentSummary
from services.skill_management_service import SkillManagementService
from tests.unit_tests.controllers.openapi.conftest import openapi_handler

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_SKILL_ID = "11111111-1111-4111-8111-111111111111"
_AGENT = RosterAgentSummary(
    agent_id="agent-1",
    app_id="app-1",
    name="Market watch",
    description="",
    role="",
    published=False,
    draft_is_live=False,
    updated_at=datetime(2026, 12, 24),
    service_api_enabled=False,
)


@dataclass
class _Directory:
    def get(self, context: RequestContext, app_id: str) -> RosterAgentSummary:
        assert context == _CONTEXT
        if app_id != _AGENT.app_id:
            raise AgentAppNotFoundError
        return replace(_AGENT)


@dataclass
class _AgentApps:
    directory: _Directory = field(default_factory=_Directory)


@dataclass
class _Services:
    agent_apps: _AgentApps = field(default_factory=_AgentApps)


@dataclass
class _Bindings:
    skill_ids: list[str] = field(default_factory=list)

    def read(self, _service: object, *, tenant_id: str, agent_id: str) -> Mapping[str, object]:
        assert (tenant_id, agent_id) == ("workspace-1", "agent-1")
        return {"data": [_row(skill_id) for skill_id in self.skill_ids]}

    def write(self, _service: object, *, tenant_id: str, user_id: str, agent_id: str, skill_ids: Sequence[str]) -> None:
        assert (tenant_id, user_id, agent_id) == ("workspace-1", "account-1", "agent-1")
        self.skill_ids = list(skill_ids)


def _row(skill_id: str) -> dict[str, object]:
    tags: list[str] = []
    return {
        "id": skill_id,
        "name": "reports",
        "display_name": "Reports",
        "description": "Writes reports",
        "icon": None,
        "tags": tags,
        "updated_at": 1,
        "latest_published_version_id": None,
    }


@pytest.fixture
def bindings(monkeypatch: pytest.MonkeyPatch) -> _Bindings:
    bindings = _Bindings()
    monkeypatch.setattr(roster_agent_skills, "application_services", _Services)
    monkeypatch.setattr(SkillManagementService, "list_agent_bindings", lambda *a, **k: bindings.read(*a, **k))
    monkeypatch.setattr(SkillManagementService, "replace_agent_bindings", lambda *a, **k: bindings.write(*a, **k))
    return bindings


def _call(view: Callable[..., object], app_id: str = "app-1", **kwargs: object) -> list[str]:
    response = openapi_handler(view)(RosterAgentSkillsApi(), _CONTEXT, app_id=app_id, **kwargs)
    assert isinstance(response, RosterAgentSkillsResponse)
    return [skill.id for skill in response.data]


def _set(*skill_ids: str, app_id: str = "app-1") -> list[str]:
    return _call(RosterAgentSkillsApi.put, app_id, body=RosterAgentSkillsPayload(skill_ids=list(skill_ids)))


@pytest.mark.usefixtures("bindings")
def test_the_list_sent_becomes_the_whole_list() -> None:
    assert _set(_SKILL_ID) == [_SKILL_ID]
    assert _call(RosterAgentSkillsApi.get) == [_SKILL_ID]
    assert _set() == []


def test_an_id_that_is_no_uuid_changes_nothing(bindings: _Bindings) -> None:
    bindings.skill_ids = [_SKILL_ID]

    with pytest.raises(SkillNotFound):
        _set("reports")

    assert bindings.skill_ids == [_SKILL_ID]


def test_an_unknown_agent_is_not_found(bindings: _Bindings) -> None:
    with pytest.raises(AgentNotFoundError):
        _call(RosterAgentSkillsApi.get, "app-2")
    with pytest.raises(AgentNotFoundError):
        _set(_SKILL_ID, app_id="app-2")

    assert bindings.skill_ids == []
