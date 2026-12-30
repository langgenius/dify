from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, override

from graphon.nodes.base.node import Node
from services.knowledge_fs.knowledge_retrieval_v2.entities import (
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    KnowledgeRetrievalV2NodeData,
)
from services.knowledge_fs.knowledge_retrieval_v2.knowledge_retrieval_v2_node import (
    KnowledgeSearchOperation,
)


class KnowledgeRetrievalV2Node(Node[KnowledgeRetrievalV2NodeData], KnowledgeSearchOperation):
    node_type = KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE
    __init__ = KnowledgeSearchOperation.__init__
    _initialize = Node.__init__
    _run = KnowledgeSearchOperation.invoke

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    @classmethod
    @override
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Mapping[str, Any],
        node_id: str,
        node_data: KnowledgeRetrievalV2NodeData,
    ) -> Mapping[str, Sequence[str]]:
        _ = graph_config
        mapping: dict[str, Sequence[str]] = {}
        if node_data.query_variable_selector:
            mapping[f"{node_id}.query"] = node_data.query_variable_selector
        if node_data.query_attachment_selector:
            mapping[f"{node_id}.queryAttachment"] = node_data.query_attachment_selector
        return mapping
