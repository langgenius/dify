import contextlib
import json
from typing import Any

from core.app.app_config.entities import RagPipelineVariableEntity
from domain.rag_pipeline.datasource_parameters import get_input_variable_name
from graphon.variables.input_entities import VariableEntity
from models.workflow import Workflow


class WorkflowVariablesConfigManager:
    @classmethod
    def convert(cls, workflow: Workflow) -> list[VariableEntity]:
        """
        Convert workflow start variables to variables

        :param workflow: workflow instance
        """
        variables = []

        # find start node
        user_input_form = workflow.user_input_form()

        # variables
        for variable in user_input_form:
            cls._normalize_json_schema(variable)
            variables.append(VariableEntity.model_validate(variable))

        return variables

    @staticmethod
    def _normalize_json_schema(variable: dict[str, Any]) -> None:
        """
        Normalize ``json_schema`` from a JSON string to a dict.

        The workflow graph is stored as JSON in the database.  When a JSON
        object variable carries a ``json_schema`` field, nested dicts are
        preserved correctly, but older data or certain serialization paths
        may store it as a JSON *string* instead of a native dict.

        ``VariableEntity.json_schema`` expects ``dict | None``, so we
        deserialize the string here before handing it to Pydantic.
        """
        json_schema = variable.get("json_schema")
        if isinstance(json_schema, str):
            # Leave as-is; Pydantic validation will surface the error.
            with contextlib.suppress(json.JSONDecodeError, TypeError):
                variable["json_schema"] = json.loads(json_schema)

    @classmethod
    def convert_rag_pipeline_variable(cls, workflow: Workflow, start_node_id: str) -> list[RagPipelineVariableEntity]:
        """
        Validate the node's second-step inputs after excluding datasource bindings.

        Accept a stored workflow and start node ID. Return validated input entities
        without changing the configuration; propagate invalid-entity errors.
        """
        variables = []

        # get second step node
        rag_pipeline_variables = workflow.rag_pipeline_variables
        if not rag_pipeline_variables:
            return []
        variables_map = {item["variable"]: item for item in rag_pipeline_variables}

        # get datasource node data
        datasource_node_data = None
        datasource_nodes = workflow.graph_dict.get("nodes", [])
        for datasource_node in datasource_nodes:
            if datasource_node.get("id") == start_node_id:
                datasource_node_data = datasource_node.get("data", {})
                break
        if datasource_node_data:
            datasource_parameters = datasource_node_data.get("datasource_parameters", {})

            for value in datasource_parameters.values():
                input_name = get_input_variable_name(value.get("value"))
                if input_name is not None:
                    variables_map.pop(input_name, None)

        all_second_step_variables = list(variables_map.values())

        for item in all_second_step_variables:
            if item.get("belong_to_node_id") == start_node_id or item.get("belong_to_node_id") == "shared":
                variables.append(RagPipelineVariableEntity.model_validate(item))

        return variables
