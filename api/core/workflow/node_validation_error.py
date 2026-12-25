"""User-facing formatting for workflow node configuration validation errors.

Shared across draft validation, single-step variable loading, and runtime node
initialization so Pydantic union branch labels, internal class names, raw
input values, and documentation URLs never leak into user-visible errors.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from pydantic import ValidationError

from core.workflow.nodes.human_input._exc import InvalidConfigError as HumanInputInvalidConfigError

# Reverse map for keys renamed by `adapt_node_data_for_graph` so errors point at
# the field name actually present in the caller's DSL payload.
_ADAPTED_KEY_ALIASES: Final[Mapping[str, str]] = {
    "include_bound_group": "whole_workspace",
    "reference_id": "user_id",
}


class NodeConfigValidationError(ValueError):
    """User-facing node configuration error with a DSL-relative field location."""

    def __init__(
        self,
        message: str,
        *,
        node_id: str,
        field_loc: tuple[str | int, ...] = (),
        error_type: str | None = None,
    ) -> None:
        super().__init__(message)
        self.node_id = node_id
        self.field_loc = field_loc
        self.error_type = error_type


def resolve_dsl_loc(
    raw_data: Mapping[str, Any],
    loc: Sequence[str | int],
    *,
    adapted_data: Mapping[str, Any] | None = None,
    missing: bool = False,
    error_type: str | None = None,
) -> tuple[str | int, ...]:
    """Resolve a Pydantic error location to DSL-relative segments, dropping union branch labels."""
    raw_value: object = raw_data
    adapted_value: object = adapted_data
    resolved: list[str | int] = []

    for index, part in enumerate(loc):
        if isinstance(raw_value, list) and isinstance(part, int) and 0 <= part < len(raw_value):
            resolved.append(part)
            raw_value = raw_value[part]
            adapted_value = (
                adapted_value[part] if isinstance(adapted_value, list) and 0 <= part < len(adapted_value) else None
            )
            continue

        if isinstance(raw_value, Mapping) and part in raw_value:
            resolved.append(part)
            raw_value = raw_value[part]
            adapted_value = adapted_value.get(part) if isinstance(adapted_value, Mapping) else None
            continue

        if isinstance(adapted_value, Mapping) and part in adapted_value:
            alias = _ADAPTED_KEY_ALIASES.get(str(part))
            if alias is not None and isinstance(raw_value, Mapping) and alias in raw_value:
                resolved.append(alias)
                raw_value = raw_value[alias]
            else:
                resolved.append(part)
                raw_value = None
            adapted_value = adapted_value[part]
            continue

        if isinstance(adapted_value, list) and isinstance(part, int) and 0 <= part < len(adapted_value):
            resolved.append(part)
            raw_value = None
            adapted_value = adapted_value[part]
            continue

        if (
            missing
            and index == len(loc) - 1
            and isinstance(part, str)
            and (isinstance(raw_value, Mapping) or isinstance(adapted_value, Mapping))
        ):
            resolved.append(part)
            raw_value = None
            adapted_value = None

    if error_type == "union_tag_invalid" and isinstance(raw_value, Mapping) and "type" in raw_value:
        resolved.append("type")

    return tuple(resolved)


def format_dsl_path(loc: Sequence[str | int]) -> str:
    """Format DSL-relative path segments as ``field[0].nested``."""
    path = ""
    for part in loc:
        if isinstance(part, int):
            path += f"[{part}]"
        else:
            path = f"{path}.{part}" if path else part
    return path


def _node_label(node_id: str, raw_data: Mapping[str, Any]) -> str:
    title = raw_data.get("title")
    if isinstance(title, str) and title:
        return f"Node {title!r} ({node_id})" if node_id else f"Node {title!r}"
    return f"Node {node_id!r}" if node_id else "Node"


def _format_field_message(label: str, path: str, error_type: str) -> str:
    """Explain a rejected setting without echoing input values or validator diagnostics."""
    if not path:
        return f"{label} has invalid settings."
    match error_type:
        case "missing":
            return f"{label} is missing the required field {path}."
        case "uuid_parsing" | "uuid_type" | "uuid_version":
            return f"{label} requires a valid UUID for {path}."
        case "literal_error" | "enum" | "union_tag_invalid":
            return f"{label} has an unsupported value for {path}."
        case "union_tag_not_found":
            return f"{label} is missing a valid type for {path}."
        case "extra_forbidden":
            return f"{label} does not support the field {path}."
        case "list_type" | "sequence_str" | "tuple_type":
            return f"{label} requires a list for {path}."
        case "model_type" | "dict_type":
            return f"{label} requires an object for {path}."
        case "int_parsing" | "int_type" | "int_from_float":
            return f"{label} requires an integer for {path}."
        case "float_parsing" | "float_type":
            return f"{label} requires a number for {path}."
        case "bool_parsing" | "bool_type":
            return f"{label} requires true or false for {path}."
        case "string_type":
            return f"{label} requires text for {path}."
        case _:
            return f"{label} has an invalid value for {path}."


def format_node_validation_error(
    *,
    node_id: str,
    raw_data: Mapping[str, Any],
    error: BaseException,
    adapted_data: Mapping[str, Any] | None = None,
    loc_prefix: tuple[str | int, ...] = (),
) -> NodeConfigValidationError:
    """Build a user-facing ``NodeConfigValidationError`` from a schema validation failure."""
    label = _node_label(node_id, raw_data)
    if isinstance(error, ValidationError):
        problems = error.errors(include_input=False, include_context=False, include_url=False)
        if not problems:
            return NodeConfigValidationError(f"{label} has invalid settings.", node_id=node_id)
        problem = next((p for p in problems if p["type"] != "missing"), problems[0])
        error_type = problem["type"]
        field_loc = resolve_dsl_loc(
            raw_data,
            (*loc_prefix, *problem["loc"]),
            adapted_data=adapted_data,
            missing=error_type == "missing",
            error_type=error_type,
        )
        return NodeConfigValidationError(
            _format_field_message(label, format_dsl_path(field_loc), error_type),
            node_id=node_id,
            field_loc=field_loc,
            error_type=error_type,
        )
    if isinstance(error, HumanInputInvalidConfigError):
        detail = str(error).strip()
        if detail:
            suffix = "" if detail.endswith(".") else "."
            return NodeConfigValidationError(
                f"{label}: {detail}{suffix}",
                node_id=node_id,
                error_type=type(error).__name__,
            )
    return NodeConfigValidationError(f"{label} has invalid settings.", node_id=node_id)


def raw_node_data_from_graph(
    graph_config: Mapping[str, Any],
    node_id: str,
    fallback: Mapping[str, Any],
) -> Mapping[str, Any]:
    """Return the unadapted node ``data`` mapping from ``graph_config`` when present."""
    nodes = graph_config.get("nodes")
    if isinstance(nodes, list):
        for node in nodes:
            if isinstance(node, Mapping) and node.get("id") == node_id:
                node_data = node.get("data")
                if isinstance(node_data, Mapping):
                    return node_data
    return fallback


__all__ = [
    "NodeConfigValidationError",
    "format_dsl_path",
    "format_node_validation_error",
    "raw_node_data_from_graph",
    "resolve_dsl_loc",
]
