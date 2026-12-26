from collections.abc import Collection, Mapping
from dataclasses import dataclass, field

import pytest

from machinery.context import RequestContext
from services.app.package_folder_issues import FolderIssueCode
from services.app.package_folder_references import FoundReferences, LinkedAgents, SearchedKnowledge
from tests.helpers.unit.services.roster_agents import RosterAgentsInMemory, make_roster_agent_summary

_CONTEXT = RequestContext("request-1", None, "account-1", "workspace-1")
_DESK = make_roster_agent_summary(agent_id="agent-1", app_id="11111111-1111-4111-8111-11111111111a", name="Desk")
_TRAVEL = make_roster_agent_summary(agent_id="agent-2", app_id="22222222-2222-4222-8222-222222222222", name="Travel")
_DRAFT = make_roster_agent_summary(
    agent_id="agent-3", app_id="33333333-3333-4333-8333-333333333333", name="Draft", published=False
)
_NO_BINDING: Mapping[str, object] = {}
_UNKNOWN_APP = "44444444-4444-4444-8444-444444444444"
_LINK: Mapping[str, object] = {
    "binding_type": "roster_agent",
    "agent_id": "agent-1",
    "current_snapshot_id": "version-7",
}


def _graph(binding: object | None, **data: object) -> dict[str, object]:
    own = {} if binding is None else {"agent_binding": binding}
    agent = {"type": "agent", "version": "2", "agent_node_kind": "dify_agent", **data, **own}
    return {"nodes": [{"id": "start", "data": {"type": "start"}}, {"id": "desk", "data": agent}], "edges": []}


def _written(**agent: object) -> dict[str, object]:
    return {"binding_type": "roster_agent", "agent": agent}


def _found(
    sent: object | None, *, saved: object | None = _LINK, unseen: Collection[str] = (), **data: object
) -> FoundReferences:
    kind = LinkedAgents(agents=RosterAgentsInMemory([_DESK, _TRAVEL, _DRAFT], unseen=unseen))
    stored = _graph(saved)
    return kind.found(_CONTEXT, _graph(sent, **data), saved=stored, shown=kind.shown(_CONTEXT, stored))


def test_a_link_is_shown_by_the_app_id_and_name_of_its_agent() -> None:
    kind = LinkedAgents(agents=RosterAgentsInMemory([_DESK]))

    assert kind.shown(_CONTEXT, _graph(_LINK)) == _graph(_written(app_id=_DESK.app_id, name="Desk"))


def test_a_link_to_an_agent_the_caller_cannot_see_is_shown_as_stored_and_kept() -> None:
    kind = LinkedAgents(agents=RosterAgentsInMemory([_DESK], unseen=[_DESK.app_id]))
    stored = _graph(_LINK)

    assert kind.shown(_CONTEXT, stored) == stored
    assert kind.found(_CONTEXT, stored, saved=stored, shown=stored) == FoundReferences(stored)


def test_a_step_that_names_two_agents_stops_the_save() -> None:
    both = {"binding_type": "roster_agent", "package_ref": "desk", "agent": {"app_id": _TRAVEL.app_id}}

    assert [(issue.code, issue.stops_save) for issue in _found(both).issues] == [(FolderIssueCode.AGENT_UNUSABLE, True)]


def test_a_link_to_an_agent_that_is_gone_is_shown_as_stored_and_stops_the_save() -> None:
    kind = LinkedAgents(agents=RosterAgentsInMemory([]))
    stored = _graph(_LINK)

    assert kind.shown(_CONTEXT, stored) == stored
    found = kind.found(_CONTEXT, stored, saved=stored, shown=stored)
    assert [(issue.code, issue.stops_save) for issue in found.issues] == [(FolderIssueCode.AGENT_UNUSABLE, True)]


@pytest.mark.parametrize("app_id", [_TRAVEL.app_id, _TRAVEL.app_id.upper()])
@pytest.mark.parametrize("saved", [None, _LINK, {"binding_type": "inline_agent", "package_ref": "desk"}])
def test_the_app_id_links_a_step_whatever_it_used_before(app_id: str, saved: object | None) -> None:
    found = _found(_written(app_id=app_id, name="any name"), saved=saved)

    assert found == FoundReferences(_graph({"binding_type": "roster_agent", "agent_id": "agent-2"}))


@pytest.mark.parametrize(
    "agent",
    [
        {"app_id": _DESK.app_id, "name": "Desk"},
        {"app_id": _DESK.app_id},
        {"app_id": _DESK.app_id, "name": "Renamed since"},
        {"name": "Desk"},
    ],
)
def test_a_link_nobody_changed_keeps_its_stored_form(agent: dict[str, object]) -> None:
    assert _found(_written(**agent)) == FoundReferences(_graph(_LINK))


@pytest.mark.parametrize(
    ("sent", "unseen"),
    [
        (_written(app_id=_UNKNOWN_APP), ()),
        (_written(app_id="travel-desk"), ()),
        (_written(app_id=5), ()),
        (_written(app_id=_TRAVEL.app_id), (_TRAVEL.app_id,)),
        (_written(app_id=_DRAFT.app_id), ()),
        ({"binding_type": "roster_agent", "agent_id": "agent-2"}, ()),
    ],
)
def test_an_agent_that_cannot_be_linked_stops_the_save_so_a_working_link_is_never_undone(
    sent: object, unseen: Collection[str]
) -> None:
    [issue] = _found(sent, unseen=unseen).issues

    assert (issue.code, issue.stops_save, issue.node_id) == (FolderIssueCode.AGENT_UNUSABLE, True, "desk")


@pytest.mark.parametrize(
    "sent", [None, _NO_BINDING, {"binding_type": "inline_agent"}, _written(), _written(name="Travel"), _written(name=5)]
)
def test_a_step_that_chose_no_agent_is_saved_without_one_and_reported(sent: object | None) -> None:
    found = _found(sent, agent_task="Plan a trip", agent_job={"workflow_prompt": "Plan a trip"})

    assert found.graph == _graph(None, agent_task="Plan a trip")
    assert [(issue.code, issue.stops_save) for issue in found.issues] == [(FolderIssueCode.AGENT_NOT_CHOSEN, False)]


def test_a_step_with_an_agent_of_its_own_is_left_alone() -> None:
    own = {"binding_type": "inline_agent", "package_ref": "desk"}

    assert _found(own) == FoundReferences(_graph(own))


@dataclass
class _Knowledge:
    mine: Collection[str]
    asked: list[Collection[str]] = field(default_factory=list)

    def usable(self, context: RequestContext, references: Collection[str]) -> Mapping[str, str]:
        assert context == _CONTEXT
        self.asked.append(references)
        return {reference: f"exported {reference}" for reference in references if reference in self.mine}


def test_knowledge_bases_are_saved_as_an_export_writes_them_and_one_the_caller_cannot_use_is_reported() -> None:
    data = {"type": "knowledge-retrieval", "dataset_ids": ["mine", "theirs", 7]}
    graph = {"nodes": [{"id": "search", "data": data}]}
    knowledge = _Knowledge(mine=["mine"])

    found = SearchedKnowledge(knowledge_bases=knowledge).found(_CONTEXT, graph, saved=graph, shown=graph)

    saved = {**data, "dataset_ids": ["exported mine", "theirs", 7]}
    assert found.graph == {"nodes": [{"id": "search", "data": saved}]}
    assert [(issue.code, issue.loc) for issue in found.issues] == [
        (FolderIssueCode.KNOWLEDGE_BASE_UNUSABLE, ("nodes", "search", "data", "dataset_ids", 1))
    ]
    assert not found.issues[0].stops_save
    assert knowledge.asked == [{"mine", "theirs"}]
