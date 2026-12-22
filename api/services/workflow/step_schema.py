"""What the installed step types say about a step's settings, for completing an edited app (``domain.app_folder``)."""

from collections.abc import Collection
from typing import Any, override

from core.agent.workflow_references import (
    extract_workflow_node_output_selectors,
    workflow_previous_node_output_refs_from_selectors,
)
from domain.app_folder.document import JsonMapping
from domain.app_folder.steps import StepSchema
from services.workflow.node_defaults import complete_new_node_data, current_shape, fill_node_data
from services.workflow.tool_credentials import ToolCredentialConfig
from services.workflow_variable_reference_validator import branch_handles


class NodeStepSchema(StepSchema):
    @property
    @override
    def account_keys(self) -> frozenset[str]:
        return frozenset(ToolCredentialConfig.model_fields)

    @override
    def current_shape(self, data: JsonMapping) -> JsonMapping:
        return current_shape(data)

    @override
    def filled(self, data: JsonMapping) -> dict[str, Any]:
        return fill_node_data(data)

    @override
    def filled_as_new(self, data: JsonMapping) -> dict[str, Any]:
        return complete_new_node_data(data)

    @override
    def branches(self, data: JsonMapping) -> Collection[str] | None:
        return branch_handles(data)

    @override
    def outputs_read(self, task: str) -> list[dict[str, Any]]:
        selectors = extract_workflow_node_output_selectors(task)
        refs = workflow_previous_node_output_refs_from_selectors(selectors)
        return [ref.model_dump(mode="json", exclude_none=True) for ref in refs]
