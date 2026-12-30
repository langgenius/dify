from collections.abc import Mapping, Sequence
from typing import Any

from dify_runner_core.registry import AuthoringSchema

from core.workflow.nodes.knowledge_retrieval.entities import KnowledgeRetrievalNodeData
from graphon.enums import BuiltinNodeTypes


class KnowledgeRetrievalSchema(AuthoringSchema):
    data_model = KnowledgeRetrievalNodeData
    node_type = BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL

    @classmethod
    def version(cls):
        return "1"

    @classmethod
    def _extract_variable_selector_to_variable_mapping(
        cls,
        *,
        graph_config: Mapping[str, Any],
        node_id: str,
        node_data: KnowledgeRetrievalNodeData,
    ) -> Mapping[str, Sequence[str]]:
        # graph_config is not used in this node type
        variable_mapping = {}
        if node_data.query_variable_selector:
            variable_mapping[node_id + ".query"] = node_data.query_variable_selector
        if node_data.query_attachment_selector:
            variable_mapping[node_id + ".queryAttachment"] = node_data.query_attachment_selector
        return variable_mapping
