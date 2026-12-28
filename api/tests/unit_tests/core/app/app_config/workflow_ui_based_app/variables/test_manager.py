import json

import pytest
from pydantic import ValidationError

from core.app.app_config.entities import RagPipelineVariableEntity
from core.app.app_config.workflow_ui_based_app.variables.manager import (
    WorkflowVariablesConfigManager,
)
from graphon.variables.input_entities import VariableEntity, VariableEntityType
from models.workflow import Workflow, WorkflowType


def _workflow(nodes: list[dict[str, object]]) -> Workflow:
    return Workflow.new(
        tenant_id="tenant-1",
        app_id="app-1",
        type=WorkflowType.WORKFLOW,
        version=Workflow.VERSION_DRAFT,
        graph=json.dumps({"nodes": nodes}),
        features="{}",
        created_by="account-1",
        environment_variables=[],
        conversation_variables=[],
        rag_pipeline_variables=[],
    )


def _workflow_with_inputs(variables: list[dict[str, object]]) -> Workflow:
    return _workflow([{"id": "start", "data": {"type": "start", "variables": variables}}])


def _rag_variable(variable: str, belong_to_node_id: str) -> dict[str, object]:
    return {
        "variable": variable,
        "belong_to_node_id": belong_to_node_id,
        "type": "text-input",
        "label": f"Label of {variable}",
        "max_length": 48,
        "required": True,
        "tooltips": f"Tip for {variable}",
        "placeholder": f"Enter {variable}",
    }


def _rag_entity(variable: str, belong_to_node_id: str) -> RagPipelineVariableEntity:
    return RagPipelineVariableEntity(
        variable=variable,
        belong_to_node_id=belong_to_node_id,
        type=VariableEntityType.TEXT_INPUT,
        label=f"Label of {variable}",
        max_length=48,
        required=True,
        tooltips=f"Tip for {variable}",
        placeholder=f"Enter {variable}",
    )


# =============================
# Test Convert (user_input_form)
# =============================


class TestWorkflowVariablesConfigManagerConvert:
    def test_convert_success_multiple_variables(self) -> None:
        workflow = _workflow_with_inputs(
            [
                {"variable": "var2", "label": "Variable 2", "type": "text-input", "max_length": 48, "required": True},
                {"variable": "var1", "label": "Variable 1", "type": "select", "options": ["b", "a"], "default": "a"},
            ]
        )

        result = WorkflowVariablesConfigManager.convert(workflow)

        assert result == [
            VariableEntity(
                variable="var2",
                label="Variable 2",
                type=VariableEntityType.TEXT_INPUT,
                max_length=48,
                required=True,
            ),
            VariableEntity(
                variable="var1",
                label="Variable 1",
                type=VariableEntityType.SELECT,
                options=["b", "a"],
                default="a",
            ),
        ]

    def test_convert_empty_list(self) -> None:
        assert WorkflowVariablesConfigManager.convert(_workflow_with_inputs([])) == []

    def test_convert_validation_error_propagates(self) -> None:
        workflow = _workflow_with_inputs(
            [{"variable": "var1", "label": "Variable 1", "type": "text-input"}, {"invalid": "data"}]
        )

        with pytest.raises(ValidationError) as exc_info:
            WorkflowVariablesConfigManager.convert(workflow)

        assert [error["loc"] for error in exc_info.value.errors()] == [("variable",), ("label",), ("type",)]

    @pytest.mark.parametrize(
        ("json_schema", "expected"),
        [
            # Regression test for #36766: json_schema stored as a JSON string.
            (
                json.dumps({"type": "object", "properties": {"name": {"type": "string"}}}),
                {"type": "object", "properties": {"name": {"type": "string"}}},
            ),
            (
                {"type": "object", "properties": {"age": {"type": "number"}}},
                {"type": "object", "properties": {"age": {"type": "number"}}},
            ),
            (None, None),
        ],
        ids=["json-string", "dict", "none"],
    )
    def test_convert_normalizes_json_schema(
        self, json_schema: dict[str, object] | str | None, expected: dict[str, object] | None
    ) -> None:
        workflow = _workflow_with_inputs(
            [{"variable": "profile", "label": "Profile", "type": "json_object", "json_schema": json_schema}]
        )

        result = WorkflowVariablesConfigManager.convert(workflow)

        assert result == [
            VariableEntity(
                variable="profile", label="Profile", type=VariableEntityType.JSON_OBJECT, json_schema=expected
            )
        ]

    def test_convert_normalizes_json_schema_invalid_string_passthrough(self) -> None:
        """Invalid JSON string should be left as-is for Pydantic to reject."""
        workflow = _workflow_with_inputs(
            [{"variable": "profile", "label": "Profile", "type": "json_object", "json_schema": "{invalid-json"}]
        )

        with pytest.raises(ValidationError) as exc_info:
            WorkflowVariablesConfigManager.convert(workflow)

        (error,) = exc_info.value.errors()
        assert error["loc"] == ("json_schema",)
        assert error["input"] == "{invalid-json"


# =============================
# Test convert_rag_pipeline_variable
# =============================


class TestWorkflowVariablesConfigManagerConvertRag:
    def test_no_rag_pipeline_variables(self) -> None:
        result = WorkflowVariablesConfigManager.convert_rag_pipeline_variable(_workflow([]), "node1")

        assert result == []

    def test_rag_pipeline_none(self) -> None:
        workflow = _workflow([])
        workflow._rag_pipeline_variables = None

        result = WorkflowVariablesConfigManager.convert_rag_pipeline_variable(workflow, "node1")

        assert result == []

    @pytest.mark.parametrize(
        ("value", "expected_names"),
        [
            ("{{#input_check.var1#}}", ["var2"]),
            ("{{#input-check.var1#}}", ["var2"]),
            (["x", "var1"], ["var2"]),
            ("invalid_pattern", ["var2", "var1"]),
            ("var1", ["var2", "var1"]),
        ],
        ids=["selector", "selector-with-hyphen", "path", "invalid-pattern", "plain-name"],
    )
    def test_datasource_parameters_remove_bound_variables(
        self, value: list[str] | str, expected_names: list[str]
    ) -> None:
        workflow = _workflow(
            [
                {"id": "other_node", "data": {"datasource_parameters": {"param1": {"value": ["x", "var2"]}}}},
                {"id": "node1", "data": {"datasource_parameters": {"param1": {"value": value}}}},
            ]
        )
        workflow.rag_pipeline_variables = [_rag_variable("var2", "node1"), _rag_variable("var1", "node1")]

        result = WorkflowVariablesConfigManager.convert_rag_pipeline_variable(workflow, "node1")

        assert result == [_rag_entity(name, "node1") for name in expected_names]

    @pytest.mark.parametrize(
        ("node_ids", "expected_node_ids"),
        [
            (["node1"], ["node1"]),
            (["shared"], ["shared"]),
            (["other_node"], []),
            (["shared", "other_node", "node1"], ["shared", "node1"]),
        ],
    )
    def test_belong_to_node_filtering(self, node_ids: list[str], expected_node_ids: list[str]) -> None:
        workflow = _workflow([])
        workflow.rag_pipeline_variables = [_rag_variable(f"{node_id}_var", node_id) for node_id in node_ids]

        result = WorkflowVariablesConfigManager.convert_rag_pipeline_variable(workflow, "node1")

        assert result == [_rag_entity(f"{node_id}_var", node_id) for node_id in expected_node_ids]

    def test_optional_fields_left_out(self) -> None:
        workflow = _workflow([])
        workflow.rag_pipeline_variables = [
            {"variable": "var1", "belong_to_node_id": "node1", "type": "text-input", "label": "var1"}
        ]

        result = WorkflowVariablesConfigManager.convert_rag_pipeline_variable(workflow, "node1")

        assert result == [
            RagPipelineVariableEntity(
                variable="var1",
                belong_to_node_id="node1",
                type=VariableEntityType.TEXT_INPUT,
                label="var1",
                max_length=0,
                tooltips="",
                placeholder="",
            )
        ]

    def test_validation_error_propagates(self) -> None:
        workflow = _workflow([])
        workflow.rag_pipeline_variables = [
            _rag_variable("var1", "node1"),
            {**_rag_variable("var2", "node1"), "type": "unsupported"},
        ]

        with pytest.raises(ValidationError) as exc_info:
            WorkflowVariablesConfigManager.convert_rag_pipeline_variable(workflow, "node1")

        assert [error["loc"] for error in exc_info.value.errors()] == [("type",)]
