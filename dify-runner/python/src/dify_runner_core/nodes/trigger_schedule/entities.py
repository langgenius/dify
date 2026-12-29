from typing import Any

from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import NodeType
from pydantic import Field

from dify_runner_core.triggers import TRIGGER_SCHEDULE_NODE_TYPE


class TriggerScheduleNodeData(BaseNodeData):
    """Trigger Schedule Node Data."""

    type: NodeType = TRIGGER_SCHEDULE_NODE_TYPE
    mode: str = Field(default="visual")
    frequency: str | None = Field(default=None)
    cron_expression: str | None = Field(default=None)
    visual_config: dict[str, Any] | None = Field(default=None)
    timezone: str = Field(default="UTC")
