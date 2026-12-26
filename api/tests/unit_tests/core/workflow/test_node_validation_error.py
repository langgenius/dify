from __future__ import annotations

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from core.workflow.human_input_adapter import adapt_human_input_node_data_for_graph, adapt_node_data_for_graph
from core.workflow.node_validation_error import (
    NodeConfigValidationError,
    format_dsl_path,
    format_node_validation_error,
    resolve_dsl_loc,
)
from core.workflow.nodes.human_input._exc import ExtensionsNotSetErrorValueError, InvalidTransferMethodError
from core.workflow.nodes.human_input.entities import HumanInputNodeDataFull
from graphon.file.enums import FileTransferMethod
from graphon.nodes.code.entities import CodeNodeData
from graphon.nodes.llm.entities import LLMNodeData
from graphon.nodes.start.entities import StartNodeData
from graphon.nodes.tool.entities import ToolNodeData


class _TypedSample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    count: int = 1
    ratio: float = 1.0
    flag: bool = True
    mapping: dict[str, str] = {}


def test_format_strips_union_tags_and_never_echoes_raw_values() -> None:
    raw: dict[str, object] = {
        "type": "human-input",
        "title": "Review",
        "delivery_methods": [{"type": "webapp", "id": "v9-intake-webapp"}],
    }
    adapted = adapt_human_input_node_data_for_graph(raw)
    with pytest.raises(ValidationError) as exc_info:
        HumanInputNodeDataFull.model_validate(adapted)

    formatted = format_node_validation_error(node_id="n0", raw_data=raw, adapted_data=adapted, error=exc_info.value)

    assert isinstance(formatted, NodeConfigValidationError)
    assert isinstance(formatted, ValueError)
    assert str(formatted) == "Node 'Review' (n0) requires a valid UUID for delivery_methods[0].id."
    assert formatted.node_id == "n0"
    assert formatted.field_loc == ("delivery_methods", 0, "id")
    assert "v9-intake-webapp" not in str(formatted)
    assert "webapp" not in str(formatted)


@pytest.mark.parametrize(
    ("recipients", "expected_path", "expected_phrase"),
    [
        (
            {"whole_workspace": "not-a-bool", "items": []},
            "delivery_methods[0].config.recipients.whole_workspace",
            "requires true or false for",
        ),
        (
            {"items": [{"type": "member", "user_id": 123}]},
            "delivery_methods[0].config.recipients.items[0].user_id",
            "requires text for",
        ),
    ],
)
def test_format_maps_adapted_legacy_keys_back_to_dsl_names(
    recipients: dict[str, object], expected_path: str, expected_phrase: str
) -> None:
    raw: dict[str, object] = {
        "type": "human-input",
        "title": "Review",
        "delivery_methods": [{"type": "email", "config": {"recipients": recipients, "subject": "Hi", "body": "Body"}}],
    }
    adapted = adapt_human_input_node_data_for_graph(raw)
    with pytest.raises(ValidationError) as exc_info:
        HumanInputNodeDataFull.model_validate(adapted)

    formatted = format_node_validation_error(node_id="n0", raw_data=raw, adapted_data=adapted, error=exc_info.value)

    assert str(formatted) == f"Node 'Review' (n0) {expected_phrase} {expected_path}."


def test_format_handles_discriminated_union_type_errors() -> None:
    bad_type: dict[str, object] = {
        "type": "human-input",
        "title": "Review",
        "delivery_methods": [{"type": "sms"}],
    }
    with pytest.raises(ValidationError) as exc_info:
        HumanInputNodeDataFull.model_validate(bad_type)
    formatted = format_node_validation_error(node_id="n0", raw_data=bad_type, error=exc_info.value)
    assert str(formatted) == "Node 'Review' (n0) has an unsupported value for delivery_methods[0].type."

    missing_type: dict[str, object] = {
        "type": "human-input",
        "title": "Review",
        "delivery_methods": [{"enabled": True}],
    }
    with pytest.raises(ValidationError) as exc_info:
        HumanInputNodeDataFull.model_validate(missing_type)
    formatted = format_node_validation_error(node_id="n0", raw_data=missing_type, error=exc_info.value)
    assert str(formatted) == "Node 'Review' (n0) is missing a valid type for delivery_methods[0]."


def test_format_handles_relocated_legacy_tool_parameters() -> None:
    raw: dict[str, object] = {
        "type": "tool",
        "title": "Search",
        "provider_id": "p",
        "provider_type": "builtin",
        "provider_name": "p",
        "tool_name": "t",
        "tool_label": "t",
        "tool_configurations": {"query": {"type": "variable", "value": 123}},
        "tool_parameters": {},
    }
    adapted = adapt_node_data_for_graph(raw)
    with pytest.raises(ValidationError) as exc_info:
        ToolNodeData.model_validate(adapted)

    formatted = format_node_validation_error(node_id="n1", raw_data=raw, adapted_data=adapted, error=exc_info.value)

    assert str(formatted) == "Node 'Search' (n1) has an invalid value for tool_parameters.query.type."


@pytest.mark.parametrize(
    ("model", "raw", "expected"),
    [
        (StartNodeData, {"type": "start", "variables": "secret"}, "Node 'n0' requires a list for variables."),
        (
            CodeNodeData,
            {
                "type": "code",
                "title": "Transform",
                "code_language": "unsupported",
                "code": "",
                "variables": [],
                "outputs": {},
            },
            "Node 'Transform' (n0) has an unsupported value for code_language.",
        ),
        (
            CodeNodeData,
            {"type": "code", "title": "Transform", "code_language": "python3", "variables": [], "outputs": {}},
            "Node 'Transform' (n0) is missing the required field code.",
        ),
        (
            LLMNodeData,
            {
                "type": "llm",
                "title": "Chat",
                "model": {"provider": "p", "name": "m", "mode": "chat"},
                "prompt_template": [{"role": "invalid", "text": "hi"}],
                "context": {"enabled": False},
            },
            "Node 'Chat' (n0) has an unsupported value for prompt_template[0].role.",
        ),
        (_TypedSample, {"count": "abc"}, "Node 'n0' requires an integer for count."),
        (_TypedSample, {"ratio": "abc"}, "Node 'n0' requires a number for ratio."),
        (_TypedSample, {"flag": "not-a-bool"}, "Node 'n0' requires true or false for flag."),
        (_TypedSample, {"mapping": "not-an-object"}, "Node 'n0' requires an object for mapping."),
        (_TypedSample, {"unknown_key": 1}, "Node 'n0' does not support the field unknown_key."),
    ],
)
def test_format_covers_common_pydantic_error_kinds(
    model: type[BaseModel], raw: dict[str, object], expected: str
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        model.model_validate(raw)

    formatted = format_node_validation_error(node_id="n0", raw_data=raw, error=exc_info.value)

    assert str(formatted) == expected


def test_format_preserves_human_input_domain_reasons_and_hides_unknown_internals() -> None:
    raw: dict[str, object] = {"type": "human-input", "title": "Review"}

    ext_error = format_node_validation_error(node_id="n0", raw_data=raw, error=ExtensionsNotSetErrorValueError())
    assert str(ext_error) == "Node 'Review' (n0): allowed_file_extensions not set."
    assert ext_error.field_loc == ()

    transfer_error = format_node_validation_error(
        node_id="n0", raw_data=raw, error=InvalidTransferMethodError(FileTransferMethod.TOOL_FILE)
    )
    assert str(transfer_error) == "Node 'Review' (n0): invalid file transfer method: tool_file."

    unknown_error = format_node_validation_error(node_id="n0", raw_data=raw, error=KeyError("secret_key"))
    assert str(unknown_error) == "Node 'Review' (n0) has invalid settings."
    assert "secret_key" not in str(unknown_error)


def test_resolve_and_format_dsl_path_strip_leading_data_wrapper() -> None:
    loc = resolve_dsl_loc({"retry_config": "bad"}, ("data", "retry_config"))
    assert loc == ("retry_config",)
    assert format_dsl_path(loc) == "retry_config"
