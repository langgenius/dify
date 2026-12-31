"""Shared Graphon LLM & Memory adapters. Importing before fork must not initialize gRPC."""

from __future__ import annotations

import json
from collections.abc import Callable, Generator, Iterable, Mapping, Sequence
from decimal import Decimal
from typing import Any

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.model_runtime.entities.llm_entities import (
    LLMResult,
    LLMResultChunk,
    LLMResultChunkDelta,
    LLMResultChunkWithStructuredOutput,
    LLMResultWithStructuredOutput,
    LLMUsage,
)
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    PromptMessage,
    ToolPromptMessage,
    UserPromptMessage,
)
from graphon.model_runtime.entities.model_entities import AIModelEntity, ModelFeature
from graphon.model_runtime.memory import PromptMessageMemory


class HostStructuredOutputParseError(ValueError):
    """Raised when structured output JSON cannot be parsed from model response."""


def _serialize_message(
    message: PromptMessage, *, cache_control: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    content = message.content
    if isinstance(content, str):
        serialized: Any = content
    elif isinstance(content, list):
        serialized = [
            part.model_dump(mode="json") if hasattr(part, "model_dump") else dict(part)
            for part in content
        ]
    elif content is None:
        serialized = ""
    else:
        serialized = str(content)
    payload: dict[str, Any] = {
        "role": str(
            message.role.value if hasattr(message.role, "value") else message.role
        ),
        "content": serialized,
    }
    if message.name:
        payload["name"] = message.name
    if isinstance(message, AssistantPromptMessage):
        if message.tool_calls:
            payload["tool_calls"] = [
                tc.model_dump(mode="json") for tc in message.tool_calls
            ]
        if message.opaque_body is not None:
            payload["opaque_body"] = message.opaque_body
    elif isinstance(message, ToolPromptMessage):
        payload["tool_call_id"] = message.tool_call_id
    if cache_control is not None:
        payload["cache_control"] = dict(cache_control)
    return payload


def _parse_usage(raw: bytes) -> LLMUsage | None:
    if not raw:
        return None
    data = json.loads(raw)
    if not isinstance(data, dict):
        return None
    return LLMUsage(
        prompt_tokens=int(data.get("prompt_tokens", 0)),
        prompt_unit_price=Decimal(str(data.get("prompt_unit_price", "0"))),
        prompt_price_unit=Decimal(str(data.get("prompt_price_unit", "0"))),
        prompt_price=Decimal(str(data.get("prompt_price", "0"))),
        completion_tokens=int(data.get("completion_tokens", 0)),
        completion_unit_price=Decimal(str(data.get("completion_unit_price", "0"))),
        completion_price_unit=Decimal(str(data.get("completion_price_unit", "0"))),
        completion_price=Decimal(str(data.get("completion_price", "0"))),
        total_tokens=int(data.get("total_tokens", 0)),
        total_price=Decimal(str(data.get("total_price", "0"))),
        currency=str(data.get("currency", "USD")),
        latency=float(data.get("latency", 0.0)),
    )


def _extract_json_object(text: str) -> dict[str, Any]:
    stripped = text.strip()
    while stripped.startswith("<think>") and "</think>" in stripped:
        stripped = stripped.partition("</think>")[2].strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 3 and lines[-1].strip().startswith("```"):
            stripped = "\n".join(lines[1:-1]).strip()
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError as exc:
        raise HostStructuredOutputParseError(
            f"Invalid structured output JSON: {exc}"
        ) from exc
    if not isinstance(parsed, dict):
        raise HostStructuredOutputParseError("Structured output must be a JSON object")
    return parsed


class HostMemory(PromptMessageMemory):
    """Host-backed conversation memory using initial turns or LoadConversationHistory."""

    def __init__(
        self,
        *,
        conversation_id: str,
        initial_history: Sequence[rt.ChatMessage] = (),
        load_history: Callable[[rt.LoadHistoryRequest], rt.ConversationHistory]
        | None = None,
        token_counter: Callable[[Sequence[PromptMessage]], int] | None = None,
    ) -> None:
        self._conversation_id = conversation_id
        self._initial_history = tuple(initial_history)
        self._load_history = load_history
        self._token_counter = token_counter

    def get_history_prompt_messages(
        self,
        max_token_limit: int = 2000,
        message_limit: int | None = None,
    ) -> Sequence[PromptMessage]:
        turns = self._initial_history
        if not turns and self._load_history is not None and self._conversation_id:
            resp = self._load_history(
                rt.LoadHistoryRequest(
                    conversation_id=self._conversation_id,
                    limit=message_limit or 20,
                )
            )
            turns = tuple(resp.messages)
        if message_limit is not None and message_limit > 0:
            turns = turns[-message_limit:]
        messages: list[PromptMessage] = []
        for turn in turns:
            if turn.query:
                messages.append(UserPromptMessage(content=turn.query))
            if turn.answer:
                messages.append(AssistantPromptMessage(content=turn.answer))
        if max_token_limit <= 0 or self._token_counter is None or len(messages) <= 2:
            return messages
        if self._token_counter(messages) > max_token_limit:
            # Drop whole pairs, keeping the last pair even when it alone is over budget.
            lo, hi = 1, (len(messages) - 1) // 2
            while lo < hi:
                mid = (lo + hi) // 2
                if self._token_counter(messages[2 * mid :]) > max_token_limit:
                    lo = mid + 1
                else:
                    hi = mid
            messages = messages[2 * lo :]
        return messages


class HostChat:
    """Graphon LLM adapter backed by RuntimeHost ModelService RPCs."""

    def __init__(
        self,
        model: Any,
        node_id: str,
        invoke: Callable[[rt.InvokeModelRequest], Iterable[rt.ModelChunk]],
        *,
        count_tokens: Callable[[rt.CountTokensRequest], rt.CountTokensResponse]
        | None = None,
        features: Sequence[ModelFeature] = (
            ModelFeature.VISION,
            ModelFeature.DOCUMENT,
            ModelFeature.AUDIO,
            ModelFeature.VIDEO,
            ModelFeature.STRUCTURED_OUTPUT,
            ModelFeature.TOOL_CALL,
            ModelFeature.MULTI_TOOL_CALL,
        ),
    ) -> None:
        self.model_name = model.name
        self.mode = model.mode
        self.provider = model.provider
        params = dict(getattr(model, "completion_params", None) or {})
        self.stop: Sequence[str] | None = params.pop("stop", None)
        self.parameters: Mapping[str, Any] = params
        self.node_id = node_id
        self.invoke = invoke
        self._count_tokens = count_tokens
        self._features = list(features)

    def get_model_schema(self) -> AIModelEntity:
        return AIModelEntity.model_validate(
            {
                "model": self.model_name,
                "label": {"en_US": self.model_name},
                "model_type": "llm",
                "fetch_from": "predefined-model",
                "features": self._features,
                "model_properties": {"mode": self.mode, "context_size": 128000},
            }
        )

    def get_llm_num_tokens(self, prompt_messages: Sequence[PromptMessage]) -> int:
        messages = [_serialize_message(m) for m in prompt_messages]
        if self._count_tokens is not None:
            resp = self._count_tokens(
                rt.CountTokensRequest(
                    model=rt.ModelRef(
                        provider=self.provider, model=self.model_name, model_type="llm"
                    ),
                    input_json=json.dumps(messages, ensure_ascii=False).encode(),
                )
            )
            return int(resp.tokens)
        return max(
            1, sum(len(json.dumps(m, ensure_ascii=False)) for m in messages) // 4
        )

    def _build_request(
        self,
        prompt_messages: Sequence[PromptMessage],
        *,
        model_parameters: Mapping[str, Any] | None = None,
        tools: Sequence[Any] | None = None,
        stop: Sequence[str] | None = None,
        json_schema: Mapping[str, Any] | None = None,
        tool_choice: str | None = None,
        parallel_tool_calls: bool | None = None,
        prompt_cache_key: str | None = None,
        cache_breakpoint_indices: Sequence[int] | None = None,
    ) -> rt.InvokeModelRequest:
        breakpoint_set = set(cache_breakpoint_indices or ())
        messages = [
            _serialize_message(
                m,
                cache_control={"type": "ephemeral"} if idx in breakpoint_set else None,
            )
            for idx, m in enumerate(prompt_messages)
        ]
        extra: dict[str, Any] = {}
        if model_parameters:
            extra["model_parameters"] = dict(model_parameters)
        if stop:
            extra["stop"] = list(stop)
        if tools:
            extra["tools"] = [
                t.model_dump(mode="json") if hasattr(t, "model_dump") else dict(t)
                for t in tools
            ]
        if tool_choice is not None:
            extra["tool_choice"] = tool_choice
        if parallel_tool_calls is not None:
            extra["parallel_tool_calls"] = parallel_tool_calls
        if prompt_cache_key:
            extra["prompt_cache_key"] = prompt_cache_key
        if json_schema is not None:
            extra["json_schema"] = dict(json_schema)
        return rt.InvokeModelRequest(
            node_id=self.node_id,
            model=rt.ModelRef(
                provider=self.provider, model=self.model_name, model_type="llm"
            ),
            input_json=json.dumps(messages, ensure_ascii=False).encode(),
            parameters_json=json.dumps(extra, ensure_ascii=False).encode()
            if extra
            else b"",
        )

    def invoke_llm(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        model_parameters: Mapping[str, Any] | None = None,
        tools: Sequence[Any] | None = None,
        stop: Sequence[str] | None = None,
        stream: bool = True,
        tool_choice: str | None = None,
        parallel_tool_calls: bool | None = None,
        prompt_cache_key: str | None = None,
        cache_breakpoint_indices: Sequence[int] | None = None,
    ) -> LLMResult | Generator[LLMResultChunk, None, None]:
        """Invoke the host model adapter in streaming or non-streaming mode."""
        invocation = self._build_request(
            prompt_messages,
            model_parameters=model_parameters,
            tools=tools,
            stop=stop,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            prompt_cache_key=prompt_cache_key,
            cache_breakpoint_indices=cache_breakpoint_indices,
        )
        if not stream:
            parts: list[str] = []
            tool_calls: list[AssistantPromptMessage.ToolCall] = []
            opaque_body: Any = None
            usage = LLMUsage.empty_usage()
            for chunk in self.invoke(invocation):
                delta = json.loads(chunk.delta_json) if chunk.delta_json else {}
                if delta.get("text"):
                    parts.append(delta["text"])
                for raw_tc in delta.get("tool_calls") or ():
                    tool_calls.append(
                        AssistantPromptMessage.ToolCall.model_validate(raw_tc)
                    )
                if "opaque_body" in delta and delta["opaque_body"] is not None:
                    opaque_body = delta["opaque_body"]
                if parsed_usage := _parse_usage(chunk.usage_json):
                    usage = parsed_usage
            return LLMResult(
                model=self.model_name,
                prompt_messages=list(prompt_messages),
                message=AssistantPromptMessage(
                    content="".join(parts),
                    tool_calls=tool_calls,
                    opaque_body=opaque_body,
                ),
                usage=usage,
            )

        def _stream() -> Generator[LLMResultChunk, None, None]:
            for index, chunk in enumerate(self.invoke(invocation)):
                delta = json.loads(chunk.delta_json) if chunk.delta_json else {}
                tool_calls = [
                    AssistantPromptMessage.ToolCall.model_validate(raw_tc)
                    for raw_tc in (delta.get("tool_calls") or ())
                ]
                usage = _parse_usage(chunk.usage_json)
                yield LLMResultChunk(
                    model=self.model_name,
                    delta=LLMResultChunkDelta(
                        index=index,
                        message=AssistantPromptMessage(
                            content=delta.get("text", ""),
                            tool_calls=tool_calls,
                            opaque_body=delta.get("opaque_body"),
                        ),
                        usage=usage,
                    ),
                )

        return _stream()

    def invoke_llm_with_structured_output(
        self,
        *,
        prompt_messages: Sequence[PromptMessage],
        json_schema: Mapping[str, Any],
        model_parameters: Mapping[str, Any] | None = None,
        stop: Sequence[str] | None = None,
        stream: bool = True,
    ) -> (
        LLMResultWithStructuredOutput
        | Generator[LLMResultChunkWithStructuredOutput, None, None]
    ):
        invocation = self._build_request(
            prompt_messages,
            model_parameters=model_parameters,
            stop=stop,
            json_schema=json_schema,
        )
        if not stream:
            parts: list[str] = []
            usage = LLMUsage.empty_usage()
            for chunk in self.invoke(invocation):
                delta = json.loads(chunk.delta_json) if chunk.delta_json else {}
                if delta.get("text"):
                    parts.append(delta["text"])
                if parsed_usage := _parse_usage(chunk.usage_json):
                    usage = parsed_usage
            full_text = "".join(parts)
            return LLMResultWithStructuredOutput(
                model=self.model_name,
                prompt_messages=list(prompt_messages),
                message=AssistantPromptMessage(content=full_text),
                usage=usage,
                structured_output=_extract_json_object(full_text),
            )

        def _stream() -> Generator[LLMResultChunkWithStructuredOutput, None, None]:
            parts: list[str] = []
            last_usage: LLMUsage | None = None
            idx = 0
            for idx, chunk in enumerate(self.invoke(invocation)):
                delta = json.loads(chunk.delta_json) if chunk.delta_json else {}
                text = delta.get("text", "")
                if text:
                    parts.append(text)
                usage = _parse_usage(chunk.usage_json)
                if usage is not None:
                    last_usage = usage
                yield LLMResultChunkWithStructuredOutput(
                    model=self.model_name,
                    delta=LLMResultChunkDelta(
                        index=idx,
                        message=AssistantPromptMessage(content=text),
                        usage=usage,
                    ),
                )
            parsed = _extract_json_object("".join(parts))
            yield LLMResultChunkWithStructuredOutput(
                model=self.model_name,
                delta=LLMResultChunkDelta(
                    index=idx + 1,
                    message=AssistantPromptMessage(content=""),
                    usage=last_usage,
                ),
                structured_output=parsed,
            )

        return _stream()

    @staticmethod
    def is_structured_output_parse_error(error: Exception) -> bool:
        return isinstance(error, HostStructuredOutputParseError)
