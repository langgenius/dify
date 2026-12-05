"""Input bindings shared by RAG datasource execution and form discovery."""

import re
from collections.abc import Mapping

# RAG selectors optionally namespace a workflow selector with "rag."; its node ID can be numeric.
_INPUT_REFERENCE = re.compile(r"\{\{#((?:rag\.)?[a-zA-Z0-9_-]{1,50}(?:\.[a-zA-Z0-9_]{1,30}){1,10})#\}\}")


def datasource_variable_names(parameters: Mapping[str, Mapping[str, object]] | None) -> set[str]:
    """Collect variable names referenced by string templates or selector paths."""
    return {name for parameter in (parameters or {}).values() for name in _parameter_variables(parameter)}


def _parameter_variables(parameter: Mapping[str, object]) -> set[str]:
    """Read every reference in one configured parameter, including selectors from earlier graphs."""
    kind, value = parameter.get("type"), parameter.get("value")
    if kind in ("mixed", None) and isinstance(value, str):
        return {match[1].rsplit(".", 1)[-1] for match in _INPUT_REFERENCE.finditer(value)}
    if kind in ("variable", None) and isinstance(value, list) and value and isinstance(value[-1], str):
        return {value[-1]}
    return set()


def resolve_datasource_parameters(
    parameters: Mapping[str, Mapping[str, object]], inputs: Mapping[str, object]
) -> dict[str, object]:
    """Resolve whole selectors as typed values and interpolate every selector in a mixed string."""
    resolved = {}
    for key, parameter in parameters.items():
        value = parameter.get("value")
        kind = parameter.get("type")
        if kind in ("variable", None) and isinstance(value, list) and value and isinstance(value[-1], str):
            resolved[key] = inputs.get(value[-1], value)
        elif kind in ("mixed", None) and isinstance(value, str):
            if match := _INPUT_REFERENCE.fullmatch(value):
                resolved[key] = inputs.get(match[1].rsplit(".", 1)[-1], value)
            else:
                resolved[key] = _INPUT_REFERENCE.sub(
                    lambda match: str(inputs.get(match[1].rsplit(".", 1)[-1], match[0])), value
                )
        else:
            resolved[key] = value
    return resolved
