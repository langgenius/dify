"""Shared node construction and the standalone Graphon factory. No API imports."""

import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, cast

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.dsl.entities import DslCredentials
from graphon.dsl.node_factory import (
    SlimDslNodeFactory,
    _PassthroughPromptMessageSerializer,
    _TextOnlyFileSaver,
)
from graphon.engine import Engine
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.graph_config import NodeConfigDict, NodeConfigDictAdapter
from graphon.enums import BuiltinNodeTypes, NodeType
from graphon.graph.graph import Graph
from graphon.nodes.base.node import Node
from graphon.nodes.llm import LLMNodeData
from graphon.nodes.tool.entities import ToolNodeData, ToolProviderType
from graphon.nodes.tool.tool_node import ToolNode
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.init_params import InitParams

from .host_chat import HostChat
from .host_tool import HostTool, ToolStream
from .nodes.llm import DifyLLMNode
from .triggers import TRIGGER_NODE_TYPES

ModelStream = Callable[[rt.InvokeModelRequest], Iterable[rt.ModelChunk]]
_START_TYPES = frozenset(
    (BuiltinNodeTypes.START, BuiltinNodeTypes.DATASOURCE, *TRIGGER_NODE_TYPES)
)


def is_start_node_type(node_type: NodeType) -> bool:
    """True for workflow entry points, including Dify triggers."""
    return node_type in _START_TYPES


def get_default_root_node_id(graph_config: Mapping[str, Any]) -> str:
    """Select the first valid entry in saved order, skipping notes and malformed entries."""
    nodes = graph_config.get("nodes")
    if not isinstance(nodes, list):
        raise ValueError("nodes in workflow graph must be a list")  # noqa: TRY004 - legacy API contract
    for node in nodes:
        if isinstance(node, Mapping) and node.get("type") != "custom-note":
            node_id, data = node.get("id"), node.get("data")
            if isinstance(node_id, str) and isinstance(data, Mapping):
                kind = data.get("type")
                if isinstance(kind, str) and is_start_node_type(kind):
                    return node_id
    raise ValueError("Unable to determine default root node ID from workflow graph")


class NodeResolver(Protocol):
    def __call__(
        self, *, node_type: NodeType, node_version: str, node_data: BaseNodeData
    ) -> type[Node]: ...


def validate_data(node_class: type[Node], node_data: BaseNodeData) -> BaseNodeData:
    """Apply the resolved class's execution schema after permissive graph parsing."""
    validate = getattr(node_class, "validate_node_data", None)
    return cast(BaseNodeData, validate(node_data)) if callable(validate) else node_data


def validate_config(
    config: dict[str, Any], resolve: NodeResolver
) -> tuple[dict[str, Any], NodeConfigDict, type[Node], BaseNodeData]:
    """Resolve a node using the caller's registry without creating runtime dependencies."""
    typed = NodeConfigDictAdapter.validate_python(config)
    data = typed["data"]
    cls = resolve(node_type=data.type, node_version=data.version, node_data=data)
    return config, typed, cls, validate_data(cls, data)


def custom_node_class(
    node_type: NodeType, data: BaseNodeData | None = None, *, containers: bool = False
) -> type[Node] | None:
    """Select runner-owned implementations before delegating to the host registry."""
    if node_type == BuiltinNodeTypes.LLM:
        return DifyLLMNode
    if (
        containers
        and node_type == BuiltinNodeTypes.TOOL
        and data is not None
        and data.model_dump().get("provider_type") == ToolProviderType.WORKFLOW
    ):
        from .nodes.workflow_tool import DifyWorkflowToolNode

        return DifyWorkflowToolNode
    return None


def resolve_version(
    node_type: str, version: str, versions: Mapping[str, type[Node]]
) -> type[Node]:
    """Resolve a registered node version, retaining legacy fallback to latest."""
    node_class = versions.get(version) or versions.get("latest")
    if node_class is None:
        raise ValueError(f"No latest version class found for node type: {node_type}")
    return node_class


def create_node(
    *,
    node_class: type[Node],
    node_id: str,
    data: BaseNodeData,
    init_params: InitParams,
    runtime_state: RuntimeState,
    dependencies: Mapping[str, Any],
    invoke: ModelStream | None = None,
) -> Node:
    """Construct a validated node. Both hosts use the same Dify class and hosted LLM adapter."""
    kwargs = dict(dependencies)
    if invoke is not None:
        if not isinstance(data, LLMNodeData) or node_class is not DifyLLMNode:
            raise ValueError("Only text LLM nodes can use the host model stream")
        kwargs.update(
            model_instance=HostChat(data.model, node_id, invoke),
            polling_finalizer=lambda: None,
        )
    return node_class(
        node_id=node_id,
        data=data.model_dump(
            mode="python",
            by_alias=True,
            exclude_unset=data.get("agent_node_kind") == "external_a2a",
        ),
        init_params=init_params,
        runtime_state=runtime_state,
        **kwargs,
    )


@dataclass(kw_only=True)
class RunnerNodeFactory(SlimDslNodeFactory):
    invoke: ModelStream
    tool_stream: ToolStream | None = None
    path: tuple[str, ...] = ()
    retrieve: Callable[[rt.KnowledgeQuery], rt.KnowledgeResult] | None = None
    approval: rt.FormOutcome | None = None

    def _text_tool(self, payload):
        data = ToolNodeData.model_validate(payload)
        if (
            self.tool_stream is None
            or data.provider_type not in {"builtin", "plugin"}
            or data.credential_id
            or data.tool_configurations
            or any(p.type != "variable" for p in data.tool_parameters.values())
        ):
            raise ValueError("Unsupported hosted tool")
        return data

    def validate_node(self, node_config):
        req = self._node_request(node_config)
        if req.node_type == "human-input":
            from .nodes.host_form import ApprovalData, HostApproval

            ApprovalData.model_validate(req.data_payload)
            return HostApproval.execution_type
        if req.node_type == "knowledge-retrieval":
            from .nodes.host_knowledge import HostKnowledgeNode, SearchData

            if self.retrieve is None:
                raise ValueError("Missing knowledge host")
            SearchData.model_validate(req.data_payload)
            return HostKnowledgeNode.execution_type
        if req.node_type == "tool":
            self._text_tool(req.data_payload)
            return ToolNode.execution_type
        if req.node_type != "llm":
            return super().validate_node(node_config)
        LLMNodeData.model_validate(req.data_payload)
        return DifyLLMNode.execution_type

    def create_node(self, node_config):
        req = self._node_request(node_config)
        if req.node_type == "human-input":
            from .nodes.host_form import ApprovalData, HostApproval

            return create_node(
                node_class=HostApproval,
                node_id=req.node_id,
                data=ApprovalData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={"outcome": self.approval},
            )
        if req.node_type == "knowledge-retrieval":
            from .nodes.host_knowledge import HostKnowledgeNode, SearchData

            if self.retrieve is None:
                raise ValueError("Missing knowledge host")
            return create_node(
                node_class=HostKnowledgeNode,
                node_id=req.node_id,
                data=SearchData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={"retrieve": self.retrieve},
            )
        if req.node_type == "tool":
            if self.tool_stream is None:
                raise ValueError("Missing host tool stream")
            data = self._text_tool(req.data_payload)
            return create_node(
                node_class=ToolNode,
                node_id=req.node_id,
                data=data,
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={
                    "runtime": HostTool(req.node_id, data, self.tool_stream, self.path),
                    "tool_file_manager": None,
                },
            )
        if req.node_type != "llm":
            return super().create_node(node_config)
        data = LLMNodeData.model_validate(req.data_payload)
        return create_node(
            node_class=DifyLLMNode,
            node_id=req.node_id,
            data=data,
            init_params=self.init_params,
            runtime_state=self.runtime_state,
            invoke=self.invoke,
            dependencies={
                "llm_file_saver": _TextOnlyFileSaver(),
                "prompt_message_serializer": _PassthroughPromptMessageSerializer(),
            },
        )


def restore_engine(
    graph,
    workflow_id: str,
    run_id: str,
    checkpoint: bytes,
    approval: rt.FormOutcome | None = None,
) -> Engine:
    """Rebind a self-contained scheduling snapshot to its pinned graph without replaying Start."""
    from graphon.variables import StringSegment

    state = RuntimeState.from_snapshot(checkpoint.decode())
    owner = state.variable_pool.get(("sys", "workflow_run_id"))
    if (
        not state.graph_execution.paused
        or state.graph_execution.workflow_id != workflow_id
        or not isinstance(owner, StringSegment)
        or owner.value != run_id
    ):
        raise ValueError("Invalid resume snapshot")
    (root,) = [node["id"] for node in graph["nodes"] if node["data"]["type"] == "start"]
    factory = RunnerNodeFactory(
        invoke=lambda _: (),
        approval=approval,
        graph_config=graph,
        init_params=InitParams(
            workflow_id=workflow_id, graph_config=graph, run_context={}, call_depth=0
        ),
        runtime_state=state,
        credentials=DslCredentials(),
        dependencies=[],
    )
    return Engine(
        graph=Graph.init(graph_config=graph, node_factory=factory, root_node_id=root),
        runtime_state=state,
    )


def chat_engine(graph, workflow_id, inputs, invoke, tool_stream=None, retrieve=None):
    (root,) = [node["id"] for node in graph["nodes"] if node["data"]["type"] == "start"]
    pool = VariablePool()
    for key, value in inputs.items():
        pool.add((root, key), value)
    state = RuntimeState(
        variable_pool=pool, start_at=time.time(), workflow_id=workflow_id
    )
    factory = RunnerNodeFactory(
        graph_config=graph,
        init_params=InitParams(
            workflow_id=workflow_id, graph_config=graph, run_context={}, call_depth=0
        ),
        runtime_state=state,
        credentials=DslCredentials(),
        dependencies=[],
        invoke=invoke,
        tool_stream=tool_stream,
        retrieve=retrieve,
    )
    return Engine(
        graph=Graph.init(graph_config=graph, node_factory=factory, root_node_id=root),
        runtime_state=state,
    )
