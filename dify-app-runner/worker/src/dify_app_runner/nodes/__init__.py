"""Explicit Graphon node selection, including validation of nested frames."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.graph_config import NodeConfigDict
from graphon.enums import BuiltinNodeTypes, NodeExecutionType
from graphon.nodes.answer.answer_node import AnswerNode
from graphon.nodes.base.node import Node
from graphon.nodes.end.end_node import EndNode
from graphon.nodes.if_else import IfElseNode
from graphon.nodes.iteration import IterationNode, IterationStartNode
from graphon.nodes.list_operator import ListOperatorNode
from graphon.nodes.loop import LoopEndNode, LoopNode, LoopStartNode
from graphon.nodes.start import StartNode
from graphon.nodes.variable_aggregator import VariableAggregatorNode
from graphon.nodes.variable_assigner.v1.node import VariableAssignerNode as AssignerV1
from graphon.nodes.variable_assigner.v2.node import VariableAssignerNode as AssignerV2
from graphon.runtime import RuntimeState
from graphon.runtime.init_params import InitParams

from .trigger import TRIGGERS

if TYPE_CHECKING:
    from .host import EngineBuilder, Host

MEMORY_NODES: dict[str, type[Node]] = {
    cls.node_type: cls
    for cls in (
        StartNode,
        *TRIGGERS,
        EndNode,
        AnswerNode,
        IfElseNode,
        VariableAggregatorNode,
        ListOperatorNode,
        IterationNode,
        IterationStartNode,
        LoopNode,
        LoopStartNode,
        LoopEndNode,
    )
}
MEMORY_NODES[BuiltinNodeTypes.LEGACY_VARIABLE_AGGREGATOR] = VariableAggregatorNode


@dataclass(frozen=True, slots=True)
class NodeFactory:
    init_params: InitParams
    runtime_state: RuntimeState
    host: "Host | None"
    build_engine: "EngineBuilder"

    def with_runtime_state(self, runtime_state: RuntimeState) -> "NodeFactory":
        return replace(self, runtime_state=runtime_state)

    def with_graph_config(self, graph_config: Mapping[str, Any]) -> "NodeFactory":
        return replace(self, init_params=self.init_params.model_copy(update={"graph_config": graph_config}))

    def _resolve(self, data: BaseNodeData) -> type[Node]:
        if data.type == AssignerV1.node_type:
            return AssignerV2 if data.version == "2" or data.get("items") is not None else AssignerV1
        if data.type in MEMORY_NODES:
            return MEMORY_NODES[data.type]
        if self.host is not None:
            # Import gRPC adapters only in the one-shot child.
            if data.type == BuiltinNodeTypes.HUMAN_INPUT:
                from .human_input import HumanInputNode

                if (
                    data.version != HumanInputNode.version()
                    or data.get("container_id")
                    or self.init_params.call_depth
                    or self.host.workflow_tool_path
                ):
                    raise ValueError("Only root human-input v2 nodes are supported")
                return HumanInputNode

            from .compute import CodeNode, HttpNode, TemplateNode
            from .files import DocumentNode
            from .knowledge import KnowledgeNode
            from .llm import LLMNode
            from .tool import ToolNode

            for cls in (CodeNode, HttpNode, TemplateNode, DocumentNode, KnowledgeNode, LLMNode, ToolNode):
                if data.type == cls.node_type:
                    return cls
        raise ValueError("Unsupported workflow node")

    def validate_node(self, node_config: NodeConfigDict) -> NodeExecutionType:
        data = node_config["data"]
        cls = self._resolve(data)
        cls.validate_node_data(data)
        return cls.execution_type

    def create_node(self, node_config: NodeConfigDict) -> Node:
        data = node_config["data"]
        cls = self._resolve(data)
        dependencies: dict[str, object] = {}
        if data.type not in MEMORY_NODES and data.type != AssignerV1.node_type:
            dependencies["host"] = self.host
        if data.type == BuiltinNodeTypes.TOOL:
            dependencies["build_engine"] = self.build_engine
        return cls(
            node_id=node_config["id"],
            data=cls.validate_node_data(data),
            init_params=self.init_params,
            runtime_state=self.runtime_state,
            **dependencies,
        )
