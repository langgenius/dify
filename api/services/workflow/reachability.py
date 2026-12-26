"""Which steps of a workflow graph a run can reach."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any, Final

from constants.trigger import TRIGGER_NODE_TYPES
from graphon.enums import BuiltinNodeTypes

ENTRY_NODE_TYPES: Final = frozenset({BuiltinNodeTypes.START, *TRIGGER_NODE_TYPES})


def successors_of(edges: Iterable[Mapping[str, Any]]) -> dict[str, list[str]]:
    """Each step's next steps, in edge order."""
    successors: dict[str, list[str]] = {}
    for edge in edges:
        successors.setdefault(str(edge.get("source")), []).append(str(edge.get("target")))
    return successors


def reached_from(seeds: Iterable[str], successors: Mapping[str, Iterable[str]]) -> set[str]:
    """``seeds`` and every step a path from one of them leads to."""
    reached: set[str] = set()
    pending = list(seeds)
    while pending:
        node_id = pending.pop()
        if node_id not in reached:
            reached.add(node_id)
            pending.extend(successors.get(node_id, ()))
    return reached
