import asyncio

import pytest
from jsonschema.validators import validator_for
from pydantic import JsonValue, TypeAdapter, ValidationError
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.output import ToolOutput

import dify_agent.layers.output as output_exports
from dify_agent.agent_stub.protocol import file_reference
from dify_agent.layers.output import DifyOutputLayerConfig
from dify_agent.layers.output.output_layer import Capability
from dify_agent.runtime.agent_factory import create_agent
from tests.local.dify_agent.module_support import deps_for


def _json_schema() -> dict[str, JsonValue]:
    return {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "severity": {"type": "string", "enum": ["low", "medium", "high"]},
            "actions": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["title", "severity", "actions"],
        "additionalProperties": False,
    }


def _file_schema() -> dict[str, JsonValue]:
    # Mirror the two branches emitted by the workflow Agent v2 request builder.
    return {
        "title": "AgentStubFileMapping",
        "anyOf": [
            {
                "type": "object",
                "properties": {
                    "transfer_method": {"enum": ["tool_file"]},
                    "reference": {
                        "type": "string",
                        "pattern": r"^dify-file-ref:eyJyZWNvcmRfaWQiOi[A-Za-z0-9_-]+={0,2}$",
                    },
                },
                "required": ["transfer_method", "reference"],
                "additionalProperties": False,
            },
            {
                "type": "object",
                "properties": {"transfer_method": {"enum": ["remote_url"]}, "url": {"type": "string", "minLength": 1}},
                "required": ["transfer_method", "url"],
                "additionalProperties": False,
            },
        ],
    }


def _recursive_json_schema() -> dict[str, JsonValue]:
    return {
        "type": "object",
        "properties": {"node": {"$ref": "#/$defs/node"}},
        "$defs": {
            "node": {"type": "object", "properties": {"child": {"$ref": "#/$defs/node"}}, "additionalProperties": False}
        },
        "additionalProperties": False,
    }


def _remote_ref_schema() -> dict[str, JsonValue]:
    return {"type": "object", "properties": {"title": {"$ref": "https://example.com/schema.json"}}}


def _literal_dollar_ref_value_schema() -> dict[str, JsonValue]:
    return {
        "type": "object",
        "properties": {
            "payload": {"const": {"$ref": "https://example.com/literal", "kind": "literal"}},
            "metadata": {
                "type": "object",
                "default": {"$ref": "https://example.com/default", "note": "literal default"},
                "examples": [{"$ref": "https://example.com/example", "note": "example value"}],
            },
            "label": {"$ref": "#/$defs/Label"},
        },
        "required": ["payload", "metadata", "label"],
        "$defs": {"Label": {"type": "string"}},
        "additionalProperties": False,
    }


def _object_local_definitions_ref_schema() -> dict[str, JsonValue]:
    return {
        "type": "object",
        "properties": {"items": {"$ref": "#/definitions/itemArray"}},
        "required": ["items"],
        "definitions": {"itemArray": {"type": "array", "items": {"type": "string"}}},
    }


def _keyword_named_property_ref_schema(property_name: str) -> dict[str, JsonValue]:
    return {
        "type": "object",
        "properties": {property_name: {"$ref": "#/$defs/Widget"}},
        "required": [property_name],
        "$defs": {"Widget": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    }


def _keyword_named_property_remote_ref_schema(property_name: str) -> dict[str, JsonValue]:
    return {"type": "object", "properties": {property_name: {"$ref": "https://example.com/schema.json"}}}


def _object_local_defs_ref_schema() -> dict[str, JsonValue]:
    return {
        "type": "object",
        "properties": {"items": {"$ref": "#/$defs/itemArray"}},
        "required": ["items"],
        "$defs": {"itemArray": {"type": "array", "items": {"type": "string"}}},
    }


def _invalid_json_schema() -> dict[str, JsonValue]:
    return {"type": "object", "properties": {"title": {"type": "wat"}}}


def _validated_output_type(output_spec: object) -> object:
    assert isinstance(output_spec, ToolOutput)
    return output_spec.output


def test_output_package_exports_client_safe_config_symbols_only() -> None:
    assert output_exports.__all__ == ["DifyOutputLayerConfig"]
    assert not hasattr(output_exports, "DifyOutputLayer")


def test_output_layer_config_accepts_valid_object_schema_without_public_tool_name() -> None:
    config = DifyOutputLayerConfig(json_schema=_json_schema())
    assert hasattr(config, "name") is False
    assert config.model_dump(mode="json") == {"json_schema": _json_schema(), "description": None, "strict": None}


def test_output_layer_config_rejects_non_object_top_level_json_schema() -> None:
    with pytest.raises(ValidationError, match="Schema must declare an object output"):
        _ = DifyOutputLayerConfig(json_schema={"type": "array", "items": {"type": "string"}})


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"json_schema": _json_schema(), "name": "bad name"}, "Extra inputs are not permitted"),
        ({"json_schema": _json_schema(), "unknown": True}, "Extra inputs are not permitted"),
    ],
)
def test_output_layer_config_rejects_invalid_input(payload: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _ = DifyOutputLayerConfig.model_validate(payload)


def test_output_layer_builds_validated_output_contract_for_object_schema() -> None:
    config = DifyOutputLayerConfig(json_schema=_json_schema(), description="Structured incident summary.", strict=True)
    layer = _output(config)
    output_contract = layer
    output_type = output_contract.output_type
    output_schema = TypeAdapter(output_type.output).json_schema() if isinstance(output_type, ToolOutput) else {}
    valid_output = {"title": "Database outage", "severity": "high", "actions": ["page on-call"]}
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    assert isinstance(output_type, ToolOutput)
    assert output_type.name == "final_output"
    assert output_type.description is None
    assert output_type.strict is True
    assert output_schema["type"] == "object"
    assert output_schema["title"] == "final_output"
    assert output_schema["description"] == "Structured incident summary."
    assert output_adapter.validate_python(valid_output) == valid_output


@pytest.mark.parametrize(
    ("invalid_output", "message"),
    [
        (
            {"title": "Database outage", "severity": "high", "actions": "page on-call"},
            "Output does not match JSON Schema",
        ),
        ({"title": "Database outage", "actions": []}, "Output does not match JSON Schema"),
        ({"title": "Database outage", "severity": "urgent", "actions": []}, "Output does not match JSON Schema"),
        (
            {"title": "Database outage", "severity": "high", "actions": [], "extra": True},
            "Output does not match JSON Schema",
        ),
    ],
)
def test_output_layer_object_contract_rejects_invalid_output(invalid_output: JsonValue, message: str) -> None:
    output_contract = _output(DifyOutputLayerConfig(json_schema=_json_schema()))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    with pytest.raises(ValidationError, match=message):
        _ = output_adapter.validate_python(invalid_output)


def test_output_layer_rejects_non_defs_local_ref_in_direct_object_schema() -> None:
    config = DifyOutputLayerConfig(json_schema=_object_local_definitions_ref_schema())
    with pytest.raises(ValueError, match="Only local refs under '#/\\$defs/' are supported"):
        _ = _output(config)


def test_output_layer_keeps_local_defs_ref_working_in_direct_object_schema() -> None:
    output_contract = _output(DifyOutputLayerConfig(json_schema=_object_local_defs_ref_schema()))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()
    assert isinstance(output_contract.output_type, ToolOutput)
    assert output_schema == {
        "type": "object",
        "properties": {"items": {"type": "array", "items": {"type": "string"}}},
        "required": ["items"],
        "title": "final_output",
    }
    assert output_adapter.validate_python({"items": ["a", "b"]}) == {"items": ["a", "b"]}


@pytest.mark.parametrize(
    ("definition_name", "reference"),
    [
        ("Widget/Info", "#/$defs/Widget~1Info"),
        ("Widget Info", "#/$defs/Widget%20Info"),
        ("Widget/Info", "#/$defs/Widget%7E1Info"),
        ("Widget~Info", "#/$defs/Widget~0Info"),
        ("Widget~1Info", "#/$defs/Widget~01Info"),
        ("Widget", "#/%24defs/Widget"),
    ],
)
def test_output_layer_resolves_json_pointer_escaped_defs_names(
    definition_name: str,
    reference: str,
) -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "properties": {"widget": {"$ref": reference}},
        "required": ["widget"],
        "$defs": {
            definition_name: {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
            }
        },
    }
    output_contract = _output(DifyOutputLayerConfig(json_schema=schema))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))

    assert output_adapter.json_schema()["properties"]["widget"] == {
        "type": "object",
        "properties": {"id": {"type": "string"}},
        "required": ["id"],
    }
    assert output_adapter.validate_python({"widget": {"id": "widget-1"}}) == {"widget": {"id": "widget-1"}}
    with pytest.raises(ValidationError, match="'id' is a required property"):
        _ = output_adapter.validate_python({"widget": {}})


@pytest.mark.parametrize(
    ("reference", "message"),
    [
        ("#%2F$defs/Widget", r"Only local refs under '#/\$defs/' are supported"),
        ("#/$defs/Widget/Nested", r"Nested local \$ref paths are not supported"),
        ("#/$defs/Widget%2FNested", r"Nested local \$ref paths are not supported"),
        ("#/$defs/Widget~2Info", "Invalid JSON Pointer escape"),
        ("#/$defs/Widget~", "Invalid JSON Pointer escape"),
        ("#/$defs/Widget%FFInfo", "Invalid percent-encoded JSON Pointer"),
    ],
)
def test_output_layer_rejects_invalid_local_defs_refs_during_contract_build(reference: str, message: str) -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "properties": {"widget": {"$ref": reference}},
        "$defs": {
            "Widget": {"Nested": {"type": "string"}},
            "Widget/Nested": {"type": "string"},
        },
    }
    config = DifyOutputLayerConfig(json_schema=schema)
    with pytest.raises(ValueError, match=message):
        _ = _output(config)


@pytest.mark.parametrize("definitions", [None, {}], ids=["omitted", "empty"])
def test_output_layer_rejects_unresolved_local_defs_ref_during_contract_build(
    definitions: dict[str, JsonValue] | None,
) -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "properties": {"widget": {"$ref": "#/$defs/Widget"}},
    }
    if definitions is not None:
        schema["$defs"] = definitions
    config = DifyOutputLayerConfig(json_schema=schema)
    with pytest.raises(ValueError, match=r"Local \$ref '#/\$defs/Widget' could not be resolved from \$defs\."):
        _ = _output(config)


@pytest.mark.parametrize("property_name", ["const", "default", "enum", "example", "examples"])
def test_output_layer_resolves_local_defs_ref_under_keyword_named_property(property_name: str) -> None:
    config = DifyOutputLayerConfig(json_schema=_keyword_named_property_ref_schema(property_name))
    output_contract = _output(config)
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()
    assert output_schema["properties"] == {
        property_name: {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
    }
    assert "$defs" not in output_schema
    payload = {property_name: {"id": "widget-1"}}
    assert output_adapter.validate_python(payload) == payload


@pytest.mark.parametrize("property_name", ["const", "default", "enum", "example", "examples"])
def test_output_layer_rejects_remote_ref_under_keyword_named_property(property_name: str) -> None:
    config = DifyOutputLayerConfig(json_schema=_keyword_named_property_remote_ref_schema(property_name))
    with pytest.raises(ValueError, match="Remote \\$ref values are not supported"):
        _ = _output(config)


def test_output_layer_runs_agent_with_keyword_named_ref_property() -> None:
    config = DifyOutputLayerConfig(json_schema=_keyword_named_property_ref_schema("default"))
    output_contract = _output(config)

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        output_tool = next(tool for tool in info.output_tools if tool.name == "final_output")
        assert output_tool.parameters_json_schema["properties"] == {
            "default": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
        }
        assert "$defs" not in output_tool.parameters_json_schema
        return ModelResponse(parts=[ToolCallPart("final_output", {"default": {"id": "widget-1"}})])

    agent = create_agent(
        FunctionModel(model),
        toolsets=[],
        capabilities=[],
        output_type=output_contract.output_type,
    )
    with asyncio.Runner():
        result = agent.run_sync("Return a widget with id widget-1.", deps=deps_for("output", config))
    assert result.output == {"default": {"id": "widget-1"}}


def test_output_layer_retries_unpadded_tool_file_in_same_run() -> None:
    config = DifyOutputLayerConfig(
        json_schema={"type": "object", "properties": {"result_file": _file_schema()}, "required": ["result_file"]}
    )
    reference = file_reference("0b9e6c3a-5d2f-4c1e-9a7b-3f8e2d1c4b5a")
    assert reference.endswith("==")
    attempts: list[str] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if attempts:
            retry = next(
                part
                for message in messages
                for part in message.parts
                if isinstance(part, ToolReturnPart) and part.outcome == "retried" and part.tool_name == "final_output"
            )
            assert "$.result_file.reference" in retry.model_response_str()
            assert "including padding" in retry.model_response_str()
        attempts.append(reference if attempts else reference.rstrip("="))
        file = {"transfer_method": "tool_file", "reference": attempts[-1]}
        return ModelResponse(parts=[ToolCallPart("final_output", {"result_file": file})])

    agent = create_agent(FunctionModel(model), toolsets=[], capabilities=[], output_type=_output(config).output_type)
    with asyncio.Runner():
        result = agent.run_sync("Return the uploaded file.", deps=deps_for("output", config))
    assert attempts == [reference.rstrip("="), reference]
    assert result.output == {"result_file": {"transfer_method": "tool_file", "reference": reference}}


def test_output_layer_validates_only_declared_file_references() -> None:
    config = DifyOutputLayerConfig(
        json_schema={
            "type": "object",
            "properties": {"files": {"type": "array", "items": _file_schema()}, "metadata": {"type": "object"}},
        }
    )
    adapter = TypeAdapter(_validated_output_type(_output(config).output_type))
    remote = {"transfer_method": "remote_url", "url": "https://example.com/report"}
    uploaded = {"transfer_method": "tool_file", "reference": file_reference("xy")}
    metadata = {"transfer_method": "tool_file", "reference": "opaque"}
    payload = {"files": [remote, uploaded], "metadata": metadata}
    assert adapter.validate_python(payload) == payload

    # Both an empty record_id and truncated JSON can match the schema pattern.
    for reference in (file_reference(""), file_reference("xy")[:-4]):
        with pytest.raises(ValidationError, match=r"\$\.files\[1\]\.reference") as exc:
            adapter.validate_python({"files": [remote, {**uploaded, "reference": reference}]})
        assert reference not in exc.value.errors()[0]["msg"]


def test_output_layer_rejects_recursive_json_schema_during_contract_build() -> None:
    config = DifyOutputLayerConfig(json_schema=_recursive_json_schema())
    with pytest.raises(ValueError):
        _ = _output(config)


def test_output_layer_rejects_invalid_json_schema_during_contract_build() -> None:
    config = DifyOutputLayerConfig(json_schema=_invalid_json_schema())
    with pytest.raises(ValueError):
        _ = _output(config)


def test_output_layer_rejects_remote_ref_during_contract_build() -> None:
    config = DifyOutputLayerConfig(json_schema=_remote_ref_schema())
    with pytest.raises(ValueError, match="Remote \\$ref values are not supported"):
        _ = _output(config)


def test_output_layer_keeps_literal_dollar_ref_values_when_inlining_local_defs() -> None:
    output_contract = _output(DifyOutputLayerConfig(json_schema=_literal_dollar_ref_value_schema()))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()
    assert "$defs" not in output_schema
    assert output_schema["properties"] == {
        "payload": {"const": {"$ref": "https://example.com/literal", "kind": "literal"}},
        "metadata": {
            "type": "object",
            "default": {"$ref": "https://example.com/default", "note": "literal default"},
            "examples": [{"$ref": "https://example.com/example", "note": "example value"}],
        },
        "label": {"type": "string"},
    }
    payload = {
        "payload": {"$ref": "https://example.com/literal", "kind": "literal"},
        "metadata": {"note": "runtime value"},
        "label": "label-1",
    }
    assert output_adapter.validate_python(payload) == payload
    with pytest.raises(ValidationError, match="Output does not match JSON Schema"):
        _ = output_adapter.validate_python({**payload, "payload": {"kind": "different"}})


def _keyword_named_schema_map_ref_schema(map_keyword: str, *, remote: bool = False) -> dict[str, JsonValue]:
    ref = "https://example.com/schema.json" if remote else "#/$defs/Widget"
    root_defs: dict[str, JsonValue] = {
        "Widget": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
    }
    schema: dict[str, JsonValue] = {"type": "object", "$defs": root_defs}
    if map_keyword == "$defs":
        root_defs["default"] = {"$ref": ref}
        schema["properties"] = {"default": {"$ref": "#/$defs/default"}}
    else:
        schema[map_keyword] = {"default": {"$ref": ref}}
    if map_keyword == "dependencies":
        # Draft-07 evaluates schema dependencies; newer drafts use dependentSchemas.
        schema["$schema"] = "http://json-schema.org/draft-07/schema#"
    return schema


@pytest.mark.parametrize("map_keyword", ["$defs", "dependentSchemas", "dependencies", "patternProperties"])
def test_output_layer_resolves_ref_under_keyword_named_schema_map_entry(map_keyword: str) -> None:
    config = DifyOutputLayerConfig(json_schema=_keyword_named_schema_map_ref_schema(map_keyword))
    output_contract = _output(config)
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()
    assert "$defs" not in output_schema
    exposed_map = output_schema["properties" if map_keyword == "$defs" else map_keyword]
    assert exposed_map["default"] == {
        "type": "object",
        "properties": {"id": {"type": "string"}},
        "required": ["id"],
    }
    if map_keyword in {"dependencies", "dependentSchemas"}:
        valid_output = {"default": "trigger", "id": "widget-1"}
        invalid_output = {"default": "trigger"}
        assert output_adapter.validate_python({}) == {}
    else:
        valid_output = {"default": {"id": "widget-1"}}
        invalid_output = {"default": {}}
    assert output_adapter.validate_python(valid_output) == valid_output
    with pytest.raises(ValidationError, match="'id' is a required property"):
        _ = output_adapter.validate_python(invalid_output)


@pytest.mark.parametrize(
    "map_keyword", ["$defs", "definitions", "dependentSchemas", "dependencies", "patternProperties"]
)
def test_output_layer_rejects_remote_ref_under_keyword_named_schema_map_entry(map_keyword: str) -> None:
    config = DifyOutputLayerConfig(json_schema=_keyword_named_schema_map_ref_schema(map_keyword, remote=True))
    with pytest.raises(ValueError, match="Remote \\$ref values are not supported"):
        _ = _output(config)


def test_output_layer_preserves_ref_and_sibling_object_constraints_via_all_of() -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "$defs": {
            "Base": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
            }
        },
        "properties": {
            "item": {
                "$ref": "#/$defs/Base",
                "description": "Extended widget",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            }
        },
        "required": ["item"],
    }
    output_contract = _output(DifyOutputLayerConfig(json_schema=schema))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()

    assert "$defs" not in output_schema
    item_schema = output_schema["properties"]["item"]
    assert item_schema["description"] == "Extended widget"
    assert item_schema["allOf"] == [
        {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        {"properties": {"name": {"type": "string"}}, "required": ["name"]},
    ]

    exposed_validator = validator_for(output_schema)(output_schema)
    valid_payload = {"item": {"id": "1", "name": "alpha"}}
    missing_id_payload = {"item": {"name": "alpha"}}
    missing_name_payload = {"item": {"id": "1"}}

    assert exposed_validator.is_valid(valid_payload)
    assert output_adapter.validate_python(valid_payload) == valid_payload
    assert not exposed_validator.is_valid(missing_id_payload)
    assert not exposed_validator.is_valid(missing_name_payload)
    with pytest.raises(ValidationError, match="Output does not match JSON Schema"):
        _ = output_adapter.validate_python(missing_id_payload)
    with pytest.raises(ValidationError, match="Output does not match JSON Schema"):
        _ = output_adapter.validate_python(missing_name_payload)


def test_output_layer_preserves_ref_numeric_bound_when_sibling_is_looser() -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "$defs": {"Positive": {"type": "integer", "minimum": 0}},
        "properties": {"score": {"$ref": "#/$defs/Positive", "minimum": -10}},
        "required": ["score"],
    }
    output_contract = _output(DifyOutputLayerConfig(json_schema=schema))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()

    exposed_validator = validator_for(output_schema)(output_schema)
    assert exposed_validator.is_valid({"score": 5})
    assert output_adapter.validate_python({"score": 5}) == {"score": 5}
    assert not exposed_validator.is_valid({"score": -5})
    with pytest.raises(ValidationError, match="Output does not match JSON Schema"):
        _ = output_adapter.validate_python({"score": -5})


def test_output_layer_keeps_unevaluated_properties_beside_all_of_for_ref_siblings() -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "$defs": {
            "Base": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
            }
        },
        "properties": {
            "item": {
                "$ref": "#/$defs/Base",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
                "unevaluatedProperties": False,
            }
        },
        "required": ["item"],
    }
    output_contract = _output(DifyOutputLayerConfig(json_schema=schema))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()

    item_schema = output_schema["properties"]["item"]
    assert item_schema["unevaluatedProperties"] is False
    assert "allOf" in item_schema

    exposed_validator = validator_for(output_schema)(output_schema)
    valid_payload = {"item": {"id": "1", "name": "alpha"}}
    extra_prop_payload = {"item": {"id": "1", "name": "alpha", "extra": True}}

    assert exposed_validator.is_valid(valid_payload)
    assert output_adapter.validate_python(valid_payload) == valid_payload
    assert not exposed_validator.is_valid(extra_prop_payload)
    with pytest.raises(ValidationError, match="Output does not match JSON Schema"):
        _ = output_adapter.validate_python(extra_prop_payload)


def test_output_layer_keeps_pure_annotation_siblings_flat_on_ref() -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "$defs": {
            "Widget": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
            }
        },
        "properties": {
            "widget": {
                "$ref": "#/$defs/Widget",
                "description": "Primary widget",
                "examples": [{"id": "w1"}],
            }
        },
        "required": ["widget"],
    }
    output_contract = _output(DifyOutputLayerConfig(json_schema=schema))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()

    assert output_schema["properties"]["widget"] == {
        "type": "object",
        "properties": {"id": {"type": "string"}},
        "required": ["id"],
        "description": "Primary widget",
        "examples": [{"id": "w1"}],
    }
    assert output_adapter.validate_python({"widget": {"id": "w1"}}) == {"widget": {"id": "w1"}}


def test_output_layer_strips_root_defs_and_preserves_root_ref_siblings() -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "$ref": "#/$defs/Base",
        "properties": {"extra": {"type": "integer"}},
        "required": ["extra"],
        "$defs": {
            "Base": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
            }
        },
    }
    output_contract = _output(DifyOutputLayerConfig(json_schema=schema))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()

    assert "$defs" not in output_schema
    assert output_schema["type"] == "object"
    assert output_schema["title"] == "final_output"
    assert output_schema["allOf"] == [
        {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
        {"properties": {"extra": {"type": "integer"}}, "required": ["extra"]},
    ]

    exposed_validator = validator_for(output_schema)(output_schema)
    assert exposed_validator.is_valid({"id": "1", "extra": 2})
    assert output_adapter.validate_python({"id": "1", "extra": 2}) == {"id": "1", "extra": 2}
    assert not exposed_validator.is_valid({"extra": 2})
    assert not exposed_validator.is_valid({"id": "1"})
    with pytest.raises(ValidationError, match="Output does not match JSON Schema"):
        _ = output_adapter.validate_python({"extra": 2})


def test_output_layer_ignores_ref_siblings_under_draft7_schema() -> None:
    schema: dict[str, JsonValue] = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "type": "object",
        "$defs": {
            "Widget": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
            }
        },
        "properties": {
            "widget": {
                "$ref": "#/$defs/Widget",
                "required": ["other"],
                "properties": {"other": {"type": "string"}},
            }
        },
        "required": ["widget"],
    }
    output_contract = _output(DifyOutputLayerConfig(json_schema=schema))
    output_adapter = TypeAdapter(_validated_output_type(output_contract.output_type))
    output_schema = output_adapter.json_schema()

    assert "$defs" not in output_schema
    assert output_schema["properties"]["widget"] == {
        "type": "object",
        "properties": {"id": {"type": "string"}},
        "required": ["id"],
    }

    exposed_validator = validator_for(output_schema)(output_schema)
    assert exposed_validator.is_valid({"widget": {"id": "w1"}})
    assert output_adapter.validate_python({"widget": {"id": "w1"}}) == {"widget": {"id": "w1"}}
    assert not exposed_validator.is_valid({"widget": {"other": "x"}})
    with pytest.raises(ValidationError, match="Output does not match JSON Schema"):
        _ = output_adapter.validate_python({"widget": {"other": "x"}})


def test_output_layer_runs_agent_with_ref_and_sibling_constraints() -> None:
    schema: dict[str, JsonValue] = {
        "type": "object",
        "$defs": {
            "Base": {
                "type": "object",
                "properties": {"id": {"type": "string"}},
                "required": ["id"],
            }
        },
        "properties": {
            "item": {
                "$ref": "#/$defs/Base",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
            }
        },
        "required": ["item"],
    }
    config = DifyOutputLayerConfig(json_schema=schema)
    output_contract = _output(config)

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del messages
        output_tool = next(tool for tool in info.output_tools if tool.name == "final_output")
        assert "$defs" not in output_tool.parameters_json_schema
        assert output_tool.parameters_json_schema["properties"]["item"] == {
            "allOf": [
                {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
                {"properties": {"name": {"type": "string"}}, "required": ["name"]},
            ]
        }
        return ModelResponse(parts=[ToolCallPart("final_output", {"item": {"id": "widget-1", "name": "alpha"}})])

    agent = create_agent(
        FunctionModel(model),
        toolsets=[],
        capabilities=[],
        output_type=output_contract.output_type,
    )
    with asyncio.Runner():
        result = agent.run_sync("Return an extended item.", deps=deps_for("output", config))
    assert result.output == {"item": {"id": "widget-1", "name": "alpha"}}


def _output(config):
    return Capability("output").build_output_contract(deps_for("output", config))
