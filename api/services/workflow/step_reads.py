"""Which outputs of other steps a workflow step reads, including the reads the engine does not list."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final

from core.workflow.variable_prefixes import ROOT_VARIABLE_NODE_IDS
from graphon.enums import BuiltinNodeTypes
from services.workflow.graph_check import GraphNode
from services.workflow_node_variables import template_selectors, unlisted_selectors

type StepData = Mapping[str, Any]


# These compare with nothing, so a value left beside one is not read.
_WITHOUT_VALUE: Final = frozenset({"empty", "not empty", "null", "not null", "exists", "not exists"})


def _compared_with(conditions: Iterable[StepData]) -> Iterable[object]:
    values = (item.get("value") for item in conditions if item.get("comparison_operator") not in _WITHOUT_VALUE)
    return (selector for value in values if isinstance(value, str) for selector in template_selectors(value))


def _loop(data: StepData) -> Iterable[object]:
    conditions = data.get("break_conditions") or []
    return (*(item.get("variable_selector") for item in conditions), *_compared_with(conditions))


def _if_else(data: StepData) -> Iterable[object]:
    return _compared_with(condition for case in data.get("cases") or [] for condition in case["conditions"])


def _http_sign_in(data: StepData) -> Iterable[object]:
    authorization = data.get("authorization") or {}
    config = authorization.get("config") or {}
    return template_selectors(config["api_key"]) if authorization.get("type") == "api-key" and config else ()


# Reads the debugger does not load: a container's own inner steps run with it, and the others it has always left out.
_NOT_LOADED: Final[Mapping[str, Callable[[StepData], Iterable[object]]]] = {
    BuiltinNodeTypes.ITERATION: lambda data: [data.get("output_selector")],
    BuiltinNodeTypes.LOOP: _loop,
    BuiltinNodeTypes.IF_ELSE: _if_else,
    BuiltinNodeTypes.HTTP_REQUEST: _http_sign_in,
}


def step_reads(node: GraphNode) -> list[tuple[str, str]]:
    """Each step and output name ``node`` reads, once, in a fixed order.

    Leaves out system, environment and conversation variables, and selectors nobody has filled in yet. A step whose
    settings cannot be read has no known reads.
    """
    if not node.readable:
        return []
    not_loaded = _NOT_LOADED.get(node.type)
    selectors: list[object] = [
        *node.references.values(),
        *unlisted_selectors(node.data),
        *(not_loaded(node.data) if not_loaded else ()),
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
