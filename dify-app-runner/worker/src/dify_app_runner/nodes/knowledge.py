import grpc
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.runtime import RuntimeState
from graphon.runtime.init_params import InitParams
from graphon.variables import StringSegment

from .host import HOST_EXECUTION_TIMEOUT_SECONDS, Host


class KnowledgeData(BaseNodeData):
    query_variable_selector: tuple[str, ...]


class KnowledgeNode(Node[KnowledgeData]):
    node_type = BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL

    @classmethod
    def version(cls) -> str:
        return "1"

    def __init__(
        self, node_id: str, data: KnowledgeData, *, init_params: InitParams, runtime_state: RuntimeState, host: Host
    ) -> None:
        super().__init__(node_id, data, init_params=init_params, runtime_state=runtime_state)
        self.host = host

    def _run(self) -> NodeRunResult:
        query = self.runtime_state.variable_pool.get(self.node_data.query_variable_selector)
        if not isinstance(query, StringSegment):
            raise TypeError("Expected text knowledge query")
        # The host selects datasets and search settings from the authorized snapshot.
        request = rt.KnowledgeQuery(
            run_id=self.host.run_id, identity=self.host.identity, node_id=self.id, query=query.value
        )
        try:
            result = self.host.client.knowledge.RetrieveKnowledge(request, timeout=HOST_EXECUTION_TIMEOUT_SECONDS)
        except grpc.RpcError as error:
            raise ValueError(f"Knowledge retrieval failed: {error.code().name}") from None
        sources = [
            {
                "title": record.title,
                "content": record.content,
                "summary": record.summary if record.HasField("summary") else None,
                "metadata": {
                    "_source": "knowledge",
                    "retriever_from": "workflow",
                    "position": position,
                    "dataset_id": record.dataset_id,
                    "dataset_name": record.dataset_name,
                    "document_id": record.document_id,
                    "document_name": record.document_name,
                    "data_source_type": record.data_source_type,
                    "segment_id": record.segment_id or None,
                    "score": record.score if record.HasField("score") else None,
                },
            }
            for position, record in enumerate(result.records, 1)
        ]
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED, inputs={"query": query.value}, outputs={"result": sources}
        )
