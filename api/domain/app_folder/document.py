"""An app as a folder an agent edits: its ``app.yaml`` as a document, and the files beside it.

  app.yaml                                    the App DSL; Agents' skills and files listed by name only
  agents/<agent>/skills/<skill>/...           an Agent's own skills, unzipped
  agents/<agent>/workspace_skills/<skill>/... shared skills the Agent uses, read only here
  agents/<agent>/files/<file>                 an Agent's files
  icons/<icon>                                image icons of the app and its Agents, by their package name

Invariants:

- An ``AppFolder`` exists only for a readable ``app.yaml``. What is inside may still be wrong: a person or an agent
  wrote it, and every problem has to be reported. So each reader here skips what has another shape.
- Values are kept as written, with the keys nobody knows. A change returns a new folder and never edits this one.
"""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any, Final, Self

from domain.workflow.agent_node import AGENT_PACKAGE_REF_KEY, iter_agent_v2_nodes
from graphon.variables.types import SegmentType

type JsonMapping = Mapping[str, Any]

APP_FILE: Final = "app.yaml"
APP_KEY: Final = "app"
MODE_KEY: Final = "mode"
NAME_KEY: Final = "name"
WORKFLOW_KEY: Final = "workflow"
GRAPH_KEY: Final = "graph"
ENVIRONMENT_VARIABLES_KEY: Final = "environment_variables"
CONVERSATION_VARIABLES_KEY: Final = "conversation_variables"
VARIABLE_LISTS: Final = (ENVIRONMENT_VARIABLES_KEY, CONVERSATION_VARIABLES_KEY)
AGENT_KEY: Final = "agent"
AGENT_PACKAGES_KEY: Final = "agent_packages"
METADATA_KEY: Final = "metadata"
SOUL_KEY: Final = "soul"
WORKSPACE_SKILLS_KEY: Final = "workspace_skills"
_AGENT_BINDING_KEY: Final = "agent_binding"
_NODES_KEY: Final = "nodes"
_EDGES_KEY: Final = "edges"
_EDGE_NAMES: Final = ("id", "source", "target", "sourceHandle", "targetHandle")
_ID_KEY: Final = "id"
_DATA_KEY: Final = "data"
_VALUE_KEY: Final = "value"
_VALUE_TYPE_KEY: Final = "value_type"
_NUMBER_TYPES: Final = frozenset({SegmentType.NUMBER, SegmentType.INTEGER, SegmentType.FLOAT})
_STORED_NUMBER_TYPES: Final[Mapping[type, str]] = {
    int: SegmentType.INTEGER.value,
    float: SegmentType.FLOAT.value,
}


@dataclass(frozen=True, slots=True)
class FolderProblem:
    """Why a folder cannot become a package, or cannot be saved over its app; ``path`` is the folder path."""

    path: str
    message: str


def mapping(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def items(value: object) -> list[Any]:
    return value if isinstance(value, list) else []


def readable_steps(graph: JsonMapping) -> list[dict[str, Any]]:
    """The steps of a graph that can be drawn; an older draft may hold others."""
    return [
        node for node in items(graph.get(_NODES_KEY)) if _is_step(node) and isinstance(node.get("parentId"), str | None)
    ]


def readable_connections(graph: JsonMapping) -> list[dict[str, Any]]:
    """The connections of a graph later code can read; an older draft may hold others."""
    return [
        edge
        for edge in items(graph.get(_EDGES_KEY))
        if isinstance(edge, dict) and all(isinstance(edge.get(key), str | None) for key in _EDGE_NAMES)
    ]


def package_ref(step_data: JsonMapping) -> str | None:
    """The Agent package a step uses; None for a step linked to a standalone Agent, or with none."""
    reference = mapping(step_data.get(_AGENT_BINDING_KEY)).get(AGENT_PACKAGE_REF_KEY)
    return reference if isinstance(reference, str) else None


@dataclass(frozen=True, slots=True, kw_only=True)
class AppFolder:
    """``app`` is the document of ``app.yaml``; ``files`` are all other files by their folder path."""

    app: JsonMapping
    files: Mapping[str, bytes]

    @property
    def settings(self) -> dict[str, Any]:
        """The app's own settings, such as its name and mode."""
        return mapping(self.app.get(APP_KEY))

    @property
    def graph(self) -> dict[str, Any]:
        """The workflow graph; empty for an app that has none."""
        return mapping(mapping(self.app.get(WORKFLOW_KEY)).get(GRAPH_KEY))

    @property
    def agent_packages(self) -> dict[str, Any]:
        return mapping(self.app.get(AGENT_PACKAGES_KEY))

    def steps(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """The id and data of every readable step, whatever its type."""
        return ((node[_ID_KEY], node[_DATA_KEY]) for node in items(self.graph.get(_NODES_KEY)) if _is_step(node))

    def agent_steps(self) -> Iterator[tuple[str, dict[str, Any]]]:
        """The id and data of every native Agent step, with an Agent of its own or not."""
        return ((step_id, data) for step_id, data in iter_agent_v2_nodes(self.graph) if isinstance(data, dict))

    def agent_users(self) -> dict[str | None, str]:
        """What uses each packaged Agent, with its name: every step by its id, a standalone Agent's app as None."""
        of_app = mapping(self.app.get(AGENT_KEY)).get(AGENT_PACKAGE_REF_KEY)
        users: dict[str | None, str] = {
            step_id: ref for step_id, data in self.agent_steps() if (ref := package_ref(data)) is not None
        }
        return {**users, None: of_app} if isinstance(of_app, str) else users

    def with_graph(self, graph: JsonMapping) -> Self:
        """Precondition: the app has a workflow."""
        return self._with_app({WORKFLOW_KEY: {**self.app[WORKFLOW_KEY], GRAPH_KEY: graph}})

    def with_step_data(self, change: Callable[[str, JsonMapping], JsonMapping]) -> Self:
        """The folder with the data of each readable step replaced by ``change(step id, data)``."""
        if not any(self.steps()):
            return self
        nodes = [
            {**node, _DATA_KEY: change(node[_ID_KEY], node[_DATA_KEY])} if _is_step(node) else node
            for node in self.graph[_NODES_KEY]
        ]
        return self.with_graph({**self.graph, _NODES_KEY: nodes})

    def with_agent_packages(self, packages: JsonMapping) -> Self:
        return self._with_app({AGENT_PACKAGES_KEY: packages})

    def with_kept_settings(self, current: "AppFolder") -> Self:
        """This folder with each app and workflow setting it leaves out, such as its variables, as ``current`` has it.

        An empty setting is one the editor cleared, and stays empty. A variable is the saved one of its name, so it
        keeps its id: a running conversation finds what it remembers by that.
        """
        kept = {
            section: {**mapping(current.app[section]), **sent}
            for section in (APP_KEY, WORKFLOW_KEY)
            if section in current.app and isinstance(sent := self.app.get(section, {}), dict)
        }
        if WORKFLOW_KEY in kept:
            saved = mapping(current.app[WORKFLOW_KEY])
            kept[WORKFLOW_KEY] |= {
                key: _with_kept_variables(kept[WORKFLOW_KEY][key], items(saved.get(key)))
                for key in VARIABLE_LISTS
                if key in kept[WORKFLOW_KEY]
            }
        return self._with_app(kept)

    def _with_app(self, sections: JsonMapping) -> Self:
        return replace(self, app={**self.app, **sections})


def _with_kept_variables(sent: object, saved: list[Any]) -> object:
    """The ``sent`` variables, each with what it leaves out as the ``saved`` one of its name has it.

    A value belongs to its type, so it is not kept for another one. A list that is none is left for the check.
    """
    if not isinstance(sent, list):
        return sent
    by_name = {one[NAME_KEY]: one for one in saved if isinstance(one, dict) and isinstance(one.get(NAME_KEY), str)}
    return [
        _with_kept_variable(one, by_name.get(one[NAME_KEY], {}))
        if isinstance(one, dict) and isinstance(one.get(NAME_KEY), str)
        else one
        for one in sent
    ]


def _with_kept_variable(sent: JsonMapping, saved: JsonMapping) -> JsonMapping:
    """A number gets the type a save stores for its value: ``number`` is only what the editor calls both."""
    sent_type = sent.get(_VALUE_TYPE_KEY, saved.get(_VALUE_TYPE_KEY))
    saved_type = saved.get(_VALUE_TYPE_KEY)
    same_type = sent_type == saved_type or (_is_number(sent_type) and _is_number(saved_type))
    kept = saved if same_type else {key: value for key, value in saved.items() if key != _VALUE_KEY}
    variable = {**kept, **sent}
    if not _is_number(sent_type):
        return variable
    return {**variable, _VALUE_TYPE_KEY: _STORED_NUMBER_TYPES.get(type(variable.get(_VALUE_KEY)), sent_type)}


def _is_number(value_type: object) -> bool:
    return isinstance(value_type, str) and value_type in _NUMBER_TYPES


def _is_step(node: object) -> bool:
    return (
        isinstance(node, dict)
        and isinstance(node.get(_ID_KEY), str)
        and bool(node[_ID_KEY])
        and isinstance(node.get(_DATA_KEY), dict)
    )
