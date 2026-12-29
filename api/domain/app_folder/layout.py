"""Where a step without a position goes on the canvas: right of the steps before it, inside its container."""

from collections.abc import Collection, Mapping, Sequence
from graphlib import CycleError, TopologicalSorter
from typing import Any, Final

from domain.app_folder.steps import Node
from domain.workflow.containers import CONTAINERS, START_CANVAS_TYPES

# The canvas's own measures (web/app/components/workflow/constants.ts, node-start.ts and node-resizer.tsx).
_ORIGIN: Final = (80.0, 282.0)
_INNER_ORIGIN: Final = (128.0, 68.0)
START_POSITION: Final = {"x": 24.0, "y": 68.0}
_START_SIZE: Final = 44.0
_STEP_WIDTH: Final = 240.0
_STEP_HEIGHT: Final = 100.0
_GAP_X: Final = 60.0
_GAP_Y: Final = 39.0
_CONTAINER_MIN: Final = (258.0, 152.0)
_CONTAINER_PADDING: Final = (16.0, 20.0)


def place_steps(
    nodes: Mapping[str, Node],
    edges: Sequence[Mapping[str, Any]],
    owners: Mapping[str, str],
    *,
    skip: Collection[str],
) -> None:
    """Give a position to each step without one and not in ``skip``, a container's inner steps before itself.

    ``owners`` names the container of each inner step. Postcondition: ``nodes`` is changed in place, and a container
    that got a step is large enough to hold it.
    """
    scopes: dict[str | None, list[Node]] = {}
    for node_id, node in nodes.items():
        scopes.setdefault(owners.get(node_id), []).append(node)
    for owner in sorted(scopes, key=lambda scope: _depth(scope, owners), reverse=True):
        origin = _ORIGIN if owner is None else _INNER_ORIGIN
        placed_any = _place_scope(scopes[owner], edges, origin=origin, skip=skip)
        if placed_any and owner is not None:
            _fit(nodes[owner], scopes[owner])


def _depth(node_id: str | None, owners: Mapping[str, str]) -> int:
    return 0 if node_id is None else 1 + _depth(owners.get(node_id), owners)


def _place_scope(
    steps: Sequence[Node],
    edges: Sequence[Mapping[str, Any]],
    *,
    origin: tuple[float, float],
    skip: Collection[str],
) -> bool:
    """Place each step right of the steps before it, moved down past any step already there."""
    by_id = {step["id"]: step for step in steps}
    before: dict[str, list[str]] = {step["id"]: [] for step in steps}
    for edge in edges:
        if edge.get("source") in by_id and edge.get("target") in by_id and edge["source"] != edge["target"]:
            before[edge["target"]].append(edge["source"])
    missing = [step_id for step_id in _in_order(before) if step_id not in skip and not has_position(by_id[step_id])]
    boxes = {step["id"]: _box(step) for step in steps if has_position(step)}
    for step_id in missing:
        step = by_id[step_id]
        previous = [boxes[other] for other in before[step_id] if other in boxes]
        x = max((left + width + _GAP_X for left, _, width, _ in previous), default=origin[0])
        y = previous[0][1] if previous else origin[1]
        width, height = _size(step)
        box = _free_box((x, y, width, height), list(boxes.values()))
        boxes[step_id] = box
        step["position"] = {"x": box[0], "y": box[1]}
    return bool(missing)


_Box = tuple[float, float, float, float]


def _free_box(box: _Box, others: Sequence[_Box]) -> _Box:
    x, y, width, height = box
    column = sorted((top, top + tall) for left, top, wide, tall in others if x < left + wide and left < x + width)
    for top, bottom in column:
        if top < y + height and y < bottom:
            y = bottom + _GAP_Y
    return x, y, width, height


def _in_order(before: Mapping[str, Sequence[str]]) -> list[str]:
    try:
        return list(TopologicalSorter(before).static_order())
    except CycleError:
        return list(before)


def has_position(node: Mapping[str, Any]) -> bool:
    position = node.get("position")
    return isinstance(position, Mapping) and all(_is_number(position.get(axis)) for axis in ("x", "y"))


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _number(value: object, default: float) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _size(node: Mapping[str, Any]) -> tuple[float, float]:
    kind = str(node["data"].get("type", ""))
    default = (
        (_START_SIZE, _START_SIZE)
        if kind in START_CANVAS_TYPES
        else _CONTAINER_MIN
        if kind in CONTAINERS
        else (_STEP_WIDTH, _STEP_HEIGHT)
    )
    return _number(node.get("width"), default[0]), _number(node.get("height"), default[1])


def _box(node: Mapping[str, Any]) -> _Box:
    return (float(node["position"]["x"]), float(node["position"]["y"]), *_size(node))


def _fit(container: Node, steps: Sequence[Node]) -> None:
    """Grow the container to hold its steps; the canvas reads the size from the data, the engine from neither."""
    boxes = [_box(step) for step in steps if has_position(step)]
    least = _size(container)
    right = max((x + width for x, _, width, _ in boxes), default=0.0) + _CONTAINER_PADDING[0]
    bottom = max((y + height for _, y, _, height in boxes), default=0.0) + _CONTAINER_PADDING[1]
    width, height = max(least[0], right), max(least[1], bottom)
    container.update(width=width, height=height)
    container["data"].update(width=width, height=height)
