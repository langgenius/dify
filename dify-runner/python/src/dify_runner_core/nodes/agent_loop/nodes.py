"""Graphon node definitions for AgentLoop, AgentLoopStart, and AgentLoopEnd."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Generator, Mapping
from typing import Any, override

from graphon.enums import NodeExecutionType, WorkflowNodeExecutionStatus
from graphon.graph.scoping import resolve_container_id
from graphon.node_events.base import NodeEventPayload, NodeRunResult
from graphon.node_events.node import StreamCompletedEvent
from graphon.nodes.base.node import Node
from graphon.nodes.container_effects import (
    ContainerExecutionResult,
    ContainerRunResult,
    CustomContainerRequest,
)

from ...constants import (
    AGENT_LOOP_END_NODE_TYPE,
    AGENT_LOOP_NODE_TYPE,
    AGENT_LOOP_START_NODE_TYPE,
)
from .entities import (
    AgentLoopEndNodeData,
    AgentLoopNodeData,
    AgentLoopStartNodeData,
    builtin_sandbox_tool_bindings,
    canonical_prompt_tools,
)


def _extract_child_node_ids(graph_config: Mapping[str, Any], loop_node_id: str) -> list[str]:
    nodes = graph_config.get("nodes", [])
    nodes_by_id = {
        node["id"]: node
        for node in nodes
        if isinstance(node, Mapping) and isinstance(node.get("id"), str)
    }
    return [
        node["id"]
        for node in nodes
        if isinstance(node, Mapping)
        and isinstance(node.get("id"), str)
        and resolve_container_id(node, nodes_by_id=nodes_by_id) == loop_node_id
    ]


class AgentLoopNode(Node[AgentLoopNodeData]):
    """Agentic loop container node interpreted by AgentLoopContainerHandler."""

    node_type = AGENT_LOOP_NODE_TYPE
    execution_type = NodeExecutionType.CONTAINER

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    @override
    def _run(self) -> Generator[NodeEventPayload | CustomContainerRequest, None, None]:
        context_id = self.node_data.context_id or self._node_id
        effective_tools = list(self.node_data.tools)
        existing_names = {t.name for t in effective_tools}
        for sandbox_tool in builtin_sandbox_tool_bindings(
            self.node_data.sandbox, context_id=context_id
        ):
            if sandbox_tool.name not in existing_names:
                effective_tools.append(sandbox_tool)
        _, tools_digest = canonical_prompt_tools(effective_tools)
        loop_node_ids = _extract_child_node_ids(self.graph_config, self._node_id)
        system_prompt_sha = hashlib.sha256(
            self.node_data.system_prompt.encode("utf-8")
        ).hexdigest()
        payload = {
            "kind": "agent_loop",
            "node_id": self._node_id,
            "root_node_id": self.node_data.start_node_id,
            "max_steps": self.node_data.max_steps,
            "system_prompt": self.node_data.system_prompt,
            "system_prompt_sha256": system_prompt_sha,
            "tools": [tool.model_dump(mode="json") for tool in effective_tools],
            "sandbox": self.node_data.sandbox.model_dump(mode="json"),
            "skills": [skill.model_dump(mode="json") for skill in self.node_data.skills],
            "canonical_tools_digest": tools_digest,
            "persist_in_conversation": self.node_data.persist_in_conversation,
            "context_id": context_id,
            "output_selector": self.node_data.output_selector,
            "cache_control_enabled": self.node_data.cache_control_enabled,
            "max_context_tokens": self.node_data.max_context_tokens,
            "loop_node_ids": loop_node_ids,
        }
        yield CustomContainerRequest(payload=json.dumps(payload, ensure_ascii=False))

    @override
    def _resume_container_events(
        self,
        *,
        result: ContainerRunResult,
    ) -> Generator[NodeEventPayload, None, None]:
        if isinstance(result, ContainerExecutionResult):
            node_result = result.node_run_result.to_node_run_result()
            if result.node_run_result.process_data:
                node_result = node_result.model_copy(
                    update={
                        "process_data": {
                            key: value.to_object()
                            for key, value in result.node_run_result.process_data.items()
                        }
                    }
                )
            yield StreamCompletedEvent(node_run_result=node_result)
            return
        msg = f"Unsupported AgentLoop container result: {type(result).__name__}"
        raise TypeError(msg)


class AgentLoopStartNode(Node[AgentLoopStartNodeData]):
    """Synthetic entry node for each AgentLoop step frame."""

    node_type = AGENT_LOOP_START_NODE_TYPE
    execution_type = NodeExecutionType.ROOT

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    @override
    def _run(self) -> NodeRunResult:
        return NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED)


class AgentLoopEndNode(Node[AgentLoopEndNodeData]):
    """Signals clean break/completion of the enclosing AgentLoop."""

    node_type = AGENT_LOOP_END_NODE_TYPE

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    @override
    def _run(self) -> NodeRunResult:
        return NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED)
