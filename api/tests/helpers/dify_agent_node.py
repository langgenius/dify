from __future__ import annotations

from collections.abc import Mapping, Sequence
from functools import singledispatchmethod
from typing import Any, override

from core.workflow.agent_log_events import (
    AgentLogEvent,
    NodeRunAgentLogEvent,
    node_run_agent_log_event,
)
from core.workflow.nodes.agent_v2.agent_node import AgentBackendOperation
from core.workflow.nodes.agent_v2.entities import DifyAgentNodeData
from graphon.engine_events import NodeEvent
from graphon.enums import (
    BuiltinNodeTypes,
)
from graphon.node_events import (
    NodeEventPayload,
)
from graphon.nodes.base.node import Node
from graphon.nodes.base.variable_template_parser import VariableTemplateParser
from models.agent_config_entities import WorkflowOutputRoutes
from services.agent.prompt_mentions import extract_workflow_node_output_selectors


class DifyAgentNode(Node[DifyAgentNodeData], AgentBackendOperation):
    node_type = BuiltinNodeTypes.AGENT
    __init__ = AgentBackendOperation.__init__
    _initialize = Node.__init__
    _run = AgentBackendOperation.invoke

    @classmethod
    @override
    def version(cls) -> str:
        return "2"

    @override
    def populate_start_event(self, event) -> None:
        event.extras["agent_node"] = {"version": "2", "agent_node_kind": self.node_data.agent_node_kind}

    @override
    @singledispatchmethod
    def _dispatch(  # pyrefly: ignore[missing-override-decorator]
        self, event: NodeEventPayload
    ) -> NodeEvent:
        return super()._dispatch(event)

    @_dispatch.register
    def _dispatch_agent_log(self, event: AgentLogEvent) -> NodeRunAgentLogEvent:
        return node_run_agent_log_event(
            event,
            execution_id=self.execution_id,
            node_id=self._node_id,
            node_type=self.node_type,
        )

    @classmethod
    @override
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
