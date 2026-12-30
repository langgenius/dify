"""Host-delegated Knowledge Retrieval V2 (KnowledgeFS) Graphon node. No API imports."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from typing import Any, override

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import (
    NodeType,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.variables import ArrayFileSegment, FileSegment, StringSegment
from graphon.variables.segments import ArrayObjectSegment, ObjectSegment
from pydantic import Field

from ..constants import KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE
from ..host_chat import _parse_usage
from ..host_tool import _encode_tool_param_value

RetrieveKnowledgeV2Rpc = Callable[
    [rt.RetrieveKnowledgeV2Request], rt.RetrieveKnowledgeV2Response
]


class KnowledgeV2Data(BaseNodeData):
    type: NodeType = KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE
    query_variable_selector: list[str] | None = None
    query_attachment_selector: list[str] | None = None
    manual_filter_selectors: list[list[str]] = Field(default_factory=list)


class HostKnowledgeV2Node(Node[KnowledgeV2Data]):
    """Delegate KnowledgeFS retrieval, reranking, and metadata filtering to RuntimeHost."""

    node_type = KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE

    def __init__(
        self,
        *args: Any,
        retrieve_v2: RetrieveKnowledgeV2Rpc,
        path: tuple[str, ...] = (),
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._retrieve_v2 = retrieve_v2
        self._path = path

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    @override
    def _run(self) -> NodeRunResult:
        pool = self.runtime_state.variable_pool
        query = ""
        if self.node_data.query_variable_selector:
            q_seg = pool.get(self.node_data.query_variable_selector)
            if q_seg is not None:
                if not isinstance(q_seg, StringSegment):
                    return NodeRunResult(
                        status=WorkflowNodeExecutionStatus.FAILED,
                        inputs={},
                        error="Agent Knowledge Base query variable must be a string",
                        error_type="KnowledgeFSRetrievalConfigurationError",
                    )
                query = q_seg.value.strip()

        query_files: list[object] = []
        if self.node_data.query_attachment_selector:
            a_seg = pool.get(self.node_data.query_attachment_selector)
            if isinstance(a_seg, FileSegment):
                query_files = [_encode_tool_param_value(a_seg.value)]
            elif isinstance(a_seg, ArrayFileSegment):
                query_files = [_encode_tool_param_value(f) for f in a_seg.value]
            elif a_seg is not None:
                return NodeRunResult(
                    status=WorkflowNodeExecutionStatus.FAILED,
                    inputs={},
                    error="Agent Knowledge Base query attachment variable must be a file or array of files",
                    error_type="KnowledgeFSRetrievalConfigurationError",
                )

        manual_vars: dict[str, Any] = {}
        for sel in self.node_data.manual_filter_selectors:
            if len(sel) >= 2:
                seg = pool.get(sel)
                if seg is not None:
                    manual_vars[".".join(sel)] = _encode_tool_param_value(seg.value)

        try:
            resp = self._retrieve_v2(
                rt.RetrieveKnowledgeV2Request(
                    node_id=self.id,
                    workflow_tool_path=self._path,
                    query=query,
                    query_files_json=json.dumps(
                        query_files, ensure_ascii=False, allow_nan=False
                    ).encode()
                    if query_files
                    else b"",
                    manual_filter_vars_json=json.dumps(
                        manual_vars, ensure_ascii=False, allow_nan=False
                    ).encode()
                    if manual_vars
                    else b"",
                )
            )
        except Exception as exc:  # noqa: BLE001
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED,
                inputs={"query": query},
                error=str(exc) or "Hosted Knowledge Retrieval V2 failed",
                error_type="KnowledgeFSRetrievalV2NodeError",
            )

        inputs = json.loads(resp.inputs_json) if resp.inputs_json else {"query": query}
        result_items = json.loads(resp.result_items_json) if resp.result_items_json else []
        metrics = json.loads(resp.metrics_json) if resp.metrics_json else {}
        usage = _parse_usage(resp.llm_usage_json) or LLMUsage.empty_usage()
        meta: dict[WorkflowNodeExecutionMetadataKey, Any] = {}
        if usage.total_tokens > 0:
            meta = {
                WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: usage.total_tokens,
                WorkflowNodeExecutionMetadataKey.TOTAL_PRICE: usage.total_price,
                WorkflowNodeExecutionMetadataKey.CURRENCY: usage.currency,
            }
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            inputs=inputs if isinstance(inputs, dict) else {"query": query},
            process_data={"knowledge_fs": metrics if isinstance(metrics, dict) else {}},
            outputs={
                "result": ArrayObjectSegment(
                    value=result_items if isinstance(result_items, list) else []
                ),
                "metrics": ObjectSegment(
                    value=metrics if isinstance(metrics, dict) else {}
                ),
            },
            metadata=meta,
            llm_usage=usage,
        )

    @classmethod
    @override
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Any,
        node_id: str,
        node_data: KnowledgeV2Data,
    ) -> dict[str, Sequence[str]]:
        _ = graph_config
        mapping: dict[str, Sequence[str]] = {}
        if node_data.query_variable_selector:
            mapping[f"{node_id}.query"] = node_data.query_variable_selector
        if node_data.query_attachment_selector:
            mapping[f"{node_id}.queryAttachment"] = node_data.query_attachment_selector
        return mapping
