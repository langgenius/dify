"""Which outputs of other steps a workflow step reads, including the reads the engine does not list."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final

from core.workflow.variable_prefixes import ROOT_VARIABLE_NODE_IDS
from graphon.enums import BuiltinNodeTypes
from services.workflow.graph_check import GraphNode
from services.workflow_node_variables import unlisted_selectors

type StepData = Mapping[str, Any]


def _loop(data: StepData) -> Iterable[object]:
    conditions = data.get("break_conditions") or []
    return (condition.get("variable_selector") for condition in conditions)


# What a container reads from its own inner steps; the debugger runs those with it, so it does not load them.
_FROM_INSIDE: Final[Mapping[str, Callable[[StepData], Iterable[object]]]] = {
    BuiltinNodeTypes.ITERATION: lambda data: [data.get("output_selector")],
    BuiltinNodeTypes.LOOP: _loop,
}


def step_reads(node: GraphNode) -> list[tuple[str, str]]:
    """Each step and output name ``node`` reads, once, in a fixed order.

    Leaves out system, environment and conversation variables, and selectors nobody has filled in yet. A step whose
    settings cannot be read has no known reads.
    """
    if not node.readable:
        return []
    from_inside = _FROM_INSIDE.get(node.type)
    selectors: list[object] = [
        *node.references.values(),
        *unlisted_selectors(node.data),
        *(from_inside(node.data) if from_inside else ()),
    ]
    return sorted(
        {
            (selector[0], ".".join(selector[1:]))
            for selector in selectors
            if isinstance(selector, (list, tuple))
            and len(selector) > 1
            and all(isinstance(part, str) for part in selector)
            and selector[0] not in ROOT_VARIABLE_NODE_IDS
        }
    )
