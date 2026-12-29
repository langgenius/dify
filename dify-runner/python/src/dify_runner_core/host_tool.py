"""Graphon adapter for text tools selected by the API host."""

import json
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.nodes.tool.entities import ToolNodeData
from graphon.nodes.tool.exc import ToolRuntimeInvocationError
from graphon.nodes.tool_runtime_entities import (
    ToolRuntimeHandle,
    ToolRuntimeMessage,
    ToolRuntimeParameter,
)

type ToolStream = Callable[[rt.InvokeToolRequest], Iterable[rt.ToolEvent]]


@dataclass(frozen=True)
class HostTool:
    node_id: str
    data: ToolNodeData
    stream: ToolStream
    path: tuple[str, ...]

    def get_runtime(self, **kwargs):
        return ToolRuntimeHandle(raw=self.data)

    def get_runtime_parameters(self, *, tool_runtime):
        return [ToolRuntimeParameter(name, True) for name in self.data.tool_parameters]

    def get_usage(self, *, tool_runtime):
        return LLMUsage.empty_usage()

    def invoke(
        self, *, tool_runtime, tool_parameters, workflow_call_depth, provider_name
    ):
        """Emit only text from an admitted tool; never relay provider errors or metadata."""
        try:
            call = rt.InvokeToolRequest(
                node_id=self.node_id,
                workflow_tool_path=self.path,
                provider_type=self.data.provider_type.value,
                provider=self.data.provider_id,
                tool_name=self.data.tool_name,
                parameters_json=json.dumps(
                    tool_parameters, ensure_ascii=False, allow_nan=False
                ).encode(),
            )
            for event in self.stream(call):
                if event.event_type == "text" and not event.payload_json:
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.TEXT,
                        message=ToolRuntimeMessage.TextMessage(text=event.text),
                    )
                elif event.event_type == "json" and event.payload_json:
                    payload = json.loads(event.payload_json)
                    obj = payload.get("json_object") if isinstance(payload, dict) else payload
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.JSON,
                        message=ToolRuntimeMessage.JsonMessage(json_object=obj),
                    )
                elif event.event_type == "link":
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.LINK,
                        message=ToolRuntimeMessage.TextMessage(text=event.text),
                    )
                elif event.event_type == "image_link":
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.IMAGE_LINK,
                        message=ToolRuntimeMessage.TextMessage(text=event.text),
                    )
                elif event.event_type == "variable" and event.payload_json:
                    payload = json.loads(event.payload_json)
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.VARIABLE,
                        message=ToolRuntimeMessage.VariableMessage(
                            variable_name=str(payload["variable_name"]),
                            variable_value=payload.get("variable_value"),
                            stream=bool(payload.get("stream", False)),
                        ),
                    )
                else:
                    raise ValueError("Unexpected tool event")
        except Exception as exc:
            raise ToolRuntimeInvocationError("Hosted tool failed") from exc
