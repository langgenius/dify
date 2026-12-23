"""What the installed step types say about a step's settings, for completing an edited app (``domain.app_folder``)."""

from collections.abc import Collection
from typing import Any, override

from pydantic import ValidationError

from core.agent.workflow_references import (
    extract_workflow_node_output_selectors,
    workflow_previous_node_output_refs_from_selectors,
)
from domain.app_folder.document import JsonMapping
from domain.app_folder.steps import StepSchema
from domain.workflow.agent_job import AGENT_OUTPUTS_KEY
from models.agent_config_entities import DeclaredOutputConfig
from services.workflow.node_defaults import complete_new_node_data, current_shape, fill_node_data
from services.workflow.tool_credentials import ToolCredentialConfig
from services.workflow_variable_reference_validator import branch_handles


def _whole_output(output: object) -> object:
    """An output an Agent step declares, with every default a save writes; one that is refused stays as sent."""
    try:
        return DeclaredOutputConfig.model_validate(output).model_dump(mode="json")
    except ValidationError:
        return output


class NodeStepSchema(StepSchema):
    @property
    @override
    def account_keys(self) -> frozenset[str]:
        return frozenset(ToolCredentialConfig.model_fields)

    @override
    def current_shape(self, data: JsonMapping) -> JsonMapping:
        shape = current_shape(data)
        outputs = shape.get(AGENT_OUTPUTS_KEY)
        if not isinstance(outputs, list):
            return shape
        return {**shape, AGENT_OUTPUTS_KEY: [_whole_output(output) for output in outputs]}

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
