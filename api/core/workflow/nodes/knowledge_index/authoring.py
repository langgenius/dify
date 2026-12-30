from dify_runner_core.registry import AuthoringSchema

from core.workflow.nodes.knowledge_index import KNOWLEDGE_INDEX_NODE_TYPE
from core.workflow.nodes.knowledge_index.entities import KnowledgeIndexNodeData


class KnowledgeIndexSchema(AuthoringSchema):
    data_model = KnowledgeIndexNodeData
    node_type = KNOWLEDGE_INDEX_NODE_TYPE

    @classmethod
    def version(cls) -> str:
        return "1"
