from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from dify_runner_core.registry import AuthoringSchema

from services.knowledge_fs.knowledge_retrieval_v2.entities import (
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    KnowledgeRetrievalV2NodeData,
)


class KnowledgeRetrievalV2Schema(AuthoringSchema):
    data_model = KnowledgeRetrievalV2NodeData
    node_type = KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE

    @classmethod
    def version(cls) -> str:
        return "1"

    @classmethod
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
