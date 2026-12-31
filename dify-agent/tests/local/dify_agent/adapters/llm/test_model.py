import asyncio
import json
import unittest
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from decimal import Decimal
from typing import cast, override
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from graphon.model_runtime.entities.message_entities import (
    AudioPromptMessageContent,
    DocumentPromptMessageContent,
    ImagePromptMessageContent,
    TextPromptMessageContent,
    VideoPromptMessageContent,
)
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from pydantic_ai import Agent
from pydantic_ai.exceptions import (
    ContentFilterError,
    ModelAPIError,
    ModelHTTPError,
    OutputTokenLimitExceeded,
    UnexpectedModelBehavior,
    UserError,
)
from pydantic_ai.messages import (
    CompactionPart,
    FilePart,
    InstructionPart,
    ImageUrl,
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    PartDeltaEvent,
    PartStartEvent,
    RetryPromptPart,
    SpeechPart,
    SystemPromptPart,
    TextPart,
    TextPartDelta,
    ThinkingPart,
    ThinkingPartDelta,
    ToolAvailabilityDeltaPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import ModelRequestParameters
from pydantic_ai.models.instrumented import InstrumentationSettings, InstrumentedModel
from pydantic_ai.tools import ToolDefinition

from dify_agent.adapters.llm import DifyApiLLMProvider, DifyLLMAdapterModel
from dify_agent.layers.execution_context import ApplicationTracingContext, DifyExecutionContextLayerConfig
from dify_agent.runtime.compaction import build_compaction_capability
from dify_agent.runtime.context import Deps, Services
from dify_agent.layers.read_media.layer import Capability as ReadMediaCapability
from dify_agent.agent_stub.protocol import file_reference

from ._test_support import (
    AssistantPromptMessage,
    LLMResultChunk,
    LLMResultChunkDelta,
    build_error_response,
    build_stream_error,
    build_stream_response,
    make_usage,
    single_text_chunk,
    wrap_plugin_daemon_stream_item,
)

_OMIT_ID = object()


def media_adapter(client):
    provider = DifyApiLLMProvider(
        plugin_id="openai",
        inner_api_url="http://dify-api",
        inner_api_key="inner-key",
        execution_context=DifyExecutionContextLayerConfig(
            tenant_id="tenant",
            user_id="user",
            user_from="account",
            app_id="app",
            agent_mode="agent_app",
            invoke_from="debugger",
        ),
        agent_run_id="run",
        http_client=client,
    )
    return DifyLLMAdapterModel("demo-model", provider, model_provider="openai")


def marked_media_messages(*, marked=True, filename="chart.png"):
    return [
        ModelRequest(
            parts=[
                UserPromptPart(
                    content=[
                        f"Attached vision media from read_media ({filename}):",
                        ImageUrl(
                            url=f"https://example.com/{filename}",
                            media_type="image/png",
                            vendor_metadata={
                                "dify_read_media": marked,
                                "modality": "vision",
                                "filename": filename,
                                "mime_type": "image/png",
                                "locator": {"path": f"./{filename}"},
                            },
                        ),
                    ]
                )
            ]
        )
    ]


@pytest.mark.anyio
async def test_prefetched_media_usage_is_retained_when_stream_is_closed_before_iteration():
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: build_stream_response(*single_text_chunk("seen")))
    ) as client:
        model = media_adapter(client)
        async with model.request_stream(marked_media_messages(), None, ModelRequestParameters()):
            pass
        assert model.accumulated_usage is not None
        assert model.accumulated_usage.total_tokens == 8


@pytest.mark.anyio
@pytest.mark.parametrize("status", [400, 413, 415, 422, "parameter-sse", "dimensions-sse", "wrapped-content-sse"])
async def test_media_rejection_before_first_chunk_retries_once_with_persistent_text(status):
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            if status == "dimensions-sse":
                return build_stream_error("InvokeError", "Invalid image dimensions: expected width below 512 pixels")
            if status == "wrapped-content-sse":
                return build_stream_error("InvokeError", "Error code: 413 - Image content too large: 512 pixels")
            return (
                build_stream_error("InvokeError", "unsupported image format")
                if status == "parameter-sse"
                else build_error_response("InvokeBadRequestError", "invalid image", status_code=status)
            )
        return build_stream_response(*single_text_chunk("text fallback succeeded"))

    messages = marked_media_messages()
    original_part = messages[0].parts[0]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        model = media_adapter(client)
        response = await model.request(messages, None, ModelRequestParameters())
        assert response.parts[0].content == "text fallback succeeded"
    assert len(requests) == 2
    first = requests[0]["target"]["prompt_messages"]
    assert any(isinstance(m["content"], list) and any(p["type"] == "image" for p in m["content"]) for m in first)
    assert all(isinstance(m["content"], str) for m in requests[1]["target"]["prompt_messages"])
    assert "read_media fallback" in str(original_part.content) and "./chart.png" in str(original_part.content)
    assert not any(isinstance(p, ImageUrl) for p in original_part.content)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "status",
    [
        401,
        403,
        404,
        429,
        500,
        503,
        "quota-sse",
        "connection-sse",
        "model-missing-sse",
        "plugin-id-sse",
        "http-status-sse",
    ],
)
async def test_auth_quota_and_infrastructure_errors_do_not_trigger_media_fallback(status):
    requests = []

    def handler(request):
        requests.append(request)
        if status == "quota-sse":
            return build_stream_error("UnknownProviderError", "quota exhausted for image model")
        if status == "connection-sse":
            return build_stream_error("UnknownProviderError", "image server connection failed")
        if status == "model-missing-sse":
            return build_stream_error("ModelNotExistError", "Unknown image model")
        if status == "plugin-id-sse":
            return build_stream_error("PluginUniqueIdentifierError", "Invalid plugin identifier for image model")
        if status == "http-status-sse":
            return build_stream_error("InvokeError", "HTTP Error 503: invalid upstream image request")
        return build_error_response("gateway_error", "provider unavailable", status_code=status)

    messages = marked_media_messages()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ModelAPIError):
            await media_adapter(client).request(messages, None, ModelRequestParameters())
    assert len(requests) == 1
    assert isinstance(messages[0].parts[0].content[-1], ImageUrl)


@pytest.mark.anyio
@pytest.mark.parametrize("source", ["http", "InvokeBadRequestError", "PluginDaemonBadRequestError", "InvokeError"])
@pytest.mark.parametrize(
    "filename",
    ["credentials.png", "permissions.pdf", "timeout_chart.png", "connection_diagram.png", "unavailable_chart.png"],
)
async def test_media_rejections_with_error_words_in_filenames_retry_as_text(source, filename):
    requests = []
    rejection = f"unsupported image format: {filename}"

    def handler(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            return (
                build_error_response("InvokeBadRequestError", rejection, status_code=400)
                if source == "http"
                else build_stream_error(source, rejection)
            )
        return build_stream_response(*single_text_chunk("text fallback succeeded"))

    messages = marked_media_messages(filename=filename)
    original_part = messages[0].parts[0]
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        response = await media_adapter(client).request(messages, None, ModelRequestParameters())
    assert response.parts[0].content == "text fallback succeeded"
    assert len(requests) == 2
    assert any(
        isinstance(message["content"], list) and any(part["type"] == "image" for part in message["content"])
        for message in requests[0]["target"]["prompt_messages"]
    )
    assert all(isinstance(message["content"], str) for message in requests[1]["target"]["prompt_messages"])
    assert "read_media fallback" in str(original_part.content)
    assert rejection in str(original_part.content)
    assert not any(isinstance(part, ImageUrl) for part in original_part.content)


@pytest.mark.anyio
@pytest.mark.parametrize("error_type", ["InvokeError", "InvokeBadRequestError"])
@pytest.mark.parametrize(
    "rejection",
    [
        "Error code: 503 - {'error': {'message': 'Image service failed', 'type': 'server_error'}}",
        "error_code=503 - Image service failed",
        "Image service failed - {'error': {'type': 'server_error'}}",
        'Image service failed - {"error": {"type": "server_error"}}',
        "Error code: 400, upstream status_code=503 - Image service failed",
    ],
)
async def test_wrapped_upstream_infrastructure_errors_preserve_media_without_retry(error_type, rejection):
    requests = []

    def handler(request):
        requests.append(request)
        return build_stream_error(error_type, rejection)

    messages = marked_media_messages()
    original_content = list(messages[0].parts[0].content)
    expected_type = ModelAPIError if error_type == "InvokeError" else ModelHTTPError
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(expected_type, match="Image service failed") as exc_info:
            await media_adapter(client).request(messages, None, ModelRequestParameters())
    assert type(exc_info.value) is expected_type
    if isinstance(exc_info.value, ModelHTTPError):
        assert exc_info.value.status_code == 400
        assert exc_info.value.body == {"error_type": error_type, "message": rejection}
    else:
        assert str(exc_info.value) == f"{error_type}: {rejection}"
    assert len(requests) == 1
    assert messages[0].parts[0].content == original_content


@pytest.mark.anyio
@pytest.mark.parametrize(
    "rejection",
    [
        "Model image-test credentials is not initialized.",
        "provider token not init",
        "model is not configured",
        "model quota has been exceeded",
        "no permission to use this model",
        "model is disabled",
        "model currently not support image-test",
    ],
)
async def test_gateway_model_preparation_errors_preserve_media_without_retry(rejection):
    requests = []

    def handler(request):
        requests.append(request)
        return build_error_response("invalid_model_request", rejection, status_code=400)

    messages = marked_media_messages()
    original_content = list(messages[0].parts[0].content)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ModelHTTPError) as exc_info:
            await media_adapter(client).request(messages, None, ModelRequestParameters())
    assert exc_info.value.status_code == 400
    assert exc_info.value.body == rejection
    assert len(requests) == 1
    assert messages[0].parts[0].content == original_content


@pytest.mark.anyio
async def test_credentials_validation_failure_preserves_media_and_propagates_without_retry():
    requests = []

    def handler(request):
        requests.append(request)
        return build_stream_error("CredentialsValidateFailedError", "Invalid API key for image model")

    messages = marked_media_messages()
    original_content = list(messages[0].parts[0].content)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ModelHTTPError, match="CredentialsValidateFailedError") as exc_info:
            await media_adapter(client).request(messages, None, ModelRequestParameters())
    assert exc_info.value.status_code == 400
    assert exc_info.value.body == {
        "error_type": "CredentialsValidateFailedError",
        "message": "Invalid API key for image model",
    }
    assert len(requests) == 1
    assert messages[0].parts[0].content == original_content


@pytest.mark.anyio
@pytest.mark.parametrize("case", ["unmarked", "after-first-chunk", "retry-failed"])
async def test_media_retry_is_local_to_marked_content_before_first_chunk(case):
    requests = []

    def handler(request):
        requests.append(request)
        if case == "after-first-chunk":
            body = build_stream_response(*single_text_chunk("partial")).content
            return httpx.Response(200, content=body + build_stream_error("InvokeBadRequestError", "bad image").content)
        return build_error_response("InvokeBadRequestError", "bad image", status_code=400)

    messages = marked_media_messages(marked=case != "unmarked")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ModelHTTPError):
            await media_adapter(client).request(messages, None, ModelRequestParameters())
    assert len(requests) == (2 if case == "retry-failed" else 1)


@pytest.mark.anyio
async def test_native_agent_reads_media_handles_and_recovers_from_provider_rejection():
    """Real Agent + ToolReturn + HTTP/SSE adapter; no provider SDK or media bytes."""
    requests = []
    mapping = {"transfer_method": "tool_file", "reference": file_reference("chart")}

    def handler(request):
        payload = json.loads(request.content)
        if request.url.path.endswith("/files/download-request"):
            assert payload["file"] == mapping
            return httpx.Response(
                200,
                json={
                    "filename": "chart.png",
                    "mime_type": "image/png",
                    "size": 42,
                    "download_uri": "/files/do-not-fetch",
                },
            )
        requests.append(payload["target"]["prompt_messages"])
        if len(requests) == 1:
            return build_stream_response(_tool_chunk(_tool_call("read_media", json.dumps({"file": mapping}))))
        if len(requests) == 2:
            media = [
                p
                for m in requests[-1]
                if m["role"] == "user" and isinstance(m["content"], list)
                for p in m["content"]
                if p["type"] == "image"
            ]
            assert len(media) == 1 and media[0]["url"] == f"dify-file://tool_file/{mapping['reference']}"
            assert media[0]["base64_data"] == ""
            assert all(isinstance(m["content"], str) for m in requests[-1] if m["role"] == "tool")
            return build_stream_error("InvokeBadRequestError", "provider cannot accept this image")
        assert all(isinstance(m["content"], str) for m in requests[-1])
        return build_stream_response(*single_text_chunk("I can continue using text."))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        deps = Deps(
            layers={
                "read_media": {"config": {}, "state": {}},
                "llm": {
                    "config": {
                        "plugin_id": "openai",
                        "model_provider": "openai",
                        "model": "demo-model",
                        "supported_modalities": ["vision"],
                    },
                    "state": {},
                },
                "execution_context": {
                    "config": {
                        "tenant_id": "tenant",
                        "user_id": "user",
                        "user_from": "account",
                        "agent_mode": "agent_app",
                        "invoke_from": "debugger",
                    },
                    "state": {},
                },
            },
            services=Services(client, client, inner_api_url="http://dify-api"),
            run_id="run",
        )
        result = await Agent(
            media_adapter(client), deps_type=Deps, capabilities=[ReadMediaCapability("read_media")]
        ).run(
            "Inspect chart",
            deps=deps,
        )
    assert result.output == "I can continue using text." and len(requests) == 3
    assert b"read_media fallback" in ModelMessagesTypeAdapter.dump_json(result.all_messages())
    assert b"image-url" not in ModelMessagesTypeAdapter.dump_json(result.all_messages())


def _tool_call(
    tool_name: str,
    arguments: str,
    *,
    call_id: str | None | object = _OMIT_ID,
) -> AssistantPromptMessage.ToolCall:
    """Build a gateway tool call, defaulting ``id`` to ``tool_name`` like name-based plugins."""
    resolved_id = tool_name if call_id is _OMIT_ID else cast(str | None, call_id)
    return AssistantPromptMessage.ToolCall(
        id=resolved_id,  # pyright: ignore[reportArgumentType]
        type="function",
        function=AssistantPromptMessage.ToolCall.ToolCallFunction(name=tool_name, arguments=arguments),
    )


def _tool_chunk(
    *tool_calls: AssistantPromptMessage.ToolCall,
    index: int = 0,
    finish_reason: str | None = None,
) -> LLMResultChunk:
    return LLMResultChunk(
        model="demo-model",
        delta=LLMResultChunkDelta(
            index=index,
            message=AssistantPromptMessage(content="", tool_calls=list(tool_calls)),
            finish_reason=finish_reason,
        ),
    )


class _TrackingResponseBody(httpx.AsyncByteStream):
    def __init__(self, payloads: list[bytes], *, close_error: Exception | None = None) -> None:
        self.payloads = payloads
        self.close_error = close_error
        self.close_count = 0

    async def __aiter__(self) -> AsyncGenerator[bytes, None]:
        for payload in self.payloads:
            yield payload

    async def aclose(self) -> None:
        self.close_count += 1
        if self.close_error is not None:
            raise self.close_error


def _stream_lifecycle_payloads(*, usage_in_first_chunk: bool = False) -> list[bytes]:
    first_chunk = LLMResultChunk(
        model="demo-model",
        delta=LLMResultChunkDelta(
            index=0,
            message=AssistantPromptMessage(content="hello ", tool_calls=[]),
            usage=make_usage(prompt_tokens=6, completion_tokens=4) if usage_in_first_chunk else None,
        ),
    )
    final_chunk = LLMResultChunk(
        model="demo-model",
        delta=LLMResultChunkDelta(
            index=1,
            message=AssistantPromptMessage(content="world", tool_calls=[]),
            usage=make_usage(prompt_tokens=6, completion_tokens=4),
            finish_reason="stop",
        ),
    )
    return [build_stream_response(first_chunk).content, build_stream_response(final_chunk).content]


class DifyLLMAdapterModelTests(unittest.IsolatedAsyncioTestCase):
    _http_clients: list[httpx.AsyncClient] = []

    async def asyncSetUp(self) -> None:
        self._http_clients: list[httpx.AsyncClient] = []

    async def asyncTearDown(self) -> None:
        for client in self._http_clients:
            await client.aclose()

    def make_provider(
        self,
        *,
        user_id: str = "user-123",
        http_client: httpx.AsyncClient | None = None,
        plugin_id: str = "langgenius/openai",
    ) -> DifyApiLLMProvider:
        if http_client is None:
            http_client = httpx.AsyncClient(trust_env=False)
            self._http_clients.append(http_client)
        return DifyApiLLMProvider(
            plugin_id=plugin_id,
            inner_api_url="http://dify-api",
            inner_api_key="inner-secret",
            execution_context=DifyExecutionContextLayerConfig(
                tenant_id="tenant-1",
                user_id=user_id,
                user_from="account",
                app_id="app-1",
                agent_mode="single_step",
                invoke_from="debugger",
            ),
            agent_run_id="run-1",
            http_client=http_client,
        )

    def make_streaming_adapter(self, *bodies: _TrackingResponseBody) -> DifyLLMAdapterModel:
        """Serve bodies in request order, exercising HTTPX cleanup that mock_gateway_stream bypasses."""
        response_bodies = iter(bodies)

        async def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                request=request,
                headers={"content-type": "text/event-stream"},
                stream=next(response_bodies),
            )

        http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler), trust_env=False)
        self._http_clients.append(http_client)
        return DifyLLMAdapterModel(
            "demo-model",
            self.make_provider(http_client=http_client),
            model_provider="openai",
        )

    async def cancel_request_after_first_chunk(
        self,
        inflight_chunk: LLMResultChunk,
        *,
        stream: bool,
        completed_chunk: LLMResultChunk | None = None,
    ) -> DifyLLMAdapterModel:
        """Cancel while awaiting the next gateway chunk, optionally after a completed round."""
        read_blocked = asyncio.Event()

        class BlockingResponseBody(_TrackingResponseBody):
            @override
            async def __aiter__(self) -> AsyncGenerator[bytes, None]:
                async for payload in super().__aiter__():
                    yield payload
                read_blocked.set()
                await asyncio.Event().wait()

        inflight_body = BlockingResponseBody([build_stream_response(inflight_chunk).content])
        bodies: list[_TrackingResponseBody] = []
        if completed_chunk is not None:
            bodies.append(_TrackingResponseBody([build_stream_response(completed_chunk).content]))
        bodies.append(inflight_body)
        adapter = self.make_streaming_adapter(*bodies)
        messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("hello")])]
        if completed_chunk is not None:
            await adapter.request(messages, None, ModelRequestParameters())

        async def consume_request() -> None:
            if stream:
                async with adapter.request_stream(messages, None, ModelRequestParameters()) as response:
                    async for _event in response:
                        pass
            else:
                await adapter.request(messages, None, ModelRequestParameters())

        async with asyncio.timeout(5), asyncio.TaskGroup() as tasks:
            task = tasks.create_task(consume_request())
            await read_blocked.wait()
            task.cancel("run stopped")
            with self.assertRaises(asyncio.CancelledError) as cancellation:
                await task

        self.assertEqual(cancellation.exception.args, ("run stopped",))
        self.assertEqual(inflight_body.close_count, 1)
        return adapter

    @asynccontextmanager
    async def mock_gateway_stream(self, handler: httpx.MockTransport):
        @asynccontextmanager
        async def mock_stream(
            client: httpx.AsyncClient,
            method: str,
            url: str,
            **kwargs: object,
        ):
            request = client.build_request(
                method,
                url,
                headers=cast(dict[str, str] | None, kwargs.get("headers")),
                json=kwargs.get("json"),
            )
            yield handler.handle_request(request)

        with patch.object(httpx.AsyncClient, "stream", new=mock_stream):
            yield

    async def invoke_adapter(
        self,
        messages: list[ModelMessage],
        *,
        stream: bool,
        model_provider: str = "ollama",
    ) -> ModelResponse:
        adapter = DifyLLMAdapterModel(
            "demo-model",
            self.make_provider(),
            model_provider=model_provider,
        )
        if not stream:
            return await adapter.request(
                messages,
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            )
        async with adapter.request_stream(
            messages,
            model_settings=None,
            model_request_parameters=ModelRequestParameters(),
        ) as response_stream:
            _ = [event async for event in response_stream]
            return response_stream.get()

    async def test_request_uses_api_gateway_contract(self) -> None:
        messages = [
            ModelRequest(
                parts=[
                    SystemPromptPart("   "),
                    SystemPromptPart("request system"),
                    UserPromptPart("hello"),
                    ToolReturnPart(
                        tool_name="lookup",
                        content={"city": "Paris"},
                        tool_call_id="tool-1",
                    ),
                    RetryPromptPart(content="try again", tool_name="lookup", tool_call_id="tool-1"),
                    CompactionPart(content="Earlier turns established the city."),
                ]
            ),
            ModelResponse(
                parts=[
                    TextPart(content="previous answer"),
                    ToolCallPart(
                        tool_name="lookup",
                        args='{"city":"Paris"}',
                        tool_call_id="tool-1",
                    ),
                ]
            ),
        ]
        request_parameters = ModelRequestParameters(
            function_tools=[
                ToolDefinition(
                    name="weather",
                    description="Look up the weather",
                    parameters_json_schema={
                        "type": "object",
                        "properties": {"city": {"type": "string"}},
                    },
                )
            ],
            output_mode="tool",
            output_tools=[
                ToolDefinition(
                    name="incident_summary",
                    description="Return the final structured incident summary",
                    parameters_json_schema={
                        "type": "object",
                        "properties": {"title": {"type": "string"}},
                        "required": ["title"],
                        "additionalProperties": False,
                    },
                )
            ],
            allow_text_output=False,
            instruction_parts=[InstructionPart(content="be concise")],
        )

        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.url.path, "/inner/api/agent/llm/invoke")
            self.assertEqual(request.headers["X-Inner-Api-Key"], "inner-secret")

            payload = json.loads(request.content.decode("utf-8"))
            self.assertEqual(payload["caller"]["user_id"], "user-123")
            self.assertNotIn("tracing", payload["caller"])
            data = payload["target"]
            self.assertEqual(data["provider"], "langgenius/openai/openai")
            self.assertEqual(data["model"], "demo-model")
            self.assertNotIn("credentials", data)
            self.assertEqual(
                data["model_parameters"],
                {"temperature": 0.2, "max_tokens": 128, "logit_bias": {"1": 2}},
            )
            self.assertEqual(data["stop"], ["END"])
            self.assertFalse(data["stream"])
            tools_by_name = {tool["name"]: tool for tool in data["tools"]}
            self.assertEqual(set(tools_by_name), {"weather", "incident_summary"})
            self.assertEqual(tools_by_name["incident_summary"]["parameters"]["required"], ["title"])
            self.assertEqual(data["prompt_messages"][0]["role"], "system")
            self.assertEqual(data["prompt_messages"][0]["content"], "request system\n\nbe concise")
            self.assertEqual(data["prompt_messages"][1]["content"], "hello")
            self.assertEqual(data["prompt_messages"][2]["role"], "tool")
            self.assertEqual(data["prompt_messages"][3]["role"], "tool")
            summary = data["prompt_messages"][4]
            self.assertEqual(summary["role"], "user")
            self.assertIn("<pyai:conversation_summary>", summary["content"])
            self.assertIn("Earlier turns established the city.", summary["content"])
            self.assertEqual(data["prompt_messages"][5]["role"], "assistant")
            return build_stream_response(
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=AssistantPromptMessage(content="adapter response", tool_calls=[]),
                        usage=make_usage(prompt_tokens=11, completion_tokens=7),
                    ),
                )
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(user_id="user-123"),
                model_provider="openai",
                model_settings={"temperature": 0.2, "stop_sequences": ["DEFAULT_STOP"]},
            )

            response = await adapter.request(
                messages,
                model_settings={"max_tokens": 128, "logit_bias": {"1": 2}, "stop_sequences": ["END"]},
                model_request_parameters=request_parameters,
            )

        self.assertEqual(response.model_name, "demo-model")
        self.assertEqual(response.provider_name, "DifyAPI/langgenius/openai")
        self.assertEqual(response.usage.input_tokens, 11)
        self.assertEqual(response.usage.output_tokens, 7)
        self.assertEqual(response.parts[0].part_kind, "text")
        self.assertEqual(cast(TextPart, response.parts[0]).content, "adapter response")

    async def test_application_tracing_policy_is_excluded_from_gateway_caller(self) -> None:
        provider = self.make_provider()
        provider.execution_context.tracing = ApplicationTracingContext(
            run_id=uuid4(),
            invocation_id=uuid4(),
            trace_id=uuid4().hex,
            parent_span_id=uuid4().hex[:16],
            session_id="test-session",
            capture_content=True,
        )

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content)
            self.assertNotIn("tracing", payload["caller"])
            self.assertEqual(payload["caller"]["tenant_id"], "tenant-1")
            return build_stream_response(*single_text_chunk("hello"))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel("demo-model", provider, model_provider="openai")
            await adapter.request([ModelRequest(parts=[UserPromptPart("hello")])], None, ModelRequestParameters())

    async def test_real_model_span_records_gateway_accounting_on_streaming_and_nonstreaming_requests(self) -> None:
        exporter = InMemorySpanExporter()
        tracer_provider = TracerProvider()
        tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))
        usage = make_usage(
            prompt_tokens=17,
            completion_tokens=9,
            total_price=Decimal("0.001234"),
            currency="CNY",
            time_to_first_token=0.125,
        )

        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=AssistantPromptMessage(content="hello"),
                        usage=usage,
                    ),
                ),
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=1,
                        message=AssistantPromptMessage(content=" world"),
                    ),
                ),
            )

        try:
            async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                adapter = InstrumentedModel(
                    DifyLLMAdapterModel("demo-model", self.make_provider(), model_provider="openai"),
                    InstrumentationSettings(tracer_provider=tracer_provider),
                )
                messages = [ModelRequest(parts=[UserPromptPart("test")])]
                await adapter.request(messages, None, ModelRequestParameters())
                async with adapter.request_stream(messages, None, ModelRequestParameters()) as stream:
                    async for _ in stream:
                        pass
            spans = exporter.get_finished_spans()
            self.assertEqual(len(spans), 2)
            for span in spans:
                attributes = span.attributes or {}
                self.assertEqual(attributes["gen_ai.operation.name"], "chat")
                self.assertEqual(attributes["dify.llm.total_price"], "0.001234")
                self.assertEqual(attributes["dify.llm.currency"], "CNY")
                self.assertEqual(attributes["gen_ai.response.time_to_first_token"], 0.125)
                self.assertEqual(attributes["dify.llm.time_to_first_token_unit"], "s")
                self.assertEqual(attributes["dify.llm.time_to_first_token_source"], "gateway_usage")
                self.assertEqual(attributes["gen_ai.usage.input_tokens"], 17)
                self.assertEqual(attributes["gen_ai.usage.output_tokens"], 9)
                self.assertEqual(attributes["gen_ai.usage.total_tokens"], 26)
                self.assertNotIn("gen_ai.usage.cache_read.input_tokens", attributes)
        finally:
            tracer_provider.shutdown()

    async def test_streaming_gateway_failure_marks_the_real_chat_span_as_error(self) -> None:
        exporter = InMemorySpanExporter()
        tracer_provider = TracerProvider()
        tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))

        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_error("EndpointSetupFailedError", "sensitive-provider-detail")

        try:
            async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                adapter = InstrumentedModel(
                    DifyLLMAdapterModel("demo-model", self.make_provider(), model_provider="openai"),
                    InstrumentationSettings(tracer_provider=tracer_provider),
                )
                with self.assertRaises(UserError):
                    async with adapter.request_stream(
                        [ModelRequest(parts=[UserPromptPart("test")])], None, ModelRequestParameters()
                    ) as stream:
                        async for _ in stream:
                            pass
            spans = exporter.get_finished_spans()
            self.assertEqual(len(spans), 1)
            self.assertEqual(spans[0].status.status_code, StatusCode.ERROR)
            self.assertEqual((spans[0].attributes or {}).get("error.type"), "UserError")
            self.assertNotIn("dify.llm.total_price", spans[0].attributes or {})
        finally:
            tracer_provider.shutdown()

    async def test_model_span_measures_first_content_without_inventing_missing_cost(self) -> None:
        exporter = InMemorySpanExporter()
        tracer_provider = TracerProvider()
        tracer_provider.add_span_processor(SimpleSpanProcessor(exporter))

        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=AssistantPromptMessage(content=""),
                    ),
                ),
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=1,
                        message=AssistantPromptMessage(content="hello"),
                    ),
                ),
            )

        try:
            async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                adapter = InstrumentedModel(
                    DifyLLMAdapterModel("demo-model", self.make_provider(), model_provider="openai"),
                    InstrumentationSettings(tracer_provider=tracer_provider),
                )
                await adapter.request([ModelRequest(parts=[UserPromptPart("test")])], None, ModelRequestParameters())
            attributes = exporter.get_finished_spans()[0].attributes or {}
            self.assertGreaterEqual(attributes["gen_ai.response.time_to_first_token"], 0)
            self.assertEqual(attributes["dify.llm.time_to_first_token_source"], "gateway_first_content")
            self.assertNotIn("dify.llm.total_price", attributes)
            self.assertNotIn("dify.llm.currency", attributes)
        finally:
            tracer_provider.shutdown()

    async def test_request_accumulates_complete_dify_usage_across_model_rounds(self) -> None:
        usages = [
            make_usage(
                prompt_tokens=10,
                completion_tokens=2,
                prompt_unit_price=Decimal("5"),
                prompt_price_unit=Decimal("0.000001"),
                prompt_price=Decimal("0.000050"),
                completion_unit_price=Decimal("30"),
                completion_price_unit=Decimal("0.000001"),
                completion_price=Decimal("0.000060"),
                total_price=Decimal("0.000110"),
                latency=0.4,
                time_to_first_token=0.1,
                time_to_generate=0.3,
            ),
            make_usage(
                prompt_tokens=20,
                completion_tokens=3,
                prompt_unit_price=Decimal("5"),
                prompt_price_unit=Decimal("0.000001"),
                prompt_price=Decimal("0.000100"),
                completion_unit_price=Decimal("30"),
                completion_price_unit=Decimal("0.000001"),
                completion_price=Decimal("0.000090"),
                total_price=Decimal("0.000190"),
                latency=0.8,
                time_to_first_token=0.2,
                time_to_generate=0.6,
            ),
        ]
        request_count = 0

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal request_count
            usage = usages[request_count]
            request_count += 1
            return build_stream_response(
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=AssistantPromptMessage(content="done", tool_calls=[]),
                        usage=usage,
                    ),
                )
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )
            _ = await adapter.request(
                [ModelRequest(parts=[UserPromptPart("first")])],
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            )
            async with adapter.request_stream(
                [ModelRequest(parts=[UserPromptPart("second")])],
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            ) as stream:
                events = [event async for event in stream]

        usage = adapter.accumulated_usage
        self.assertEqual(request_count, 2)
        self.assertTrue(events)
        self.assertIsNotNone(usage)
        assert usage is not None
        self.assertEqual(usage.prompt_tokens, 30)
        self.assertEqual(usage.completion_tokens, 5)
        self.assertEqual(usage.total_tokens, 35)
        self.assertEqual(usage.prompt_price, Decimal("0.000150"))
        self.assertEqual(usage.completion_price, Decimal("0.000150"))
        self.assertEqual(usage.total_price, Decimal("0.000300"))
        self.assertEqual(usage.currency, "USD")
        self.assertAlmostEqual(usage.latency, 1.2)
        self.assertEqual(usage.time_to_first_token, 0.2)
        self.assertEqual(usage.time_to_generate, 0.6)

    async def test_request_stream_records_usage_when_the_consumer_fails_after_stream_eof(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(*single_text_chunk("adapter response", prompt_tokens=11, completion_tokens=7))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )
            with self.assertRaises(RuntimeError):
                async with adapter.request_stream(
                    [ModelRequest(parts=[UserPromptPart("hello")])],
                    model_settings=None,
                    model_request_parameters=ModelRequestParameters(),
                ) as stream:
                    events = [event async for event in stream]
                    raise RuntimeError("the run was stopped")

        self.assertTrue(events)
        usage = adapter.accumulated_usage
        self.assertIsNotNone(usage)
        assert usage is not None
        self.assertEqual(usage.prompt_tokens, 11)
        self.assertEqual(usage.completion_tokens, 7)

    async def test_request_records_usage_when_the_response_stream_aborts(self) -> None:
        body = wrap_plugin_daemon_stream_item(single_text_chunk("partial", prompt_tokens=11, completion_tokens=7)[0])

        async def byte_stream():
            yield body.encode("utf-8")
            raise httpx.ReadError("connection lost")

        def handler(_request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                status_code=200,
                headers={"content-type": "text/event-stream"},
                content=byte_stream(),
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )
            with self.assertRaises(ModelHTTPError):
                _ = await adapter.request(
                    [ModelRequest(parts=[UserPromptPart("hello")])],
                    model_settings=None,
                    model_request_parameters=ModelRequestParameters(),
                )

        usage = adapter.accumulated_usage
        self.assertIsNotNone(usage)
        assert usage is not None
        self.assertEqual(usage.prompt_tokens, 11)
        self.assertEqual(usage.completion_tokens, 7)

    async def test_request_accumulates_inflight_usage_on_cancellation_after_a_completed_round(self) -> None:
        completed_chunk = LLMResultChunk(
            model="demo-model",
            delta=LLMResultChunkDelta(
                index=0,
                message=AssistantPromptMessage(content="done"),
                usage=make_usage(
                    prompt_tokens=10,
                    completion_tokens=2,
                    prompt_price=Decimal("0.000050"),
                    completion_price=Decimal("0.000060"),
                    total_price=Decimal("0.000110"),
                ),
            ),
        )
        inflight_chunk = LLMResultChunk(
            model="demo-model",
            delta=LLMResultChunkDelta(
                index=0,
                message=AssistantPromptMessage(content="partial"),
                usage=make_usage(
                    prompt_tokens=20,
                    completion_tokens=3,
                    prompt_price=Decimal("0.000100"),
                    completion_price=Decimal("0.000090"),
                    total_price=Decimal("0.000190"),
                ),
            ),
        )

        for stream in (False, True):
            with self.subTest(stream=stream):
                adapter = await self.cancel_request_after_first_chunk(
                    inflight_chunk, stream=stream, completed_chunk=completed_chunk
                )
                usage = adapter.accumulated_usage
                assert usage is not None
                self.assertEqual(usage.prompt_tokens, 30)
                self.assertEqual(usage.completion_tokens, 5)
                self.assertEqual(usage.total_tokens, 35)
                self.assertEqual(usage.prompt_price, Decimal("0.000150"))
                self.assertEqual(usage.completion_price, Decimal("0.000150"))
                self.assertEqual(usage.total_price, Decimal("0.000300"))

    async def test_request_cancellation_before_usage_leaves_accumulated_usage_unchanged(self) -> None:
        completed_usage = make_usage(prompt_tokens=10, completion_tokens=2, total_price=Decimal("0.000110"))
        completed_chunk = LLMResultChunk(
            model="demo-model",
            delta=LLMResultChunkDelta(
                index=0,
                message=AssistantPromptMessage(content="done"),
                usage=completed_usage,
            ),
        )
        text_chunk = LLMResultChunk(
            model="demo-model",
            delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="partial")),
        )

        for stream in (False, True):
            for with_previous_usage in (False, True):
                with self.subTest(stream=stream, with_previous_usage=with_previous_usage):
                    adapter = await self.cancel_request_after_first_chunk(
                        text_chunk,
                        stream=stream,
                        completed_chunk=completed_chunk if with_previous_usage else None,
                    )
                    self.assertEqual(adapter.accumulated_usage, completed_usage if with_previous_usage else None)

    async def test_request_falls_back_to_tool_name_when_description_is_missing(self) -> None:
        """Some providers (e.g. Bedrock's Converse API) reject an empty toolSpec description."""
        messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("hello")])]
        request_parameters = ModelRequestParameters(
            function_tools=[
                ToolDefinition(
                    name="weather",
                    description=None,
                    parameters_json_schema={"type": "object", "properties": {}},
                )
            ],
        )

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content.decode("utf-8"))
            tools_by_name = {tool["name"]: tool for tool in payload["target"]["tools"]}
            self.assertEqual(tools_by_name["weather"]["description"], "weather")
            return build_stream_response(
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=AssistantPromptMessage(content="ok", tool_calls=[]),
                        usage=make_usage(prompt_tokens=1, completion_tokens=1),
                    ),
                )
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )
            await adapter.request(messages, model_settings=None, model_request_parameters=request_parameters)

    async def test_request_merges_system_messages_before_history(self) -> None:
        messages = [
            ModelRequest(parts=[UserPromptPart("previous user")]),
            ModelResponse(parts=[TextPart(content="previous answer")]),
            ModelRequest(parts=[SystemPromptPart("current system"), UserPromptPart("current user")]),
        ]
        request_parameters = ModelRequestParameters(instruction_parts=[InstructionPart(content="runtime instruction")])

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content.decode("utf-8"))
            prompt_messages = payload["target"]["prompt_messages"]

            self.assertEqual(
                [message["role"] for message in prompt_messages],
                ["system", "user", "assistant", "user"],
            )
            self.assertEqual(prompt_messages[0]["content"], "current system\n\nruntime instruction")
            self.assertEqual(prompt_messages[1]["content"], "previous user")
            self.assertEqual(prompt_messages[2]["content"], "previous answer")
            self.assertEqual(prompt_messages[3]["content"], "current user")
            return build_stream_response(*single_text_chunk("adapter response", prompt_tokens=11, completion_tokens=7))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            response = await adapter.request(
                messages,
                model_settings=None,
                model_request_parameters=request_parameters,
            )

        self.assertEqual(response.model_name, "demo-model")
        self.assertEqual(cast(TextPart, response.parts[0]).content, "adapter response")

    async def test_request_merges_scattered_system_messages_without_instructions(self) -> None:
        messages = [
            ModelRequest(parts=[SystemPromptPart("first system"), UserPromptPart("hello")]),
            ModelResponse(parts=[TextPart(content="answer")]),
            ModelRequest(parts=[SystemPromptPart("second system"), UserPromptPart("follow up")]),
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content.decode("utf-8"))
            prompt_messages = payload["target"]["prompt_messages"]

            self.assertEqual(
                [message["role"] for message in prompt_messages],
                ["system", "user", "assistant", "user"],
            )
            self.assertEqual(prompt_messages[0]["content"], "first system\n\nsecond system")
            return build_stream_response(*single_text_chunk("adapter response", prompt_tokens=11, completion_tokens=7))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            response = await adapter.request(
                messages,
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            )

        self.assertEqual(response.model_name, "demo-model")
        self.assertEqual(cast(TextPart, response.parts[0]).content, "adapter response")

    async def test_tool_round_replays_original_signed_message(self) -> None:
        tool = _tool_call("lookup", "{}", call_id="call-1")
        block = TextPromptMessageContent(data="", opaque_body={"signature": "test-signature"})
        reply = AssistantPromptMessage(content=[block], opaque_body=False, tool_calls=[tool])
        chunks = [
            *single_text_chunk("before"),
            LLMResultChunk(model="demo-model", delta=LLMResultChunkDelta(index=1, message=reply)),
            *single_text_chunk("after"),
        ]
        requests = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(json.loads(request.content)["target"]["prompt_messages"])
            return build_stream_response(*(chunks if len(requests) == 1 else single_text_chunk("done")))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel("demo-model", self.make_provider(), model_provider="openai")
            messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("look up")])]
            response = await adapter.request(messages, None, ModelRequestParameters())
            messages.extend([response, ModelRequest(parts=[ToolReturnPart("lookup", "result", "call-1")])])
            await adapter.request(messages, None, ModelRequestParameters())
            fresh_adapter = DifyLLMAdapterModel("demo-model", self.make_provider(), model_provider="openai")
            await fresh_adapter.request(messages, None, ModelRequestParameters())

        replayed = AssistantPromptMessage.model_validate(requests[1][1])
        self.assertIs(replayed.opaque_body, False)
        self.assertEqual(
            replayed.content, [TextPromptMessageContent(data="before"), block, TextPromptMessageContent(data="after")]
        )
        self.assertEqual(replayed.tool_calls, [tool])
        self.assertEqual(requests[1][2]["tool_call_id"], "call-1")
        self.assertNotIn("test-signature", json.dumps(requests[2]))

    async def test_unsigned_text_blocks_in_a_tool_round_replay_as_plain_text(self) -> None:
        requests = []
        reply = AssistantPromptMessage(
            content=[TextPromptMessageContent(data="checking")], tool_calls=[_tool_call("lookup", "{}")]
        )

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(json.loads(request.content)["target"]["prompt_messages"])
            return build_stream_response(
                LLMResultChunk(model="demo-model", delta=LLMResultChunkDelta(index=0, message=reply))
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel("demo-model", self.make_provider(), model_provider="openai")
            messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("look up")])]
            async with adapter.request_stream(messages, None, ModelRequestParameters()) as stream:
                async for _ in stream:
                    pass
                messages.append(stream.get())
            messages.append(ModelRequest(parts=[ToolReturnPart("lookup", "result", "lookup")]))
            await adapter.request(messages, None, ModelRequestParameters())
        self.assertEqual(requests[1][1]["content"], "checking")

    async def test_agent_runs_fragmented_tool_call_and_replays_signed_content(self) -> None:
        for fragment_id in ("call-1", ""):
            with self.subTest(fragment_id=fragment_id):
                requests = []
                seen_queries = []
                block = TextPromptMessageContent(data="<think>checking", opaque_body={"signature": "signed"})
                messages = [
                    AssistantPromptMessage(
                        content=[block],
                        opaque_body=False,
                        tool_calls=[_tool_call("lookup", '{"query":', call_id="call-1")],
                    ),
                    AssistantPromptMessage(
                        content=" details</think>",
                        tool_calls=[_tool_call("", '"first"', call_id=fragment_id)],
                    ),
                    AssistantPromptMessage(tool_calls=[_tool_call("", "}", call_id=fragment_id)]),
                ]

                def handler(request: httpx.Request) -> httpx.Response:
                    requests.append(json.loads(request.content)["target"]["prompt_messages"])
                    if len(requests) == 1:
                        return build_stream_response(
                            *[
                                LLMResultChunk(
                                    model="demo-model", delta=LLMResultChunkDelta(index=index, message=message)
                                )
                                for index, message in enumerate(messages)
                            ]
                        )
                    return build_stream_response(*single_text_chunk("done"))

                async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                    adapter = DifyLLMAdapterModel("demo-model", self.make_provider(), model_provider="openai")
                    agent = Agent(adapter)

                    @agent.tool_plain
                    async def lookup(query: str) -> str:
                        seen_queries.append(query)
                        return f"result for {query}"

                    result = await agent.run("look up first")

                self.assertEqual(seen_queries, ["first"])
                self.assertEqual(result.output, "done")
                self.assertEqual(len(requests), 2)
                self.assertEqual(
                    AssistantPromptMessage.model_validate(requests[1][1]),
                    AssistantPromptMessage(
                        content=[block, TextPromptMessageContent(data=" details</think>")],
                        opaque_body=False,
                        tool_calls=[_tool_call("lookup", '{"query":"first"}', call_id="call-1")],
                    ),
                )
                self.assertEqual(requests[1][2]["tool_call_id"], "call-1")
                self.assertEqual(requests[1][2]["content"], "result for first")

    async def test_agent_runs_tool_when_its_name_arrives_in_a_later_chunk(self) -> None:
        requests: list[list[dict[str, object]]] = []
        queries: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(json.loads(request.content)["target"]["prompt_messages"])
            if len(requests) == 1:
                return build_stream_response(
                    _tool_chunk(_tool_call("", "", call_id="call-1")),
                    _tool_chunk(
                        _tool_call("lookup", '{"query":"hello"}', call_id="call-1"), finish_reason="tool_calls"
                    ),
                )
            return build_stream_response(*single_text_chunk("done"))

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            provider = self.make_provider(http_client=client)
            agent = Agent(DifyLLMAdapterModel("demo-model", provider, model_provider="ollama"))

            @agent.tool_plain
            async def lookup(query: str) -> str:
                queries.append(query)
                return f"result for {query}"

            result = await agent.run("look up hello")

        self.assertEqual(queries, ["hello"])
        self.assertEqual(len(requests), 2)
        tool_results = [(m["tool_call_id"], m["content"]) for m in requests[1] if m["role"] == "tool"]
        self.assertEqual(tool_results, [("call-1", "result for hello")])
        self.assertEqual(result.output, "done")

    async def test_request_maps_tool_call_only_assistant_history_to_empty_string_content(self) -> None:
        messages = [
            ModelRequest(parts=[SystemPromptPart("request system"), UserPromptPart("hello")]),
            ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="weather",
                        args='{"city":"Paris"}',
                        tool_call_id="tool-1",
                    )
                ]
            ),
            ModelRequest(
                parts=[
                    ToolReturnPart(
                        tool_name="weather",
                        content={"temperature": "18C"},
                        tool_call_id="tool-1",
                    )
                ]
            ),
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content.decode("utf-8"))
            prompt_messages = payload["target"]["prompt_messages"]

            self.assertEqual([message["role"] for message in prompt_messages], ["system", "user", "assistant", "tool"])
            self.assertEqual(prompt_messages[2]["content"], "")
            self.assertEqual(prompt_messages[2]["tool_calls"][0]["id"], "tool-1")
            self.assertEqual(prompt_messages[2]["tool_calls"][0]["type"], "function")
            self.assertEqual(prompt_messages[2]["tool_calls"][0]["function"]["name"], "weather")
            self.assertEqual(prompt_messages[2]["tool_calls"][0]["function"]["arguments"], '{"city":"Paris"}')
            self.assertEqual(prompt_messages[3]["tool_call_id"], "tool-1")

            return build_stream_response(*single_text_chunk("adapter response", prompt_tokens=11, completion_tokens=7))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            response = await adapter.request(
                messages,
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            )

        self.assertEqual(response.model_name, "demo-model")
        self.assertEqual(response.parts[0].part_kind, "text")
        self.assertEqual(cast(TextPart, response.parts[0]).content, "adapter response")

    async def test_request_uses_unique_fallback_ids_for_same_name_tool_calls(self) -> None:
        messages = [
            ModelRequest(parts=[UserPromptPart("hello")]),
            ModelResponse(
                parts=[
                    ToolCallPart(tool_name="lookup", args={"query": "first"}, tool_call_id=""),
                    ToolCallPart(tool_name="lookup", args={"query": "second"}, tool_call_id=""),
                ]
            ),
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content.decode("utf-8"))
            prompt_messages = payload["target"]["prompt_messages"]
            tool_calls = prompt_messages[1]["tool_calls"]

            self.assertEqual(tool_calls[0]["id"], "tool-call-0-lookup")
            self.assertEqual(tool_calls[1]["id"], "tool-call-1-lookup")

            return build_stream_response(*single_text_chunk("adapter response", prompt_tokens=11, completion_tokens=7))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            response = await adapter.request(
                messages,
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            )

        self.assertEqual(response.model_name, "demo-model")
        self.assertEqual(response.parts[0].part_kind, "text")
        self.assertEqual(cast(TextPart, response.parts[0]).content, "adapter response")

    async def test_request_collapses_text_only_assistant_history_parts_to_string_content(self) -> None:
        cases = [
            (
                "text_only",
                ModelResponse(parts=[TextPart(content="an"), TextPart(content="swer")]),
                AssistantPromptMessage(content="answer"),
            ),
            (
                "thinking_and_text",
                ModelResponse(parts=[ThinkingPart(content="plan"), TextPart(content="answer")]),
                AssistantPromptMessage(content="answer"),
            ),
            (
                "thinking_and_tool_call",
                ModelResponse(
                    parts=[
                        ThinkingPart(content="plan"),
                        ToolCallPart(tool_name="weather", args='{"city":"Paris"}', tool_call_id="tool-1"),
                    ]
                ),
                AssistantPromptMessage(
                    content="",
                    tool_calls=[_tool_call("weather", '{"city":"Paris"}', call_id="tool-1")],
                ),
            ),
            ("thinking_only", ModelResponse(parts=[ThinkingPart(content="plan")]), None),
            (
                "deepseek_thinking_and_text",
                ModelResponse(
                    parts=[
                        ThinkingPart(content="\n<!--dify-deepseek-reasoning-->plan\n"),
                        TextPart(content="PUBLIC_ANSWER"),
                    ]
                ),
                AssistantPromptMessage(content="<think>\n<!--dify-deepseek-reasoning-->plan\n</think>PUBLIC_ANSWER"),
            ),
            (
                "deepseek_thinking_and_tool_call",
                ModelResponse(
                    parts=[
                        ThinkingPart(content="\n<!--dify-deepseek-reasoning-->plan\n"),
                        ToolCallPart(tool_name="weather", args='{"city":"Paris"}', tool_call_id="tool-1"),
                    ]
                ),
                AssistantPromptMessage(
                    content="<think>\n<!--dify-deepseek-reasoning-->plan\n</think>",
                    tool_calls=[_tool_call("weather", '{"city":"Paris"}', call_id="tool-1")],
                ),
            ),
            (
                "deepseek_thinking_preserves_payload_newlines",
                ModelResponse(parts=[ThinkingPart(content="\n<!--dify-deepseek-reasoning-->\nline 1\n\n")]),
                AssistantPromptMessage(content="<think>\n<!--dify-deepseek-reasoning-->\nline 1\n\n</think>"),
            ),
            (
                "deepseek_thinking_without_transport_newlines",
                ModelResponse(parts=[ThinkingPart(content="<!--dify-deepseek-reasoning-->direct")]),
                AssistantPromptMessage(content="<think>\n<!--dify-deepseek-reasoning-->direct\n</think>"),
            ),
            (
                "unmarked_thinking_with_mid_string_marker",
                ModelResponse(parts=[ThinkingPart(content="Check <!--dify-deepseek-reasoning--> in logs")]),
                None,
            ),
            (
                "unmarked_thinking_with_mid_string_marker_and_text",
                ModelResponse(
                    parts=[
                        ThinkingPart(content="Check <!--dify-deepseek-reasoning--> in logs"),
                        TextPart(content="answer"),
                    ]
                ),
                AssistantPromptMessage(content="answer"),
            ),
            (
                "unmarked_thinking_with_extra_leading_newlines",
                ModelResponse(parts=[ThinkingPart(content="\n\n<!--dify-deepseek-reasoning-->plan\n")]),
                None,
            ),
            (
                "unmarked_thinking_with_extra_leading_newlines_and_text",
                ModelResponse(
                    parts=[
                        ThinkingPart(content="\n\n<!--dify-deepseek-reasoning-->plan\n"),
                        TextPart(content="answer"),
                    ]
                ),
                AssistantPromptMessage(content="answer"),
            ),
        ]

        for name, history, expected_message in cases:
            for stream in (False, True):
                with self.subTest(name=name, stream=stream):
                    follow_up = (
                        ModelRequest(parts=[ToolReturnPart(tool_name="weather", content="18C", tool_call_id="tool-1")])
                        if history.tool_calls
                        else ModelRequest(parts=[UserPromptPart("follow up")])
                    )
                    messages = [ModelRequest(parts=[UserPromptPart("initial request")]), history, follow_up]
                    original_history = ModelMessagesTypeAdapter.dump_json(messages)

                    def handler(request: httpx.Request) -> httpx.Response:
                        payload = json.loads(request.content)
                        prompt_messages = payload["target"]["prompt_messages"]
                        expected_roles = ["user"]
                        if expected_message is not None:
                            expected_roles.append("assistant")
                        expected_roles.append("tool" if history.tool_calls else "user")
                        self.assertEqual([message["role"] for message in prompt_messages], expected_roles)
                        if expected_message is not None:
                            self.assertEqual(prompt_messages[1]["content"], expected_message.content)
                            self.assertEqual(
                                prompt_messages[1]["tool_calls"],
                                [call.model_dump(mode="json") for call in expected_message.tool_calls],
                            )
                        if history.tool_calls:
                            self.assertEqual(prompt_messages[-1]["tool_call_id"], "tool-1")
                            self.assertEqual(prompt_messages[-1]["content"], "18C")
                        return build_stream_response(*single_text_chunk("adapter response"))

                    async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                        response = await self.invoke_adapter(messages, stream=stream)

                    self.assertEqual(response.text, "adapter response")
                    self.assertEqual(ModelMessagesTypeAdapter.dump_json(messages), original_history)

    async def _assert_streaming_tool_round_thinking_replay(
        self,
        *,
        plugin_id: str,
        model_provider: str,
        contents: list[str],
        content_list: bool,
        expected_part_kinds: list[str],
        expected_thinking: str,
        expected_first_text: str | None,
        expected_replayed_content: str,
    ) -> None:
        tool_call = _tool_call("weather", '{"city":"Paris"}', call_id="tool-1")
        requests: list[dict[str, object]] = []
        chunks = [
            LLMResultChunk(
                model="demo-model",
                delta=LLMResultChunkDelta(
                    index=index,
                    message=AssistantPromptMessage(
                        content=[TextPromptMessageContent(data=content)] if content_list else content,
                    ),
                ),
            )
            for index, content in enumerate(contents)
        ]
        chunks.append(_tool_chunk(tool_call, index=len(contents), finish_reason="tool_calls"))

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(json.loads(request.content))
            if len(requests) == 1:
                return build_stream_response(*chunks)
            return build_stream_response(*single_text_chunk("The temperature is 18C."))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(plugin_id=plugin_id),
                model_provider=model_provider,
            )
            messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("Check the weather in Paris.")])]
            async with adapter.request_stream(messages, None, ModelRequestParameters()) as stream:
                _ = [event async for event in stream]
                first_response = stream.get()

            self.assertEqual([part.part_kind for part in first_response.parts], expected_part_kinds)
            self.assertEqual(cast(ThinkingPart, first_response.parts[0]).content, expected_thinking)
            self.assertEqual(first_response.text, expected_first_text)
            self.assertEqual(first_response.finish_reason, "tool_call")
            self.assertEqual(first_response.tool_calls[0].tool_name, "weather")
            self.assertEqual(first_response.tool_calls[0].args, '{"city":"Paris"}')
            self.assertEqual(first_response.tool_calls[0].tool_call_id, "tool-1")
            messages.extend(
                [
                    first_response,
                    ModelRequest(parts=[ToolReturnPart(tool_name="weather", content="18C", tool_call_id="tool-1")]),
                ]
            )
            original_history = ModelMessagesTypeAdapter.dump_json(messages)
            async with adapter.request_stream(messages, None, ModelRequestParameters()) as stream:
                _ = [event async for event in stream]
                second_response = stream.get()

        self.assertEqual(len(requests), 2)
        self.assertTrue(all(cast(dict[str, object], request["target"])["stream"] for request in requests))
        prompt_messages = cast(
            list[dict[str, object]],
            cast(dict[str, object], requests[1]["target"])["prompt_messages"],
        )
        self.assertEqual([message["role"] for message in prompt_messages], ["user", "assistant", "tool"])
        self.assertEqual(prompt_messages[1]["content"], expected_replayed_content)
        self.assertEqual(prompt_messages[1]["tool_calls"], [tool_call.model_dump(mode="json")])
        self.assertEqual(prompt_messages[2]["name"], "weather")
        self.assertEqual(prompt_messages[2]["tool_call_id"], "tool-1")
        self.assertEqual(prompt_messages[2]["content"], "18C")
        self.assertEqual(second_response.text, "The temperature is 18C.")
        self.assertEqual(ModelMessagesTypeAdapter.dump_json(messages), original_history)

    async def test_request_stream_replays_deepseek_thinking_in_tool_round_trip(self) -> None:
        contents = [
            "<th",
            "ink>\n<!",
            "--dify-deep",
            "seek-reasoning-->",
            "\nInspect &lt;/think&gt; and &lt;!--dify-",
            "deepseek-reasoning--&gt; safely.\n",
            "\n</th",
            "ink>PUBLIC_",
            "ANSWER",
        ]
        expected_thinking = (
            "\n<!--dify-deepseek-reasoning-->"
            "\nInspect &lt;/think&gt; and &lt;!--dify-deepseek-reasoning--&gt; safely.\n\n"
        )
        expected_content = (
            "<think>\n<!--dify-deepseek-reasoning-->"
            "\nInspect &lt;/think&gt; and &lt;!--dify-deepseek-reasoning--&gt; safely.\n\n</think>PUBLIC_ANSWER"
        )
        for content_list in (False, True):
            with self.subTest(content_list=content_list):
                await self._assert_streaming_tool_round_thinking_replay(
                    plugin_id="langgenius/deepseek",
                    model_provider="deepseek",
                    contents=contents,
                    content_list=content_list,
                    expected_part_kinds=["thinking", "text", "tool-call"],
                    expected_thinking=expected_thinking,
                    expected_first_text="PUBLIC_ANSWER",
                    expected_replayed_content=expected_content,
                )

    async def test_request_stream_omits_unmarked_thinking_in_active_tool_round_trip(self) -> None:
        cases = [
            (
                "thinking_only",
                ["<th", "ink>private ", "plan</thi", "nk>"],
                ["thinking", "tool-call"],
                None,
                "",
            ),
            (
                "thinking_and_text",
                ["<th", "ink>private ", "plan</thi", "nk>Checking ", "weather"],
                ["thinking", "text", "tool-call"],
                "Checking weather",
                "Checking weather",
            ),
        ]
        for name, contents, expected_part_kinds, expected_first_text, expected_replayed_content in cases:
            for content_list in (False, True):
                with self.subTest(name=name, content_list=content_list):
                    await self._assert_streaming_tool_round_thinking_replay(
                        plugin_id="langgenius/openai",
                        model_provider="openai",
                        contents=contents,
                        content_list=content_list,
                        expected_part_kinds=expected_part_kinds,
                        expected_thinking="private plan",
                        expected_first_text=expected_first_text,
                        expected_replayed_content=expected_replayed_content,
                    )

    async def test_request_omits_empty_assistant_history_when_response_has_no_content_or_tool_calls(self) -> None:
        messages = [
            ModelRequest(parts=[SystemPromptPart("request system"), UserPromptPart("hello")]),
            ModelResponse(parts=[]),
            ModelRequest(parts=[UserPromptPart("follow up")]),
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content.decode("utf-8"))
            prompt_messages = payload["target"]["prompt_messages"]

            self.assertEqual([message["role"] for message in prompt_messages], ["system", "user", "user"])
            self.assertEqual(prompt_messages[2]["content"], "follow up")

            return build_stream_response(*single_text_chunk("adapter response", prompt_tokens=11, completion_tokens=7))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            response = await adapter.request(
                messages,
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            )

        self.assertEqual(response.model_name, "demo-model")
        self.assertEqual(response.parts[0].part_kind, "text")
        self.assertEqual(cast(TextPart, response.parts[0]).content, "adapter response")

    async def test_provider_does_not_close_external_http_client(self) -> None:
        http_client = httpx.AsyncClient(trust_env=False)
        provider = self.make_provider(http_client=http_client)

        self.assertEqual(provider.name, "DifyAPI/langgenius/openai")
        self.assertIs(provider.client.http_client, http_client)
        async with provider:
            pass

        self.assertFalse(http_client.is_closed)
        await http_client.aclose()

    async def test_request_returns_a_response(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(*single_text_chunk("adapter response", prompt_tokens=11, completion_tokens=7))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            response = await adapter.request(
                [ModelRequest(parts=[UserPromptPart("hello")])],
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            )

        self.assertEqual(response.model_name, "demo-model")
        self.assertEqual(response.parts[0].part_kind, "text")
        self.assertEqual(cast(TextPart, response.parts[0]).content, "adapter response")
        self.assertEqual(response.usage.input_tokens, 11)
        self.assertEqual(response.usage.output_tokens, 7)

    async def test_request_stream_closes_gateway_body_after_natural_eof_and_records_usage(self) -> None:
        body = _TrackingResponseBody(_stream_lifecycle_payloads())
        adapter = self.make_streaming_adapter(body)

        async with adapter.request_stream(
            [ModelRequest(parts=[UserPromptPart("hello")])],
            model_settings=None,
            model_request_parameters=ModelRequestParameters(),
        ) as stream:
            events = [event async for event in stream]

        self.assertTrue(events)
        self.assertEqual(body.close_count, 1)
        usage = adapter.accumulated_usage
        self.assertIsNotNone(usage)
        assert usage is not None
        self.assertEqual(usage.prompt_tokens, 6)
        self.assertEqual(usage.completion_tokens, 4)

    def _record_text_or_thinking_event(
        self,
        streamed_parts: list[tuple[str, str]],
        event: object,
    ) -> None:
        if isinstance(event, PartStartEvent):
            assert isinstance(event.part, TextPart | ThinkingPart)
            streamed_parts.append((event.part.part_kind, event.part.content))
        elif isinstance(event, PartDeltaEvent):
            assert isinstance(event.delta, TextPartDelta | ThinkingPartDelta)
            previous_kind, previous_content = streamed_parts[event.index]
            self.assertEqual(event.delta.part_delta_kind, previous_kind)
            streamed_parts[event.index] = (
                previous_kind,
                previous_content + (event.delta.content_delta or ""),
            )

    async def test_request_stream_flushes_pending_thinking_tags_only_after_natural_eof(self) -> None:
        inflight_usage = make_usage(prompt_tokens=6, completion_tokens=2)
        final_usage = make_usage(prompt_tokens=6, completion_tokens=4)
        cases = [
            ("answer</thi", "text", "answer"),
            ("<think>plan</thi", "thinking", "plan"),
        ]
        for content, part_kind, initial_content in cases:
            for content_list in (False, True):
                for stop_early in (False, True):
                    with self.subTest(
                        content=content,
                        content_list=content_list,
                        stop_early=stop_early,
                    ):
                        chunks = [
                            LLMResultChunk(
                                model="demo-model",
                                delta=LLMResultChunkDelta(
                                    index=0,
                                    message=AssistantPromptMessage(
                                        content=[TextPromptMessageContent(data=content)] if content_list else content,
                                    ),
                                    usage=inflight_usage,
                                ),
                            ),
                            LLMResultChunk(
                                model="demo-model",
                                delta=LLMResultChunkDelta(
                                    index=1,
                                    message=AssistantPromptMessage(content=""),
                                    usage=final_usage,
                                    finish_reason="stop",
                                ),
                            ),
                        ]
                        body = _TrackingResponseBody([build_stream_response(chunk).content for chunk in chunks])
                        adapter = self.make_streaming_adapter(body)
                        streamed_parts: list[tuple[str, str]] = []

                        async with adapter.request_stream(
                            [ModelRequest(parts=[UserPromptPart("hello")])], None, ModelRequestParameters()
                        ) as stream:
                            async for event in stream:
                                # Final part snapshots can mask a missing flush delta.
                                self._record_text_or_thinking_event(streamed_parts, event)
                                if stop_early:
                                    break

                        response = stream.get()
                        expected_parts = [(part_kind, initial_content if stop_early else initial_content + "</thi")]
                        self.assertEqual(streamed_parts, expected_parts)
                        self.assertEqual(
                            [(part.part_kind, cast(TextPart | ThinkingPart, part).content) for part in response.parts],
                            expected_parts,
                        )
                        self.assertEqual(body.close_count, 1)
                        self.assertEqual(adapter.accumulated_usage, inflight_usage if stop_early else final_usage)

    async def test_request_stream_closes_gateway_body_after_consumer_error_without_masking_it(self) -> None:
        body = _TrackingResponseBody(
            _stream_lifecycle_payloads(usage_in_first_chunk=True),
            close_error=RuntimeError("gateway response close failed"),
        )
        adapter = self.make_streaming_adapter(body)
        original_error = RuntimeError("consumer failed")

        with self.assertRaises(RuntimeError) as context:
            async with adapter.request_stream(
                [ModelRequest(parts=[UserPromptPart("hello")])],
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            ) as stream:
                event_count = 0
                async for _event in stream:
                    event_count += 1
                    break
                self.assertEqual(event_count, 1)
                self.assertEqual(stream.usage.input_tokens, 6)
                raise original_error

        self.assertIs(context.exception, original_error)
        self.assertEqual(body.close_count, 1)
        self.assertIn("gateway response close failed", "\n".join(original_error.__notes__))
        self.assertEqual(adapter.accumulated_usage, make_usage(prompt_tokens=6, completion_tokens=4))

    async def test_request_stream_closes_gateway_body_when_cancelled(self) -> None:
        for close_error in (None, RuntimeError("gateway response close failed")):
            with self.subTest(close_error=close_error):
                body = _TrackingResponseBody(
                    _stream_lifecycle_payloads(usage_in_first_chunk=True),
                    close_error=close_error,
                )
                adapter = self.make_streaming_adapter(body)
                started = asyncio.Event()
                # Keep a strong reference so CPython GC cannot hide missing deterministic cleanup.
                held_streams: list[object] = []

                async def consume_until_cancelled() -> None:
                    async with adapter.request_stream(
                        [ModelRequest(parts=[UserPromptPart("hello")])],
                        model_settings=None,
                        model_request_parameters=ModelRequestParameters(),
                    ) as stream:
                        held_streams.append(stream)
                        event_count = 0
                        async for _event in stream:
                            event_count += 1
                            break
                        self.assertEqual(event_count, 1)
                        self.assertEqual(stream.usage.input_tokens, 6)
                        started.set()
                        await asyncio.Event().wait()

                task = asyncio.create_task(consume_until_cancelled())
                await asyncio.wait_for(started.wait(), timeout=1)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError) as context:
                    await task

                self.assertTrue(task.cancelled())
                self.assertTrue(held_streams)
                self.assertEqual(body.close_count, 1)
                self.assertEqual(adapter.accumulated_usage, make_usage(prompt_tokens=6, completion_tokens=4))
                if close_error is not None:
                    self.assertIn(str(close_error), "\n".join(context.exception.__notes__))

    async def test_request_stream_closes_gateway_body_after_caller_breaks(self) -> None:
        for usage_in_first_chunk in (False, True):
            with self.subTest(usage_in_first_chunk=usage_in_first_chunk):
                body = _TrackingResponseBody(_stream_lifecycle_payloads(usage_in_first_chunk=usage_in_first_chunk))
                adapter = self.make_streaming_adapter(body)
                event_count = 0

                async with adapter.request_stream(
                    [ModelRequest(parts=[UserPromptPart("hello")])],
                    model_settings=None,
                    model_request_parameters=ModelRequestParameters(),
                ) as stream:
                    async for _event in stream:
                        event_count += 1
                        break

                self.assertEqual(event_count, 1)
                self.assertEqual(body.close_count, 1)
                if usage_in_first_chunk:
                    self.assertEqual(adapter.accumulated_usage, make_usage(prompt_tokens=6, completion_tokens=4))
                else:
                    self.assertIsNone(adapter.accumulated_usage)

    async def test_request_stream_propagates_gateway_close_error_after_caller_breaks(self) -> None:
        close_errors = [
            (RuntimeError("gateway response close failed on caller break"), RuntimeError, None),
            (httpx.ReadError("gateway response close failed on caller break"), ModelHTTPError, 503),
            (httpx.ReadTimeout("gateway response close timed out on caller break"), ModelHTTPError, 504),
        ]
        for close_error, error_type, status_code in close_errors:
            with self.subTest(close_error=close_error):
                body = _TrackingResponseBody(
                    _stream_lifecycle_payloads(usage_in_first_chunk=True),
                    close_error=close_error,
                )
                adapter = self.make_streaming_adapter(body)

                with self.assertRaises(error_type) as context:
                    async with adapter.request_stream(
                        [ModelRequest(parts=[UserPromptPart("hello")])],
                        model_settings=None,
                        model_request_parameters=ModelRequestParameters(),
                    ) as stream:
                        event_count = 0
                        async for _event in stream:
                            event_count += 1
                            break
                        self.assertEqual(event_count, 1)
                        self.assertEqual(stream.usage.input_tokens, 6)

                if isinstance(context.exception, ModelHTTPError):
                    self.assertEqual(context.exception.status_code, status_code)
                    self.assertIs(context.exception.__cause__, close_error)
                else:
                    self.assertIs(context.exception, close_error)
                self.assertEqual(body.close_count, 1)
                self.assertEqual(adapter.accumulated_usage, make_usage(prompt_tokens=6, completion_tokens=4))

    async def test_request_closes_gateway_body_after_mapping_error_without_masking_it(self) -> None:
        chunks = [
            LLMResultChunk(
                model="demo-model",
                delta=LLMResultChunkDelta(
                    index=0,
                    message=AssistantPromptMessage(
                        content=[TextPromptMessageContent(data="before<think>plan</thi")],
                    ),
                    usage=make_usage(),
                ),
            ),
            LLMResultChunk(
                model="demo-model",
                delta=LLMResultChunkDelta(
                    index=1,
                    message=AssistantPromptMessage(
                        content=[
                            ImagePromptMessageContent(
                                format="png",
                                mime_type="image/png",
                                url="https://example.com/assistant.png",
                            ),
                        ],
                    ),
                ),
            ),
        ]
        for stream_response in (False, True):
            for close_error in (None, RuntimeError("gateway response close failed")):
                with self.subTest(stream=stream_response, close_error=close_error):
                    body = _TrackingResponseBody(
                        [build_stream_response(chunk).content for chunk in chunks],
                        close_error=close_error,
                    )
                    adapter = self.make_streaming_adapter(body)

                    with self.assertRaisesRegex(UnexpectedModelBehavior, "URL-based assistant multimodal") as context:
                        messages = [ModelRequest(parts=[UserPromptPart("hello")])]
                        if stream_response:
                            streamed_parts: list[tuple[str, str]] = []
                            async with adapter.request_stream(
                                messages, None, ModelRequestParameters()
                            ) as streamed_response:
                                async for event in streamed_response:
                                    self._record_text_or_thinking_event(streamed_parts, event)
                        else:
                            await adapter.request(messages, None, ModelRequestParameters())

                    if stream_response:
                        expected_parts = [("text", "before"), ("thinking", "plan")]
                        self.assertEqual(streamed_parts, expected_parts)
                        self.assertEqual(
                            [
                                (part.part_kind, cast(TextPart | ThinkingPart, part).content)
                                for part in streamed_response.get().parts
                            ],
                            expected_parts,
                        )
                    self.assertEqual(body.close_count, 1)
                    self.assertEqual(adapter.accumulated_usage, make_usage())
                    if close_error is not None:
                        self.assertIn(str(close_error), "\n".join(context.exception.__notes__))

    async def test_request_preserves_cancellation_while_waiting_for_gateway_data(self) -> None:
        for stream_response in (False, True):
            for close_error in (None, RuntimeError("gateway response close failed")):
                with self.subTest(stream=stream_response, close_error=close_error):
                    read_started = asyncio.Event()

                    class WaitingResponseBody(_TrackingResponseBody):
                        async def __aiter__(self) -> AsyncGenerator[bytes, None]:
                            async for payload in super().__aiter__():
                                yield payload
                            read_started.set()
                            await asyncio.Event().wait()

                    body = WaitingResponseBody(
                        _stream_lifecycle_payloads(usage_in_first_chunk=True)[:1],
                        close_error=close_error,
                    )
                    adapter = self.make_streaming_adapter(body)
                    # Keep a strong reference so CPython GC cannot hide missing deterministic cleanup.
                    held_streams: list[object] = []

                    async def consume_until_cancelled() -> None:
                        messages = [ModelRequest(parts=[UserPromptPart("hello")])]
                        if stream_response:
                            async with adapter.request_stream(messages, None, ModelRequestParameters()) as stream:
                                held_streams.append(stream)
                                async for _event in stream:
                                    self.assertEqual(stream.usage.input_tokens, 6)
                        else:
                            await adapter.request(messages, None, ModelRequestParameters())

                    task = asyncio.create_task(consume_until_cancelled())
                    await asyncio.wait_for(read_started.wait(), timeout=1)
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError) as context:
                        await task

                    self.assertTrue(task.cancelled())
                    self.assertEqual(body.close_count, 1)
                    self.assertEqual(adapter.accumulated_usage, make_usage(prompt_tokens=6, completion_tokens=4))
                    if close_error is not None:
                        self.assertIn(str(close_error), "\n".join(context.exception.__notes__))

    async def test_request_preserves_gateway_error_when_closing_also_fails(self) -> None:
        payloads = [
            (build_stream_error("UnknownProviderError", "gateway failed").content, ModelAPIError, "gateway failed"),
            (build_stream_error("InvokeRateLimitError", "too many").content, ModelHTTPError, "too many"),
            (b'data: {"code": 0, "message": "", "data": null}\n\n', UnexpectedModelBehavior, "empty stream item"),
        ]
        for payload, error_type, message in payloads:
            with self.subTest(error_type=error_type):
                close_error = RuntimeError("gateway response close failed")
                body = _TrackingResponseBody(
                    [_stream_lifecycle_payloads(usage_in_first_chunk=True)[0], payload],
                    close_error=close_error,
                )
                adapter = self.make_streaming_adapter(body)

                with self.assertRaisesRegex(error_type, message) as context:
                    await adapter.request(
                        [ModelRequest(parts=[UserPromptPart("hello")])],
                        None,
                        ModelRequestParameters(),
                    )

                self.assertEqual(body.close_count, 1)
                self.assertIn(str(close_error), "\n".join(context.exception.__notes__))
                self.assertEqual(adapter.accumulated_usage, make_usage(prompt_tokens=6, completion_tokens=4))

    async def test_request_stream_propagates_cancellation_arriving_during_cleanup(self) -> None:
        for failure_source in ("consumer", "gateway"):
            with self.subTest(failure_source=failure_source):
                close_started = asyncio.Event()

                class ClosingResponseBody(_TrackingResponseBody):
                    async def aclose(self) -> None:
                        self.close_count += 1
                        close_started.set()
                        await asyncio.Event().wait()

                payloads = _stream_lifecycle_payloads(usage_in_first_chunk=True)
                if failure_source == "gateway":
                    payloads[1] = build_stream_error("UnknownProviderError", "gateway failed").content
                body = ClosingResponseBody(payloads)
                adapter = self.make_streaming_adapter(body)
                # Keep a strong reference so CPython GC cannot hide missing deterministic cleanup.
                held_streams: list[object] = []

                async def consume_until_cleanup() -> None:
                    async with adapter.request_stream(
                        [ModelRequest(parts=[UserPromptPart("hello")])], None, ModelRequestParameters()
                    ) as stream:
                        held_streams.append(stream)
                        async for _event in stream:
                            self.assertEqual(stream.usage.input_tokens, 6)
                            if failure_source == "consumer":
                                raise RuntimeError("consumer failed")

                task = asyncio.create_task(consume_until_cleanup())
                await asyncio.wait_for(close_started.wait(), timeout=1)
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

                self.assertTrue(task.cancelled())
                self.assertTrue(held_streams)
                self.assertEqual(body.close_count, 1)
                self.assertEqual(adapter.accumulated_usage, make_usage(prompt_tokens=6, completion_tokens=4))

    async def test_request_stream_splits_embedded_thinking_tags_from_text_content_parts(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=AssistantPromptMessage(
                            content=[TextPromptMessageContent(data="before<think>reasoning")],
                            tool_calls=[],
                        ),
                    ),
                ),
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=1,
                        message=AssistantPromptMessage(
                            content=[TextPromptMessageContent(data=" continues</think>after")],
                            tool_calls=[],
                        ),
                    ),
                ),
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=2,
                        message=AssistantPromptMessage(content="", tool_calls=[]),
                        usage=make_usage(prompt_tokens=6, completion_tokens=4),
                        finish_reason="stop",
                    ),
                ),
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            async with adapter.request_stream(
                [ModelRequest(parts=[UserPromptPart("hello")])],
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            ) as stream:
                events = [event async for event in stream]
                response = stream.get()

        self.assertTrue(events)
        self.assertEqual([part.part_kind for part in response.parts], ["text", "thinking", "text"])
        self.assertEqual(cast(TextPart, response.parts[0]).content, "before")
        self.assertEqual(cast(ThinkingPart, response.parts[1]).content, "reasoning continues")
        self.assertEqual(cast(TextPart, response.parts[2]).content, "after")

    async def test_request_normalizes_embedded_thinking_tags_across_chunk_content_forms(self) -> None:
        cases = [
            ("bare_close", ["</think>"], []),
            ("padded_close", ["\n\n</think>"], [("text", "\n\n")]),
            ("inline_close", ["before</think>after"], [("text", "beforeafter")]),
            (
                "close_after_thinking",
                ["<think>reasoning</think>\n\n</think>answer"],
                [("thinking", "reasoning"), ("text", "\n\nanswer")],
            ),
            (
                "close_before_thinking",
                ["before</think>middle<think>reasoning</think>after"],
                [("text", "beforemiddle"), ("thinking", "reasoning"), ("text", "after")],
            ),
            ("split_close", ["</th", "ink>after"], [("text", "after")]),
            (
                "split_open_and_close",
                ["<th", "ink>reasoning</thi", "nk>answer"],
                [("thinking", "reasoning"), ("text", "answer")],
            ),
            (
                "character_chunks",
                list("<think>reasoning</think></think>answer"),
                [("thinking", "reasoning"), ("text", "answer")],
            ),
            ("non_tag", ["a < b </div >"], [("text", "a < b </div >")]),
            ("incomplete_close_at_eof", ["</thi"], [("text", "</thi")]),
            ("incomplete_open_at_eof", ["before<th"], [("text", "before<th")]),
            (
                "incomplete_close_in_thinking_at_eof",
                ["<think>reasoning</thi"],
                [("thinking", "reasoning</thi")],
            ),
            (
                "thinking_whitespace",
                ["<think>\nreasoning\n</think>answer"],
                [("thinking", "\nreasoning\n"), ("text", "answer")],
            ),
            (
                "earlier_lt_before_split_stray_close",
                ["a < b </th", "ink>after"],
                [("text", "a < b after")],
            ),
            (
                "earlier_lt_before_split_close_in_thinking",
                ["<think>a < b </th", "ink>after"],
                [("thinking", "a < b "), ("text", "after")],
            ),
            (
                "earlier_lt_before_split_open",
                ["a < b <th", "ink>plan</think>after"],
                [("text", "a < b "), ("thinking", "plan"), ("text", "after")],
            ),
            (
                "false_prefix_recovery_in_text",
                ["<th>cell</th", ">"],
                [("text", "<th>cell</th>")],
            ),
            (
                "false_prefix_recovery_in_thinking",
                ["<think><th>cell</th", ">plan</think>after"],
                [("thinking", "<th>cell</th>plan"), ("text", "after")],
            ),
        ]

        for name, contents, expected_parts in cases:
            for stream in (False, True):
                for content_list in (False, True):
                    with self.subTest(name=name, stream=stream, content_list=content_list):
                        chunks = [
                            LLMResultChunk(
                                model="demo-model",
                                delta=LLMResultChunkDelta(
                                    index=index,
                                    message=AssistantPromptMessage(
                                        content=[TextPromptMessageContent(data=content)] if content_list else content,
                                    ),
                                ),
                            )
                            for index, content in enumerate(contents)
                        ]

                        def handler(_request: httpx.Request) -> httpx.Response:
                            return build_stream_response(*chunks)

                        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                            response = await self.invoke_adapter(
                                [ModelRequest(parts=[UserPromptPart("hello")])], stream=stream
                            )

                        self.assertEqual(
                            [(part.part_kind, cast(TextPart | ThinkingPart, part).content) for part in response.parts],
                            expected_parts,
                        )

    async def test_request_preserves_assistant_multimodal_content_handling(self) -> None:
        media_types = [
            (ImagePromptMessageContent, "png", "image/png"),
            (AudioPromptMessageContent, "wav", "audio/wav"),
            (VideoPromptMessageContent, "mp4", "video/mp4"),
            (DocumentPromptMessageContent, "pdf", "application/pdf"),
        ]
        for content_type, file_format, mime_type in media_types:
            for source in ("base64", "empty", "url"):
                for stream in (False, True):
                    with self.subTest(mime_type=mime_type, source=source, stream=stream):
                        content = content_type(
                            format=file_format,
                            mime_type=mime_type,
                            base64_data="aGVsbG8=" if source == "base64" else "",
                            url="https://example.com/file" if source == "url" else "",
                        )

                        def handler(_request: httpx.Request) -> httpx.Response:
                            return build_stream_response(
                                LLMResultChunk(
                                    model="demo-model",
                                    delta=LLMResultChunkDelta(
                                        index=0,
                                        message=AssistantPromptMessage(
                                            content=[
                                                TextPromptMessageContent(data="before"),
                                                content,
                                                TextPromptMessageContent(data="after"),
                                            ]
                                        ),
                                    ),
                                )
                            )

                        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                            messages = [ModelRequest(parts=[UserPromptPart("hello")])]
                            if source == "url":
                                with self.assertRaisesRegex(UnexpectedModelBehavior, "URL-based assistant multimodal"):
                                    await self.invoke_adapter(messages, stream=stream)
                                continue
                            response = await self.invoke_adapter(messages, stream=stream)

                        if source == "empty":
                            self.assertEqual([part.part_kind for part in response.parts], ["text"])
                            self.assertEqual(response.text, "beforeafter")
                        else:
                            self.assertEqual([part.part_kind for part in response.parts], ["text", "file", "text"])
                            self.assertEqual(cast(TextPart, response.parts[0]).content, "before")
                            self.assertEqual(cast(TextPart, response.parts[2]).content, "after")
                            file_part = cast(FilePart, response.parts[1])
                            self.assertEqual(file_part.content.data, b"hello")
                            self.assertEqual(file_part.content.media_type, mime_type)

    async def test_request_stream_yields_response_parts_and_usage(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=AssistantPromptMessage(content="hello ", tool_calls=[]),
                    ),
                ),
                _tool_chunk(_tool_call("weather", '{"city":"Paris"}', call_id="call-1")),
                LLMResultChunk(
                    model="demo-model",
                    delta=LLMResultChunkDelta(
                        index=2,
                        message=AssistantPromptMessage(content="world", tool_calls=[]),
                        usage=make_usage(prompt_tokens=6, completion_tokens=4),
                        finish_reason="tool_calls",
                    ),
                ),
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            async with adapter.request_stream(
                [ModelRequest(parts=[UserPromptPart("hello")])],
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            ) as stream:
                events = [event async for event in stream]
                response = stream.get()

        self.assertTrue(events)
        self.assertEqual(response.usage.input_tokens, 6)
        self.assertEqual(response.usage.output_tokens, 4)
        self.assertEqual(response.finish_reason, "tool_call")
        self.assertEqual([part.part_kind for part in response.parts], ["text", "tool-call", "text"])
        self.assertEqual(cast(TextPart, response.parts[0]).content, "hello ")
        self.assertEqual(response.tool_calls[0].tool_name, "weather")
        self.assertEqual(cast(TextPart, response.parts[2]).content, "world")

    async def test_request_stream_maps_provider_native_finish_reasons(self) -> None:
        cases = {
            # stop
            "stop": "stop",
            "end_turn": "stop",
            "End_Turn": "stop",
            " end_turn ": "stop",
            "stop_sequence": "stop",
            "compaction": "stop",
            "completed": "stop",
            "complete": "stop",
            "eos_token": "stop",
            # length
            "length": "length",
            "max_tokens": "length",
            "MAX_TOKENS": "length",
            "max_output_tokens": "length",
            "model_context_window_exceeded": "length",
            "model_length": "length",
            "continuation": "length",
            "CONTINUATION": "length",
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
            "SAFETY": "content_filter",
            "recitation": "content_filter",
            "RECITATION": "content_filter",
            "blocklist": "content_filter",
            "BLOCKLIST": "content_filter",
            "prohibited_content": "content_filter",
            "PROHIBITED_CONTENT": "content_filter",
            "spii": "content_filter",
            "SPII": "content_filter",
            "image_safety": "content_filter",
            "IMAGE_SAFETY": "content_filter",
            "image_prohibited_content": "content_filter",
            "IMAGE_PROHIBITED_CONTENT": "content_filter",
            "image_recitation": "content_filter",
            "IMAGE_RECITATION": "content_filter",
            "model_armor": "content_filter",
            "MODEL_ARMOR": "content_filter",
            "sensitive": "content_filter",
            # error and unknown fallback
            "error": "error",
            "something_else": "error",
        }
        for raw, expected in cases.items():
            with self.subTest(finish_reason=raw):

                def handler(_request: httpx.Request, raw: str = raw) -> httpx.Response:
                    return build_stream_response(
                        LLMResultChunk(
                            model="demo-model",
                            delta=LLMResultChunkDelta(
                                index=0,
                                message=AssistantPromptMessage(content="hi", tool_calls=[]),
                                finish_reason=raw,
                            ),
                        )
                    )

                async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                    response = await self.invoke_adapter(
                        [ModelRequest(parts=[UserPromptPart("hello")])],
                        stream=True,
                        model_provider="anthropic",
                    )

                self.assertEqual(response.finish_reason, expected)

    async def test_request_stream_ignores_blank_and_trailing_empty_finish_reasons(self) -> None:
        for blank in ("", "   "):
            with self.subTest(standalone_blank=blank):

                def handler(_request: httpx.Request, blank: str = blank) -> httpx.Response:
                    return build_stream_response(
                        LLMResultChunk(
                            model="demo-model",
                            delta=LLMResultChunkDelta(
                                index=0,
                                message=AssistantPromptMessage(content="hi", tool_calls=[]),
                                finish_reason=blank,
                            ),
                        )
                    )

                async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                    response = await self.invoke_adapter(
                        [ModelRequest(parts=[UserPromptPart("hello")])],
                        stream=True,
                        model_provider="anthropic",
                    )

                self.assertIsNone(response.finish_reason)

        for trailing in (None, "", "   "):
            with self.subTest(trailing_finish_reason=trailing):

                def handler(_request: httpx.Request, trailing: str | None = trailing) -> httpx.Response:
                    return build_stream_response(
                        LLMResultChunk(
                            model="demo-model",
                            delta=LLMResultChunkDelta(
                                index=0,
                                message=AssistantPromptMessage(content="hi", tool_calls=[]),
                                finish_reason="end_turn",
                            ),
                        ),
                        LLMResultChunk(
                            model="demo-model",
                            delta=LLMResultChunkDelta(
                                index=1,
                                message=AssistantPromptMessage(content="", tool_calls=[]),
                                usage=make_usage(5, 3),
                                finish_reason=trailing,
                            ),
                        ),
                    )

                async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                    response = await self.invoke_adapter(
                        [ModelRequest(parts=[UserPromptPart("hello")])],
                        stream=True,
                        model_provider="anthropic",
                    )

                self.assertEqual(response.finish_reason, "stop")
                self.assertEqual(response.usage.input_tokens, 5)
                self.assertEqual(response.usage.output_tokens, 3)

    async def test_agent_does_not_retry_empty_terminal_finish_reasons(self) -> None:
        cases: list[tuple[str, type[Exception]]] = [
            ("max_tokens", OutputTokenLimitExceeded),
            ("MAX_TOKENS", OutputTokenLimitExceeded),
            ("refusal", ContentFilterError),
            ("SAFETY", ContentFilterError),
            ("PROHIBITED_CONTENT", ContentFilterError),
            ("guardrail_intervened", ContentFilterError),
        ]
        for finish_reason, expected_error in cases:
            with self.subTest(finish_reason=finish_reason):
                requests: list[httpx.Request] = []

                def handler(request: httpx.Request, finish_reason: str = finish_reason) -> httpx.Response:
                    requests.append(request)
                    return build_stream_response(
                        LLMResultChunk(
                            model="demo-model",
                            delta=LLMResultChunkDelta(
                                index=0,
                                message=AssistantPromptMessage(content="", tool_calls=[]),
                                finish_reason=finish_reason,
                            ),
                        )
                    )

                async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                    adapter = DifyLLMAdapterModel("demo-model", self.make_provider(), model_provider="anthropic")
                    with self.assertRaises(expected_error):
                        await Agent(adapter).run("hello")

                self.assertEqual(len(requests), 1)

    async def test_request_stream_assigns_fallback_ids_to_tool_calls_without_ids(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(
                _tool_chunk(_tool_call("shell_run", '{"script":"lookup find"}', call_id=None), index=0),
                _tool_chunk(_tool_call("shell_run", '{"script":"lookup out"}', call_id=None), index=1),
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            async with adapter.request_stream(
                [ModelRequest(parts=[UserPromptPart("hello")])],
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            ) as stream:
                events = [event async for event in stream]
                response = stream.get()

        self.assertTrue(events)
        self.assertEqual([part.part_kind for part in response.parts], ["tool-call", "tool-call"])
        self.assertEqual([part.tool_call_id for part in response.tool_calls], ["chunk-0-tool-0", "chunk-1-tool-0"])
        self.assertEqual(
            [part.args for part in response.tool_calls],
            ['{"script":"lookup find"}', '{"script":"lookup out"}'],
        )
        self.assertEqual([part.provider_details for part in response.tool_calls], [None, None])

    async def test_request_stream_keeps_parallel_tool_calls_that_share_a_plugin_id(self) -> None:
        # Some plugins (e.g. Tongyi, or Ollama when the server omits ids) use the function name as the id.
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(
                _tool_chunk(
                    _tool_call("lookup", '{"query":"first"}'),
                    _tool_call("lookup", '{"query":"second"}'),
                    _tool_call("lookup", '{"query":"third"}'),
                ),
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            response = await self.invoke_adapter([ModelRequest(parts=[UserPromptPart("hello")])], stream=True)

        self.assertEqual([part.part_kind for part in response.parts], ["tool-call", "tool-call", "tool-call"])
        self.assertEqual([part.tool_call_id for part in response.tool_calls], ["lookup", "lookup-2", "lookup-3"])
        self.assertEqual(
            [part.args for part in response.tool_calls],
            ['{"query":"first"}', '{"query":"second"}', '{"query":"third"}'],
        )
        self.assertEqual(
            [part.provider_details for part in response.tool_calls],
            [
                None,
                {"dify_provider_tool_call_id": "lookup"},
                {"dify_provider_tool_call_id": "lookup"},
            ],
        )

    async def test_request_stream_updates_reemitted_tool_call_lists_in_place(self) -> None:
        # Cumulative list plugins re-send every call seen so far on each chunk, updating arguments in place.
        scenarios: list[
            tuple[
                str,
                list[ModelMessage],
                list[str],
                list[dict[str, object] | None],
            ]
        ] = [
            (
                "fresh_history",
                [ModelRequest(parts=[UserPromptPart("hello")])],
                ["plugin-call", "plugin-call-2"],
                [None, {"dify_provider_tool_call_id": "plugin-call"}],
            ),
            (
                "history_occupies_first_slot",
                [
                    ModelRequest(parts=[UserPromptPart("earlier")]),
                    ModelResponse(
                        parts=[
                            ToolCallPart(tool_name="search_docs", args='{"query":"old"}', tool_call_id="plugin-call")
                        ]
                    ),
                    ModelRequest(
                        parts=[
                            ToolReturnPart(tool_name="search_docs", content="old result", tool_call_id="plugin-call"),
                            UserPromptPart("follow up"),
                        ]
                    ),
                ],
                ["plugin-call-2", "plugin-call-3"],
                [
                    {"dify_provider_tool_call_id": "plugin-call"},
                    {"dify_provider_tool_call_id": "plugin-call"},
                ],
            ),
        ]

        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(
                _tool_chunk(_tool_call("search_docs", '{"query":"first-draft"}', call_id="plugin-call"), index=0),
                _tool_chunk(
                    _tool_call("search_docs", '{"query":"first-v2"}', call_id="plugin-call"),
                    _tool_call("search_docs", '{"query":"second-draft"}', call_id="plugin-call"),
                    index=1,
                ),
                _tool_chunk(
                    _tool_call("search_docs", '{"query":"first-final"}', call_id="plugin-call"),
                    _tool_call("search_docs", '{"query":"second-final"}', call_id="plugin-call"),
                    index=2,
                ),
            )

        for label, messages, expected_ids, expected_details in scenarios:
            with self.subTest(case=label):
                async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                    response = await self.invoke_adapter(messages, stream=True)

                self.assertEqual(len(response.tool_calls), 2)
                self.assertEqual([part.tool_call_id for part in response.tool_calls], expected_ids)
                self.assertEqual(
                    [part.args for part in response.tool_calls],
                    ['{"query":"first-final"}', '{"query":"second-final"}'],
                )
                self.assertEqual([part.provider_details for part in response.tool_calls], expected_details)

    async def test_tool_call_id_allocation_avoids_single_and_cross_chunk_suffix_collisions(self) -> None:
        scenarios: list[
            tuple[
                str,
                list[LLMResultChunk],
                list[str],
                list[str | dict[str, object] | None],
                list[dict[str, object] | None],
            ]
        ] = [
            (
                "single_chunk_trailing_explicit_suffix",
                [
                    _tool_chunk(
                        _tool_call("search_docs", '{"query":"first"}', call_id="call-a"),
                        _tool_call("search_docs", '{"query":"second"}', call_id="call-a"),
                        _tool_call("search_docs", '{"query":"third"}', call_id="call-a-2"),
                    )
                ],
                ["call-a", "call-a-3", "call-a-2"],
                ['{"query":"first"}', '{"query":"second"}', '{"query":"third"}'],
                [None, {"dify_provider_tool_call_id": "call-a"}, None],
            ),
            (
                "single_chunk_leading_explicit_suffix",
                [
                    _tool_chunk(
                        _tool_call("search_docs", '{"query":"first"}', call_id="call-a-2"),
                        _tool_call("search_docs", '{"query":"second"}', call_id="call-a"),
                        _tool_call("search_docs", '{"query":"third"}', call_id="call-a"),
                    )
                ],
                ["call-a-2", "call-a", "call-a-3"],
                ['{"query":"first"}', '{"query":"second"}', '{"query":"third"}'],
                [None, None, {"dify_provider_tool_call_id": "call-a"}],
            ),
            (
                "cross_chunk_independent_explicit_suffix",
                [
                    _tool_chunk(
                        _tool_call("search_docs", '{"query":"first"}', call_id="call-a"),
                        _tool_call("search_docs", '{"query":"second"}', call_id="call-a"),
                        index=0,
                    ),
                    _tool_chunk(_tool_call("search_docs", '{"query":"third-draft"}', call_id="call-a-2"), index=1),
                    _tool_chunk(_tool_call("search_docs", '{"query":"third"}', call_id="call-a-2"), index=2),
                ],
                ["call-a", "call-a-2", "call-a-2-2"],
                ['{"query":"first"}', '{"query":"second"}', '{"query":"third"}'],
                [
                    None,
                    {"dify_provider_tool_call_id": "call-a"},
                    {"dify_provider_tool_call_id": "call-a-2"},
                ],
            ),
            (
                "cross_chunk_cumulative_explicit_suffix",
                [
                    _tool_chunk(
                        _tool_call("search_docs", '{"query":"first-v1"}', call_id="call-a"),
                        _tool_call("search_docs", '{"query":"second-v1"}', call_id="call-a"),
                        index=0,
                    ),
                    _tool_chunk(
                        _tool_call("search_docs", '{"query":"first-v2"}', call_id="call-a"),
                        _tool_call("search_docs", '{"query":"second-v2"}', call_id="call-a"),
                        _tool_call("search_docs", '{"query":"third"}', call_id="call-a-2"),
                        index=1,
                    ),
                ],
                ["call-a", "call-a-2", "call-a-2-2"],
                ['{"query":"first-v2"}', '{"query":"second-v2"}', '{"query":"third"}'],
                [
                    None,
                    {"dify_provider_tool_call_id": "call-a"},
                    {"dify_provider_tool_call_id": "call-a-2"},
                ],
            ),
        ]

        for label, chunks, expected_ids, expected_args, expected_details in scenarios:
            for stream in (False, True):
                with self.subTest(case=label, stream=stream):

                    def handler(
                        _request: httpx.Request, *, response_chunks: list[LLMResultChunk] = chunks
                    ) -> httpx.Response:
                        return build_stream_response(*response_chunks)

                    async with self.mock_gateway_stream(httpx.MockTransport(handler)):
                        response = await self.invoke_adapter(
                            [ModelRequest(parts=[UserPromptPart("hello")])], stream=stream
                        )

                    self.assertEqual([part.tool_call_id for part in response.tool_calls], expected_ids)
                    self.assertEqual([part.args for part in response.tool_calls], expected_args)
                    self.assertEqual([part.provider_details for part in response.tool_calls], expected_details)

    async def test_tool_call_id_allocation_avoids_missing_id_and_history_collisions(self) -> None:
        prior_history: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart("first turn")]),
            ModelResponse(
                parts=[
                    ToolCallPart(tool_name="shell_run", args='{"script":"old"}', tool_call_id="chunk-0-tool-0"),
                    ToolCallPart(tool_name="search_docs", args='{"query":"old-1"}', tool_call_id="call-a"),
                    ToolCallPart(
                        tool_name="search_docs",
                        args='{"query":"old-2"}',
                        tool_call_id="call-a-2",
                        provider_details={"dify_provider_tool_call_id": "call-a"},
                    ),
                ]
            ),
            ModelRequest(
                parts=[
                    ToolReturnPart(tool_name="shell_run", content="ok", tool_call_id="chunk-0-tool-0"),
                    ToolReturnPart(tool_name="search_docs", content="r1", tool_call_id="call-a"),
                    ToolReturnPart(tool_name="search_docs", content="r2", tool_call_id="call-a-2"),
                    UserPromptPart("second turn"),
                ]
            ),
        ]

        for stream in (False, True):
            with self.subTest(case="same_chunk_fallback_collision", stream=stream):

                def same_chunk_handler(_request: httpx.Request) -> httpx.Response:
                    return build_stream_response(
                        _tool_chunk(
                            _tool_call("shell_run", '{"script":"first"}', call_id=None),
                            _tool_call("shell_run", '{"script":"second"}', call_id="chunk-0-tool-0"),
                        )
                    )

                async with self.mock_gateway_stream(httpx.MockTransport(same_chunk_handler)):
                    response = await self.invoke_adapter([ModelRequest(parts=[UserPromptPart("hello")])], stream=stream)

                self.assertEqual(
                    [part.tool_call_id for part in response.tool_calls],
                    ["chunk-0-tool-0-2", "chunk-0-tool-0"],
                )
                self.assertEqual([part.provider_details for part in response.tool_calls], [None, None])

            with self.subTest(case="history_fallback_and_plugin_id_collision", stream=stream):

                def history_handler(_request: httpx.Request) -> httpx.Response:
                    return build_stream_response(
                        _tool_chunk(
                            _tool_call("shell_run", '{"script":"next"}', call_id=None),
                            _tool_call("search_docs", '{"query":"next"}', call_id="call-a"),
                        )
                    )

                async with self.mock_gateway_stream(httpx.MockTransport(history_handler)):
                    response = await self.invoke_adapter(prior_history, stream=stream)

                self.assertEqual(
                    [part.tool_call_id for part in response.tool_calls],
                    ["chunk-0-tool-0-2", "call-a-3"],
                )
                self.assertEqual(
                    [part.provider_details for part in response.tool_calls],
                    [None, {"dify_provider_tool_call_id": "call-a"}],
                )

    async def test_request_restores_and_scopes_renamed_plugin_ids_across_turns(self) -> None:
        # Keep tool_name, dify_provider_tool_call_id, and internal renamed tool_call_id distinct,
        # and verify a later unrenamed response reusing the same string is not rewritten by earlier state.
        messages: list[ModelMessage] = [
            ModelRequest(parts=[UserPromptPart("hello")]),
            ModelResponse(
                parts=[
                    ToolCallPart(tool_name="search_docs", args='{"query":"first"}', tool_call_id="plugin-call"),
                    ToolCallPart(
                        tool_name="search_docs",
                        args='{"query":"second"}',
                        tool_call_id="plugin-call-2",
                        provider_name="dify",
                        provider_details={"dify_provider_tool_call_id": "plugin-call"},
                    ),
                    ToolCallPart(
                        tool_name="search_docs",
                        args='{"query":"third"}',
                        tool_call_id="plugin-call-3",
                        provider_name="dify",
                        provider_details={"dify_provider_tool_call_id": "plugin-call"},
                    ),
                ]
            ),
            ModelRequest(
                parts=[
                    ToolReturnPart(tool_name="search_docs", content="first result", tool_call_id="plugin-call"),
                    ToolReturnPart(tool_name="search_docs", content="second result", tool_call_id="plugin-call-2"),
                    RetryPromptPart(content="bad query", tool_name="search_docs", tool_call_id="plugin-call-3"),
                ]
            ),
            ModelResponse(
                parts=[
                    ToolCallPart(
                        tool_name="fetch_page",
                        args='{"url":"https://example.com"}',
                        tool_call_id="plugin-call-2",
                    )
                ]
            ),
            ModelRequest(
                parts=[
                    ToolReturnPart(tool_name="fetch_page", content="page body", tool_call_id="plugin-call-2"),
                    RetryPromptPart(content="retry fetch", tool_name="fetch_page", tool_call_id="plugin-call-2"),
                ]
            ),
        ]

        def handler(request: httpx.Request) -> httpx.Response:
            payload = json.loads(request.content.decode("utf-8"))
            prompt_messages = payload["target"]["prompt_messages"]

            self.assertEqual(
                [message["role"] for message in prompt_messages],
                ["user", "assistant", "tool", "tool", "tool", "assistant", "tool", "tool"],
            )
            self.assertEqual(
                [call["id"] for call in prompt_messages[1]["tool_calls"]],
                ["plugin-call", "plugin-call", "plugin-call"],
            )
            self.assertEqual(
                [call["function"]["name"] for call in prompt_messages[1]["tool_calls"]],
                ["search_docs", "search_docs", "search_docs"],
            )
            self.assertEqual(
                [call["function"]["arguments"] for call in prompt_messages[1]["tool_calls"]],
                ['{"query":"first"}', '{"query":"second"}', '{"query":"third"}'],
            )
            self.assertEqual(
                [message["tool_call_id"] for message in prompt_messages[2:5]],
                ["plugin-call", "plugin-call", "plugin-call"],
            )
            self.assertEqual(
                [message["name"] for message in prompt_messages[2:5]],
                ["search_docs", "search_docs", "search_docs"],
            )
            self.assertEqual([call["id"] for call in prompt_messages[5]["tool_calls"]], ["plugin-call-2"])
            self.assertEqual([call["function"]["name"] for call in prompt_messages[5]["tool_calls"]], ["fetch_page"])
            self.assertEqual(
                [message["tool_call_id"] for message in prompt_messages[6:]],
                ["plugin-call-2", "plugin-call-2"],
            )

            return build_stream_response(*single_text_chunk("adapter response"))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            response = await self.invoke_adapter(messages, stream=False)

        self.assertEqual(cast(TextPart, response.parts[0]).content, "adapter response")

    async def test_tool_call_id_metadata_survives_model_messages_json_round_trip(self) -> None:
        requests: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(json.loads(request.content.decode("utf-8")))
            if len(requests) == 1:
                return build_stream_response(
                    _tool_chunk(
                        _tool_call("search_docs", '{"query":"first"}', call_id="plugin-call"),
                        _tool_call("search_docs", '{"query":"second"}', call_id="plugin-call"),
                        _tool_call("search_docs", '{"query":"third"}', call_id="plugin-call"),
                    )
                )
            return build_stream_response(
                _tool_chunk(_tool_call("search_docs", '{"query":"fourth"}', call_id="plugin-call"))
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            first_response = await self.invoke_adapter([ModelRequest(parts=[UserPromptPart("hello")])], stream=False)
            history: list[ModelMessage] = [
                ModelRequest(parts=[UserPromptPart("hello")]),
                first_response,
                ModelRequest(
                    parts=[
                        ToolReturnPart(tool_name="search_docs", content="r1", tool_call_id="plugin-call"),
                        ToolReturnPart(tool_name="search_docs", content="r2", tool_call_id="plugin-call-2"),
                        RetryPromptPart(content="bad query", tool_name="search_docs", tool_call_id="plugin-call-3"),
                        UserPromptPart("continue"),
                    ]
                ),
            ]
            restored_history = ModelMessagesTypeAdapter.validate_json(ModelMessagesTypeAdapter.dump_json(history))
            second_response = await self.invoke_adapter(restored_history, stream=False)

        prompt_messages = cast(
            list[dict[str, object]],
            cast(dict[str, object], requests[1]["target"])["prompt_messages"],
        )
        assistant_calls = cast(list[dict[str, object]], prompt_messages[1]["tool_calls"])
        self.assertEqual([call["id"] for call in assistant_calls], ["plugin-call", "plugin-call", "plugin-call"])
        self.assertEqual(
            [message["tool_call_id"] for message in prompt_messages[2:5]],
            ["plugin-call", "plugin-call", "plugin-call"],
        )
        self.assertEqual([part.tool_call_id for part in second_response.tool_calls], ["plugin-call-4"])
        self.assertEqual(
            [part.provider_details for part in second_response.tool_calls],
            [{"dify_provider_tool_call_id": "plugin-call"}],
        )

    async def test_agent_runs_every_parallel_tool_call_that_shares_a_plugin_id(self) -> None:
        requests: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            requests.append(json.loads(request.content.decode("utf-8")))
            if len(requests) == 1:
                return build_stream_response(
                    _tool_chunk(
                        _tool_call("lookup", '{"query":"first"}'),
                        _tool_call("lookup", '{"query":"second"}'),
                        finish_reason="tool_calls",
                    )
                )
            return build_stream_response(*single_text_chunk("done"))

        seen_queries: list[str] = []

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="ollama",
            )
            agent = Agent(adapter)

            @agent.tool_plain
            async def lookup(query: str) -> str:
                seen_queries.append(query)
                return f"result for {query}"

            result = await agent.run("look up both")

        self.assertEqual(result.output, "done")
        self.assertEqual(sorted(seen_queries), ["first", "second"])
        follow_up = cast(list[dict[str, object]], cast(dict[str, object], requests[1]["target"])["prompt_messages"])
        tool_messages = [message for message in follow_up if message["role"] == "tool"]
        self.assertEqual([message["tool_call_id"] for message in tool_messages], ["lookup", "lookup"])
        self.assertEqual(
            [message["content"] for message in tool_messages],
            ["result for first", "result for second"],
        )

    async def test_agent_compaction_preserves_recent_tool_results_across_repeated_plugin_ids(self) -> None:
        requests: list[dict[str, object]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            step = len(requests)
            requests.append(json.loads(request.content.decode("utf-8")))
            if step < 4:
                return build_stream_response(
                    _tool_chunk(
                        _tool_call("lookup", json.dumps({"query": f"q{step}"})),
                        finish_reason="tool_calls",
                    )
                )
            return build_stream_response(*single_text_chunk("done"))

        capability = build_compaction_capability(context_window_tokens=4_100, model_settings=None)
        assert capability is not None

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            provider = self.make_provider()
            adapter = DifyLLMAdapterModel(
                "demo-model",
                provider,
                model_provider="ollama",
            )
            agent = Agent[Deps, str](adapter, deps_type=Deps, capabilities=[capability])

            @agent.tool_plain
            async def lookup(query: str) -> str:
                return f"{query}-" + ("x" * 4_000)

            deps = Deps(
                layers={},
                services=Services(
                    plugin_daemon_http_client=provider.client.http_client,
                    dify_api_http_client=provider.client.http_client,
                ),
                run_id="run-1",
            )
            result = await agent.run("run four steps", deps=deps)

        self.assertEqual(result.output, "done")
        self.assertEqual(len(requests), 5)

        internal_ids = [
            part.tool_call_id
            for message in result.all_messages()
            if isinstance(message, ModelResponse)
            for part in message.tool_calls
        ]
        self.assertEqual(internal_ids, ["lookup", "lookup-2", "lookup-3", "lookup-4"])

        final_prompt_messages = cast(
            list[dict[str, object]],
            cast(dict[str, object], requests[4]["target"])["prompt_messages"],
        )
        assistant_ids = [
            call["id"]
            for message in final_prompt_messages
            if message["role"] == "assistant"
            for call in cast(list[dict[str, object]], message.get("tool_calls", []))
        ]
        tool_messages = [message for message in final_prompt_messages if message["role"] == "tool"]

        self.assertEqual(assistant_ids, ["lookup", "lookup", "lookup", "lookup"])
        self.assertEqual(
            [message["tool_call_id"] for message in tool_messages], ["lookup", "lookup", "lookup", "lookup"]
        )
        self.assertEqual(
            [message["content"] for message in tool_messages],
            [
                "[tool result cleared]",
                "q1-" + ("x" * 4_000),
                "q2-" + ("x" * 4_000),
                "q3-" + ("x" * 4_000),
            ],
        )

    async def test_request_splits_embedded_thinking_tags_into_parts(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_response(*single_text_chunk("before<think>reasoning</think>after"))

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            response = await adapter.request(
                [ModelRequest(parts=[UserPromptPart("hello")])],
                model_settings=None,
                model_request_parameters=ModelRequestParameters(),
            )

        self.assertEqual([part.part_kind for part in response.parts], ["text", "thinking", "text"])
        self.assertEqual(cast(TextPart, response.parts[0]).content, "before")
        self.assertEqual(cast(ThinkingPart, response.parts[1]).content, "reasoning")
        self.assertEqual(cast(TextPart, response.parts[2]).content, "after")

    async def test_request_maps_stream_envelope_rate_limit_error_to_http_error(
        self,
    ) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_error(
                "PluginInvokeError",
                json.dumps({"error_type": "InvokeRateLimitError", "message": "too many"}),
            )

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            with self.assertRaises(ModelHTTPError) as context:
                await adapter.request(
                    [ModelRequest(parts=[UserPromptPart("hello")])],
                    model_settings=None,
                    model_request_parameters=ModelRequestParameters(),
                )

        self.assertEqual(context.exception.status_code, 429)
        self.assertEqual(
            context.exception.body,
            {"error_type": "InvokeRateLimitError", "message": "too many"},
        )

    async def test_request_maps_http_error_payload_to_http_error(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_error_response("PluginDaemonUnauthorizedError", "invalid api key", status_code=401)

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            with self.assertRaises(ModelHTTPError) as context:
                await adapter.request(
                    [ModelRequest(parts=[UserPromptPart("hello")])],
                    model_settings=None,
                    model_request_parameters=ModelRequestParameters(),
                )

        self.assertEqual(context.exception.status_code, 401)
        self.assertEqual(context.exception.body, "invalid api key")

    async def test_request_maps_endpoint_setup_error_to_user_error(self) -> None:
        def handler(_request: httpx.Request) -> httpx.Response:
            return build_stream_error("EndpointSetupFailedError", "missing endpoint config")

        async with self.mock_gateway_stream(httpx.MockTransport(handler)):
            adapter = DifyLLMAdapterModel(
                "demo-model",
                self.make_provider(),
                model_provider="openai",
            )

            with self.assertRaises(UserError) as context:
                await adapter.request(
                    [ModelRequest(parts=[UserPromptPart("hello")])],
                    model_settings=None,
                    model_request_parameters=ModelRequestParameters(),
                )

        self.assertEqual(str(context.exception), "missing endpoint config")


@pytest.mark.parametrize(
    "part",
    [
        pytest.param(SpeechPart(speaker="user", transcript="hello"), id="speech"),
        pytest.param(ToolAvailabilityDeltaPart(tools_added=["lookup"]), id="tool-availability-delta"),
    ],
)
def test_request_rejects_unsupported_pydantic_ai_request_parts(
    part: SpeechPart | ToolAvailabilityDeltaPart,
) -> None:
    async def scenario() -> None:
        async with httpx.AsyncClient(trust_env=False) as http_client:
            provider = DifyApiLLMProvider(
                plugin_id="langgenius/openai",
                inner_api_url="http://dify-api",
                inner_api_key="inner-secret",
                execution_context=DifyExecutionContextLayerConfig(
                    tenant_id="tenant-1",
                    user_id="user-123",
                    user_from="account",
                    app_id="app-1",
                    agent_mode="single_step",
                    invoke_from="debugger",
                ),
                agent_run_id="run-1",
                http_client=http_client,
            )
            adapter = DifyLLMAdapterModel("demo-model", provider, model_provider="openai")

            with pytest.raises(UnexpectedModelBehavior, match=type(part).__name__):
                _ = await adapter.request(
                    [ModelRequest(parts=[part])],
                    model_settings=None,
                    model_request_parameters=ModelRequestParameters(),
                )

    asyncio.run(scenario())
