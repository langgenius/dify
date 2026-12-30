from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from dify_runner_core.registry import AuthoringSchema

from core.workflow.nodes.agent_v2.entities import DifyAgentNodeData
from graphon.enums import (
    BuiltinNodeTypes,
)
from graphon.nodes.base.variable_template_parser import VariableTemplateParser
from models.agent_config_entities import WorkflowOutputRoutes
from services.agent.prompt_mentions import extract_workflow_node_output_selectors


class DifyAgentSchema(AuthoringSchema):
    data_model = DifyAgentNodeData
    node_type = BuiltinNodeTypes.AGENT

    @classmethod
    def version(cls) -> str:
        return "2"

    @classmethod
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Mapping[str, Any],
        node_id: str,
        node_data: DifyAgentNodeData,
    ) -> Mapping[str, Sequence[str]]:
        """Map each task or enabled route dependency to one debug input key.

        Task mentions use the publish parser. Enabled route conditions use
        Graphon template selectors, including environment and system variables;
        disabled jobs do not load their saved conditions. Both parsers produce
        selectors without loading or modifying the referenced values.
        """
        del graph_config

        if isinstance(node_data, Mapping):
            task = node_data.get("agent_task", "")
            routes = WorkflowOutputRoutes.model_validate(node_data.get("agent_output_routes", {}))
        else:
            task = node_data.agent_task
            routes = node_data.agent_output_routes
        selectors = list(extract_workflow_node_output_selectors(task))
        if routes.enabled:
            for route in routes.routes:
                selectors.extend(
                    tuple(selector.value_selector)
                    for selector in VariableTemplateParser(template=route.name).extract_variable_selectors()
                )
        return {f"{node_id}.#{'.'.join(selector)}#": list(selector) for selector in dict.fromkeys(selectors)}
