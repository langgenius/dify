"""Bridge Dify API LLM invocations into Pydantic AI's model interface.

The agent calls Dify API's trusted LLM gateway rather than hosting provider SDK implementations.
This adapter maps Pydantic AI messages into the gateway's Graphon-compatible request and stream
response schema. Pydantic AI keeps token counts only, so the adapter separately accumulates Dify's complete
Graphon usage for the lifetime of one model instance. The Agent runner creates one adapter per run
and reads that accumulated usage after all model/tool rounds finish.
"""

from __future__ import annotations

import base64
import logging
import math
import re
import time
from collections.abc import AsyncGenerator, AsyncIterator, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import KW_ONLY, InitVar, dataclass, field
from datetime import datetime, timezone
from typing import cast
from uuid import uuid4

from opentelemetry.trace import Span, StatusCode, get_current_span

from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMUsage
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    AudioPromptMessageContent,
    DocumentPromptMessageContent,
    ImagePromptMessageContent,
    PromptMessage,
    PromptMessageContentUnionTypes,
    PromptMessageTool,
    SystemPromptMessage,
    TextPromptMessageContent,
    ToolPromptMessage,
    UserPromptMessage,
    VideoPromptMessageContent,
)
from graphon.model_runtime.model_providers.base.large_language_model import LLMResultAccumulator
from typing_extensions import assert_never, override

from pydantic_ai._parts_manager import ModelResponsePartsManager
from pydantic_ai.exceptions import ModelAPIError, ModelHTTPError, UnexpectedModelBehavior
from pydantic_ai.messages import (
    AudioUrl,
    BinaryContent,
    CachePoint,
    DocumentUrl,
    FilePart,
    FinishReason,
    ImageUrl,
    InstructionPart,
    ModelMessage,
    ModelRequest,
    ModelResponse,
    ModelResponsePart,
    ModelResponseStreamEvent,
    MultiModalContent,
    SystemPromptPart,
    TextContent,
    TextPart,
    ThinkingPart,
    ToolCallPart,
    ToolReturnPart,
    UploadedFile,
    UserContent,
    UserPromptPart,
    VideoUrl,
)
from pydantic_ai.models import Model, ModelRequestParameters, StreamedResponse, _sendable_request_parts
from pydantic_ai.profiles import ModelProfileSpec
from pydantic_ai.providers import Provider
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

from .provider import DifyLLMClient
from dify_agent.layers.read_media.history import collapse_read_media_content, is_read_media_content

_THINK_START = "<think>\n"
_THINK_END = "\n</think>"
_THINK_OPEN_TAG = "<think>"
_THINK_CLOSE_TAG = "</think>"
_THINK_TAG_PATTERN = re.compile(r"<think>(.*?)</think>", re.DOTALL)
_DETAIL_HIGH = "high"
# ToolCallPart.provider_details key holding the plugin's own id when the adapter renamed a call.
_PROVIDER_TOOL_CALL_ID_DETAIL = "dify_provider_tool_call_id"
logger = logging.getLogger(__name__)


@dataclass(slots=True)
class DifyLLMAdapterModel(Model[DifyLLMClient]):
    """Use Dify API's LLM transport and retain complete usage for one Agent run.

    A model instance belongs to one runner invocation. Pydantic AI may call it repeatedly while
    resolving tools or retrying structured output; those sequential requests are accumulated so
    the terminal event reflects every billed model round.
    """

    model: str
    dify_provider: Provider[DifyLLMClient]
    _: KW_ONLY
    model_provider: str
    model_profile: InitVar[ModelProfileSpec | None] = None
    model_settings: InitVar[ModelSettings | None] = None
    _tool_round_messages: dict[str, AssistantPromptMessage] = field(default_factory=dict, init=False, repr=False)
    _accumulated_usage: LLMUsage | None = field(default=None, init=False, repr=False)

    def __post_init__(
        self,
        model_profile: ModelProfileSpec | None,
        model_settings: ModelSettings | None,
    ) -> None:
        Model.__init__(
            self,
            settings=model_settings,
            profile=model_profile or self.dify_provider.model_profile(self.model),
        )

    @property
    @override
    def provider(self) -> Provider[DifyLLMClient]:
        return self.dify_provider

    @property
    @override
    def model_name(self) -> str:
        return self.model

    @property
    @override
    def system(self) -> str:
        return self.dify_provider.name

    @property
    def accumulated_usage(self) -> LLMUsage | None:
        """Return complete Dify usage reported by the gateway across this run's requests.

        Includes usage received before cancellation, failure, or early exit.
        """
        return self._accumulated_usage

    @override
    async def request(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        async with self._open_streamed_response(
            messages,
            model_settings,
            model_request_parameters,
            stream=False,
        ) as response:
            async for _event in response:
                pass
            return response.get()

    @asynccontextmanager
    @override
    async def request_stream(
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        run_context: object | None = None,
    ) -> AsyncGenerator[StreamedResponse, None]:
        del run_context
        async with self._open_streamed_response(
            messages,
            model_settings,
            model_request_parameters,
            stream=True,
        ) as response:
            yield response

    def _record_usage(self, usage: LLMUsage | None) -> None:
        """Add one request's gateway-reported complete Dify usage to this run's total.

        Includes usage received before cancellation, failure, or early exit; missing usage is a no-op.
        """
        if usage is None:
            return
        if self._accumulated_usage is None:
            self._accumulated_usage = usage.model_copy(deep=True)
            return
        self._accumulated_usage = self._accumulated_usage.plus(usage)

    @asynccontextmanager
    async def _open_streamed_response(
        self,
        messages: Sequence[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
        *,
        stream: bool,
    ) -> AsyncGenerator[DifyStreamedResponse, None]:
        """Own chunk cleanup and usage accounting for one request scope.

        Close chunks here: ``StreamedResponse.close_stream()`` is a concurrent cancellation
        hook that may run during ``__anext__()``, when generator ``aclose()`` is unsafe.
        Preserve primary failures, attaching secondary cleanup Exceptions with ``add_note``.
        Record gateway-reported complete Dify usage once before awaiting cleanup, retaining
        usage received before cancellation, failure, or early exit even if cleanup fails or is cancelled.
        Marked read_media attachments are retried as text once only when a
        request-content error occurs before the first gateway chunk. Mutate the
        shared prompt parts so later requests cannot replay rejected content.
        """
        prepared_settings, prepared_params = self.prepare_request(model_settings, model_request_parameters)
        instruction_parts = self._get_instruction_parts(messages, prepared_params) or []

        def open_chunks() -> AsyncGenerator[LLMResultChunk, None]:
            return self.dify_provider.client.iter_llm_result_chunks(
                provider=self.model_provider,
                model=self.model_name,
                prompt_messages=_map_messages_to_prompt_messages(
                    messages, instruction_parts, self._tool_round_messages
                ),
                model_parameters=_map_model_settings_to_parameters(prepared_settings),
                tools=_map_tool_definitions_to_prompt_tools(prepared_params),
                stop=_get_stop_sequences(prepared_settings),
                stream=stream,
                timeout=prepared_settings.get("timeout") if prepared_settings else None,
                extra_headers=prepared_settings.get("extra_headers") if prepared_settings else None,
            )

        started_at = time.perf_counter()
        chunks = open_chunks()
        response: DifyStreamedResponse | None = None
        prefetched_usage: LLMUsage | None = None
        primary_error: BaseException | None = None
        try:
            response_chunks: AsyncIterator[LLMResultChunk] = chunks
            if _has_read_media_content(messages):
                try:
                    first = await anext(chunks, None)
                except ModelAPIError as exc:
                    if not _is_media_request_rejection(exc):
                        raise
                    await chunks.aclose()
                    collapse_read_media_content(messages, rejection_reason=str(exc)[:1000])
                    chunks = open_chunks()
                    # The retry has no catch: failures propagate and are never
                    # retried again, including failures of the text request.
                    first = await anext(chunks, None)
                response_chunks = _prepend_chunk(first, chunks)
                prefetched_usage = first.delta.usage if first is not None else None
            response = DifyStreamedResponse(
                model_request_parameters=prepared_params,
                chunks=response_chunks,
                response_model_name=self.model_name,
                provider_name_value=self.system,
                tool_round_messages=self._tool_round_messages,
                _reserved_tool_call_ids=_history_tool_call_ids(messages),
            )
            response._request_started_at = started_at
            yield response
        except BaseException as exc:
            primary_error = exc
            raise
        finally:
            # A caller can close immediately after __aenter__, before the
            # response consumes the chunk we already received from the gateway.
            usage = response.dify_usage if response is not None else None
            self._record_usage(usage if usage is not None else prefetched_usage)
            try:
                await chunks.aclose()
            except Exception as close_error:
                if primary_error is None:
                    raise
                primary_error.add_note(f"Closing the Dify LLM stream also failed: {close_error!r}")


def _has_read_media_content(messages: Sequence[ModelMessage]) -> bool:
    return any(
        is_read_media_content(item)
        for message in messages
        if isinstance(message, ModelRequest)
        for part in message.parts
        if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
        for item in part.content
    )


def _is_media_request_rejection(error: ModelAPIError) -> bool:
    """Identify content rejections before the first chunk without changing errors.

    HTTP status and structured gateway error types take precedence. Wrapped
    upstream failures and explicit model-state errors never become media
    retries; ordinary words in filenames are not failure classifications.
    """
    retryable_status_codes = {400, 413, 415, 422}
    if isinstance(error, ModelHTTPError):
        if error.status_code not in retryable_status_codes:
            return False
        if isinstance(error.body, Mapping) and "error_type" in error.body:
            gateway_error_type = error.body["error_type"]
            if not isinstance(gateway_error_type, str) or gateway_error_type not in {
                "InvokeBadRequestError",
                "PluginDaemonBadRequestError",
            }:
                return False

    text = str(error.body if isinstance(error, ModelHTTPError) else error).lower()
    # Non-HTTP SSE errors preserve "ErrorType: message". Match failure names
    # only in that prefix, never against a filename in the message body.
    error_type = re.match(r"^([\w.]+error):", text)
    if error_type is not None and any(
        token in error_type[1]
        for token in (
            "authoriz",
            "authenticat",
            "credential",
            "permission",
            "quota",
            "ratelimit",
            "notfound",
            "notexist",
            "uniqueidentifier",
            "tokennotinit",
            "currentlynotsupport",
            "timeout",
            "connection",
            "unavailable",
            "internalserver",
        )
    ):
        return False

    # Both HTTP 400 bodies and generic SSE errors can wrap an upstream status.
    # Inspect every explicit status, including SDK "Error code: 503" messages;
    # dimensions such as "512 pixels" carry no status context.
    statuses = re.findall(
        r"\b(?:http(?:/\d(?:\.\d)?)?(?:\s+(?:error|status)(?:\s+code)?)?"
        r"|status(?:[_ ]code)?|error[_ ]code)['\"]?\s*[:=]?\s*([1-5]\d\d)\b",
        text,
    )
    if any(int(status) not in retryable_status_codes for status in statuses):
        return False
    if re.search(
        r"['\"](?:type|code)['\"]\s*:\s*['\"](?:server_error|invalid_api_key|insufficient_quota"
        r"|rate_limit(?:_error|_exceeded)?|authentication_error|permission_denied|model_not_found|plugin_not_found)['\"]",
        text,
    ):
        return False
    # prepare() maps non-media ValueErrors to HTTP 400 too. These complete
    # state/failure phrases remain exclusions when no error type is available.
    if any(
        phrase in text
        for phrase in (
            "credentials is not initialized",
            "credentials are not initialized",
            "provider token not init",
            "model is not configured",
            "model quota has been exceeded",
            "no permission to use this model",
            "model is disabled",
            "model currently not support",
            "invalid api key",
            "incorrect api key",
            "invalid credentials",
            "authentication failed",
            "authorization failed",
            "insufficient quota",
            "quota exhausted",
            "rate limit",
            "connection failed",
            "connection refused",
            "connection reset",
            "timed out",
            "service unavailable",
            "server unavailable",
            "internal server error",
            "model not found",
            "model does not exist",
            "plugin not found",
            "plugin does not exist",
        )
    ):
        return False
    return isinstance(error, ModelHTTPError) or any(
        token in text
        for token in (
            "badrequest",
            "bad request",
            "invalid",
            "unsupported",
            "parameter",
            "payload",
            "multimodal",
            "image",
            "audio",
            "video",
            "document",
            "media",
            "format",
            "too large",
            "context length",
        )
    )


async def _prepend_chunk(
    first: LLMResultChunk | None, chunks: AsyncIterator[LLMResultChunk]
) -> AsyncIterator[LLMResultChunk]:
    if first is not None:
        yield first
    async for chunk in chunks:
        yield chunk


@dataclass
class DifyStreamedResponse(StreamedResponse):
    """Map one Dify gateway stream into Pydantic AI events, usage, and unique tool-call IDs.

    Some providers repeat cumulative usage across stream chunks, so ``_dify_usage`` retains the
    latest payload for the owning model to count once. ``_reserved_tool_call_ids`` (seeded from
    prior ``ModelResponse`` messages in the conversation) and ``_assigned_tool_call_ids`` are
    mutated by ``_allocate_chunk_tool_call_ids`` while iterating chunks so internal
    ``tool_call_id`` values stay unique across parallel calls and multi-turn history.
    """

    chunks: AsyncIterator[LLMResultChunk]
    response_model_name: str
    provider_name_value: str
    tool_round_messages: dict[str, AssistantPromptMessage] = field(repr=False)
    _reserved_tool_call_ids: set[str] = field(default_factory=set, repr=False)
    _assigned_tool_call_ids: dict[tuple[str, int], tuple[str, str | None]] = field(
        default_factory=dict,
        init=False,
        repr=False,
    )
    _latest_tool_call_ids: tuple[str, str | None] | None = field(default=None, init=False, repr=False)
    _timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    _embedded_thinking_parser: "_EmbeddedThinkingParser" = field(default_factory=lambda: _EmbeddedThinkingParser())
    _dify_usage: LLMUsage | None = field(default=None, init=False, repr=False)
    # Pydantic AI opens its actual chat span before calling the wrapped model.
    # Capture that span here; HTTP transport spans may be current while iterating.
    _model_span: Span = field(default_factory=get_current_span, init=False, repr=False)
    _request_started_at: float = field(default_factory=time.perf_counter, init=False, repr=False)
    _first_content_seconds: float | None = field(default=None, init=False, repr=False)
    _usage_ttft_seconds: float | None = field(default=None, init=False, repr=False)

    @override
    async def _get_event_iterator(self) -> AsyncIterator[ModelResponseStreamEvent]:
        try:
            async for event in self._iterate_gateway_events():
                yield event
        except BaseException as error:
            # Some instrumentation versions end the chat span without marking
            # errors raised while consuming an asynchronous response. Keep the
            # actual model call consistent with the failed Agent envelope.
            try:
                if self._model_span.is_recording():
                    self._model_span.set_status(StatusCode.ERROR, "Model request did not complete")
                    self._model_span.set_attribute("error.type", type(error).__name__)
            except Exception:
                logger.debug("Unable to record model trace failure")
            raise

    async def _iterate_gateway_events(self) -> AsyncIterator[ModelResponseStreamEvent]:
        chunk_sequence = 0
        result = LLMResultAccumulator()
        async for chunk in self.chunks:
            # Graphon may assign a missing tool ID. The gateway ID allocator owns the IDs used by the agent.
            result.consume(chunk.model_copy(deep=True) if chunk.delta.message.tool_calls else chunk)
            self._observe_trace_usage(chunk)
            if chunk.delta.usage is not None:
                self._dify_usage = chunk.delta.usage
                self._usage: RequestUsage = _map_usage(chunk.delta.usage)
            if (finish_reason := _normalize_finish_reason(chunk.delta.finish_reason)) is not None:
                self.finish_reason = finish_reason

            tool_call_ids = self._allocate_chunk_tool_call_ids(
                chunk.delta.message.tool_calls,
                chunk_sequence,
            )
            for event in _chunk_to_stream_events(
                self._parts_manager,
                chunk,
                self.provider_name_value,
                self._embedded_thinking_parser,
                tool_call_ids,
            ):
                yield event
            chunk_sequence += 1

        for event in self._embedded_thinking_parser.flush(self._parts_manager, self.provider_name_value):
            yield event

        parts = self._parts_manager.get_parts()
        if any(isinstance(part, ToolCallPart) for part in parts) and (
            result.opaque_body is not None
            or any(block.opaque_body is not None for block in result.content_list)
            or any(isinstance(part, ThinkingPart) for part in parts)
        ):
            # Only a lookup key enters agent history. The signed payload belongs to this run's adapter.
            replay_key = uuid4().hex
            self.tool_round_messages[replay_key] = result.to_result(model=self.model_name, prompt_messages=[]).message
            self.provider_details = {**(self.provider_details or {}), "dify_tool_round": replay_key}

    def _allocate_chunk_tool_call_ids(
        self,
        tool_calls: Sequence[AssistantPromptMessage.ToolCall],
        chunk_sequence: int,
    ) -> list[tuple[str, str | None]]:
        """Allocate ``(tool_call_id, renamed_provider_id)`` for one gateway chunk's tool calls.

        Internal ``tool_call_id`` values must be unique both within a single response (Pydantic AI
        overwrites matching ``vendor_part_id`` slots and rejects duplicate ``tool_call_id`` values)
        and across conversation turns (``ClearToolResults`` compaction blanks every ``ToolReturnPart``
        matching a cleared ``tool_call_id``, which would erase recent results inside ``keep_pairs`` if
        later turns reused an earlier id). ``_reserved_tool_call_ids`` starts with all non-empty
        ``ToolCallPart.tool_call_id`` values from prior ``ModelResponse`` history and grows with every
        id allocated in this response.

        ``_assigned_tool_call_ids`` keys slots by ``(provider_id, 1-based occurrence in chunk)``:
        - Unclaimed raw plugin ids in the current chunk whose first slot is still free are reserved up
          front so synthetic ``-<n>`` suffixes or ``None``-id fallbacks cannot collide with an explicit
          id later in the same chunk.
        - Re-visiting an already assigned ``(provider_id, occurrence)`` reuses its exact
          ``(tool_call_id, renamed_provider_id)`` pair so ``ModelResponsePartsManager.handle_tool_call_part``
          replaces the snapshot in place, matching Dify gateway plugins that emit full or cumulative
          argument snapshots rather than deltas. Separate single-item chunks repeating the same
          non-empty plugin id map to ``(provider_id, 1)`` and update that call in place rather than
          guessing parallel boundaries from partial JSON arguments.
        - Named calls with missing, blank, or ``"null"``/``"none"`` plugin ids allocate
          ``chunk-{chunk_sequence}-tool-{index}`` (with ``-<n>`` suffix on collision).
          Unnamed fragments without an id reuse the latest created call, including across text chunks.
        """
        if not tool_calls:
            return []

        provider_ids = [_normalize_tool_call_id(tool_call.id) for tool_call in tool_calls]
        claimable_raw_ids = {
            provider_id
            for provider_id in provider_ids
            if provider_id is not None
            and (provider_id, 1) not in self._assigned_tool_call_ids
            and provider_id not in self._reserved_tool_call_ids
        }
        self._reserved_tool_call_ids.update(claimable_raw_ids)

        occurrences: dict[str, int] = {}
        allocated: list[tuple[str, str | None]] = []
        for index, provider_id in enumerate(provider_ids):
            if provider_id is None:
                if not tool_calls[index].function.name and self._latest_tool_call_ids is not None:
                    allocated.append(self._latest_tool_call_ids)
                else:
                    base = f"chunk-{chunk_sequence}-tool-{index}"
                    tool_call_id = _next_available_id(
                        base,
                        self._reserved_tool_call_ids,
                        start_suffix=2,
                        keep_base=True,
                    )
                    self._reserved_tool_call_ids.add(tool_call_id)
                    self._latest_tool_call_ids = (tool_call_id, None)
                    allocated.append(self._latest_tool_call_ids)
                continue

            occurrence = occurrences.get(provider_id, 0) + 1
            occurrences[provider_id] = occurrence
            slot = (provider_id, occurrence)
            existing = self._assigned_tool_call_ids.get(slot)
            if existing is not None:
                allocated.append(existing)
                continue

            if occurrence == 1 and provider_id in claimable_raw_ids:
                assignment: tuple[str, str | None] = (provider_id, None)
            else:
                tool_call_id = _next_available_id(
                    provider_id,
                    self._reserved_tool_call_ids,
                    start_suffix=max(occurrence, 2),
                    keep_base=False,
                )
                self._reserved_tool_call_ids.add(tool_call_id)
                assignment = (tool_call_id, provider_id)

            self._assigned_tool_call_ids[slot] = assignment
            self._latest_tool_call_ids = assignment
            allocated.append(assignment)

        return allocated

    def _observe_trace_usage(self, chunk: LLMResultChunk) -> None:
        """Attach gateway accounting to the real model span, without inventing usage.

        Dify's usage TTFT is in seconds. If absent, measure from gateway request
        issue to the first content/tool-call chunk, excluding empty usage chunks.
        Price is the gateway's billed decimal amount in its accompanying currency.
        Graphon's current LLMUsage has no cache counters, so none are synthesized.
        """
        try:
            if not self._model_span.is_recording():
                return
            if self._first_content_seconds is None and (chunk.delta.message.content or chunk.delta.message.tool_calls):
                self._first_content_seconds = time.perf_counter() - self._request_started_at
            usage = chunk.delta.usage
            attributes: dict[str, str | int | float] = {}
            ttft = self._first_content_seconds
            source = "gateway_first_content"
            if usage is not None:
                attributes.update(
                    {
                        "gen_ai.usage.input_tokens": usage.prompt_tokens,
                        "gen_ai.usage.output_tokens": usage.completion_tokens,
                        "gen_ai.usage.total_tokens": usage.total_tokens,
                    }
                )
                if usage.total_price.is_finite() and usage.total_price >= 0 and usage.currency:
                    attributes["dify.llm.total_price"] = str(usage.total_price)
                    attributes["dify.llm.currency"] = usage.currency
                if (
                    usage.time_to_first_token is not None
                    and math.isfinite(usage.time_to_first_token)
                    and usage.time_to_first_token >= 0
                ):
                    self._usage_ttft_seconds = usage.time_to_first_token
            if self._usage_ttft_seconds is not None:
                ttft = self._usage_ttft_seconds
                source = "gateway_usage"
            if ttft is not None and math.isfinite(ttft) and ttft >= 0:
                attributes["gen_ai.response.time_to_first_token"] = ttft
                attributes["dify.llm.time_to_first_token_unit"] = "s"
                attributes["dify.llm.time_to_first_token_source"] = source
            self._model_span.set_attributes(attributes)
        except Exception:
            # Observability must never change a successful/failed model outcome.
            logger.warning("Failed to annotate Dify LLM accounting span", exc_info=True)

    @property
    def dify_usage(self) -> LLMUsage | None:
        """Return Dify's complete usage for this model request."""
        return self._dify_usage

    @property
    @override
    def model_name(self) -> str:
        return self.response_model_name

    @property
    @override
    def provider_name(self) -> str:
        return self.provider_name_value

    @property
    @override
    def provider_url(self) -> None:
        return None

    @property
    @override
    def timestamp(self) -> datetime:
        return self._timestamp


def _history_tool_call_ids(messages: Sequence[ModelMessage]) -> set[str]:
    """Collect non-empty internal ``tool_call_id`` values already used in ``messages``."""
    return {
        part.tool_call_id
        for message in messages
        if isinstance(message, ModelResponse)
        for part in message.tool_calls
        if part.tool_call_id
    }


def _next_available_id(
    base: str,
    reserved_ids: set[str],
    *,
    start_suffix: int,
    keep_base: bool,
) -> str:
    if keep_base and base not in reserved_ids:
        return base
    suffix = start_suffix
    candidate = f"{base}-{suffix}"
    while candidate in reserved_ids:
        suffix += 1
        candidate = f"{base}-{suffix}"
    return candidate


def _map_messages_to_prompt_messages(
    messages: Sequence[ModelMessage],
    instruction_parts: Sequence[InstructionPart],
    tool_round_messages: Mapping[str, AssistantPromptMessage],
) -> list[PromptMessage]:
    prompt_messages: list[PromptMessage] = []
    # Internal tool_call_ids are unique across turns, while each ModelResponse carries the
    # original plugin ids for calls renamed in that turn. Refresh per response so following
    # ToolReturnPart and RetryPromptPart messages restore the plugin id expected by that turn.
    provider_tool_call_ids: dict[str, str] = {}

    for message in messages:
        if isinstance(message, ModelRequest):
            prompt_messages.extend(_map_model_request_to_prompt_messages(message, provider_tool_call_ids))
        elif isinstance(message, ModelResponse):
            provider_tool_call_ids = _response_provider_tool_call_ids(message)
            replay_key = (message.provider_details or {}).get("dify_tool_round")
            original = tool_round_messages.get(replay_key) if isinstance(replay_key, str) else None
            assistant_message = _map_model_response_to_prompt_message(message, original)
            if assistant_message is not None:
                prompt_messages.append(assistant_message)
        else:
            assert_never(message)

    instruction_messages = [
        SystemPromptMessage(content=part.content) for part in instruction_parts if part.content.strip()
    ]
    prompt_messages = _order_system_messages_first(prompt_messages, instruction_messages)

    return prompt_messages


def _order_system_messages_first(
    prompt_messages: Sequence[PromptMessage],
    instruction_messages: Sequence[SystemPromptMessage],
) -> list[PromptMessage]:
    """Merge all system content into a single leading system message.

    Some providers (e.g. vLLM serving Qwen3.5/3.6 chat templates) reject any
    system message that is not exactly the first message, so sorting alone is
    not enough: multiple system messages must be merged into one.
    """
    system_contents: list[str] = []
    non_system_messages: list[PromptMessage] = []
    for message in prompt_messages:
        if isinstance(message, SystemPromptMessage):
            text = message.get_text_content()
            if text.strip():
                system_contents.append(text)
        else:
            non_system_messages.append(message)
    for instruction in instruction_messages:
        text = instruction.get_text_content()
        if text.strip():
            system_contents.append(text)

    if not system_contents:
        return non_system_messages
    return [SystemPromptMessage(content="\n\n".join(system_contents)), *non_system_messages]


def _response_provider_tool_call_ids(message: ModelResponse) -> dict[str, str]:
    """Map internal tool call ids renamed in ``message`` back to their plugin ids."""
    return {
        part.tool_call_id: provider_id
        for part in message.tool_calls
        if part.tool_call_id and (provider_id := _provider_tool_call_id(part)) is not None
    }


def _provider_tool_call_id(part: ToolCallPart) -> str | None:
    """Return the plugin's original tool call id when inbound allocation renamed ``part``."""
    details = part.provider_details
    if details is None:
        return None
    provider_id = details.get(_PROVIDER_TOOL_CALL_ID_DETAIL)
    return provider_id if isinstance(provider_id, str) and provider_id else None


def _map_model_request_to_prompt_messages(
    message: ModelRequest,
    provider_tool_call_ids: Mapping[str, str],
) -> list[PromptMessage]:
    prompt_messages: list[PromptMessage] = []

    for part in _sendable_request_parts(message.parts):
        if isinstance(part, SystemPromptPart):
            if part.content.strip():
                prompt_messages.append(SystemPromptMessage(content=part.content))
        elif isinstance(part, UserPromptPart):
            prompt_messages.append(UserPromptMessage(content=_map_user_prompt_content(part.content)))
        elif isinstance(part, ToolReturnPart):
            prompt_messages.append(
                _map_tool_return_part_to_prompt_message(
                    part,
                    tool_call_id=provider_tool_call_ids.get(part.tool_call_id, part.tool_call_id),
                )
            )
        else:
            raise UnexpectedModelBehavior(f"Unsupported request part for daemon adapter: {type(part).__name__}")

    return prompt_messages


def _map_tool_return_part_to_prompt_message(part: ToolReturnPart, *, tool_call_id: str) -> ToolPromptMessage:
    items = part.content_items(mode="str")
    if len(items) == 1 and isinstance(items[0], str):
        content: str | list[PromptMessageContentUnionTypes] | None = items[0]
    else:
        content_items: list[PromptMessageContentUnionTypes] = []
        for item in items:
            if isinstance(item, str):
                content_items.append(TextPromptMessageContent(data=item))
            elif isinstance(item, CachePoint):
                continue
            elif _is_multi_modal_content(item):
                content_items.append(_map_multi_modal_user_content(item))
            else:
                raise UnexpectedModelBehavior(f"Unsupported daemon tool message content: {type(item).__name__}")
        content = content_items or None

    return ToolPromptMessage(content=content, tool_call_id=tool_call_id, name=part.tool_name)


def _map_model_response_to_prompt_message(
    message: ModelResponse,
    original: AssistantPromptMessage | None,
) -> AssistantPromptMessage | None:
    """Map prior assistant output into daemon prompt history.

    The plugin daemon requires ``PromptMessage.content`` to be present even when
    an assistant turn contains only tool calls. Tool-call-only assistant history
    therefore uses the empty string instead of ``null`` so the second request in
    a tool round trip remains schema-compatible.
    """
    content_parts: list[PromptMessageContentUnionTypes] = []
    tool_calls: list[AssistantPromptMessage.ToolCall] = []

    for index, part in enumerate(message.parts):
        if isinstance(part, TextPart):
            if part.content:
                content_parts.append(TextPromptMessageContent(data=part.content))
        elif isinstance(part, ThinkingPart):
            if part.content:
                content_parts.append(TextPromptMessageContent(data=f"{_THINK_START}{part.content}{_THINK_END}"))
        elif isinstance(part, FilePart):
            content_parts.append(_map_binary_content_to_prompt_content(part.content))
        elif isinstance(part, ToolCallPart):
            tool_calls.append(
                AssistantPromptMessage.ToolCall(
                    id=_provider_tool_call_id(part) or part.tool_call_id or f"tool-call-{index}-{part.tool_name}",
                    type="function",
                    function=AssistantPromptMessage.ToolCall.ToolCallFunction(
                        name=part.tool_name,
                        arguments=part.args_as_json_str(),
                    ),
                )
            )
        else:
            raise UnexpectedModelBehavior(f"Unsupported response part for daemon adapter: {type(part).__name__}")

    if original is not None:
        return original.model_copy(update={"content": original.content or "", "tool_calls": tool_calls})

    content = _normalize_prompt_content(content_parts)
    if content is None and not tool_calls:
        return None
    if content is None:
        content = ""

    return AssistantPromptMessage(content=content, tool_calls=tool_calls)


def _map_user_prompt_content(
    content: str | Sequence[UserContent],
) -> str | list[PromptMessageContentUnionTypes] | None:
    if isinstance(content, str):
        return content

    prompt_content: list[PromptMessageContentUnionTypes] = []
    for item in content:
        if isinstance(item, CachePoint):
            continue
        if isinstance(item, str):
            prompt_content.append(TextPromptMessageContent(data=item))
        elif isinstance(item, TextContent):
            prompt_content.append(TextPromptMessageContent(data=item.content))
        elif _is_multi_modal_content(item):
            prompt_content.append(_map_multi_modal_user_content(item))
        else:
            raise UnexpectedModelBehavior(f"Unsupported user prompt content: {type(item).__name__}")
    return _normalize_prompt_content(prompt_content)


def _is_multi_modal_content(item: object) -> bool:
    return isinstance(
        item,
        ImageUrl | AudioUrl | DocumentUrl | VideoUrl | BinaryContent | UploadedFile,
    )


def _map_multi_modal_user_content(
    item: MultiModalContent,
) -> PromptMessageContentUnionTypes:
    if isinstance(item, ImageUrl):
        detail = (
            ImagePromptMessageContent.DETAIL.HIGH
            if _get_detail(item) == _DETAIL_HIGH
            else ImagePromptMessageContent.DETAIL.LOW
        )
        return ImagePromptMessageContent(
            url=item.url,
            mime_type=item.media_type,
            format=item.format,
            filename=f"{item.identifier}.{item.format}",
            detail=detail,
        )
    if isinstance(item, AudioUrl):
        return AudioPromptMessageContent(
            url=item.url,
            mime_type=item.media_type,
            format=item.format,
            filename=f"{item.identifier}.{item.format}",
        )
    if isinstance(item, VideoUrl):
        return VideoPromptMessageContent(
            url=item.url,
            mime_type=item.media_type,
            format=item.format,
            filename=f"{item.identifier}.{item.format}",
        )
    if isinstance(item, DocumentUrl):
        return DocumentPromptMessageContent(
            url=item.url,
            mime_type=item.media_type,
            format=item.format,
            filename=f"{item.identifier}.{item.format}",
        )
    if isinstance(item, BinaryContent):
        return _map_binary_content_to_prompt_content(item)
    if isinstance(item, UploadedFile):
        raise UnexpectedModelBehavior("UploadedFile content is not supported by the daemon adapter")
    assert_never(item)


def _map_binary_content_to_prompt_content(
    item: BinaryContent,
) -> PromptMessageContentUnionTypes:
    filename = f"{item.identifier}.{item.format}"
    if item.is_image:
        detail = (
            ImagePromptMessageContent.DETAIL.HIGH
            if _get_detail(item) == _DETAIL_HIGH
            else ImagePromptMessageContent.DETAIL.LOW
        )
        return ImagePromptMessageContent(
            base64_data=item.base64,
            mime_type=item.media_type,
            format=item.format,
            filename=filename,
            detail=detail,
        )
    if item.is_audio:
        return AudioPromptMessageContent(
            base64_data=item.base64,
            mime_type=item.media_type,
            format=item.format,
            filename=filename,
        )
    if item.is_video:
        return VideoPromptMessageContent(
            base64_data=item.base64,
            mime_type=item.media_type,
            format=item.format,
            filename=filename,
        )
    if item.is_document:
        return DocumentPromptMessageContent(
            base64_data=item.base64,
            mime_type=item.media_type,
            format=item.format,
            filename=filename,
        )
    raise UnexpectedModelBehavior(f"Unsupported binary media type for daemon adapter: {item.media_type}")


def _normalize_prompt_content(
    content: list[PromptMessageContentUnionTypes],
) -> str | list[PromptMessageContentUnionTypes] | None:
    """Collapse text-only daemon message content to the string form.

    The daemon protocol supports content-part lists for multimodal messages, but
    text-only history is safer as plain text because provider plugins commonly
    JSON-encode text payloads without Graphon model encoders.
    """
    if not content:
        return None
    if all(isinstance(item, TextPromptMessageContent) for item in content):
        return "".join(item.data for item in content)
    return content


def _map_tool_definitions_to_prompt_tools(
    model_request_parameters: ModelRequestParameters,
) -> list[PromptMessageTool] | None:
    tool_definitions = [
        *model_request_parameters.function_tools,
        *model_request_parameters.output_tools,
    ]
    if not tool_definitions:
        return None

    return [
        PromptMessageTool(
            name=tool_definition.name,
            # Some providers (e.g. Bedrock's Converse API) reject an empty toolSpec description.
            description=tool_definition.description or tool_definition.name,
            parameters=cast(dict[str, object], tool_definition.parameters_json_schema),
        )
        for tool_definition in tool_definitions
    ]


def _map_model_settings_to_parameters(model_settings: ModelSettings | None) -> dict[str, object]:
    if not model_settings:
        return {}

    parameters: dict[str, object] = {
        key: value
        for key, value in model_settings.items()
        if value is not None and key not in {"extra_body", "stop_sequences", "timeout", "extra_headers"}
    }

    extra_body = model_settings.get("extra_body")
    if isinstance(extra_body, Mapping):
        parameters.update(cast(Mapping[str, object], extra_body))

    return parameters


def _get_stop_sequences(model_settings: ModelSettings | None) -> list[str] | None:
    if not model_settings:
        return None
    return list(model_settings.get("stop_sequences") or []) or None


def _map_usage(usage: LLMUsage) -> RequestUsage:
    return RequestUsage(input_tokens=usage.prompt_tokens, output_tokens=usage.completion_tokens)


# Dify model plugins forward raw provider stop reasons (e.g. Anthropic, Gemini, Bedrock)
# through the LLM gateway, so normalize them to Pydantic AI's FinishReason literals here
# at the adapter boundary without changing plugin or gateway contracts.
_FINISH_REASON_MAP: dict[str, FinishReason] = {
    # stop
    "stop": "stop",
    "end_turn": "stop",
    "stop_sequence": "stop",
    "compaction": "stop",
    "completed": "stop",
    "complete": "stop",
    "eos_token": "stop",
    # length
    "length": "length",
    "max_tokens": "length",
    "max_output_tokens": "length",
    "model_context_window_exceeded": "length",
    "model_length": "length",
    "continuation": "length",
    # tool_call
    "tool_call": "tool_call",
    "tool_calls": "tool_call",
    "function_call": "tool_call",
    "function_calls": "tool_call",
    "tool_use": "tool_call",
    # content_filter
    "content_filter": "content_filter",
    "refusal": "content_filter",
    "content_filtered": "content_filter",
    "guardrail_intervened": "content_filter",
    "safety": "content_filter",
    "recitation": "content_filter",
    "blocklist": "content_filter",
    "prohibited_content": "content_filter",
    "spii": "content_filter",
    "image_safety": "content_filter",
    "image_prohibited_content": "content_filter",
    "image_recitation": "content_filter",
    "model_armor": "content_filter",
    "sensitive": "content_filter",
}


def _normalize_finish_reason(finish_reason: str | None) -> FinishReason | None:
    """Normalize a provider finish reason, returning ``None`` for absent or blank values.

    Blank strings are treated as absent so trailing usage-only chunks with ``finish_reason=""``
    do not overwrite an earlier finish reason with ``"error"``.
    """
    if finish_reason is None or not (normalized := finish_reason.strip().lower()):
        return None
    return _FINISH_REASON_MAP.get(normalized, "error")


def _normalize_tool_call_id(tool_call_id: str | None) -> str | None:
    if tool_call_id is None:
        return None
    normalized = tool_call_id.strip()
    if not normalized or normalized.lower() in {"none", "null"}:
        return None
    return normalized


def _chunk_to_stream_events(
    parts_manager: ModelResponsePartsManager,
    chunk: LLMResultChunk,
    provider_name: str,
    embedded_thinking_parser: "_EmbeddedThinkingParser",
    tool_call_ids: Sequence[tuple[str, str | None]],
) -> list[ModelResponseStreamEvent]:
    """Convert a gateway chunk using allocated call IDs, preserving snapshot and fragment semantics.

    Named tool calls replace their snapshots; unnamed calls append arguments to their allocated slot.
    Unsupported content raises before a response is returned.
    """
    events: list[ModelResponseStreamEvent] = []
    message = chunk.delta.message

    if isinstance(message.content, str):
        if message.content:
            events.extend(embedded_thinking_parser.parse(parts_manager, message.content, provider_name))
    elif isinstance(message.content, list):
        for part in _map_assistant_content_to_response_parts(message.content):
            if isinstance(part, TextPart):
                events.extend(embedded_thinking_parser.parse(parts_manager, part.content, provider_name))
            else:
                events.append(parts_manager.handle_part(vendor_part_id=None, part=part))

    for tool_call, (tool_call_id, provider_tool_call_id) in zip(message.tool_calls, tool_call_ids, strict=True):
        provider_details = (
            {_PROVIDER_TOOL_CALL_ID_DETAIL: provider_tool_call_id} if provider_tool_call_id is not None else None
        )
        if tool_call.function.name:
            event = parts_manager.handle_tool_call_part(
                vendor_part_id=tool_call_id,
                tool_name=tool_call.function.name,
                args=tool_call.function.arguments,
                tool_call_id=tool_call_id,
                provider_name=provider_name,
                provider_details=provider_details,
            )
        else:
            event = parts_manager.handle_tool_call_delta(
                vendor_part_id=tool_call_id,
                args=tool_call.function.arguments,
                tool_call_id=tool_call_id,
                provider_name=provider_name,
                provider_details=provider_details,
            )
        if event is not None:
            events.append(event)

    return events


def _map_assistant_content_to_response_parts(
    content: Sequence[PromptMessageContentUnionTypes],
) -> list[ModelResponsePart]:
    response_parts: list[ModelResponsePart] = []

    for item in content:
        if isinstance(item, TextPromptMessageContent):
            if item.data:
                response_parts.extend(_parse_assistant_text_parts(item.data))
        elif isinstance(
            item,
            ImagePromptMessageContent
            | AudioPromptMessageContent
            | VideoPromptMessageContent
            | DocumentPromptMessageContent,
        ):
            if item.url:
                raise UnexpectedModelBehavior(
                    "URL-based assistant multimodal output is not supported by the daemon adapter"
                )
            if not item.base64_data:
                continue
            response_parts.append(
                FilePart(
                    content=BinaryContent(
                        data=base64.b64decode(item.base64_data),
                        media_type=item.mime_type,
                    ),
                    provider_name=None,
                )
            )
        else:
            assert_never(item)

    return response_parts


def _get_detail(item: ImageUrl | BinaryContent) -> str | None:
    metadata = item.vendor_metadata or {}
    detail = metadata.get("detail")
    return detail if isinstance(detail, str) else None


def _parse_assistant_text_parts(content: str) -> list[ModelResponsePart]:
    response_parts: list[ModelResponsePart] = []
    cursor = 0

    for match in _THINK_TAG_PATTERN.finditer(content):
        if match.start() > cursor:
            response_parts.append(TextPart(content=content[cursor : match.start()], provider_name=None))

        thinking_content = match.group(1).strip("\n")
        if thinking_content:
            response_parts.append(ThinkingPart(content=thinking_content, provider_name=None))
        cursor = match.end()

    if cursor < len(content):
        response_parts.append(TextPart(content=content[cursor:], provider_name=None))

    if response_parts:
        return response_parts
    return [TextPart(content=content, provider_name=None)]


@dataclass(slots=True)
class _EmbeddedThinkingParser:
    _pending: str = ""
    _inside_thinking: bool = False

    def parse(
        self,
        parts_manager: ModelResponsePartsManager,
        content: str,
        provider_name: str,
    ) -> list[ModelResponseStreamEvent]:
        events: list[ModelResponseStreamEvent] = []
        buffer = self._pending + content
        self._pending = ""

        while buffer:
            if self._inside_thinking:
                end_index = buffer.find(_THINK_CLOSE_TAG)
                if end_index >= 0:
                    if end_index > 0:
                        events.extend(
                            parts_manager.handle_thinking_delta(
                                vendor_part_id=None,
                                content=buffer[:end_index],
                                provider_name=provider_name,
                            )
                        )
                    buffer = buffer[end_index + len(_THINK_CLOSE_TAG) :]
                    self._inside_thinking = False
                    continue

                safe_content, self._pending = _split_incomplete_tag_suffix(buffer, _THINK_CLOSE_TAG)
                if safe_content:
                    events.extend(
                        parts_manager.handle_thinking_delta(
                            vendor_part_id=None,
                            content=safe_content,
                            provider_name=provider_name,
                        )
                    )
                break

            start_index = buffer.find(_THINK_OPEN_TAG)
            if start_index >= 0:
                if start_index > 0:
                    events.extend(
                        parts_manager.handle_text_delta(
                            vendor_part_id=None,
                            content=buffer[:start_index],
                            provider_name=provider_name,
                        )
                    )
                buffer = buffer[start_index + len(_THINK_OPEN_TAG) :]
                self._inside_thinking = True
                continue

            safe_content, self._pending = _split_incomplete_tag_suffix(buffer, _THINK_OPEN_TAG)
            if safe_content:
                events.extend(
                    parts_manager.handle_text_delta(
                        vendor_part_id=None,
                        content=safe_content,
                        provider_name=provider_name,
                    )
                )
            break

        return events

    def flush(
        self,
        parts_manager: ModelResponsePartsManager,
        provider_name: str,
    ) -> list[ModelResponseStreamEvent]:
        if not self._pending:
            return []

        pending = self._pending
        self._pending = ""
        if self._inside_thinking:
            return list(
                parts_manager.handle_thinking_delta(
                    vendor_part_id=None,
                    content=pending,
                    provider_name=provider_name,
                )
            )
        return list(
            parts_manager.handle_text_delta(
                vendor_part_id=None,
                content=pending,
                provider_name=provider_name,
            )
        )


def _split_incomplete_tag_suffix(content: str, tag: str) -> tuple[str, str]:
    for suffix_length in range(len(tag) - 1, 0, -1):
        if content.endswith(tag[:suffix_length]):
            return content[:-suffix_length], content[-suffix_length:]
    return content, ""
