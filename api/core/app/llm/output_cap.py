"""Pure schema-based output-token limits for metered LLM calls."""

from collections.abc import Mapping
from dataclasses import dataclass
from operator import itemgetter
from typing import Any

from graphon.model_runtime.entities.model_entities import AIModelEntity, ParameterRule

DEFAULT_METERED_OUTPUT_TOKEN_CAP = 16384
# Anthropic can translate max_tokens_to_sample after dispatch, overriding max_tokens.
_OUTPUT_ALIASES = frozenset(
    {"max_tokens", "max_output_tokens", "max_completion_tokens", "maxtoken", "max_tokens_to_sample"}
)


def positive_schema_limit(value: object) -> int | None:
    """Return a finite positive integral schema limit, or None for unknown/invalid limits.

    Keep the catalog's existing upper bound and acceptance of integral floats.
    """
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not 0 < value <= 1_000_000_000 or value != int(value):
        return None
    return int(value)


def _output_rules(schema: AIModelEntity) -> list[ParameterRule]:
    return [
        rule for rule in schema.parameter_rules if rule.name in _OUTPUT_ALIASES or rule.use_template == "max_tokens"
    ]


def resolve_schema_output_limit(schema: AIModelEntity) -> tuple[str | None, int | None]:
    """Resolve the tightest bounded output rule, or the first unbounded declared rule.

    The parameter name remains available even when its maximum is unknown.
    Never use a parameter default as a model maximum.
    """
    rules = _output_rules(schema)
    bounded = [(rule.name, limit) for rule in rules if (limit := positive_schema_limit(rule.max)) is not None]
    if bounded:
        return min(bounded, key=itemgetter(1))
    return (rules[0].name if rules else None, None)


@dataclass(frozen=True)
class MeteredOutputCap:
    """The reservation cap and its matching plugin parameters.

    The parameter mapping is a new dictionary; the caller's mapping is untouched.
    """

    effective_output_cap: int
    enforced_model_parameters: dict[str, Any]


def resolve_metered_output_cap(
    model_schema: AIModelEntity | None, model_parameters: Mapping[str, Any]
) -> MeteredOutputCap:
    """Resolve an output cap and write it under the schema-declared parameter name.

    Multiple valid requests take the smallest value. Ignore booleans, floats,
    nonpositive values and strings. When the schema has no output rule, use
    max_tokens as a best-effort fallback; an unknown schema cannot guarantee
    that a plugin accepts this parameter. Other unrelated parameters survive.
    """
    parameter, model_max = resolve_schema_output_limit(model_schema) if model_schema is not None else (None, None)
    target = parameter or "max_tokens"
    aliases = _OUTPUT_ALIASES | {target}
    if model_schema is not None:
        aliases |= {rule.name for rule in _output_rules(model_schema)}

    requested = [
        value
        for key, value in model_parameters.items()
        if key in aliases and isinstance(value, int) and not isinstance(value, bool) and value > 0
    ]
    cap = min(requested) if requested else DEFAULT_METERED_OUTPUT_TOKEN_CAP
    if model_max is not None:
        cap = min(cap, model_max)
    # Remove conflicting aliases (including invalid values) rather than sending
    # several output limits and letting the provider choose a different one.
    enforced = {key: value for key, value in model_parameters.items() if key not in aliases}
    enforced[target] = cap
    return MeteredOutputCap(effective_output_cap=cap, enforced_model_parameters=enforced)
