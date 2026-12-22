"""Which import a draft graph comes from.

An open canvas saves with the hash it last saw. A refused save does not tell it that the draft was replaced: a page
also falls behind its own saves, for example the one it sends while it closes. So an import marks its graph with a new
id. A page sends back the id of the graph it draws on, and a save drawn on another import's graph is refused, whatever
its hash is. The id is stored in the graph, so the two can never be out of step.
"""

from collections.abc import Mapping
from typing import Any, Final
from uuid import uuid4

from services.errors.app import WorkflowReplacedError
from services.workflow.graph_diff import same_graph

REPLACEMENT_ID_KEY: Final = "replacement_id"


def without_replacement_id(graph: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in graph.items() if key != REPLACEMENT_ID_KEY}


def tracks_imports(graph: Mapping[str, Any]) -> bool:
    return REPLACEMENT_ID_KEY in graph


def as_tracked(graph: Mapping[str, Any]) -> dict[str, Any]:
    """``graph`` from a canvas. A page loaded before imports were marked sends no id: it drew on an unmarked graph."""
    return {REPLACEMENT_ID_KEY: None, **graph}


def edited_graph(graph: Mapping[str, Any], *, saved: Mapping[str, Any]) -> dict[str, Any]:
    """``graph`` as an edit of ``saved``, whose id it keeps. A graph without the key comes from a caller that does not
    track imports, and is not checked.

    Raises WorkflowReplacedError when ``graph`` was drawn on another import's graph.
    """
    saved_id = saved.get(REPLACEMENT_ID_KEY)
    if tracks_imports(graph) and graph[REPLACEMENT_ID_KEY] != saved_id:
        raise WorkflowReplacedError()
    return _marked(graph, saved_id)


def imported_graph(graph: Mapping[str, Any], *, saved: Mapping[str, Any]) -> dict[str, Any]:
    """``graph`` as a replacement of ``saved``, with a new id unless the two run the same."""
    return _marked(graph, saved.get(REPLACEMENT_ID_KEY) if same_graph(graph, saved) else str(uuid4()))


def _marked(graph: Mapping[str, Any], replacement_id: str | None) -> dict[str, Any]:
    mark = {} if replacement_id is None else {REPLACEMENT_ID_KEY: replacement_id}
    return without_replacement_id(graph) | mark
