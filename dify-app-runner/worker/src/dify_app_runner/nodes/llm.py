import json
import re
from collections.abc import Generator
from typing import Literal, override

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionMetadataKey, WorkflowNodeExecutionStatus
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.node_events import (
    NodeEventPayload,
    NodeRunResult,
    StreamChunkEvent,
    StreamCompletedEvent,
    StreamReasoningEvent,
)
from graphon.nodes.base.node import Node
from graphon.nodes.base.variable_template_parser import SELECTOR_PATTERN
from graphon.nodes.llm.entities import ContextConfig, ModelConfig, VisionConfig
from graphon.nodes.llm.reasoning import FilterPiece, ThinkStreamFilter
from graphon.runtime.init_params import InitParams
from graphon.runtime.runtime_state import RuntimeState
from graphon.variables.segments import ArraySegment, BooleanSegment, FloatSegment, IntegerSegment, StringSegment
from pydantic import BaseModel, ConfigDict

from .host import HOST_EXECUTION_TIMEOUT_SECONDS, Host, NodeInputError

_PLACEHOLDER = re.compile(SELECTOR_PATTERN.pattern + r"|\{\{#context#\}\}")


class _Prompt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str | None = None
    role: Literal["system", "user", "assistant"]
    text: str
    edition_type: Literal["basic"] | None = None
    jinja2_text: Literal[""] | None = None


class LLMNodeData(BaseNodeData):
    model: ModelConfig
    prompt_template: list[_Prompt]
    context: ContextConfig = ContextConfig(enabled=False)
    vision: VisionConfig = VisionConfig()
    memory: None = None
    structured_output_enabled: Literal[False] = False
    structured_output_switch_on: Literal[False] = False


class LLMNode(Node[LLMNodeData]):
    node_type = BuiltinNodeTypes.LLM

    @classmethod
    @override
    def version(cls) -> str:
        return "1"

    def __init__(
        self,
        node_id: str,
        data: LLMNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        host: Host,
    ) -> None:
        super().__init__(node_id, data, init_params=init_params, runtime_state=runtime_state)
        self._host = host

    def _context(self) -> str:
        config = self.node_data.context
        if not config.enabled or not config.variable_selector:
            raise NodeInputError("Missing knowledge context")
        value = self.runtime_state.variable_pool.get(config.variable_selector)
        if isinstance(value, StringSegment):
            return value.value
        if not isinstance(value, ArraySegment):
            raise NodeInputError("Unsupported knowledge context")
        parts: list[str] = []
        for item in value.value:
            if isinstance(item, dict) and not item.get("files"):
                if item.get("summary"):
                    parts.append(item["summary"])
                item = item.get("content")
            if not isinstance(item, str):
                raise NodeInputError("Expected text knowledge result")
            parts.append(item)
        return "\n".join(parts)

    def _render(self, match: re.Match[str]) -> str:
        selector = match[1]
        if selector is None:
            return self._context()
        value = self.runtime_state.variable_pool.get(selector[1:-1].split("."))
        if not isinstance(value, (StringSegment, BooleanSegment, FloatSegment, IntegerSegment)):
            raise NodeInputError("Expected scalar prompt variable")
        return value.text

    def _stream(self, usage: LLMUsage) -> Generator[FilterPiece]:
        data = self.node_data
        model = data.model
        if data.vision.enabled or model.mode != "chat" or not data.prompt_template:
            raise NodeInputError("Only text chat is supported")
        messages = [{"role": p.role, "content": _PLACEHOLDER.sub(self._render, p.text)} for p in data.prompt_template]
        request = rt.InvokeModelRequest(
            node_id=self.id,
            run_id=self._host.run_id,
            identity=self._host.identity,
            workflow_tool_path=self._host.workflow_tool_path,
            model=rt.ModelRef(provider=model.provider, model=model.name, model_type="llm"),
            input_json=json.dumps(messages).encode(),
        )
        splitter = ThinkStreamFilter()
        stream = self._host.client.model.InvokeModelStream(request, timeout=HOST_EXECUTION_TIMEOUT_SECONDS)
        for chunk in self._host.track_stream(stream):
            if chunk.usage_json:
                stats = json.loads(chunk.usage_json)
                total = stats.get("total_tokens") if isinstance(stats, dict) else None
                if type(total) is not int or not 0 <= total < 2**63:
                    raise NodeInputError("Invalid model usage")
                usage.total_tokens = total
            if not chunk.delta_json and chunk.usage_json:
                continue
            delta = json.loads(chunk.delta_json)
            if not isinstance(delta, dict) or delta.keys() != {"text"} or not isinstance(delta["text"], str):
                raise NodeInputError("Expected text delta")
            yield from splitter.feed(delta["text"])
        yield from splitter.finalize()

    @override
    def _run(self) -> Generator[NodeEventPayload]:
        text: list[str] = []
        reasoning: list[str] = []
        usage = LLMUsage.empty_usage()
        error = None
        try:
            for piece in self._stream(usage):
                if piece.kind == "reasoning":
                    reasoning.append(piece.chunk)
                    yield StreamReasoningEvent(
                        selector=[self.id, "reasoning_content"], chunk=piece.chunk, is_final=False
                    )
                else:
                    text.append(piece.chunk)
                    yield StreamChunkEvent(selector=[self.id, "text"], chunk=piece.chunk, is_final=False)
            if not text and not reasoning:
                raise NodeInputError("Empty model response")
        except grpc.RpcError as exc:
            error = f"Model invocation failed: {exc.code().name}"
        except NodeInputError as exc:
            error = str(exc)
        except (json.JSONDecodeError, UnicodeDecodeError):
            error = "Invalid model response JSON"
        except Exception:  # noqa: BLE001 - Never expose arbitrary exception text to Graphon.
            error = "Model invocation failed"
        if error:
            yield StreamCompletedEvent(
                node_run_result=NodeRunResult(status=WorkflowNodeExecutionStatus.FAILED, error=error)
            )
            return

        if reasoning:
            yield StreamReasoningEvent(selector=[self.id, "reasoning_content"], chunk="", is_final=True)
        yield StreamChunkEvent(selector=[self.id, "text"], chunk="", is_final=True)
        yield StreamCompletedEvent(
            node_run_result=NodeRunResult(
                status=WorkflowNodeExecutionStatus.SUCCEEDED,
                outputs={"text": "".join(text), "reasoning_content": "".join(reasoning)},
                metadata={WorkflowNodeExecutionMetadataKey.TOTAL_TOKENS: usage.total_tokens},
                llm_usage=usage,
            )
        )
