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

from domain.app_folder.agent_links import BINDING_KEY, AgentChoice, LinkProblem, linked_agent_id, with_shown_link
from domain.app_folder.document import AppFolder
from domain.workflow.agent_node import iter_agent_v2_nodes
from graphon.enums import BuiltinNodeTypes
from machinery.context import RequestContext
from services.agent.roster_directory import RosterAgentSummary
from services.app.package_folder_issues import FolderIssue, FolderIssueCode

_DATASET_IDS_KEY: Final = "dataset_ids"
_SAVED_WITHOUT_AGENT: Final = (
    ", so it is saved without one and cannot run. Write agent_binding.agent.app_id of a standalone Agent that "
    "get.roster_agent lists, or give the step its own Agent (binding_type inline_agent)"
)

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

    def shown(self, context: RequestContext, folder: AppFolder) -> AppFolder:
        """``folder``, made by the server from an app, as an agent gets it."""
        graph = saved = folder.graph
        for kind in self._kinds:
            graph = kind.shown(context, graph)
        return folder if graph == saved else folder.with_graph(graph)

    def found(
        self, context: RequestContext, folder: AppFolder, *, saved: AppFolder, shown: AppFolder
    ) -> tuple[AppFolder, list[FolderIssue]]:
        """``folder`` as the app stores it, with the problems of every kind. ``shown`` is ``shown(saved)``."""
        graph = sent = folder.graph
        issues: list[FolderIssue] = []
        for kind in self._kinds:
            found = kind.found(context, graph, saved=saved.graph, shown=shown.graph)
            graph = found.graph
            issues.extend(found.issues)
        return (folder if graph == sent else folder.with_graph(graph)), issues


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
    """The standalone Agent a step uses (``domain.app_folder.agent_links``).

    A step that names no Agent is saved without one, as on the canvas. One that names an Agent which cannot be linked
    stops the save, so a mistyped id never undoes a working link.
    """

    def __init__(self, *, agents: StandaloneAgents) -> None:
        self._agents = agents

    @override
    def shown(self, context: RequestContext, graph: _Graph) -> _Graph:
        links = {step_id: linked for step_id, data in iter_agent_v2_nodes(graph) if (linked := linked_agent_id(data))}
        visible = self._agents.visible(context, set(links.values())) if links else {}
        agents = {step_id: visible[agent_id] for step_id, agent_id in links.items() if agent_id in visible}
        if not agents:
            return graph
        return _with_step_data(
            graph, lambda step_id, data: with_shown_link(data, agents[step_id]) if step_id in agents else data
        )

    @override
    def found(self, context: RequestContext, graph: _Graph, *, saved: _Graph, shown: _Graph) -> FoundReferences:
        saved_steps, shown_steps = dict(iter_agent_v2_nodes(saved)), dict(iter_agent_v2_nodes(shown))
        choices = {
            step_id: AgentChoice.of(data, saved=saved_steps.get(step_id, {}), shown=shown_steps.get(step_id, {}))
            for step_id, data in iter_agent_v2_nodes(graph)
        }
        kept = {agent_id for choice in choices.values() if (agent_id := choice.kept_agent_id)}
        callable_ids = self._agents.callable_ids(context, kept) if kept else ()
        chosen = {app_id for choice in choices.values() if (app_id := choice.app_id)}
        usable = self._agents.usable(context, chosen) if chosen else {}
        agents = {step_id: usable.get(choice.app_id) if choice.app_id else None for step_id, choice in choices.items()}
        return FoundReferences(
            _with_step_data(
                graph, lambda step_id, data: choices[step_id].stored(agents[step_id]) if step_id in choices else data
            ),
            tuple(
                _link_issue(step_id, problem, name=agent.name if agent is not None else choice.name)
                for step_id, choice in choices.items()
                for agent in (agents[step_id],)
                if (problem := choice.problem(agent, callable_ids=callable_ids)) is not None
            ),
        )


_LINK_ISSUES: Final[Mapping[LinkProblem, tuple[FolderIssueCode, str]]] = {
    LinkProblem.TWO_AGENTS: (
        FolderIssueCode.AGENT_UNUSABLE,
        "names an Agent of its own (package_ref) and a standalone one (agent); keep one of them",
    ),
    LinkProblem.LOST: (
        FolderIssueCode.AGENT_UNUSABLE,
        "is linked to a standalone Agent that is gone or has no published version; choose another one that "
        "get.roster_agent lists, or publish it",
    ),
    LinkProblem.UNPUBLISHED: (
        FolderIssueCode.AGENT_UNUSABLE,
        "uses the standalone Agent {name!r}, which is not published; publish it first with publish.roster_agent",
    ),
    LinkProblem.UNUSABLE: (
        FolderIssueCode.AGENT_UNUSABLE,
        "uses a standalone Agent that is not in this workspace or is not shared with you; write "
        "agent_binding.agent.app_id as get.roster_agent lists it",
    ),
    LinkProblem.ONLY_NAMED: (
        FolderIssueCode.AGENT_NOT_CHOSEN,
        f"names the Agent {{name!r}} but not which one it is{_SAVED_WITHOUT_AGENT}",
    ),
    LinkProblem.NOT_CHOSEN: (FolderIssueCode.AGENT_NOT_CHOSEN, f"has no Agent{_SAVED_WITHOUT_AGENT}"),
}


def _link_issue(step_id: str, problem: LinkProblem, *, name: object) -> FolderIssue:
    code, message = _LINK_ISSUES[problem]
    return FolderIssue.of_step(code, f"Step {step_id!r} {message.format(name=name)}", step_id, BINDING_KEY)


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
