from collections.abc import Mapping
from typing import Any, override

from graphon.enums import (
    NodeExecutionType,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node

from dify_runner_core.triggers import TRIGGER_PLUGIN_NODE_TYPE
from dify_runner_core.variable_prefixes import SYSTEM_VARIABLE_NODE_ID

from .entities import TriggerEventNodeData


class TriggerEventNode(Node[TriggerEventNodeData]):
    node_type = TRIGGER_PLUGIN_NODE_TYPE
    execution_type = NodeExecutionType.ROOT

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    @classmethod
    @override
    def get_default_config(
        cls, filters: Mapping[str, object] | None = None
    ) -> Mapping[str, object]:
        return {
            "type": "plugin",
            "config": {
                "title": "",
                "plugin_id": "",
                "provider_id": "",
                "event_name": "",
                "subscription_id": "",
                "plugin_unique_identifier": "",
                "event_parameters": {},
            },
        }

    @override
    def populate_start_event(self, event) -> None:
        """Attach the configured provider to the trigger start event."""
        event.provider_id = self.node_data.provider_id

    @override
    def _run(self) -> NodeRunResult:
        metadata: dict[WorkflowNodeExecutionMetadataKey, Any] = {
            WorkflowNodeExecutionMetadataKey.TRIGGER_INFO: {
                "provider_id": self.node_data.provider_id,
                "event_name": self.node_data.event_name,
                "plugin_unique_identifier": self.node_data.plugin_unique_identifier,
            },
        }
        node_inputs = dict(self.runtime_state.variable_pool.get_by_prefix(self.id))
        system_inputs = self.runtime_state.variable_pool.get_by_prefix(
            SYSTEM_VARIABLE_NODE_ID
        )
        for variable_name, value in system_inputs.items():
            node_inputs[f"{SYSTEM_VARIABLE_NODE_ID}.{variable_name}"] = value
        outputs = dict(node_inputs)
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            inputs=node_inputs,
            outputs=outputs,
            metadata=metadata,
        )
