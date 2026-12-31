"""Shared standalone node allowlist and bundled host callback capabilities. No API imports."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.enums import BuiltinNodeTypes

from .constants import (
    AGENT_LOOP_END_NODE_TYPE,
    AGENT_LOOP_NODE_TYPE,
    AGENT_LOOP_START_NODE_TYPE,
    INTENT_EXECUTOR_NODE_TYPE,
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    MODEL_NODE_TYPES,
)
from .host_compute import (
    ExecuteCodeCallback,
    HttpProxyCallback,
    RenderTemplateCallback,
)
from .host_tool import ToolStream
from .triggers import TRIGGER_NODE_TYPES

ModelStream = Callable[[rt.InvokeModelRequest], Iterable[rt.ModelChunk]]
CountTokens = Callable[[rt.CountTokensRequest], rt.CountTokensResponse]
ModerateContent = Callable[[rt.ModerateRequest], rt.ModerateResponse]
KnowledgeRetrieve = Callable[[rt.KnowledgeQuery], rt.KnowledgeResult]
KnowledgeRetrieveV2 = Callable[
    [rt.RetrieveKnowledgeV2Request], rt.RetrieveKnowledgeV2Response
]
AgentNodeStream = Callable[[rt.InvokeAgentNodeRequest], Iterable[rt.AgentNodeEvent]]
ReadTextFile = Callable[[tuple[str, ...], str, str], str]
ReadBinaryFile = Callable[[tuple[str, ...], str, str], tuple[bytes, str, str, str]]
ReadRuntimeFile = Callable[[str, str, str], bytes]
WriteToolFile = Callable[[str, str, bytes], rt.StoredFile]
LoadRetrieverAttachments = Callable[[list[str]], list[rt.StoredFile]]
UpdateConvVar = Callable[[rt.UpdateConvVarRequest], rt.Empty]
SaveChatMessage = Callable[[rt.SaveChatMessageRequest], rt.Empty]
LoadHistory = Callable[[rt.LoadHistoryRequest], rt.ConversationHistory]
LoadDraftVars = Callable[[rt.LoadDraftVarsRequest], rt.DraftVariables]
SaveDraftVars = Callable[[rt.SaveDraftVarsRequest], rt.Empty]
LoadAgentContext = Callable[[rt.LoadAgentContextRequest], rt.AgentContextSnapshot]
SaveAgentContext = Callable[[rt.SaveAgentContextRequest], rt.Empty]

# Pure Graphon node types that require no host callback or external adapter.
# Shared between the API publisher/selector and the standalone runner worker so
# adding a self-contained Graphon node requires updating only one allowlist.
LOCAL_NODES: frozenset[str] = (
    frozenset(
        {
            BuiltinNodeTypes.START,
            BuiltinNodeTypes.END,
            BuiltinNodeTypes.ANSWER,
            BuiltinNodeTypes.IF_ELSE,
            BuiltinNodeTypes.VARIABLE_AGGREGATOR,
            BuiltinNodeTypes.LEGACY_VARIABLE_AGGREGATOR,
            BuiltinNodeTypes.LIST_OPERATOR,
            BuiltinNodeTypes.ITERATION,
            BuiltinNodeTypes.ITERATION_START,
            BuiltinNodeTypes.LOOP,
            BuiltinNodeTypes.LOOP_START,
            BuiltinNodeTypes.LOOP_END,
            BuiltinNodeTypes.VARIABLE_ASSIGNER,
            AGENT_LOOP_NODE_TYPE,
            AGENT_LOOP_START_NODE_TYPE,
            AGENT_LOOP_END_NODE_TYPE,
        }
    )
    | TRIGGER_NODE_TYPES
)


@dataclass(frozen=True)
class HostCapabilities:
    """Bundled host RPC callbacks passed once from worker job -> execution -> node factory."""

    invoke: ModelStream | None = None
    count_tokens: CountTokens | None = None
    moderate_input: ModerateContent | None = None
    moderate_output: ModerateContent | None = None
    tool_stream: ToolStream | None = None
    retrieve: KnowledgeRetrieve | None = None
    pipeline: (
        Callable[[rt.PipelineNodeRequest, bool], Iterable[rt.PipelineNodeResult]] | None
    ) = None
    retrieve_v2: KnowledgeRetrieveV2 | None = None
    stream_agent_node: AgentNodeStream | None = None
    execute_code: ExecuteCodeCallback | None = None
    render_template: RenderTemplateCallback | None = None
    http_proxy: HttpProxyCallback | None = None
    read_text: ReadTextFile | None = None
    read_bytes: ReadBinaryFile | None = None
    read_runtime_file: ReadRuntimeFile | None = None
    write_tool_file: WriteToolFile | None = None
    load_attachments: LoadRetrieverAttachments | None = None
    file_grants: Mapping[str, Any] = field(default_factory=dict)
    file_runtime: Any = None
    approval: rt.FormOutcome | None = None
    approvals: tuple[rt.FormOutcome, ...] = ()
    update_conv_var: UpdateConvVar | None = None
    save_chat_message: SaveChatMessage | None = None
    load_history: LoadHistory | None = None
    load_draft_vars: LoadDraftVars | None = None
    save_draft_vars: SaveDraftVars | None = None
    load_agent_context: LoadAgentContext | None = None
    save_agent_context: SaveAgentContext | None = None
    initial_history: tuple[rt.ChatMessage, ...] = ()
    conversation_id: str = ""
    message_id: str = ""
    workflow_tools: Mapping[str, Any] = field(default_factory=dict)

    def hosted_node_types(
        self, *, has_revision: bool, has_bundle: bool, allow_form: bool
    ) -> set[str]:
        """Return node types backed by installed host callbacks for the current run."""
        hosted: set[str] = set()
        if self.pipeline is not None and has_revision and has_bundle:
            hosted.update({BuiltinNodeTypes.DATASOURCE, "knowledge-index"})
        if self.invoke is not None and has_revision:
            hosted.update(MODEL_NODE_TYPES)
        if allow_form:
            hosted.add(BuiltinNodeTypes.HUMAN_INPUT)
        if not (has_revision and has_bundle):
            return hosted
        if self.tool_stream is not None:
            hosted.add(BuiltinNodeTypes.TOOL)
            hosted.add(INTENT_EXECUTOR_NODE_TYPE)
        if self.retrieve is not None:
            hosted.add(BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL)
        if self.retrieve_v2 is not None:
            hosted.add(KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE)
        if self.stream_agent_node is not None:
            hosted.add(BuiltinNodeTypes.AGENT)
        if self.execute_code is not None:
            hosted.add(BuiltinNodeTypes.CODE)
        if self.render_template is not None:
            hosted.add(BuiltinNodeTypes.TEMPLATE_TRANSFORM)
        if self.http_proxy is not None:
            hosted.add(BuiltinNodeTypes.HTTP_REQUEST)
        if self.read_bytes is not None or self.read_text is not None:
            hosted.add(BuiltinNodeTypes.DOCUMENT_EXTRACTOR)
        return hosted
