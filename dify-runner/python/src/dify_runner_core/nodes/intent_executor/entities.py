"""Schema and execution policy for the IntentExecutor (tool selection & invocation) node."""

from __future__ import annotations

from enum import StrEnum

from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import NodeType
from pydantic import Field

from ...constants import INTENT_EXECUTOR_NODE_TYPE
from ..agent_loop.entities import ToolBinding


class IntentExecutionMode(StrEnum):
    EXECUTE = "execute"
    REJECT_ALL = "reject_all"


class IntentErrorPolicy(StrEnum):
    RETURN_TO_MODEL = "return_to_model"
    FAIL_NODE = "fail_node"


class IntentExecutorNodeData(BaseNodeData):
    """Configuration for executing or rejecting LLM-declared tool calls."""

    type: NodeType = INTENT_EXECUTOR_NODE_TYPE
    tool_calls_selector: list[str] | None = None
    use_enclosing_toolset: bool = True
    tools: list[ToolBinding] = Field(default_factory=list)
    execution_mode: IntentExecutionMode = IntentExecutionMode.EXECUTE
    decisions_selector: list[str] | None = None
    rejection_reason_template: str = "Tool execution was rejected by user."
    error_policy: IntentErrorPolicy = IntentErrorPolicy.RETURN_TO_MODEL
    max_output_chars: int = Field(default=16000, ge=256)
    auto_append_context: bool = True
