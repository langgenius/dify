"""Pipeline graph nodes. The host owns provider access and dataset writes."""

import json

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import (
    BuiltinNodeTypes,
    NodeExecutionType,
    WorkflowNodeExecutionStatus,
)
from graphon.node_events import NodeRunResult, StreamChunkEvent, StreamCompletedEvent
from graphon.nodes.base.node import Node
from graphon.nodes.base.template import Template
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter

from ..file_runtime import HostFileReferenceFactory, hydrate_runtime_value


class PipelineData(BaseNodeData):
    index_chunk_variable_selector: list[str] | None = None


class HostDatasource(Node[PipelineData]):
    node_type = BuiltinNodeTypes.DATASOURCE
    execution_type = NodeExecutionType.ROOT

    def __init__(self, *args, capabilities, **kwargs):
        super().__init__(*args, **kwargs)
        self._caps = capabilities

    @classmethod
    def version(cls) -> str:
        return "1"

    def _run(self):
        call = rt.PipelineNodeRequest(
            node_id=self.id, node_execution_id=self.execution_id
        )
        files = HostFileReferenceFactory(self._caps.file_runtime)
        for response in self._caps.pipeline(call, False):
            payload = json.loads(response.outputs_json)
            if "chunk" in payload:
                yield StreamChunkEvent(**payload)
                continue
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    outputs=hydrate_runtime_value(payload["outputs"], files),
                    metadata=payload.get("metadata", {}),
                    inputs=payload.get("inputs", {}),
                )
            )
            return
        raise ValueError("Datasource returned no result")


class HostKnowledgeIndex(Node[PipelineData]):
    node_type = "knowledge-index"
    execution_type = NodeExecutionType.RESPONSE

    def get_streaming_template(self) -> Template:
        return Template(segments=[])

    def __init__(self, *args, capabilities, **kwargs):
        super().__init__(*args, **kwargs)
        self._caps = capabilities

    @classmethod
    def version(cls) -> str:
        return "1"

    def _run(self):
        selector = self.node_data.index_chunk_variable_selector
        chunks = self.runtime_state.variable_pool.get(selector) if selector else None
        if not chunks or not chunks.value:
            return NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED, error="Chunks is required."
            )
        inputs = WorkflowRuntimeTypeConverter().to_json_encodable(
            {"chunks": chunks.value}
        )
        call = rt.PipelineNodeRequest(
            node_id=self.id,
            node_execution_id=self.execution_id,
            inputs_json=json.dumps(inputs, allow_nan=False).encode(),
        )
        (response,) = self._caps.pipeline(call, True)
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            inputs=inputs,
            outputs=json.loads(response.outputs_json),
        )
