from collections.abc import Mapping
from typing import Any

from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import NodeType
from pydantic import Field

from dify_runner_core.triggers import TRIGGER_PLUGIN_NODE_TYPE


class TriggerEventNodeData(BaseNodeData):
    """Plugin trigger node data."""

    type: NodeType = TRIGGER_PLUGIN_NODE_TYPE
    plugin_id: str = Field(default="")
    provider_id: str = Field(default="")
    event_name: str = Field(default="")
    subscription_id: str = Field(default="")
    plugin_unique_identifier: str = Field(default="")
    event_parameters: Mapping[str, Any] = Field(default_factory=dict)
