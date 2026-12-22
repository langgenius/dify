import contextlib
import json
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from core.app.app_config.entities import RagPipelineVariableEntity
from graphon.variables.input_entities import VariableEntity
from models.workflow import Workflow
from services.rag_pipeline.datasource_parameters import datasource_variable_names


class WorkflowVariableSource(Protocol):
    @property
    def graph_dict(self) -> Mapping[str, Any]: ...

    def user_input_form(self, to_old_structure: bool = False) -> list[Any]: ...


class WorkflowVariablesConfigManager:
    @classmethod
    def convert(cls, workflow: WorkflowVariableSource) -> list[VariableEntity]:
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
        return cls.convert_pipeline_inputs(
            workflow, start_node_id, rag_pipeline_variables=workflow.rag_pipeline_variables
        )

    @classmethod
    def convert_pipeline_inputs(
        cls, workflow: WorkflowVariableSource, start_node_id: str, *, rag_pipeline_variables: Sequence[dict[str, Any]]
    ) -> list[RagPipelineVariableEntity]:
        node = next(
            (n.get("data", {}) for n in workflow.graph_dict.get("nodes", []) if n.get("id") == start_node_id), {}
        )
        preprocessing = datasource_variable_names(node.get("datasource_parameters"))
        return [
            RagPipelineVariableEntity.model_validate(item)
            for item in rag_pipeline_variables
            if item.get("belong_to_node_id") in (start_node_id, "shared") and item["variable"] not in preprocessing
        ]
