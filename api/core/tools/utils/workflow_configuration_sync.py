from collections.abc import Mapping, Sequence
from typing import Any

from core.tools.entities.tool_entities import WorkflowToolParameterConfiguration
from core.tools.workflow_as_tool.configuration_models import WorkflowToolGraph
from graphon.nodes.base.entities import OutputVariableEntity
from graphon.variables.input_entities import VariableEntity


class WorkflowToolConfigurationUtils:
    @classmethod
    def get_workflow_graph_variables(cls, graph: Mapping[str, Any]) -> Sequence[VariableEntity]:
        """
        get workflow graph variables
        """
        parsed = WorkflowToolGraph.model_validate(graph)
        start_node = next((node for node in parsed.nodes if node.data.get("type") == "start"), None)
        if start_node is None:
            return []
        raw_variables = start_node.data.get("variables", [])
        if not isinstance(raw_variables, list):
            return []
        return [VariableEntity.model_validate(variable) for variable in raw_variables]

    @classmethod
    def get_workflow_graph_output(cls, graph: Mapping[str, Any]) -> Sequence[OutputVariableEntity]:
        """
        get workflow graph output
        """
        parsed = WorkflowToolGraph.model_validate(graph)
        outputs_by_variable: dict[str, OutputVariableEntity] = {}
        variable_order: list[str] = []

        for node in parsed.nodes:
            if node.data.get("type") != "end":
                continue
            raw_outputs = node.data.get("outputs", [])
            if not isinstance(raw_outputs, list):
                continue

            for output in raw_outputs:
                entity = OutputVariableEntity.model_validate(output)
                variable = entity.variable

                if variable not in variable_order:
                    variable_order.append(variable)

                # Later end nodes override duplicated variable definitions.
                outputs_by_variable[variable] = entity

        return [outputs_by_variable[variable] for variable in variable_order]

    @classmethod
    def check_is_synced(
        cls, variables: list[VariableEntity], tool_configurations: list[WorkflowToolParameterConfiguration]
    ):
        """
        check is synced

        raise ValueError if not synced
        """
        variable_names = [variable.variable for variable in variables]

        if len(tool_configurations) != len(variables):
            raise ValueError("parameter configuration mismatch, please republish the tool to update")

        for parameter in tool_configurations:
            if parameter.name not in variable_names:
                raise ValueError("parameter configuration mismatch, please republish the tool to update")
