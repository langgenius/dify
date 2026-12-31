"""Shared node construction and the standalone Graphon factory. No API imports."""

import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, cast

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.dsl.entities import DslCredentials
from graphon.dsl.node_factory import (
    SlimDslNodeFactory,
    _DefaultJinja2TemplateRenderer,
    _PassthroughPromptMessageSerializer,
    _TextOnlyFileSaver,
    _TextOnlyHttpResponseFileManager,
)
from graphon.engine import Engine
from graphon.entities.base_node_data import BaseNodeData
from graphon.entities.graph_config import NodeConfigDict, NodeConfigDictAdapter
from graphon.enums import BuiltinNodeTypes, NodeType
from graphon.graph.graph import Graph
from graphon.nodes.base.node import Node
from graphon.nodes.code.code_node import CodeNode
from graphon.nodes.code.entities import CodeNodeData
from graphon.nodes.code.limits import CodeNodeLimits
from graphon.nodes.document_extractor import (
    DocumentExtractorNode,
    DocumentExtractorNodeData,
)
from graphon.nodes.http_request import build_http_request_config
from graphon.nodes.http_request.entities import HttpRequestNodeData
from graphon.nodes.http_request.node import HttpRequestNode, HttpRequestNodeDependencies
from graphon.nodes.llm import LLMNodeData
from graphon.nodes.parameter_extractor.entities import ParameterExtractorNodeData
from graphon.nodes.parameter_extractor.parameter_extractor_node import (
    ParameterExtractorNode,
)
from graphon.nodes.question_classifier.entities import QuestionClassifierNodeData
from graphon.nodes.question_classifier.question_classifier_node import (
    QuestionClassifierNode,
    QuestionClassifierNodeDependencies,
)
from graphon.nodes.template_transform.entities import TemplateTransformNodeData
from graphon.nodes.template_transform.template_transform_node import (
    TemplateTransformNode,
)
from graphon.nodes.tool.entities import ToolNodeData, ToolProviderType
from graphon.nodes.tool.tool_node import ToolNode
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.init_params import InitParams

from .capabilities import HostCapabilities, ModelStream
from .constants import (
    AGENT_LOOP_END_NODE_TYPE,
    AGENT_LOOP_NODE_TYPE,
    AGENT_LOOP_START_NODE_TYPE,
    AGENT_V2_EDITOR_NODE_TYPE,
    EXTERNAL_TOOL_PROVIDER_TYPES,
    INTENT_EXECUTOR_NODE_TYPE,
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    ToolProviderKind,
)
from .file_runtime import (
    HostFileReferenceFactory,
    HostRetrieverAttachmentLoader,
    HostToolFileManager,
    HostWorkflowFileRuntime,
    hydrate_runtime_value,
    normalize_file_grant,
)
from .host_chat import HostChat, HostMemory
from .host_compute import (
    ExecuteCodeCallback,
    HostCodeExecutor,
    HostHttpClient,
    HostTemplateRenderer,
    HttpProxyCallback,
    RenderTemplateCallback,
)
from .host_tool import HostTool, ToolStream
from .nodes.agent_loop import (
    AgentLoopContainerHandler,
    AgentLoopEndNode,
    AgentLoopEndNodeData,
    AgentLoopNode,
    AgentLoopNodeData,
    AgentLoopStartNode,
    AgentLoopStartNodeData,
)
from .nodes.intent_executor import IntentExecutorNode, IntentExecutorNodeData
from .nodes.llm import DifyLLMNode, DifyLLMNodeData
from .nodes.trigger_plugin import TriggerEventNode, TriggerEventNodeData
from .nodes.trigger_schedule import TriggerScheduleNode, TriggerScheduleNodeData
from .nodes.trigger_webhook.entities import WebhookData
from .nodes.trigger_webhook.node import TriggerWebhookNode
from .triggers import (
    TRIGGER_NODE_TYPES,
    TRIGGER_PLUGIN_NODE_TYPE,
    TRIGGER_SCHEDULE_NODE_TYPE,
    TRIGGER_WEBHOOK_NODE_TYPE,
    is_trigger_node_type,
)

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
    capabilities: HostCapabilities = field(default_factory=HostCapabilities)
    invoke: ModelStream | None = None
    tool_stream: ToolStream | None = None
    path: tuple[str, ...] = ()
    retrieve: Callable[[rt.KnowledgeQuery], rt.KnowledgeResult] | None = None
    retrieve_v2: (
        Callable[[rt.RetrieveKnowledgeV2Request], rt.RetrieveKnowledgeV2Response] | None
    ) = None
    stream_agent_node: Callable[[rt.InvokeAgentNodeRequest], Any] | None = None
    approval: rt.FormOutcome | None = None
    approvals: tuple[rt.FormOutcome, ...] = ()
    execute_code: ExecuteCodeCallback | None = None
    render_template: RenderTemplateCallback | None = None
    http_proxy: HttpProxyCallback | None = None

    def __post_init__(self) -> None:
        caps = self.capabilities
        if self.invoke is None:
            self.invoke = caps.invoke
        if self.tool_stream is None:
            self.tool_stream = caps.tool_stream
        if self.retrieve is None:
            self.retrieve = caps.retrieve
        if self.retrieve_v2 is None:
            self.retrieve_v2 = caps.retrieve_v2
        if self.stream_agent_node is None:
            self.stream_agent_node = caps.stream_agent_node
        if self.approval is None:
            self.approval = caps.approval
        if not self.approvals:
            if caps.approvals:
                self.approvals = caps.approvals
            elif self.approval is not None:
                self.approvals = (self.approval,)
        if self.execute_code is None:
            self.execute_code = caps.execute_code
        if self.render_template is None:
            self.render_template = caps.render_template
        if self.http_proxy is None:
            self.http_proxy = caps.http_proxy
        self._file_runtime = HostWorkflowFileRuntime.from_capabilities(caps)
        self._file_ref_factory = HostFileReferenceFactory(self._file_runtime)
        self._tool_file_manager = HostToolFileManager(
            self._file_runtime, caps.write_tool_file
        )
        self._attachment_loader = (
            HostRetrieverAttachmentLoader(
                self._file_runtime, self._file_ref_factory, caps.load_attachments
            )
            if caps.load_attachments is not None
            else None
        )

    def _llm_file_saver(self):
        if self.capabilities.write_tool_file is None:
            return _TextOnlyFileSaver()
        from graphon.nodes.llm.file_saver import FileSaverImpl

        http_client = (
            HostHttpClient("__llm_file_saver__", self.http_proxy)
            if self.http_proxy is not None
            else None
        )
        return FileSaverImpl(
            tool_file_manager=self._tool_file_manager,
            file_reference_factory=self._file_ref_factory,
            http_client=http_client,
        )

    def _text_tool(self, payload):
        data = ToolNodeData.model_validate(payload)
        if (
            self.tool_stream is None
            or data.provider_type not in EXTERNAL_TOOL_PROVIDER_TYPES
        ):
            raise ValueError("Unsupported hosted tool")
        return data

    def _normalize_legacy_config(self, node_config: NodeConfigDict) -> NodeConfigDict:
        data = node_config["data"]
        raw_type = data.type if hasattr(data, "type") else data.get("type")
        if raw_type == BuiltinNodeTypes.LEGACY_VARIABLE_AGGREGATOR:
            dumped = data.model_dump() if hasattr(data, "model_dump") else dict(data)
            dumped["type"] = BuiltinNodeTypes.VARIABLE_AGGREGATOR
            return NodeConfigDictAdapter.validate_python(
                {**node_config, "data": dumped}
            )
        if raw_type == AGENT_V2_EDITOR_NODE_TYPE:
            dumped = data.model_dump() if hasattr(data, "model_dump") else dict(data)
            dumped["type"] = BuiltinNodeTypes.AGENT
            return NodeConfigDictAdapter.validate_python(
                {**node_config, "data": dumped}
            )
        return node_config

    def validate_node(self, node_config):
        node_config = self._normalize_legacy_config(node_config)
        req = self._node_request(node_config)
        if req.node_type in (BuiltinNodeTypes.DATASOURCE, "knowledge-index"):
            from .nodes.host_pipeline import (
                HostDatasource,
                HostKnowledgeIndex,
                PipelineData,
            )

            if not self.capabilities.pipeline:
                raise ValueError("Missing pipeline host")
            PipelineData.model_validate(req.data_payload)
            return (
                HostDatasource
                if req.node_type == BuiltinNodeTypes.DATASOURCE
                else HostKnowledgeIndex
            ).execution_type
        if req.node_type == BuiltinNodeTypes.DOCUMENT_EXTRACTOR:
            if (
                self.capabilities.read_bytes is None
                and self.capabilities.read_text is None
            ):
                raise ValueError("Missing host document reader")
            DocumentExtractorNodeData.model_validate(req.data_payload)
            return DocumentExtractorNode.execution_type
        if req.node_type == BuiltinNodeTypes.CODE:
            if self.execute_code is None:
                raise ValueError("Missing host code executor")
            CodeNodeData.model_validate(req.data_payload)
            return CodeNode.execution_type
        if req.node_type == BuiltinNodeTypes.TEMPLATE_TRANSFORM:
            if self.render_template is None:
                raise ValueError("Missing host template renderer")
            TemplateTransformNodeData.model_validate(req.data_payload)
            return TemplateTransformNode.execution_type
        if req.node_type == BuiltinNodeTypes.HTTP_REQUEST:
            if self.http_proxy is None:
                raise ValueError("Missing host HTTP proxy")
            HttpRequestNodeData.model_validate(req.data_payload)
            return HttpRequestNode.execution_type
        if req.node_type == BuiltinNodeTypes.HUMAN_INPUT:
            from .nodes.host_form import ApprovalData, HostApproval

            ApprovalData.model_validate(req.data_payload)
            return HostApproval.execution_type
        if req.node_type == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
            from .nodes.host_knowledge import HostKnowledgeNode, SearchData

            if self.retrieve is None:
                raise ValueError("Missing knowledge host")
            SearchData.model_validate(req.data_payload)
            return HostKnowledgeNode.execution_type
        if req.node_type == KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE:
            from .nodes.host_knowledge_v2 import HostKnowledgeV2Node, KnowledgeV2Data

            if self.retrieve_v2 is None:
                raise ValueError("Missing knowledge v2 host")
            KnowledgeV2Data.model_validate(req.data_payload)
            return HostKnowledgeV2Node.execution_type
        if req.node_type == BuiltinNodeTypes.AGENT:
            from graphon.enums import NodeExecutionType

            from .nodes.host_agent_v2 import HostAgentNode, HostedAgentData

            if self.stream_agent_node is None:
                raise ValueError("Missing Agent host")
            agent_data = HostedAgentData.model_validate(req.data_payload)
            return (
                NodeExecutionType.BRANCH
                if agent_data.branch_mode
                else HostAgentNode.execution_type
            )
        if req.node_type == BuiltinNodeTypes.TOOL:
            if req.data_payload.get("provider_type") == ToolProviderKind.WORKFLOW:
                from .nodes.workflow_tool import DifyWorkflowToolNode

                data = ToolNodeData.model_validate(req.data_payload)
                if data.provider_id not in self.capabilities.workflow_tools:
                    raise ValueError("Missing workflow tool template")
                return DifyWorkflowToolNode.execution_type
            self._text_tool(req.data_payload)
            return ToolNode.execution_type
        if req.node_type == BuiltinNodeTypes.QUESTION_CLASSIFIER:
            if self.invoke is None:
                raise ValueError("Missing host model stream")
            QuestionClassifierNodeData.model_validate(req.data_payload)
            return QuestionClassifierNode.execution_type
        if req.node_type == BuiltinNodeTypes.PARAMETER_EXTRACTOR:
            if self.invoke is None:
                raise ValueError("Missing host model stream")
            ParameterExtractorNodeData.model_validate(req.data_payload)
            return ParameterExtractorNode.execution_type
        if req.node_type == TRIGGER_WEBHOOK_NODE_TYPE:
            WebhookData.model_validate(req.data_payload)
            return TriggerWebhookNode.execution_type
        if req.node_type == TRIGGER_SCHEDULE_NODE_TYPE:
            TriggerScheduleNodeData.model_validate(req.data_payload)
            return TriggerScheduleNode.execution_type
        if req.node_type == TRIGGER_PLUGIN_NODE_TYPE:
            TriggerEventNodeData.model_validate(req.data_payload)
            return TriggerEventNode.execution_type
        if req.node_type == AGENT_LOOP_NODE_TYPE:
            AgentLoopNodeData.model_validate(req.data_payload)
            return AgentLoopNode.execution_type
        if req.node_type == AGENT_LOOP_START_NODE_TYPE:
            AgentLoopStartNodeData.model_validate(req.data_payload)
            return AgentLoopStartNode.execution_type
        if req.node_type == AGENT_LOOP_END_NODE_TYPE:
            AgentLoopEndNodeData.model_validate(req.data_payload)
            return AgentLoopEndNode.execution_type
        if req.node_type == INTENT_EXECUTOR_NODE_TYPE:
            IntentExecutorNodeData.model_validate(req.data_payload)
            return IntentExecutorNode.execution_type
        if req.node_type != BuiltinNodeTypes.LLM:
            return super().validate_node(node_config)
        DifyLLMNodeData.model_validate(req.data_payload)
        return DifyLLMNode.execution_type

    def create_node(self, node_config):
        node_config = self._normalize_legacy_config(node_config)
        req = self._node_request(node_config)
        if req.node_type in (BuiltinNodeTypes.DATASOURCE, "knowledge-index"):
            from .nodes.host_pipeline import (
                HostDatasource,
                HostKnowledgeIndex,
                PipelineData,
            )

            cls = (
                HostDatasource
                if req.node_type == BuiltinNodeTypes.DATASOURCE
                else HostKnowledgeIndex
            )
            return cls(
                node_id=req.node_id,
                data=PipelineData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                capabilities=self.capabilities,
            )
        if req.node_type == BuiltinNodeTypes.DOCUMENT_EXTRACTOR:
            from .nodes.text_extractor import TextExtractor

            read_bytes = self.capabilities.read_bytes
            read_text = self.capabilities.read_text
            if read_bytes is None and read_text is None:
                raise ValueError("Missing host document reader")
            return TextExtractor(
                node_id=req.node_id,
                data=DocumentExtractorNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                read_bytes=(
                    (lambda file_id: read_bytes(self.path, req.node_id, file_id))
                    if read_bytes is not None
                    else None
                ),
                read_text=(
                    (lambda file_id: read_text(self.path, req.node_id, file_id))
                    if read_text is not None
                    else None
                ),
            )
        if req.node_type == BuiltinNodeTypes.CODE:
            if self.execute_code is None:
                raise ValueError("Missing host code executor")
            return create_node(
                node_class=CodeNode,
                node_id=req.node_id,
                data=CodeNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={
                    "code_executor": HostCodeExecutor(req.node_id, self.execute_code),
                    "code_limits": CodeNodeLimits(
                        max_string_length=80000,
                        max_number=9223372036854775807,
                        min_number=-9223372036854775808,
                        max_precision=20,
                        max_depth=5,
                        max_number_array_length=1000,
                        max_string_array_length=30,
                        max_object_array_length=30,
                    ),
                },
            )
        if req.node_type == BuiltinNodeTypes.TEMPLATE_TRANSFORM:
            if self.render_template is None:
                raise ValueError("Missing host template renderer")
            return create_node(
                node_class=TemplateTransformNode,
                node_id=req.node_id,
                data=TemplateTransformNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={
                    "jinja2_template_renderer": HostTemplateRenderer(
                        req.node_id, self.render_template
                    ),
                    "max_output_length": 80000,
                },
            )
        if req.node_type == BuiltinNodeTypes.HTTP_REQUEST:
            if self.http_proxy is None:
                raise ValueError("Missing host HTTP proxy")
            from graphon.file.file_manager import file_manager as graphon_file_manager

            tool_file_mgr = self._tool_file_manager
            has_writer = self.capabilities.write_tool_file is not None
            return create_node(
                node_class=HttpRequestNode,
                node_id=req.node_id,
                data=HttpRequestNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={
                    "http_request_config": build_http_request_config(
                        max_connect_timeout=60,
                        max_read_timeout=120,
                        max_write_timeout=60,
                        max_binary_size=2 << 20,
                        max_text_size=1 << 20,
                        ssl_verify=True,
                        ssrf_default_max_retries=3,
                    ),
                    "dependencies": HttpRequestNodeDependencies(
                        http_client=HostHttpClient(req.node_id, self.http_proxy),
                        tool_file_manager_factory=(
                            (lambda: tool_file_mgr)
                            if has_writer
                            else _TextOnlyHttpResponseFileManager
                        ),
                        file_manager=graphon_file_manager,
                        file_reference_factory=self._file_ref_factory,
                    ),
                },
            )
        if req.node_type == BuiltinNodeTypes.HUMAN_INPUT:
            from .nodes.host_form import ApprovalData, HostApproval

            return create_node(
                node_class=HostApproval,
                node_id=req.node_id,
                data=ApprovalData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={
                    "outcome": self.approval,
                    "outcomes": self.approvals,
                },
            )
        if req.node_type == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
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
        if req.node_type == KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE:
            from .nodes.host_knowledge_v2 import HostKnowledgeV2Node, KnowledgeV2Data

            if self.retrieve_v2 is None:
                raise ValueError("Missing knowledge v2 host")
            return create_node(
                node_class=HostKnowledgeV2Node,
                node_id=req.node_id,
                data=KnowledgeV2Data.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={"retrieve_v2": self.retrieve_v2, "path": self.path},
            )
        if req.node_type == BuiltinNodeTypes.AGENT:
            from .nodes.host_agent_v2 import (
                HostAgentNode,
                HostedAgentData,
                HostPluginAgentNode,
            )

            if self.stream_agent_node is None:
                raise ValueError("Missing Agent host")
            agent = HostedAgentData.model_validate(req.data_payload)
            return create_node(
                node_class=HostPluginAgentNode
                if agent.version == "1"
                else HostAgentNode,
                node_id=req.node_id,
                data=agent,
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies={
                    "stream_agent_node": self.stream_agent_node,
                    "path": self.path,
                    "file_runtime": self._file_runtime,
                    "file_reference_factory": self._file_ref_factory,
                },
            )
        if req.node_type == BuiltinNodeTypes.TOOL:
            if req.data_payload.get("provider_type") == ToolProviderKind.WORKFLOW:
                from .bundled_tools import ToolRuntime
                from .nodes.workflow_tool import DifyWorkflowToolNode

                data = ToolNodeData.model_validate(req.data_payload)
                source = self.capabilities.workflow_tools.get(data.provider_id)
                if source is None:
                    raise ValueError("Missing workflow tool template")
                return create_node(
                    node_class=DifyWorkflowToolNode,
                    node_id=req.node_id,
                    data=data,
                    init_params=self.init_params,
                    runtime_state=self.runtime_state,
                    dependencies={
                        "runtime": ToolRuntime(
                            source,
                            tool_configurations=dict(data.tool_configurations or {}),
                        ),
                        "tool_file_manager": self._tool_file_manager,
                    },
                )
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
                    "runtime": HostTool(
                        req.node_id,
                        data,
                        self.tool_stream,
                        self.path,
                        file_runtime=self._file_runtime,
                        file_reference_factory=self._file_ref_factory,
                    ),
                    "tool_file_manager": self._tool_file_manager,
                },
            )
        if req.node_type == BuiltinNodeTypes.QUESTION_CLASSIFIER:
            if self.invoke is None:
                raise ValueError("Missing host model stream")
            qc_data = QuestionClassifierNodeData.model_validate(req.data_payload)
            host_chat = HostChat(
                qc_data.model,
                req.node_id,
                self.invoke,
                count_tokens=self.capabilities.count_tokens,
            )
            memory = (
                HostMemory(
                    conversation_id=self.capabilities.conversation_id,
                    initial_history=self.capabilities.initial_history,
                    load_history=self.capabilities.load_history,
                    token_counter=host_chat.get_llm_num_tokens,
                )
                if qc_data.memory is not None
                else None
            )
            return QuestionClassifierNode(
                node_id=req.node_id,
                data=qc_data,
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                dependencies=QuestionClassifierNodeDependencies(
                    model_instance=host_chat,
                    template_renderer=_DefaultJinja2TemplateRenderer(),
                    llm_file_saver=self._llm_file_saver(),
                    prompt_message_serializer=_PassthroughPromptMessageSerializer(),
                    memory=memory,
                ),
            )
        if req.node_type == BuiltinNodeTypes.PARAMETER_EXTRACTOR:
            if self.invoke is None:
                raise ValueError("Missing host model stream")
            pe_data = ParameterExtractorNodeData.model_validate(req.data_payload)
            host_chat = HostChat(
                pe_data.model,
                req.node_id,
                self.invoke,
                count_tokens=self.capabilities.count_tokens,
            )
            memory = (
                HostMemory(
                    conversation_id=self.capabilities.conversation_id,
                    initial_history=self.capabilities.initial_history,
                    load_history=self.capabilities.load_history,
                    token_counter=host_chat.get_llm_num_tokens,
                )
                if pe_data.memory is not None
                else None
            )
            return ParameterExtractorNode(
                node_id=req.node_id,
                data=pe_data,
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                model_instance=host_chat,
                memory=memory,
                prompt_message_serializer=_PassthroughPromptMessageSerializer(),
            )
        if req.node_type == TRIGGER_WEBHOOK_NODE_TYPE:
            return TriggerWebhookNode(
                node_id=req.node_id,
                data=WebhookData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                file_reference_factory=self._file_ref_factory,
            )
        if req.node_type == TRIGGER_SCHEDULE_NODE_TYPE:
            return TriggerScheduleNode(
                node_id=req.node_id,
                data=TriggerScheduleNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
            )
        if req.node_type == TRIGGER_PLUGIN_NODE_TYPE:
            return TriggerEventNode(
                node_id=req.node_id,
                data=TriggerEventNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
            )
        if req.node_type == AGENT_LOOP_NODE_TYPE:
            return AgentLoopNode(
                node_id=req.node_id,
                data=AgentLoopNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
            )
        if req.node_type == AGENT_LOOP_START_NODE_TYPE:
            return AgentLoopStartNode(
                node_id=req.node_id,
                data=AgentLoopStartNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
            )
        if req.node_type == AGENT_LOOP_END_NODE_TYPE:
            return AgentLoopEndNode(
                node_id=req.node_id,
                data=AgentLoopEndNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
            )
        if req.node_type == INTENT_EXECUTOR_NODE_TYPE:
            return IntentExecutorNode(
                node_id=req.node_id,
                data=IntentExecutorNodeData.model_validate(req.data_payload),
                init_params=self.init_params,
                runtime_state=self.runtime_state,
                tool_stream=self.tool_stream,
                path=self.path,
                file_runtime=self._file_runtime,
                file_reference_factory=self._file_ref_factory,
            )
        if req.node_type != BuiltinNodeTypes.LLM:
            return super().create_node(node_config)
        data = DifyLLMNodeData.model_validate(req.data_payload)
        if self.invoke is None:
            raise ValueError("Missing host model stream")
        host_chat = HostChat(
            data.model,
            req.node_id,
            self.invoke,
            count_tokens=self.capabilities.count_tokens,
        )
        memory = (
            HostMemory(
                conversation_id=self.capabilities.conversation_id,
                initial_history=self.capabilities.initial_history,
                load_history=self.capabilities.load_history,
                token_counter=host_chat.get_llm_num_tokens,
            )
            if data.memory is not None
            else None
        )
        return DifyLLMNode(
            node_id=req.node_id,
            data=data.model_dump(mode="python", by_alias=True),
            agent_options=data,
            init_params=self.init_params,
            runtime_state=self.runtime_state,
            model_instance=host_chat,
            memory=memory,
            polling_finalizer=lambda: None,
            llm_file_saver=self._llm_file_saver(),
            prompt_message_serializer=_PassthroughPromptMessageSerializer(),
            retriever_attachment_loader=self._attachment_loader,
        )


def restore_engine(
    graph,
    workflow_id: str,
    run_id: str,
    checkpoint: bytes,
    approval: rt.FormOutcome | None = None,
    capabilities: HostCapabilities | None = None,
) -> Engine:
    """Rebind a paused snapshot to its pinned graph (including downstream hosted nodes) without replaying Start."""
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
    root = get_default_root_node_id(graph)
    caps = capabilities if capabilities is not None else HostCapabilities()
    factory = RunnerNodeFactory(
        capabilities=caps,
        invoke=caps.invoke or (lambda _: ()),
        approval=approval,
        approvals=caps.approvals or ((approval,) if approval is not None else ()),
        graph_config=graph,
        init_params=InitParams(
            workflow_id=workflow_id, graph_config=graph, run_context={}, call_depth=0
        ),
        runtime_state=state,
        credentials=DslCredentials(),
        dependencies=[],
    )
    from functools import partial

    container_factories_list: list[Any] = [
        partial(AgentLoopContainerHandler, capabilities=caps)
    ]
    if caps.workflow_tools:
        from .bundled_tools import UnifiedWorkflowToolHandler

        file_rt = HostWorkflowFileRuntime.from_capabilities(caps)
        container_factories_list.append(
            partial(
                UnifiedWorkflowToolHandler,
                providers=dict(caps.workflow_tools),
                limit=5,
                run_id=run_id,
                listener=None,
                grants={
                    fid: normalize_file_grant(fid, g).size_bytes
                    for fid, g in caps.file_grants.items()
                },
                file_ref_factory=HostFileReferenceFactory(file_rt),
            )
        )
    container_factories = tuple(container_factories_list)
    return Engine(
        graph=Graph.init(graph_config=graph, node_factory=factory, root_node_id=root),
        runtime_state=state,
        container_handler_factories=container_factories,
    )


def _resolve_node_container_id(
    node: Mapping[str, Any], nodes_by_id: Mapping[str, Mapping[str, Any]]
) -> str:
    data = node.get("data")
    if isinstance(data, Mapping):
        if isinstance(data.get("container_id"), str) and data["container_id"]:
            return data["container_id"]
        for key in ("loop_id", "iteration_id"):
            cid = data.get(key)
            if isinstance(cid, str) and cid in nodes_by_id:
                return cid
    parent_id = node.get("parentId")
    if isinstance(parent_id, str) and parent_id in nodes_by_id:
        return parent_id
    return ""


def single_step_graph(graph: Mapping[str, Any], target: str) -> dict[str, Any]:
    """Isolate one unambiguous draft node, detaching it from enclosing containers and all edges."""
    matches = [node for node in graph["nodes"] if node.get("id") == target]
    if not target or len(matches) != 1:
        raise ValueError("Expected exactly one single_step target")
    node = dict(matches[0])
    data = dict(node["data"])
    if data["type"] in {"iteration", "loop", AGENT_LOOP_NODE_TYPE}:
        raise ValueError("Use single container execution for iteration and loop nodes")
    node.pop("parentId", None)
    for key in ("container_id", "loop_id", "iteration_id"):
        data.pop(key, None)
    node["data"] = data
    return {**graph, "nodes": [node], "edges": []}


def prune_single_container_graph(
    graph: Mapping[str, Any], container_node_id: str
) -> tuple[dict[str, Any], str]:
    """Narrow a draft graph to the transitive child closure of one Iteration or Loop node."""
    raw_nodes = [
        n
        for n in graph.get("nodes", [])
        if isinstance(n, Mapping) and isinstance(n.get("id"), str)
    ]
    nodes_by_id = {str(n["id"]): n for n in raw_nodes}
    if container_node_id not in nodes_by_id:
        raise ValueError("Container node not found in workflow graph")
    container_ids = {
        nid: _resolve_node_container_id(n, nodes_by_id)
        for nid, n in nodes_by_id.items()
    }
    keep_ids = {container_node_id}
    while True:
        children = {
            nid for nid, cid in container_ids.items() if cid in keep_ids
        } - keep_ids
        if not children:
            break
        keep_ids.update(children)
    selected_nodes: list[dict[str, Any]] = []
    for n in raw_nodes:
        nid = str(n["id"])
        if nid not in keep_ids:
            continue
        copied = dict(n)
        copied_data = dict(n["data"]) if isinstance(n.get("data"), Mapping) else {}
        copied_data["container_id"] = container_ids[nid]
        copied["data"] = copied_data
        selected_nodes.append(copied)
    selected_edges = [
        dict(e)
        for e in graph.get("edges", [])
        if isinstance(e, Mapping)
        and (e.get("source") is None or e.get("source") in keep_ids)
        and (e.get("target") is None or e.get("target") in keep_ids)
    ]
    return {**graph, "nodes": selected_nodes, "edges": selected_edges}, container_ids[
        container_node_id
    ]


def chat_engine(
    graph,
    workflow_id,
    inputs,
    capabilities_or_invoke: HostCapabilities | ModelStream | None = None,
    tool_stream=None,
    retrieve=None,
    execute_code=None,
    render_template=None,
    http_proxy=None,
    *,
    root_node_id: str | None = None,
    container_id: str | None = None,
    draft_vars: Mapping[str, Mapping[str, Any]] | None = None,
    prepopulated_entries: list[tuple[tuple[str, ...], Any]] | None = None,
    run_id: str = "",
    workflow_tool_limit: int = 5,
    child_listener: Any = None,
):
    if isinstance(capabilities_or_invoke, HostCapabilities):
        capabilities = capabilities_or_invoke
    else:
        capabilities = HostCapabilities(
            invoke=capabilities_or_invoke,
            tool_stream=tool_stream,
            retrieve=retrieve,
            execute_code=execute_code,
            render_template=render_template,
            http_proxy=http_proxy,
        )
    node_types_by_id = {
        node["id"]: node["data"]["type"]
        for node in graph["nodes"]
        if isinstance(node, Mapping) and isinstance(node.get("data"), Mapping)
    }
    start_ids = [nid for nid, ntype in node_types_by_id.items() if ntype == "start"]
    entry_id = root_node_id or (
        start_ids[0] if start_ids else get_default_root_node_id(graph)
    )
    entry_type = node_types_by_id.get(entry_id, "")
    input_owner_id = (
        entry_id
        if is_trigger_node_type(entry_type)
        else (start_ids[0] if start_ids else entry_id)
    )
    pool = VariablePool()

    file_runtime = HostWorkflowFileRuntime.from_capabilities(capabilities)
    file_ref_factory = HostFileReferenceFactory(file_runtime)

    if draft_vars:
        for node_id, node_outputs in draft_vars.items():
            for var_name, var_value in node_outputs.items():
                pool.add(
                    (node_id, var_name),
                    hydrate_runtime_value(var_value, file_ref_factory),
                )

    if prepopulated_entries:
        for selector, val in prepopulated_entries:
            pool.add(selector, hydrate_runtime_value(val, file_ref_factory))

    for key, value in inputs.items():
        pool.add((input_owner_id, key), hydrate_runtime_value(value, file_ref_factory))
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
        capabilities=capabilities,
    )
    from functools import partial

    container_factories_list: list[Any] = [
        partial(AgentLoopContainerHandler, capabilities=capabilities)
    ]
    if capabilities.workflow_tools:
        from .bundled_tools import UnifiedWorkflowToolHandler

        container_factories_list.append(
            partial(
                UnifiedWorkflowToolHandler,
                providers=dict(capabilities.workflow_tools),
                limit=workflow_tool_limit,
                run_id=run_id,
                listener=child_listener,
                grants={
                    fid: normalize_file_grant(fid, g).size_bytes
                    for fid, g in capabilities.file_grants.items()
                },
                file_ref_factory=file_ref_factory,
            )
        )
    container_factories = tuple(container_factories_list)
    return Engine(
        graph=Graph.init(
            graph_config=graph,
            node_factory=factory,
            root_node_id=entry_id,
            container_id=container_id or "",
            skip_validation=bool(root_node_id) and not is_trigger_node_type(entry_type),
        ),
        runtime_state=state,
        container_handler_factories=container_factories,
    )
