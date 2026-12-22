"""What the steps of an app folder name elsewhere in the workspace: standalone Agents and knowledge bases.

A folder writes a reference an agent can look up and a person can read; the app stores the real one. Each kind has two
operations, and each runs at one point only: ``shown`` when an app becomes a folder, ``found`` when a folder becomes
an app. A new kind is one class here and one line where ``FolderReferences`` is built. Accounts and keys are no
references: a folder never chooses one (``package_folder_accounts``).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from itertools import starmap
from typing import Any, Final, Protocol, override

from domain.workflow.agent_node import iter_agent_v2_nodes
from graphon.enums import BuiltinNodeTypes
from libs.uuid_utils import uuid_value
from machinery.context import RequestContext
from models.agent import WorkflowAgentBindingType
from services.agent.dsl_entities import AGENT_NODE_JOB_DSL_KEY, AGENT_PACKAGE_REF_KEY
from services.agent.roster_directory import RosterAgentSummary
from services.app.package_folder import Folder, folder_graph, with_graph
from services.app.package_folder_issues import FolderIssue, FolderIssueCode

_BINDING_KEY: Final = "agent_binding"
_BINDING_TYPE_KEY: Final = "binding_type"
_AGENT_ID_KEY: Final = "agent_id"
_AGENT_KEY: Final = "agent"
_APP_ID_KEY: Final = "app_id"
_NAME_KEY: Final = "name"
_DATASET_IDS_KEY: Final = "dataset_ids"

type _Graph = Mapping[str, Any]
type _Data = Mapping[str, Any]


@dataclass(frozen=True)
class FoundReferences:
    graph: _Graph
    issues: tuple[FolderIssue, ...] = ()


class ReferenceKind(Protocol):
    def shown(self, context: RequestContext, graph: _Graph) -> _Graph:
        """The stored ``graph`` with each reference of this kind as a folder writes it."""
        ...

    def found(self, context: RequestContext, graph: _Graph, *, saved: _Graph, shown: _Graph) -> FoundReferences:
        """The folder's ``graph`` with each reference as the app stores it, and a problem for each that names nothing
        the caller may use.

        ``saved`` is the stored graph the folder was edited from and ``shown`` is what this kind made of it, so a
        reference nobody touched keeps its stored form. Precondition: ``graph`` is completed and well formed.
        """
        ...


class FolderReferences:
    def __init__(self, *kinds: ReferenceKind) -> None:
        self._kinds = kinds

    def shown(self, context: RequestContext, folder: Folder) -> Folder:
        """``folder``, made by the server from an app, as an agent gets it."""
        graph = saved = folder_graph(folder)
        for kind in self._kinds:
            graph = kind.shown(context, graph)
        return folder if graph == saved else with_graph(folder, graph)

    def found(
        self, context: RequestContext, folder: Folder, *, saved: Folder, shown: Folder
    ) -> tuple[Folder, list[FolderIssue]]:
        """``folder`` as the app stores it, with the problems of every kind. ``shown`` is ``shown(saved)``."""
        graph = sent = folder_graph(folder)
        issues: list[FolderIssue] = []
        for kind in self._kinds:
            found = kind.found(context, graph, saved=folder_graph(saved), shown=folder_graph(shown))
            graph = found.graph
            issues.extend(found.issues)
        return (folder if graph == sent else with_graph(folder, graph)), issues


class StandaloneAgents(Protocol):
    def usable(self, context: RequestContext, app_ids: Collection[str]) -> Mapping[str, RosterAgentSummary]:
        """The Agents the caller's own list shows among ``app_ids``, by app id."""
        ...

    def visible(self, context: RequestContext, agent_ids: Collection[str]) -> Mapping[str, RosterAgentSummary]:
        """The Agents the caller's own list shows among ``agent_ids``, by Agent id."""
        ...

    def callable_ids(self, context: RequestContext, agent_ids: Collection[str]) -> Collection[str]:
        """Those of ``agent_ids`` a workflow step can run now, whoever may see them."""
        ...


class LinkedAgents(ReferenceKind):
    """The standalone Agent a step uses: ``agent: {app_id, name}`` in a folder, its Agent id in the app.

    ``app_id`` decides; ``name`` is there to be read. A link to an Agent the caller may not see is shown as stored,
    without its app id and name, and stays while nobody touches it. A step that names no Agent is saved without one, as
    on the canvas. One that names an Agent which cannot be linked stops the save, so a mistyped id never
    undoes a working link.
    """

    def __init__(self, *, agents: StandaloneAgents) -> None:
        self._agents = agents

    @override
    def shown(self, context: RequestContext, graph: _Graph) -> _Graph:
        links = {step_id: agent_id for step_id, data in iter_agent_v2_nodes(graph) if (agent_id := _linked_id(data))}
        visible = self._agents.visible(context, set(links.values())) if links else {}
        written = {
            step_id: {
                _BINDING_TYPE_KEY: WorkflowAgentBindingType.ROSTER_AGENT.value,
                _AGENT_KEY: {_APP_ID_KEY: agent.app_id, _NAME_KEY: agent.name},
            }
            for step_id, agent_id in links.items()
            if (agent := visible.get(agent_id)) is not None
        }
        if not written:
            return graph
        return _with_step_data(
            graph, lambda step_id, data: {**data, _BINDING_KEY: written[step_id]} if step_id in written else data
        )

    @override
    def found(self, context: RequestContext, graph: _Graph, *, saved: _Graph, shown: _Graph) -> FoundReferences:
        sent = {
            step_id: binding
            for step_id, data in iter_agent_v2_nodes(graph)
            if AGENT_PACKAGE_REF_KEY not in (binding := _binding(data))
        }
        saved_links = {step_id: _binding(data) for step_id, data in iter_agent_v2_nodes(saved) if _linked_id(data)}
        shown_bindings = {step_id: _binding(data) for step_id, data in iter_agent_v2_nodes(shown)}
        kept = {
            step_id: saved_links[step_id]
            for step_id, binding in sent.items()
            if step_id in saved_links
            and (
                _names_the_same(binding, shown_bindings[step_id])
                # Exported before this Agent was shared with the caller.
                or (_AGENT_KEY not in binding and binding.get(_AGENT_ID_KEY) == saved_links[step_id][_AGENT_ID_KEY])
            )
        }
        kept_ids = {binding[_AGENT_ID_KEY] for binding in kept.values()}
        callable_ids = self._agents.callable_ids(context, kept_ids) if kept_ids else ()
        chosen = {
            step_id: app_id
            for step_id, binding in sent.items()
            if step_id not in kept and (app_id := _app_id(binding)) is not None
        }
        usable = self._agents.usable(context, set(chosen.values())) if chosen else {}
        agents = {step_id: usable[app_id] for step_id, app_id in chosen.items() if app_id in usable}
        bindings = {step_id: kept.get(step_id) or _link_to(agents.get(step_id)) for step_id in sent}
        problems = [
            *(_lost_agent(step_id) for step_id, binding in kept.items() if binding[_AGENT_ID_KEY] not in callable_ids),
            *(
                _link_problem(step_id, binding, agents.get(step_id))
                for step_id, binding in sent.items()
                if step_id not in kept
            ),
            *(
                _two_agents(step_id)
                for step_id, data in iter_agent_v2_nodes(graph)
                if AGENT_PACKAGE_REF_KEY in _binding(data) and _AGENT_KEY in _binding(data)
            ),
        ]
        return FoundReferences(
            _with_step_data(
                graph, lambda step_id, data: _bound(data, bindings[step_id]) if step_id in bindings else data
            ),
            tuple(problem for problem in problems if problem is not None),
        )


def _binding(data: _Data) -> Mapping[str, Any]:
    binding = data.get(_BINDING_KEY)
    return binding if isinstance(binding, Mapping) else {}


def _linked_id(data: _Data) -> str | None:
    """The Agent id of a stored link; None for a step with an Agent of its own or none."""
    binding = _binding(data)
    agent_id = binding.get(_AGENT_ID_KEY)
    is_link = binding.get(_BINDING_TYPE_KEY) == WorkflowAgentBindingType.ROSTER_AGENT
    return agent_id if is_link and isinstance(agent_id, str) else None


def _names_the_same(binding: Mapping[str, Any], shown: Mapping[str, Any]) -> bool:
    """Whether a step still names the Agent it showed. Leaving a part out changes nothing, and a new name alone is
    another Agent."""
    agent, shown_agent = binding.get(_AGENT_KEY), shown.get(_AGENT_KEY)
    if not isinstance(agent, Mapping) or not isinstance(shown_agent, Mapping):
        return binding == shown
    if agent.get(_APP_ID_KEY):
        return agent[_APP_ID_KEY] == shown_agent[_APP_ID_KEY]
    return bool(agent) and agent.get(_NAME_KEY) == shown_agent[_NAME_KEY]


def _named_agent(binding: Mapping[str, Any]) -> Mapping[str, Any]:
    agent = binding.get(_AGENT_KEY)
    return agent if isinstance(agent, Mapping) else {}


def _app_id(binding: Mapping[str, Any]) -> str | None:
    """The app id a step chose, as the database writes it; None for none and for text that is no id."""
    app_id = _named_agent(binding).get(_APP_ID_KEY)
    try:
        return uuid_value(app_id) if isinstance(app_id, str) else None
    except ValueError:
        return None


def _link_to(agent: RosterAgentSummary | None) -> dict[str, str] | None:
    if agent is None:
        return None
    return {_BINDING_TYPE_KEY: WorkflowAgentBindingType.ROSTER_AGENT.value, _AGENT_ID_KEY: agent.agent_id}


def _bound(data: _Data, binding: Mapping[str, Any] | None) -> _Data:
    if binding is not None:
        return {**data, _BINDING_KEY: binding}
    return {key: value for key, value in data.items() if key not in (_BINDING_KEY, AGENT_NODE_JOB_DSL_KEY)}


def _lost_agent(step_id: str) -> FolderIssue:
    return FolderIssue.of_step(
        FolderIssueCode.AGENT_UNUSABLE,
        f"Step {step_id!r} is linked to a standalone Agent that is gone or has no published version; choose another "
        "one that get.roster_agent lists, or publish it",
        step_id,
        _BINDING_KEY,
    )


def _two_agents(step_id: str) -> FolderIssue:
    return FolderIssue.of_step(
        FolderIssueCode.AGENT_UNUSABLE,
        f"Step {step_id!r} names an Agent of its own (package_ref) and a standalone one (agent); keep one of them",
        step_id,
        _BINDING_KEY,
    )


def _link_problem(step_id: str, binding: Mapping[str, Any], agent: RosterAgentSummary | None) -> FolderIssue | None:
    if agent is not None:
        if agent.published:
            return None
        return FolderIssue.of_step(
            FolderIssueCode.AGENT_UNUSABLE,
            f"Step {step_id!r} uses the standalone Agent {agent.name!r}, which is not published; publish it first "
            "with publish.roster_agent",
            step_id,
            _BINDING_KEY,
        )
    named = _named_agent(binding)
    if named.get(_APP_ID_KEY) or binding.get(_AGENT_ID_KEY):
        return FolderIssue.of_step(
            FolderIssueCode.AGENT_UNUSABLE,
            f"Step {step_id!r} uses a standalone Agent that is not in this workspace or is not shared with you; write "
            "agent_binding.agent.app_id as get.roster_agent lists it",
            step_id,
            _BINDING_KEY,
        )
    name = named.get(_NAME_KEY)
    wanted = f"names the Agent {name!r} but not which one it is" if name else "has no Agent"
    return FolderIssue.of_step(
        FolderIssueCode.AGENT_NOT_CHOSEN,
        f"Step {step_id!r} {wanted}, so it is saved without one and cannot run. Write agent_binding.agent.app_id of a "
        "standalone Agent that get.roster_agent lists, or give the step its own Agent (binding_type inline_agent)",
        step_id,
        _BINDING_KEY,
    )


class KnowledgeBases(Protocol):
    def usable(self, context: RequestContext, references: Collection[str]) -> Mapping[str, str]:
        """Those of ``references`` that name a knowledge base the caller may use, each with the form an export writes.

        A reference is a plain id, as ``get.knowledge_base`` lists it, or already that form.
        """
        ...


class SearchedKnowledge(ReferenceKind):
    """The knowledge bases a step searches, listed by id in ``dataset_ids``.

    A folder may write a plain id or the form an app export gives it. The second is what is saved and compared, so the
    same knowledge base is never a change. One the caller cannot use is saved as sent, as on the canvas, and reported.
    """

    def __init__(self, *, knowledge_bases: KnowledgeBases) -> None:
        self._knowledge_bases = knowledge_bases

    @override
    def shown(self, context: RequestContext, graph: _Graph) -> _Graph:
        return graph

    @override
    def found(self, context: RequestContext, graph: _Graph, *, saved: _Graph, shown: _Graph) -> FoundReferences:
        searched = list(_searched(graph))
        references = {reference for _, _, reference in searched}
        usable = self._knowledge_bases.usable(context, references) if references else {}
        listed: dict[str, dict[int, str]] = {}
        for step_id, index, reference in searched:
            listed.setdefault(step_id, {})[index] = usable.get(reference, reference)
        return FoundReferences(
            _with_step_data(
                graph,
                lambda step_id, data: (
                    {
                        **data,
                        _DATASET_IDS_KEY: list(starmap(listed[step_id].get, enumerate(data[_DATASET_IDS_KEY]))),
                    }
                    if step_id in listed
                    else data
                ),
            ),
            tuple(
                FolderIssue.of_step(
                    FolderIssueCode.KNOWLEDGE_BASE_UNUSABLE,
                    f"Step {step_id!r} searches knowledge base {reference!r}, which is not in this workspace or is not "
                    "shared with you; get.knowledge_base lists the ones you can use",
                    step_id,
                    _DATASET_IDS_KEY,
                    index,
                )
                for step_id, index, reference in searched
                if reference not in usable
            ),
        )


def _searched(graph: _Graph) -> Iterator[tuple[str, int, str]]:
    """Each knowledge base a step searches: the step's id, the place in its list and the reference."""
    for node in graph.get("nodes") or []:
        listed = node["data"].get(_DATASET_IDS_KEY)
        if node["data"].get("type") == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL and isinstance(listed, list):
            yield from (
                (node["id"], index, reference) for index, reference in enumerate(listed) if isinstance(reference, str)
            )


def _with_step_data(graph: _Graph, change: Callable[[str, _Data], _Data]) -> _Graph:
    return {**graph, "nodes": [{**node, "data": change(node["id"], node["data"])} for node in graph["nodes"]]}
