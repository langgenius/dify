import json
from collections.abc import Generator
from contextlib import closing
from typing import Any

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.engine_events import GraphRunAbortedEvent, GraphRunFailedEvent, GraphRunSucceededEvent
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from graphon.file import File
from graphon.node_events import NodeEventPayload, NodeRunResult, StreamChunkEvent, StreamCompletedEvent
from graphon.nodes.base.node import Node
from graphon.nodes.start import StartNode
from graphon.nodes.tool.entities import ToolInputType, ToolNodeData, ToolProviderType
from graphon.runtime import RuntimeState, VariablePool
from graphon.runtime.init_params import InitParams
from graphon.variables.segments import ArrayFileSegment
from graphon.variables.template_resolution import convert_template
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter

from ..graph import PublishedWorkflow, graph_nodes
from .host import HOST_EXECUTION_TIMEOUT_SECONDS, EngineBuilder, Host, NodeInputError


class ToolNode(Node[ToolNodeData]):
    node_type = BuiltinNodeTypes.TOOL

    @classmethod
    def version(cls) -> str:
        return "1"

    def __init__(
        self,
        node_id: str,
        data: ToolNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        host: Host,
        build_engine: EngineBuilder,
    ) -> None:
        super().__init__(node_id, data, init_params=init_params, runtime_state=runtime_state)
        self.host = host
        self.build_engine = build_engine

    def _parameters(self) -> dict[str, Any]:
        data = self.node_data
        if data.credential_id or data.tool_configurations or not data.provider_id or not data.tool_name:
            raise NodeInputError("Unsupported tool configuration")
        pool = self.runtime_state.variable_pool
        parameters: dict[str, Any] = {}
        for name, binding in data.tool_parameters.items():
            if binding.type == ToolInputType.VARIABLE and isinstance(binding.value, list):
                segment = pool.get(binding.value)
                if segment is None:
                    raise NodeInputError("Missing tool input")
                parameters[name] = segment.value
            elif isinstance(binding.value, str):
                parameters[name] = convert_template(pool, binding.value).text
            else:
                raise NodeInputError("Unsupported tool input")
        return parameters

    def _invoke(self, parameters: dict[str, Any]) -> Generator[str]:
        data = self.node_data
        if not all(isinstance(value, str) for value in parameters.values()):
            raise NodeInputError("Expected text tool parameters")
        request = rt.InvokeToolRequest(
            identity=self.host.identity,
            run_id=self.host.run_id,
            node_id=self.id,
            workflow_tool_path=self.host.workflow_tool_path,
            provider_type=data.provider_type,
            provider=data.provider_id,
            tool_name=data.tool_name,
            parameters_json=json.dumps(parameters, ensure_ascii=False).encode(),
        )
        if len(request.parameters_json) > 65536:
            raise NodeInputError("Tool parameters exceed the host limit")
        remaining = 1 << 20
        stream = self.host.client.compute.InvokeTool(request, timeout=HOST_EXECUTION_TIMEOUT_SECONDS)
        for event in self.host.track_stream(stream):
            if event.event_type != "text" or event.payload_json:
                raise NodeInputError("Unexpected tool event")
            remaining -= len(event.text.encode())
            if remaining < 0:
                raise NodeInputError("Tool output exceeds the host limit")
            if event.text:
                yield event.text

    def _workflow(self, parameters: dict[str, Any]) -> NodeRunResult:
        template = self.host.templates.get(self.node_data.provider_id)
        if not template or not (template.workflow_id and template.app_id and template.version and template.dsl):
            raise NodeInputError("Missing pinned workflow template")
        child = self.host.with_tool_node(self, template.workflow_id)
        graph = PublishedWorkflow.model_validate_json(template.dsl).graph
        nodes = graph_nodes(graph)
        (start,) = [node for node in nodes if node["data"].type == "start"]
        schema = StartNode.validate_node_data(start["data"])
        if parameters.keys() - {v.variable for v in schema.variables}:
            raise NodeInputError("Unknown workflow tool input")
        pool = VariablePool()
        for variable in schema.variables:
            value = parameters.get(variable.variable, variable.default)
            if value is None and not variable.required:
                continue
            if variable.required and (value is None or value == ""):
                raise NodeInputError("Missing required workflow tool input")
            if variable.type == "file":
                if not isinstance(value, File):
                    raise NodeInputError("Expected a bound upload")
            elif variable.type in {"text-input", "paragraph"}:
                if not isinstance(value, str) or (variable.max_length is not None and len(value) > variable.max_length):
                    raise NodeInputError("Invalid workflow tool text input")
            else:
                raise NodeInputError("Unsupported workflow tool input")
            pool.add((start["id"], variable.variable), value)
        system = {"workflow_run_id": child.run_id, "workflow_id": template.workflow_id, "app_id": template.app_id}
        engine = self.build_engine(
            graph, start["id"], pool, system, self.workflow_call_depth + 1, child, child.commands.channel()
        )
        # Consume the child locally. Only the Tool's declared outputs enter the parent response stream.
        with closing(engine.run()) as stream:
            for event in stream:
                if isinstance(event, GraphRunAbortedEvent):
                    raise NodeInputError("Workflow tool aborted")
                if isinstance(event, GraphRunFailedEvent):
                    break
                if isinstance(event, GraphRunSucceededEvent):
                    outputs = event.outputs
                    encoded = WorkflowRuntimeTypeConverter().to_json_encodable(outputs) or {}
                    files = [
                        item
                        for value in outputs.values()
                        for item in (value if isinstance(value, list) else [value])
                        if isinstance(item, File)
                    ]
                    return NodeRunResult(
                        status=WorkflowNodeExecutionStatus.SUCCEEDED,
                        outputs={
                            **outputs,
                            "text": json.dumps(encoded, ensure_ascii=False),
                            "json": [encoded],
                            "files": ArrayFileSegment(value=files),
                        },
                        llm_usage=engine.runtime_state.llm_usage,
                    )
        raise NodeInputError("Workflow tool failed")

    def _run(self) -> Generator[NodeEventPayload]:
        data = self.node_data
        try:
            parameters = self._parameters()
            if data.provider_type == ToolProviderType.WORKFLOW:
                result = self._workflow(parameters)
                yield StreamChunkEvent(selector=[self.id, "text"], chunk=result.outputs["text"], is_final=False)
            else:
                text = []
                for chunk in self._invoke(parameters):
                    text.append(chunk)
                    yield StreamChunkEvent(selector=[self.id, "text"], chunk=chunk, is_final=False)
                result = NodeRunResult(
                    status=WorkflowNodeExecutionStatus.SUCCEEDED,
                    outputs={"text": "".join(text), "files": ArrayFileSegment(value=[]), "json": []},
                )
            yield StreamChunkEvent(selector=[self.id, "text"], chunk="", is_final=True)
        except grpc.RpcError as error:
            result = NodeRunResult(
                status=WorkflowNodeExecutionStatus.FAILED, error=f"Tool invocation failed: {error.code().name}"
            )
        except NodeInputError as error:
            result = NodeRunResult(status=WorkflowNodeExecutionStatus.FAILED, error=str(error))
        except Exception:  # noqa: BLE001 - Graphon would publish exception text including request data.
            result = NodeRunResult(status=WorkflowNodeExecutionStatus.FAILED, error="Tool execution failed")
        metadata = dict(result.metadata)
        metadata[WorkflowNodeExecutionMetadataKey.TOOL_INFO] = {
            "provider_type": data.provider_type,
            "provider_id": data.provider_id,
        }
        if result.llm_usage.total_tokens > 0:
            metadata[WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS] = result.llm_usage.total_tokens
        result.metadata = metadata
        yield StreamCompletedEvent(node_run_result=result)
