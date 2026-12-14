from types import MappingProxyType

import pytest

from core.app.llm.output_cap import resolve_metered_output_cap, resolve_schema_output_limit
from graphon.model_runtime.entities.model_entities import AIModelEntity


def _schema(maximum: int | None = 16384, name: str = "max_tokens") -> AIModelEntity:
    return AIModelEntity.model_validate(
        {
            "model": "gpt-4o-mini",
            "label": {"en_US": "GPT-4o mini"},
            "model_type": "llm",
            "fetch_from": "predefined-model",
            "model_properties": {"context_size": 128000},
            "parameter_rules": [
                {"name": name, "label": {"en_US": "Output"}, "type": "int", "max": maximum, "default": 256}
            ],
        }
    )


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        ({"max_tokens": 200}, 200),
        ({"max_tokens": 20000}, 16384),
        ({"max_completion_tokens": 300}, 300),
        ({"max_output_tokens": 400}, 400),
        ({"maxtoken": 500}, 500),
        ({"max_tokens": 800, "max_output_tokens": 600}, 600),
        ({"max_tokens": True, "max_output_tokens": 700}, 700),
        ({"max_tokens": False}, 16384),
        ({"max_tokens": 0}, 16384),
        ({"max_tokens": -1}, 16384),
        ({"max_tokens": 0.5}, 16384),
        ({"max_tokens": "200"}, 16384),
        ({}, 16384),
    ],
)
def test_cap_uses_schema_target_and_never_mutates_requested_parameters(
    requested: dict[str, object], expected: int
) -> None:
    original = {"temperature": 0.4, **requested}
    result = resolve_metered_output_cap(_schema(), MappingProxyType(original))
    assert result.effective_output_cap == expected
    assert result.enforced_model_parameters == {"temperature": 0.4, "max_tokens": expected}
    assert original == {"temperature": 0.4, **requested}
    assert result.enforced_model_parameters is not original


def test_default_is_capped_by_model_maximum() -> None:
    assert resolve_metered_output_cap(_schema(4096), {}).effective_output_cap == 4096
    assert resolve_metered_output_cap(_schema(4096), {"max_tokens": 8000}).effective_output_cap == 4096
    assert resolve_metered_output_cap(_schema(32768), {}).effective_output_cap == 16384
    assert resolve_metered_output_cap(_schema(32768), {"max_tokens": 20000}).effective_output_cap == 20000


@pytest.mark.parametrize("maximum", [None, 0, -1])
def test_unbounded_schema_keeps_declared_parameter_name(maximum: int | None) -> None:
    schema = _schema(maximum, "max_completion_tokens")
    assert resolve_schema_output_limit(schema) == ("max_completion_tokens", None)
    result = resolve_metered_output_cap(schema, {"max_tokens": 20000})
    assert result.effective_output_cap == 20000
    assert result.enforced_model_parameters == {"max_completion_tokens": 20000}
    assert resolve_metered_output_cap(schema, {}).enforced_model_parameters == {"max_completion_tokens": 16384}


def test_schema_absent_or_without_output_rule_uses_fallback() -> None:
    schema = _schema()
    schema.parameter_rules = []
    for candidate in (None, schema):
        assert resolve_metered_output_cap(candidate, {}).enforced_model_parameters == {"max_tokens": 16384}
        assert resolve_metered_output_cap(candidate, {"maxtoken": 20000}).effective_output_cap == 20000


def test_tightest_schema_rule_and_custom_template() -> None:
    schema = _schema(16384)
    schema.parameter_rules.extend(_schema(4096, "custom_limit").parameter_rules)
    schema.parameter_rules[-1].use_template = "max_tokens"
    assert resolve_schema_output_limit(schema) == ("custom_limit", 4096)
    result = resolve_metered_output_cap(schema, {"max_tokens": 10000, "custom_limit": 5000})
    assert result.effective_output_cap == 4096
    assert result.enforced_model_parameters == {"custom_limit": 4096}


@pytest.mark.parametrize(
    ("model", "parameter", "maximum", "expected"),
    [
        ("gpt-4o-mini", "max_tokens", 16384, 16384),
        ("claude-opus-4-8", "max_tokens", 128000, 20000),
        ("claude-opus-4-8", "max_tokens_to_sample", 64000, 20000),
        ("gemini-2.5-flash", "max_output_tokens", 65536, 20000),
        ("qwen-max", "max_tokens", 8192, 8192),
        ("grok-4.5", "max_tokens", None, 20000),
        ("deepseek-chat", "max_tokens", None, 20000),
    ],
)
def test_hosted_output_cap_uses_declared_parameter_and_tightest_limit(
    model: str, parameter: str, maximum: int | None, expected: int
) -> None:
    schema = _schema(maximum, parameter)
    schema.model = model
    if parameter == "max_output_tokens":
        schema.parameter_rules[0].use_template = "max_tokens"
    assert resolve_schema_output_limit(schema) == (parameter, maximum)
    parameters = {"max_tokens": 24000, "max_completion_tokens": 20000}
    result = resolve_metered_output_cap(schema, parameters)
    assert result.effective_output_cap == expected
    assert result.enforced_model_parameters == {parameter: expected}


@pytest.mark.parametrize("parameter", ["max_tokens", "max_tokens_to_sample"])
def test_anthropic_legacy_alias_cannot_override_reserved_cap(parameter: str) -> None:
    schema = _schema(64000, parameter)
    for legacy, expected in [(12000, 4000), (1000, 1000)]:
        result = resolve_metered_output_cap(schema, {"max_tokens": 4000, "max_tokens_to_sample": legacy})
        assert result.enforced_model_parameters == {parameter: expected}
        assert result.effective_output_cap == expected
