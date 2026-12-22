"""What the check of an edited app folder reports beyond the graph's own shape.

Each rule is one function over the completed graph; adding one means a function in ``_RULES`` and a code. A rule
reports only what is certain, and none of them stops a save. Publish and the release check do not use them.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final, Protocol

from pydantic import ValidationError

from graphon.enums import BuiltinNodeTypes
from machinery.context import RequestContext
from services.agent.dsl_entities import parse_agent_node_graph
from services.app.package_folder import APP_FILE
from services.app.package_folder_issues import FolderIssue, FolderIssueCode
from services.workflow.containers import CONTAINERS
from services.workflow.graph_check import GraphIssue, GraphNode, GraphView, IssueCode, shape_issues
from services.workflow.http_keys import TypedKey, key_place, needs_key, secret_headers
from services.workflow.kept_values import step_identity
from services.workflow.reachability import ENTRY_NODE_TYPES, reached_from, successors_of
from services.workflow.step_outputs import OutputStatus, output_status
from services.workflow.step_reads import step_reads

_OUTPUT_ISSUES: Final[Mapping[OutputStatus, tuple[FolderIssueCode, str]]] = {
    OutputStatus.MISSING: (FolderIssueCode.OUTPUT_MISSING, "has no such output"),
    OutputStatus.UNKNOWN: (
        FolderIssueCode.OUTPUT_UNKNOWN,
        "is not known to give it; run the app to see what the step gives",
    ),
}

_START_ID_KEY: Final = "start_node_id"
_DATASET_IDS_KEY: Final = "dataset_ids"


@dataclass(frozen=True)
class StepAccount:
    """The connected account a saved step uses. ``identity`` is the ``step_identity`` a step needs to keep it.

    ``short_id`` is the end of its id, since two accounts of one provider may share a name.
    """

    name: str
    short_id: str
    identity: tuple[object, ...]

    @property
    def label(self) -> str:
        return f"{self.name} ({self.short_id})"


@dataclass(frozen=True)
class SavedSignIns:
    """What the saved steps sign in with and a folder never shows, by step id."""

    accounts: Mapping[str, StepAccount]
    typed_keys: Mapping[str, TypedKey]


class StepSignIns(Protocol):
    def saved(self, context: RequestContext, app_id: str) -> SavedSignIns:
        """The account of each draft step that has one of its own, and each API key typed into an HTTP step."""
        ...


class KnowledgeBases(Protocol):
    def usable(self, context: RequestContext, references: Collection[str]) -> Collection[str]:
        """Those of ``references``, as an app folder writes them, that name a knowledge base the caller may use."""
        ...


@dataclass(frozen=True)
class _Edit:
    graph: GraphView
    shown_ids: Collection[str]
    sign_ins: SavedSignIns
    usable_knowledge: Collection[str]


def _issue(code: FolderIssueCode, message: str, node_id: str | None = None, *loc: str | int) -> FolderIssue:
    place = ("nodes", node_id, *loc) if node_id is not None else ()
    return FolderIssue(code, message, APP_FILE, node_id, place)


def _unreachable_steps(edit: _Edit) -> Iterable[FolderIssue]:
    nodes = edit.graph.nodes
    entries = [node.id for node in nodes.values() if node.type in ENTRY_NODE_TYPES]
    if not entries:
        yield _issue(FolderIssueCode.STEP_UNREACHABLE, "The app has no Start or trigger step, so nothing in it runs")
        return
    scopes = edit.graph.scopes
    into_containers = [
        {"source": node.id, "target": start}
        for node in nodes.values()
        if node.type in CONTAINERS and scopes.owners.get(start := str(node.data.get(_START_ID_KEY))) == node.id
    ]
    inside_one_scope = [
        edge for edge in edit.graph.edges if scopes.same(str(edge.get("source")), str(edge.get("target")))
    ]
    reached = reached_from(entries, successors_of([*inside_one_scope, *into_containers]))
    for node_id in nodes:
        # Steps inside a container nothing reaches are cut off with it, so only the container is reported.
        if node_id not in reached and scopes.owners.get(node_id, node_id) in {node_id, *reached}:
            yield _issue(
                FolderIssueCode.STEP_UNREACHABLE,
                f"No connection leads to step {node_id!r}, so it never runs",
                node_id,
            )


def _readable(graph: GraphView) -> list[GraphNode]:
    """The steps a rule may look into; the graph check already reports the others."""
    return [node for node in graph.nodes.values() if node.readable]


def _unreadable_outputs(edit: _Edit) -> Iterable[FolderIssue]:
    for node in _readable(edit.graph):
        # The graph check already reports these when the step they name is gone.
        listed = {selector[0] for selector in node.references.values() if selector}
        for source_id, name in step_reads(node):
            source = edit.graph.nodes.get(source_id)
            if source is None and source_id not in listed:
                yield _read_issue(node, name, source_id, FolderIssueCode.OUTPUT_MISSING, "is not in the app")
            if source is not None and source.readable:
                found = _OUTPUT_ISSUES.get(output_status(source.data, name) or OutputStatus.GIVEN)
                if found is not None:
                    yield _read_issue(node, name, source_id, *found)


def _read_issue(node: GraphNode, name: str, source_id: str, code: FolderIssueCode, reason: str) -> FolderIssue:
    return _issue(code, f"Step {node.id!r} reads {name!r} from step {source_id!r}, which {reason}", node.id, "data")


def _knowledge_references(node: GraphNode) -> list[tuple[int, str]]:
    references = node.data.get(_DATASET_IDS_KEY)
    if node.type != BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL or not isinstance(references, list):
        return []
    return [(index, reference) for index, reference in enumerate(references) if isinstance(reference, str)]


def _unusable_knowledge(edit: _Edit) -> Iterable[FolderIssue]:
    for node in _readable(edit.graph):
        for index, reference in _knowledge_references(node):
            if reference not in edit.usable_knowledge:
                yield _issue(
                    FolderIssueCode.KNOWLEDGE_BASE_UNUSABLE,
                    f"Step {node.id!r} searches knowledge base {reference!r}, which is not in this workspace or is not "
                    "shared with you; get.knowledge_base lists the ones you can use",
                    node.id,
                    "data",
                    _DATASET_IDS_KEY,
                    index,
                )


def _lost_accounts(edit: _Edit) -> Iterable[FolderIssue]:
    nodes = edit.graph.nodes
    for saved_id, account in edit.sign_ins.accounts.items():
        same_step = nodes.get(saved_id)
        if same_step is not None and step_identity(same_step.data) == account.identity:
            continue
        renamed = [
            node
            for node in nodes.values()
            if node.id not in edit.shown_ids and step_identity(node.data) == account.identity
        ]
        for node in renamed:
            yield _issue(
                FolderIssueCode.ACCOUNT_LOST,
                f"Step {node.id!r} does the work of the saved step {saved_id!r} but does not get its account "
                f"{account.name!r}; keep the id {saved_id!r} to keep the account, or connect one in Dify",
                node.id,
            )
        if same_step is not None and not renamed:
            yield _issue(
                FolderIssueCode.ACCOUNT_LOST,
                f"Step {saved_id!r} now uses something else, so it no longer has the account {account.name!r}",
                saved_id,
            )


def _missing_keys(edit: _Edit) -> Iterable[FolderIssue]:
    for node in _readable(edit.graph):
        saved = edit.sign_ins.typed_keys.get(node.id)
        if needs_key(node.data) and (saved is None or saved.place != key_place(node.data)):
            reason = (
                "it has none" if saved is None else "its address, what gives the address, its header or sign-in changed"
            )
            yield _issue(
                FolderIssueCode.KEY_MISSING,
                f"Step {node.id!r} signs in with an API key, but {reason}; write the key, or better the name of a "
                "secret environment variable, such as {{#env.API_KEY#}}",
                node.id,
                "data",
                "authorization",
            )


def _visible_secrets(edit: _Edit) -> Iterable[FolderIssue]:
    for node in _readable(edit.graph):
        for header in secret_headers(node.data):
            yield _issue(
                FolderIssueCode.SECRET_VISIBLE,
                f"Step {node.id!r} has a typed value in the header {header!r}, which everyone with this folder can "
                "read; put it in a secret environment variable and name that instead",
                node.id,
                "data",
                "headers",
            )


_RULES: Final[tuple[Callable[[_Edit], Iterable[FolderIssue]], ...]] = (
    _unreachable_steps,
    _unreadable_outputs,
    _unusable_knowledge,
    _lost_accounts,
    _missing_keys,
    _visible_secrets,
)


def unreadable_parts(graph: Mapping[str, Any]) -> list[GraphIssue]:
    """The parts of an edited graph no later step can read: completing it, checking it or exporting it again.

    Postcondition: once empty, the graph can be saved and exported, however unfinished its steps are.
    """
    malformed = shape_issues(graph)
    if malformed:
        return malformed
    try:
        parse_agent_node_graph({**graph, "edges": graph.get("edges") or []})
    except ValidationError as error:
        problems = error.errors(include_url=False, include_input=False, include_context=False)
        return [_unreadable_part(graph, problem["loc"], problem["msg"]) for problem in problems]
    return []


def _unreadable_part(graph: Mapping[str, Any], loc: tuple[str | int, ...], message: str) -> GraphIssue:
    section, index, *path = loc
    node_id = graph["nodes"][index]["id"] if section == "nodes" else None
    place = ".".join(str(part) for part in path)
    return GraphIssue(
        IssueCode.GRAPH_INVALID, f"{place}: {message}", node_id, (section, index if node_id is None else node_id, *path)
    )


def kept_setting_issues(kept: Mapping[str, Sequence[str]]) -> list[FolderIssue]:
    """One warning for each changed step that left saved settings out; the reader knows whether they still fit."""
    return [
        _issue(
            FolderIssueCode.SETTINGS_KEPT,
            f"Step {node_id!r} was changed and leaves out {', '.join(names)}; the saved values were kept. "
            "Check that they still fit, or write them",
            node_id,
        )
        for node_id, names in kept.items()
    ]


def unconnected_issues(unconnected: Mapping[str, Sequence[str]]) -> list[FolderIssue]:
    """One warning for each Agent with tools, secrets or contacts the saved Agent does not have."""
    return [
        _issue(
            FolderIssueCode.NEEDS_CONNECTING,
            f"Agent {agent!r}: {', '.join(settings)} is new or changed, so it has no account, secret value or "
            "approval of its own. A tool without one uses the workspace's default account, if there is one. "
            "Anything else a person sets in Dify",
        )
        for agent, settings in unconnected.items()
    ]


def rule_issues(
    context: RequestContext,
    *,
    graph: GraphView,
    shown: Mapping[str, Any],
    sign_ins: SavedSignIns,
    knowledge_bases: KnowledgeBases,
) -> list[FolderIssue]:
    """What every rule finds in the completed ``graph``, given the graph ``shown`` it was edited from."""
    references = {reference for node in _readable(graph) for _, reference in _knowledge_references(node)}
    edit = _Edit(
        graph=graph,
        shown_ids={str(node["id"]) for node in shown.get("nodes") or []},
        sign_ins=sign_ins,
        usable_knowledge=knowledge_bases.usable(context, references) if references else (),
    )
    return [issue for rule in _RULES for issue in rule(edit)]
