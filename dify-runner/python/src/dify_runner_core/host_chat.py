"""Shared Graphon adapter. Importing it before fork must not initialize gRPC."""

import json
from collections.abc import Callable, Iterable, Iterator

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.model_runtime.entities.llm_entities import (
    LLMResultChunk,
    LLMResultChunkDelta,
)
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage
from graphon.model_runtime.entities.model_entities import AIModelEntity


class HostChat:
    """Graphon supplies rendered text; the host resolves parameters and credentials from the saved run."""

    def __init__(
        self,
        model,
        node_id: str,
        invoke: Callable[[rt.InvokeModelRequest], Iterable[rt.ModelChunk]],
    ) -> None:
        self.model_name = model.name
        self.provider = model.provider
        self.parameters = {}
        self.stop = None
        self.node_id = node_id
        self.invoke = invoke

    def get_model_schema(self) -> AIModelEntity:
        return AIModelEntity.model_validate(
            {
                "model": self.model_name,
                "label": {"en_US": self.model_name},
                "model_type": "llm",
                "fetch_from": "predefined-model",
                "model_properties": {"mode": "chat"},
            }
        )

    def invoke_llm(
        self, *, prompt_messages, model_parameters, tools, stop, stream
    ) -> Iterator[LLMResultChunk]:
        """Stream a text-only request once. Unsupported options fail before dispatch."""
        if tools or stop or model_parameters or not stream:
            raise ValueError("Unsupported model options")
        messages = [{"role": m.role, "content": m.content} for m in prompt_messages]
        if any(not isinstance(message["content"], str) for message in messages):
            raise ValueError("Only text messages are supported")
        invocation = rt.InvokeModelRequest(
            node_id=self.node_id,
            model=rt.ModelRef(
                provider=self.provider, model=self.model_name, model_type="llm"
            ),
            input_json=json.dumps(messages).encode(),
        )
        for index, chunk in enumerate(self.invoke(invocation)):
            yield LLMResultChunk(
                model=self.model_name,
                delta=LLMResultChunkDelta(
                    index=index,
                    message=AssistantPromptMessage(
                        content=json.loads(chunk.delta_json)["text"]
                    ),
                ),
            )
