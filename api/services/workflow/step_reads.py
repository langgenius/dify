"""Which outputs of other steps a workflow step reads, including the reads the engine does not list."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final

from core.workflow.variable_prefixes import ROOT_VARIABLE_NODE_IDS
from graphon.enums import BuiltinNodeTypes
from services.workflow.graph_check import GraphNode

type StepData = Mapping[str, Any]


def _mappings(items: object) -> list[Mapping[str, Any]]:
    return [item for item in items if isinstance(item, Mapping)] if isinstance(items, list) else []


def _end(data: StepData) -> Iterable[object]:
    return (output.get("value_selector") for output in _mappings(data.get("outputs")))


def _aggregator(data: StepData) -> Iterable[object]:
    settings = data.get("advanced_settings")
    holders: list[StepData] = [data]
    if isinstance(settings, Mapping) and settings.get("group_enabled"):
        holders = _mappings(settings.get("groups"))
    return (selector for holder in holders for selector in holder.get("variables") or [])


def _loop(data: StepData) -> Iterable[object]:
    return (condition.get("variable_selector") for condition in _mappings(data.get("break_conditions")))


# Selectors a run reads that the step's class leaves out of its own list of references.
_UNLISTED: Final[Mapping[str, Callable[[StepData], Iterable[object]]]] = {
    BuiltinNodeTypes.END: _end,
    BuiltinNodeTypes.VARIABLE_AGGREGATOR: _aggregator,
    BuiltinNodeTypes.LEGACY_VARIABLE_AGGREGATOR: _aggregator,
    BuiltinNodeTypes.LIST_OPERATOR: lambda data: [data.get("variable")],
    BuiltinNodeTypes.ITERATION: lambda data: [data.get("output_selector")],
    BuiltinNodeTypes.LOOP: _loop,
}


def step_reads(node: GraphNode) -> list[tuple[str, str]]:
    """Each step and output name ``node`` reads, once, in a fixed order.

    Leaves out system, environment and conversation variables, and selectors nobody has filled in yet.
    """
    unlisted = _UNLISTED.get(node.type)
    selectors: list[object] = [*node.references.values(), *(unlisted(node.data) if unlisted else ())]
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
