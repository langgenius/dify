import json
from uuid import uuid4

import pytest
from pydantic import ValidationError

from core.workflow.file_reference import build_file_reference
from models.agent_config_entities import (
    MAX_CONFIG_NOTE_CHARS,
    AgentHarnessCompactionMode,
    AgentHarnessProfile,
    AgentKnowledgeSpaceConfig,
    AgentSoulConfig,
    AgentSoulDifyToolConfig,
    AgentSoulHarnessConfig,
    AgentSoulKnowledgeConfig,
    AgentSoulModelSettings,
    DeclaredArrayItem,
    DeclaredOutputChildConfig,
    DeclaredOutputConfig,
    DeclaredOutputType,
    WorkflowNodeJobConfig,
    effective_declared_outputs,
)


def _dify_tool_config(**overrides: object) -> dict[str, object]:
    return {
        "provider_type": "plugin",
        "provider_id": "langgenius/search/search",
        "tool_name": "search",
        "credential_type": "unauthorized",
        **overrides,
    }


def test_call_agent_candidate_ids_are_unique_after_uuid_normalization() -> None:
    candidate_id = str(uuid4())

    with pytest.raises(ValidationError, match="distinct Agent IDs"):
        AgentSoulConfig.model_validate(
            {
                "call_agents": [
                    {"agent_id": candidate_id, "kind": "dify"},
                    {"agent_id": candidate_id.upper(), "kind": "dify"},
                ]
            }
        )


@pytest.mark.parametrize("limit", [1, 3, 100])
def test_dify_tool_call_limit_survives_soul_snapshot_round_trip(limit: int) -> None:
    soul = AgentSoulConfig.model_validate({"tools": {"dify_tools": [_dify_tool_config(max_calls_per_run=limit)]}})

    restored = AgentSoulConfig.model_validate_json(soul.model_dump_json())

    assert restored.tools.dify_tools[0].max_calls_per_run == limit


@pytest.mark.parametrize("limit", [0, -1, 1.5, 3.0, "3", "", True, False, [], {}])
def test_dify_tool_call_limit_rejects_non_positive_or_non_integer_values(limit: object) -> None:
    with pytest.raises(ValidationError, match="max_calls_per_run"):
        AgentSoulDifyToolConfig.model_validate(_dify_tool_config(max_calls_per_run=limit))


@pytest.mark.parametrize("last_limit", [5, 7])
def test_disabled_tool_preserves_last_limit_without_enabling_quota(last_limit: int) -> None:
    soul = AgentSoulConfig.model_validate(
        {"tools": {"dify_tools": [_dify_tool_config(max_calls_per_run=None, last_max_calls_per_run=last_limit)]}}
    )

    restored = AgentSoulConfig.model_validate_json(soul.model_dump_json())

    assert restored.tools.dify_tools[0].max_calls_per_run is None
    assert restored.tools.dify_tools[0].last_max_calls_per_run == last_limit


@pytest.mark.parametrize("last_limit", [0, True])
def test_last_tool_limit_requires_a_positive_integer(last_limit: object) -> None:
    with pytest.raises(ValidationError, match="last_max_calls_per_run"):
        AgentSoulDifyToolConfig.model_validate(_dify_tool_config(last_max_calls_per_run=last_limit))


def test_provider_level_tool_entry_cannot_set_a_call_limit() -> None:
    with pytest.raises(ValidationError, match="requires a concrete tool_name"):
        AgentSoulDifyToolConfig.model_validate(_dify_tool_config(tool_name=None, max_calls_per_run=3))


@pytest.mark.parametrize("enabled", [False, True])
def test_show_thoughts_round_trips_in_agent_soul(enabled: bool) -> None:
    soul = AgentSoulConfig.model_validate({"app_features": {"show_thoughts": {"enabled": enabled}}})

    restored = AgentSoulConfig.model_validate_json(soul.model_dump_json())

    assert restored.app_features.show_thoughts is not None
    assert restored.app_features.show_thoughts.enabled is enabled


def test_agent_soul_model_settings_preserves_plugin_declared_parameters() -> None:
    settings = AgentSoulModelSettings.model_validate(
        {
            "temperature": 0.7,
            "enable_thinking": True,
            "thinking_budget": 4096,
        }
    )

    dumped = settings.model_dump(mode="json", exclude_none=True)

    assert dumped["temperature"] == 0.7
    assert dumped["enable_thinking"] is True
    assert dumped["thinking_budget"] == 4096


@pytest.mark.parametrize(
    "response_format",
    [
        "text",
        "json_schema",
        {"type": "text"},
        {"type": "json_schema", "json_schema": {"name": "response", "schema": {"type": "object"}}},
        None,
    ],
)
def test_agent_model_response_format_preserves_plugin_and_legacy_shapes(response_format: object) -> None:
    settings = AgentSoulModelSettings.model_validate({"response_format": response_format})

    assert settings.model_dump(mode="json", exclude_none=True) == (
        {"response_format": response_format} if response_format is not None else {}
    )


@pytest.mark.parametrize("response_format", [[], ["text"], 1, True])
def test_agent_model_response_format_rejects_non_string_or_object_values(response_format: object) -> None:
    with pytest.raises(ValidationError, match="response_format"):
        AgentSoulModelSettings.model_validate({"response_format": response_format})


def test_file_default_value_accepts_canonical_reference_mapping() -> None:
    reference = build_file_reference(record_id="tool-file-1")

    config = DeclaredOutputConfig.model_validate(
        {
            "name": "report",
            "type": "file",
            "failure_strategy": {
                "on_failure": "default_value",
                "default_value": {
                    "transfer_method": "tool_file",
                    "reference": reference,
                },
            },
        }
    )

    assert config.type == DeclaredOutputType.FILE


def test_file_default_value_rejects_legacy_file_id_shape() -> None:
    with pytest.raises(ValueError, match="default_value shape"):
        _ = DeclaredOutputConfig.model_validate(
            {
                "name": "report",
                "type": "file",
                "failure_strategy": {
                    "on_failure": "default_value",
                    "default_value": {
                        "file_id": "legacy-file-id",
                    },
                },
            }
        )


def test_file_default_value_rejects_non_canonical_reference() -> None:
    with pytest.raises(ValueError, match="default_value shape"):
        _ = DeclaredOutputConfig.model_validate(
            {
                "name": "report",
                "type": "file",
                "failure_strategy": {
                    "on_failure": "default_value",
                    "default_value": {
                        "transfer_method": "tool_file",
                        "reference": "raw-tool-file-uuid",
                    },
                },
            }
        )


def test_array_file_default_value_accepts_canonical_mappings() -> None:
    first_reference = build_file_reference(record_id="tool-file-1")
    second_reference = build_file_reference(record_id="tool-file-2")

    config = DeclaredOutputConfig.model_validate(
        {
            "name": "reports",
            "type": "array",
            "array_item": {"type": "file"},
            "failure_strategy": {
                "on_failure": "default_value",
                "default_value": [
                    {"transfer_method": "tool_file", "reference": first_reference},
                    {"transfer_method": "tool_file", "reference": second_reference},
                ],
            },
        }
    )

    assert config.type == DeclaredOutputType.ARRAY


def test_array_file_default_value_rejects_legacy_item_shape() -> None:
    with pytest.raises(ValueError, match="default_value shape"):
        _ = DeclaredOutputConfig.model_validate(
            {
                "name": "reports",
                "type": "array",
                "array_item": {"type": "file"},
                "failure_strategy": {
                    "on_failure": "default_value",
                    "default_value": [{"file_id": "legacy-file-id"}],
                },
            }
        )


def test_declared_array_item_rejects_nested_arrays_and_non_object_children() -> None:
    with pytest.raises(ValueError, match="nested arrays"):
        DeclaredArrayItem(type=DeclaredOutputType.ARRAY)

    with pytest.raises(ValueError, match="array_item.children"):
        DeclaredArrayItem(
            type=DeclaredOutputType.STRING,
            children=[DeclaredOutputChildConfig(name="label", type=DeclaredOutputType.STRING)],
        )


def test_declared_output_child_validates_shape_and_defaults() -> None:
    file_child = DeclaredOutputChildConfig(name="report", type=DeclaredOutputType.FILE)
    assert file_child.file is not None

    array_child = DeclaredOutputChildConfig(name="items", type=DeclaredOutputType.ARRAY)
    assert array_child.array_item is not None
    assert array_child.array_item.type == DeclaredOutputType.OBJECT

    with pytest.raises(ValueError, match="output child name"):
        DeclaredOutputChildConfig(name="bad-name", type=DeclaredOutputType.STRING)

    with pytest.raises(ValueError, match="file metadata"):
        DeclaredOutputChildConfig(name="title", type=DeclaredOutputType.STRING, file={})

    with pytest.raises(ValueError, match="array_item is only allowed"):
        DeclaredOutputChildConfig(
            name="title",
            type=DeclaredOutputType.STRING,
            array_item={"type": DeclaredOutputType.STRING},
        )

    with pytest.raises(ValueError, match="children is only allowed"):
        DeclaredOutputChildConfig(
            name="title",
            type=DeclaredOutputType.STRING,
            children=[DeclaredOutputChildConfig(name="label", type=DeclaredOutputType.STRING)],
        )


def test_declared_output_child_schema_matches_nullable_serialization() -> None:
    config = DeclaredOutputConfig(
        name="response",
        type=DeclaredOutputType.OBJECT,
        children=[DeclaredOutputChildConfig(name="text", type=DeclaredOutputType.STRING)],
    )
    child = config.model_dump(mode="json")["children"][0]

    assert child["file"] is None
    assert child["array_item"] is None

    children_schema = DeclaredOutputConfig.model_json_schema(mode="serialization")["properties"]["children"]
    child_properties = children_schema["items"]["properties"]
    assert {"type": "null"} in child_properties["file"]["anyOf"]
    assert {"type": "null"} in child_properties["array_item"]["anyOf"]


def test_declared_output_validates_shape_and_defaults() -> None:
    file_output = DeclaredOutputConfig(name="report", type=DeclaredOutputType.FILE)
    assert file_output.file is not None

    array_output = DeclaredOutputConfig(name="items", type=DeclaredOutputType.ARRAY)
    assert array_output.array_item is not None
    assert array_output.array_item.type == DeclaredOutputType.OBJECT

    default_failure_strategy = DeclaredOutputConfig.model_validate(
        {"name": "summary", "type": "string", "failure_strategy": None}
    )
    assert default_failure_strategy.failure_strategy.on_failure == "stop"

    with pytest.raises(ValueError, match="output name"):
        DeclaredOutputConfig(name="bad-name", type=DeclaredOutputType.STRING)

    with pytest.raises(ValueError, match="file metadata"):
        DeclaredOutputConfig(name="summary", type=DeclaredOutputType.STRING, file={})

    with pytest.raises(ValueError, match="array_item is only allowed"):
        DeclaredOutputConfig(
            name="summary",
            type=DeclaredOutputType.STRING,
            array_item={"type": DeclaredOutputType.STRING},
        )

    with pytest.raises(ValueError, match="children is only allowed"):
        DeclaredOutputConfig(
            name="summary",
            type=DeclaredOutputType.STRING,
            children=[DeclaredOutputChildConfig(name="title", type=DeclaredOutputType.STRING)],
        )

    with pytest.raises(ValueError, match="output check is only allowed"):
        DeclaredOutputConfig.model_validate(
            {
                "name": "summary",
                "type": "string",
                "check": {
                    "enabled": True,
                    "prompt": "Compare output",
                    "benchmark_file_ref": {"name": "expected.pdf"},
                },
            }
        )


def test_workflow_node_job_reserves_system_output_names() -> None:
    for name in ("text", "switch", "_session"):
        with pytest.raises(ValueError, match=f"declared output name '{name}' is reserved"):
            WorkflowNodeJobConfig.model_validate({"declared_outputs": [{"name": name, "type": "string"}]})

    node_job = WorkflowNodeJobConfig.model_validate(
        {
            "declared_outputs": [
                {"name": "files", "type": "string"},
                {"name": "json", "type": "string"},
            ]
        }
    )
    assert [output.name for output in node_job.declared_outputs] == ["files", "json"]


def test_effective_declared_outputs_prepends_optional_system_text() -> None:
    custom = DeclaredOutputConfig(name="summary", type=DeclaredOutputType.STRING)

    effective = effective_declared_outputs([custom])

    assert [output.name for output in effective] == ["text", "summary"]
    assert effective[0].type == DeclaredOutputType.STRING
    assert effective[0].required is False


@pytest.mark.parametrize(
    ("enabled", "count", "expected"),
    [(False, 0, ["text"]), (False, 1, ["text"]), (False, 2, ["text"]), (True, 2, ["text", "switch"])],
)
def test_effective_outputs_follow_route_selection_contract(enabled: bool, count: int, expected: list[str]) -> None:
    job = WorkflowNodeJobConfig.model_validate(
        {
            "output_routes": {
                "enabled": enabled,
                "routes": [{"id": str(index), "name": "condition"} for index in range(count)],
            }
        }
    )
    assert [output.name for output in effective_declared_outputs([], job.output_routes)] == expected


@pytest.mark.parametrize("count", [0, 1])
def test_enabled_output_routes_require_at_least_two_routes(count: int) -> None:
    with pytest.raises(ValueError, match="at least two routes"):
        WorkflowNodeJobConfig.model_validate(
            {"output_routes": {"enabled": True, "routes": [{"id": str(index)} for index in range(count)]}}
        )


@pytest.mark.parametrize("ids", [[""], ["source"], ["fail-branch"], ["target"], ["same", "same"]])
def test_output_routes_reject_invalid_handle_identities(ids: list[str]) -> None:
    with pytest.raises(
        ValueError,
        match=(
            "(?:1 validation error for WorkflowNodeJobConfig\\\noutput_routes|1 "
            "validation error for WorkflowNodeJobConfig\\\noutput_routes\\.routes\\"
            ".0\\.id)"
        ),
    ):
        WorkflowNodeJobConfig.model_validate({"output_routes": {"routes": [{"id": id, "name": ""} for id in ids]}})


"""KnowledgeFS authoring and historical snapshot decoding contracts."""


def binding(**overrides: object) -> dict[str, object]:
    return {
        "id": "product",
        "control_space_id": "ba0b32b1-6c20-493b-96a7-f2d0031f6ba9",
        "name": "产品文档",
        **overrides,
    }


def test_knowledge_fs_round_trip_keeps_identity_and_missing_references() -> None:
    soul = AgentSoulConfig.model_validate({"knowledge": {"spaces": [binding(is_missing=True)]}})
    restored = AgentSoulConfig.model_validate_json(soul.model_dump_json())
    assert restored.knowledge == soul.knowledge
    assert restored.knowledge.spaces[0].is_missing
    assert restored.knowledge.sets == []


@pytest.mark.parametrize("value", ["bad-id", "../space", "00000000-0000-0000-0000-not-a-uuid00"])
def test_invalid_control_space_identifiers_are_rejected(value: str) -> None:
    with pytest.raises(ValidationError):
        AgentKnowledgeSpaceConfig.model_validate(binding(control_space_id=value))


@pytest.mark.parametrize("field", ["id", "name"])
@pytest.mark.parametrize("value", [" ", "line\nbreak", "null\x00byte"])
def test_alias_and_identity_cannot_inject_control_characters(field: str, value: str) -> None:
    with pytest.raises(ValidationError):
        AgentKnowledgeSpaceConfig.model_validate(binding(**{field: value}))


@pytest.mark.parametrize(
    ("field", "value"),
    [("id", "PRODUCT"), ("name", "产品文档"), ("control_space_id", "ba0b32b1-6c20-493b-96a7-f2d0031f6ba9")],
)
def test_duplicate_binding_identity_is_rejected(field: str, value: str) -> None:
    second = binding(id="second", name="Policies", control_space_id="a84a7a42-773a-4ce1-8c30-6b932bc7d6d3")
    second[field] = value
    with pytest.raises(ValidationError, match="unique"):
        AgentSoulKnowledgeConfig.model_validate({"spaces": [binding(), second]})


def test_alias_cannot_shadow_another_stable_id() -> None:
    with pytest.raises(ValidationError, match="shadow"):
        AgentSoulKnowledgeConfig.model_validate(
            {
                "spaces": [
                    binding(),
                    binding(
                        id="second",
                        name="PRODUCT",
                        control_space_id="a84a7a42-773a-4ce1-8c30-6b932bc7d6d3",
                    ),
                ]
            }
        )


def test_mixed_legacy_and_knowledge_fs_config_round_trips() -> None:
    config = AgentSoulKnowledgeConfig.model_validate(
        {
            "spaces": [binding()],
            "sets": [
                {
                    "id": "old",
                    "name": "Old",
                    "datasets": [{"id": "old-dataset"}],
                    "query": {"mode": "generated_query"},
                    "retrieval": {"mode": "multiple", "top_k": 5},
                }
            ],
        }
    )

    assert AgentSoulKnowledgeConfig.model_validate_json(config.model_dump_json()) == config


@pytest.mark.parametrize("overrides", [{"id": "PRODUCT"}, {"name": "产品文档"}])
def test_mixed_bindings_cannot_share_identity(overrides: dict[str, str]) -> None:
    with pytest.raises(ValidationError, match="unique across Agent and Classic"):
        AgentSoulKnowledgeConfig.model_validate(
            {
                "spaces": [binding()],
                "sets": [
                    {
                        "id": "old",
                        "name": "Old",
                        "datasets": [{"id": "old-dataset"}],
                        "query": {"mode": "generated_query"},
                        "retrieval": {"mode": "multiple", "top_k": 5},
                        **overrides,
                    }
                ],
            }
        )


"""Harness profile authoring and historical snapshot decoding contracts."""


def test_harness_defaults_to_standard_profile_with_safe_ceiling() -> None:
    soul = AgentSoulConfig.model_validate({})

    assert soul.harness.profile is AgentHarnessProfile.STANDARD
    assert soul.harness.compaction is AgentHarnessCompactionMode.AUTO
    assert soul.harness.shell_timeout_ceiling_seconds == 3600


def test_agent_soul_schema_version_defaults_to_two() -> None:
    assert AgentSoulConfig.model_validate({}).schema_version == 2


def test_config_note_rejects_text_over_the_cap() -> None:
    AgentSoulConfig.model_validate({"config_note": "x" * MAX_CONFIG_NOTE_CHARS})

    with pytest.raises(ValidationError):
        AgentSoulConfig.model_validate({"config_note": "x" * (MAX_CONFIG_NOTE_CHARS + 1)})


def test_historical_snapshot_without_harness_section_decodes_as_standard() -> None:
    legacy = AgentSoulConfig.model_validate({"schema_version": 1, "config_note": "note"})
    legacy_dump = legacy.model_dump(mode="json", exclude={"harness"})

    restored = AgentSoulConfig.model_validate_json(json.dumps(legacy_dump))

    assert restored.schema_version == 1
    assert restored.harness.profile is AgentHarnessProfile.STANDARD
    assert restored.harness.compaction is AgentHarnessCompactionMode.AUTO


def test_minimal_profile_round_trips_compaction_and_timeout_ceiling() -> None:
    soul = AgentSoulConfig.model_validate(
        {"harness": {"profile": "minimal", "compaction": "off", "shell_timeout_ceiling_seconds": 7200}}
    )

    restored = AgentSoulConfig.model_validate_json(soul.model_dump_json())

    assert restored.harness == soul.harness
    assert restored.harness.profile is AgentHarnessProfile.MINIMAL
    assert restored.harness.compaction is AgentHarnessCompactionMode.OFF
    assert restored.harness.shell_timeout_ceiling_seconds == 7200


@pytest.mark.parametrize("overrides", [{"compaction": "off"}, {"shell_timeout_ceiling_seconds": 86400}])
def test_standard_profile_rejects_minimal_only_overrides(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="standard"):
        AgentSoulHarnessConfig.model_validate({"profile": "standard", **overrides})


def test_standard_profile_accepts_default_minimal_only_fields() -> None:
    config = AgentSoulHarnessConfig.model_validate(
        {"profile": "standard", "compaction": "auto", "shell_timeout_ceiling_seconds": 3600}
    )

    assert config.profile is AgentHarnessProfile.STANDARD


@pytest.mark.parametrize("ceiling", [0, -1, 86401, 1.5, True])
def test_shell_timeout_ceiling_rejects_out_of_range_values(ceiling: object) -> None:
    with pytest.raises(ValidationError, match="shell_timeout_ceiling_seconds"):
        AgentSoulHarnessConfig.model_validate({"profile": "minimal", "shell_timeout_ceiling_seconds": ceiling})


def test_unknown_profile_values_are_rejected() -> None:
    with pytest.raises(ValidationError, match="profile"):
        AgentSoulHarnessConfig.model_validate({"profile": "turbo"})


# spec: agent-v2-composer/select-a-tool-model-and-reopen-the-draft
def test_selectors_round_trip_without_ui_markers_or_changes_to_environment_values() -> None:
    model = {"provider": "p", "model": "m", "model_type": "llm", "completion_params": {"temperature": 0}}
    app: dict[str, object] = {"app_id": "app", "inputs": {"count": 0}, "files": []}
    tool = AgentSoulDifyToolConfig.model_validate(
        _dify_tool_config(
            tool_parameters={
                "model": {**model, "type": "model-selector"},
                "app": {**app, "type": "app-selector"},
                "enabled": False,
                "limit": 0,
                "tags": ["a", "b"],
            }
        )
    )
    assert AgentSoulDifyToolConfig.model_validate_json(tool.model_dump_json()).runtime_parameters == {
        "model": model,
        "app": app,
        "enabled": False,
        "limit": 0,
        "tags": ["a", "b"],
    }
    with pytest.raises(ValidationError):
        AgentSoulConfig.model_validate({"env": {"variables": [{"name": "VAR", "value": app}]}})


@pytest.mark.parametrize(
    "setting",
    [
        {"resource": {"kind": "knowledge_fs", "control_space_id": "forged"}},
        {"model": {"model": "m"}},
        {"app": {"app_id": "id", "arbitrary": "key"}},
        {"app": {"app_id": "id", "inputs": {"nested": [{"api_key": "plaintext"}]}}},
        {"model": {"model": "m", "provider": "p", "model_type": "llm", "completion_params": {"token": "plaintext"}}},
    ],
)
def test_reject_arbitrary_tool_objects_and_embedded_secrets(setting: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AgentSoulDifyToolConfig.model_validate(_dify_tool_config(runtime_parameters=setting))


def test_resource_selector_is_reserved_only_for_the_knowledge_research_tool() -> None:
    selector = {"app_id": "app", "type": "app-selector"}
    tool = AgentSoulDifyToolConfig.model_validate(_dify_tool_config(runtime_parameters={"resource": selector}))
    assert tool.runtime_parameters == {"resource": {"app_id": "app"}}

    for forged in (selector, {"kind": "knowledge_fs", "control_space_id": "forged"}):
        with pytest.raises(ValidationError):
            AgentSoulDifyToolConfig.model_validate(
                _dify_tool_config(
                    provider_type="builtin",
                    provider_id="knowledge_fs",
                    tool_name="create_research_task",
                    tool_parameters={"resource": forged},
                )
            )
