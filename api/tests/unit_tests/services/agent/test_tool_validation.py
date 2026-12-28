from uuid import uuid4

import pytest

from core.tools.entities.tool_entities import ToolParameter, ToolProviderType
from models.agent_config_entities import AgentSoulConfig
from services.agent.errors import InvalidComposerConfigError
from services.agent.tool_parameters import ToolProblem, resolve_settings
from services.agent.tool_validation import ToolDeclarations, require_valid_tools, tool_validation_result, validate_tools


def _field(name: str, kind: str = "string", **overrides: object) -> ToolParameter:
    return ToolParameter.model_validate(
        {
            "name": name,
            "label": {"en_US": name},
            "form": "form",
            "type": kind,
            "required": True,
            **overrides,
        }
    )


def _soul(*operations: dict[str, object], provider: str = "audio") -> AgentSoulConfig:
    return AgentSoulConfig.model_validate(
        {
            "tools": {
                "dify_tools": [
                    {"provider_type": "builtin", "provider_id": provider, "credential_type": "unauthorized", **op}
                    for op in operations
                ]
            }
        }
    )


def _options(*values: str) -> list[dict[str, object]]:
    return [{"value": value, "label": {"en_US": value}} for value in values]


@pytest.mark.parametrize(
    ("value", "default", "problem"),
    [
        (None, "retired", ToolProblem.INVALID_DEFAULT),
        ("retired", "available", ToolProblem.INVALID_OPTION),
        ("available", "retired", None),
        (None, None, None),
        ("  ", "available", ToolProblem.MISSING),
    ],
)
# spec: agent-v2-composer/check-a-required-selection
def test_setting_precedence(value: str | None, default: str | None, problem: ToolProblem | None) -> None:
    field = _field("model", "select", options=_options("available"), default=default)
    settings, issues = resolve_settings([field], {"model": value})
    assert [issue.code for issue in issues] == ([problem] if problem else [])
    assert settings == ({} if problem else {"model": "available"})


@pytest.mark.parametrize(
    ("required", "settings", "default", "expected"),
    [
        (True, {"model": ""}, None, [ToolProblem.NO_OPTIONS]),
        (True, {"model": "  "}, None, [ToolProblem.NO_OPTIONS]),
        (True, {}, "", [ToolProblem.NO_OPTIONS]),
        (False, {"model": "retired"}, None, [ToolProblem.NO_OPTIONS]),
        (False, {"model": ""}, None, []),
    ],
)
def test_empty_select_catalog_takes_precedence_over_empty_values(
    required: bool, settings: dict[str, str], default: str | None, expected: list[ToolProblem]
) -> None:
    field = _field("model", "select", options=[], required=required, default=default)
    values, issues = resolve_settings([field], settings)
    assert values == {}
    assert [issue.code for issue in issues] == expected


@pytest.mark.parametrize("value", [",", " , ", " , , "])
def test_empty_legacy_multiple_select_is_missing(value: str) -> None:
    field = _field("tags", "select", multiple=True, options=_options("a", "b"))
    settings, issues = resolve_settings([field], {"tags": value})
    assert settings == {}
    assert [issue.code for issue in issues] == [ToolProblem.MISSING]
    assert resolve_settings([field], {"tags": "a, , b"}) == ({"tags": ["a", "b"]}, [])


def test_validate_multiple_dynamic_and_hidden_values_without_invoking_tools() -> None:
    fields = [
        _field("flags", "select", options=_options("a", "b"), multiple=True),
        _field("dependent", show_on=[{"variable": "mode", "value": "manual"}]),
        _field("count", "number"),
        _field("enabled", "boolean"),
        _field("query", form="llm"),
        _field("dynamic", "dynamic-select"),
        _field("file", "files"),
        _field("api_key", "secret-input"),
    ]
    settings, issues = resolve_settings(
        fields,
        {
            "flags": ["a", "retired"],
            "count": 0,
            "enabled": False,
            "query": "do not pin",
            "dynamic": "pending",
        },
    )
    assert settings["count"] == 0
    assert settings["enabled"] is False
    assert "query" not in settings
    assert [issue.code for issue in issues] == [
        ToolProblem.INVALID_OPTION,
        ToolProblem.DYNAMIC,
        ToolProblem.UNSUPPORTED,
        ToolProblem.UNSUPPORTED,
    ]
    assert resolve_settings(fields[:1], {"flags": []})[1][0].code == ToolProblem.MISSING
    assert resolve_settings(fields[:1], {})[0] == {"flags": ["a"]}


def test_provider_expansion_deduplicates_reads_and_uses_explicit_settings() -> None:
    reads = []

    def catalog(tenant_id: str, kind: ToolProviderType, provider_id: str) -> ToolDeclarations:
        reads.append((tenant_id, kind, provider_id))
        return {"asr": [_field("model", "select")], "tts": [_field("model", "select", options=_options("p#m"))]}

    soul = _soul(
        {},
        {"tool_name": "tts", "runtime_parameters": {"model": "old-secret"}},
        {"tool_name": "removed"},
        {"provider_id": "ignored", "enabled": False},
    )
    findings = validate_tools("workspace", soul, catalog)
    assert reads == [("workspace", ToolProviderType.BUILT_IN, "audio")]
    assert [issue.code for issue in findings] == [
        ToolProblem.NO_OPTIONS,
        ToolProblem.INVALID_OPTION,
        ToolProblem.ACTION,
    ]
    result = tool_validation_result(findings)
    assert result["result"] == "invalid"
    assert "old-secret" not in str(result)
    with pytest.raises(InvalidComposerConfigError, match="agent_tool_no_options"):
        require_valid_tools(findings)


def test_distinguishes_missing_provider_from_retryable_failure() -> None:
    def unavailable(_tenant_id: str, _kind: ToolProviderType, _provider_id: str) -> ToolDeclarations:
        raise TimeoutError("never expose file URL or token")

    soul = _soul({"tool_name": "asr"})
    missing = validate_tools("workspace", soul, lambda *_: None)
    assert missing[0].code == ToolProblem.PROVIDER
    assert missing[0].report()["retryable"] is False
    report = validate_tools("workspace", soul, unavailable)[0].report()
    assert report["code"] == ToolProblem.UNAVAILABLE
    assert report["retryable"] is True
    assert "never expose" not in str(report)


# spec: agent-v2-composer/research-requires-an-agent-knowledge-base
@pytest.mark.parametrize("entry", [{}, {"tool_name": "create_research_task"}])
def test_research_only_uses_available_bindings(entry: dict[str, object]) -> None:
    declarations = {"create_research_task": [_field("resource", "object"), _field("query", form="llm")]}
    soul = _soul(entry, provider="knowledge_fs")
    assert validate_tools("tenant", soul, lambda *_: declarations)[0].code == ToolProblem.KNOWLEDGE
    soul = AgentSoulConfig.model_validate(
        {
            "tools": soul.tools,
            "knowledge": {
                "spaces": [{"id": "one", "control_space_id": str(uuid4()), "name": "base", "is_missing": True}]
            },
        }
    )
    assert validate_tools("tenant", soul, lambda *_: declarations)[0].code == ToolProblem.KNOWLEDGE
    soul.knowledge.spaces[0].is_missing = False
    assert validate_tools("tenant", soul, lambda *_: declarations) == []


def test_duplicate_operation_and_invalid_selector_are_distinct() -> None:
    soul = _soul({"tool_name": "search"}, {"tool_name": "search", "runtime_parameters": {"model": "bad"}})
    issues = validate_tools("tenant", soul, lambda *_: {"search": [_field("model", "model-selector")]})
    assert [issue.code for issue in issues] == [
        ToolProblem.MISSING,
        ToolProblem.DUPLICATE,
        ToolProblem.INVALID_SELECTOR,
    ]
