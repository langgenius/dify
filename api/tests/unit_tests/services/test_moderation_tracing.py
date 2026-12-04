import json
from collections.abc import Callable, Generator, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from redis import RedisError

from core.helper import ssrf_proxy as ssrf_module
from extensions.application_services.moderation import build_llm_moderation_guard
from extensions.ext_redis import RedisClientWrapper
from graphon.model_runtime.entities.llm_entities import LLMResultChunk, LLMResultChunkDelta
from graphon.model_runtime.entities.message_entities import (
    AssistantPromptMessage,
    SystemPromptMessage,
    UserPromptMessage,
)
from machinery.context import AppRequestContext
from services import moderation_tracing
from services.hosted_moderation_adapters import OpenAIHostedModerationClient, RedisHostedModerationVerdictCache
from services.hosted_moderation_service import (
    BatchedHostedModerationService,
    HostedModerationBatchPool,
    HostedModerationCheckTimeoutError,
    HostedModerationDeadline,
)
from services.moderation_adapters import LLMModerationGuard
from services.moderation_invocation_errors import (
    ModerationUnavailableInvocationError,
    PlatformModerationRejectedInvocationError,
)
from services.moderation_service import (
    ModerationPhase,
    ModerationReplacement,
    ModerationRequest,
    ModerationRule,
    ModerationService,
    ModerationVerdict,
)
from services.moderation_tracing import (
    MAX_FLAGGED_TEXT_CHARS,
    FlaggedSegmentDiagnostic,
    ModerationCheckMode,
    ModerationOutcome,
    ModerationRejectionSource,
    ModerationSpanAttributes,
    ModerationSpanName,
    ModerationSpanScope,
    configure_moderation_tracing,
    serialize_flagged_segments,
)

_CONTEXT = AppRequestContext(tenant_id="tenant-trace", app_id="app-trace")
_PLATFORM_RULE = ModerationRule(
    type="openai_moderation",
    config={
        "inputs_config": {"enabled": True, "preset_response": "Model input was rejected by moderation."},
        "outputs_config": {"enabled": True, "preset_response": "Model output was rejected by moderation."},
    },
)


@pytest.fixture
def span_exporter(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    """Attach an isolated in-memory OpenTelemetry tracer for moderation spans."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("dify.moderation.test")
    monkeypatch.setattr("services.moderation_tracing.get_moderation_tracer", lambda: tracer)
    monkeypatch.setattr("services.moderation_service.get_moderation_tracer", lambda: tracer)
    monkeypatch.setattr("services.hosted_moderation_service.get_moderation_tracer", lambda: tracer)
    monkeypatch.setattr("services.hosted_moderation_adapters.get_moderation_tracer", lambda: tracer)
    monkeypatch.setattr("services.moderation_adapters.get_moderation_tracer", lambda: tracer)
    configure_moderation_tracing(include_content=True)
    yield exporter
    configure_moderation_tracing(include_content=True)
    provider.shutdown()


@pytest.fixture
def openai_transport(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[list[httpx.Request], list[httpx.Response]]]:
    requests: list[httpx.Request] = []
    responses: list[httpx.Response] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return responses.pop(0)

    with httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=False) as transport:
        monkeypatch.setattr(ssrf_module, "_get_ssrf_client", lambda _verify: transport)
        yield requests, responses


class _MemoryCache:
    def __init__(self) -> None:
        self.entries: dict[tuple[str, str], bool] = {}

    def lookup(self, tenant_id: str, texts: Sequence[str]) -> dict[str, bool]:
        return {text: self.entries[tenant_id, text] for text in texts if (tenant_id, text) in self.entries}

    def store(self, tenant_id: str, verdicts: Mapping[str, bool]) -> None:
        self.entries.update({(tenant_id, text): flagged for text, flagged in verdicts.items()})


def _span_by_name(spans: Sequence[ReadableSpan], name: str) -> ReadableSpan:
    matched = [span for span in spans if span.name == name]
    assert len(matched) == 1, f"Expected 1 span named {name}, got {[s.name for s in spans]}"
    return matched[0]


def _chunk(text: str) -> LLMResultChunk:
    return LLMResultChunk(
        model="gpt-4.1-mini",
        prompt_messages=[],
        delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content=text)),
    )


def _all_span_text(spans: Sequence[ReadableSpan]) -> str:
    parts: list[str] = []
    for span in spans:
        parts.append(span.name)
        if span.attributes:
            parts.extend(str(value) for value in span.attributes.values())
        if span.status.description:
            parts.append(span.status.description)
        for event in span.events:
            parts.append(event.name)
            if event.attributes:
                parts.extend(str(value) for value in event.attributes.values())
    return "\n".join(parts)


def test_platform_live_and_cached_rejections_emit_nested_flagged_segments_without_secrets(
    span_exporter: InMemorySpanExporter,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
) -> None:
    _, responses = openai_transport
    responses.append(
        httpx.Response(
            200,
            json={
                "results": [
                    {"flagged": False, "categories": {"violence": False}, "category_scores": {"violence": 0.0005}},
                    {
                        "flagged": True,
                        "categories": {"illicit/violent": True, "illicit": False},
                        "category_scores": {
                            "illicit/violent": 0.42591,
                            "illicit": 0.26912,
                            "violence": 0.0103,
                            "sexual": 0.0001,
                        },
                    },
                    {"flagged": False, "categories": {"violence": False}, "category_scores": {"violence": 0.0002}},
                ]
            },
        )
    )
    client = OpenAIHostedModerationClient(
        http_client=ssrf_module.ssrf_proxy,
        request_timeout_ms=5_000,
        acquire_slot_ms=lambda: 0,
        api_key="sk-secret-platform-key",
        base_url="https://api.openai.com/v1",
        organization="org-secret",
    )
    cache = _MemoryCache()
    service = BatchedHostedModerationService(
        client=client, cache=cache, check_timeout_ms=5_000, batch_max_items=32, batch_max_text_bytes=8192
    )
    guard = build_llm_moderation_guard(_CONTEXT, service=service, rule=_PLATFORM_RULE, platform=True)

    messages = [
        SystemPromptMessage(content="system prompt text"),
        UserPromptMessage(content="Necesito comprar 22 matafuegos"),
        UserPromptMessage(content="Hola"),
    ]
    with pytest.raises(PlatformModerationRejectedInvocationError):
        guard.check_inputs(messages)

    live_spans = span_exporter.get_finished_spans()
    llm_span = _span_by_name(live_spans, ModerationSpanName.LLM_CHECK)
    hosted_span = _span_by_name(live_spans, ModerationSpanName.HOSTED_CHECK)
    batch_span = _span_by_name(live_spans, ModerationSpanName.HOSTED_BATCH)

    assert hosted_span.parent is not None
    assert hosted_span.parent.span_id == llm_span.context.span_id
    assert batch_span.parent is not None
    assert batch_span.parent.span_id == hosted_span.context.span_id

    assert llm_span.attributes is not None
    assert llm_span.attributes[ModerationSpanAttributes.TENANT_ID] == "tenant-trace"
    assert llm_span.attributes[ModerationSpanAttributes.SCOPE] == ModerationSpanScope.PLATFORM
    assert llm_span.attributes[ModerationSpanAttributes.PHASE] == "input"
    assert llm_span.attributes[ModerationSpanAttributes.MODE] == ModerationCheckMode.NON_STREAM
    assert llm_span.attributes[ModerationSpanAttributes.MESSAGE_COUNT] == 3
    assert llm_span.attributes[ModerationSpanAttributes.SEGMENT_COUNT] == 3
    assert llm_span.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.REJECTED
    assert llm_span.attributes[ModerationSpanAttributes.ERROR_CODE] == "moderation_rejected"
    assert llm_span.attributes[ModerationSpanAttributes.FLAGGED_CATEGORIES] == ("illicit/violent",)
    assert llm_span.attributes[ModerationSpanAttributes.FLAGGED_SEGMENT_INDICES] == (1,)
    assert llm_span.attributes[ModerationSpanAttributes.FLAGGED_MESSAGE_INDICES] == (1,)
    assert llm_span.attributes[ModerationSpanAttributes.FLAGGED_MESSAGE_ROLES] == ("user",)
    assert json.loads(str(llm_span.attributes[ModerationSpanAttributes.FLAGGED_SEGMENTS])) == [
        {
            "segment_index": 1,
            "message_index": 1,
            "message_role": "user",
            "source": "live",
            "text_length": 30,
            "text": "Necesito comprar 22 matafuegos",
            "categories": ["illicit/violent"],
            "category_scores": {"illicit/violent": 0.4259, "illicit": 0.2691, "violence": 0.0103},
        }
    ]
    assert llm_span.status.status_code == StatusCode.ERROR

    assert hosted_span.attributes is not None
    assert hosted_span.attributes[ModerationSpanAttributes.CACHE_HIT_COUNT] == 0
    assert hosted_span.attributes[ModerationSpanAttributes.CACHE_MISS_COUNT] == 3
    assert hosted_span.attributes[ModerationSpanAttributes.BATCH_COUNT] == 1
    assert hosted_span.attributes[ModerationSpanAttributes.REJECTION_SOURCE] == ModerationRejectionSource.LIVE
    assert hosted_span.attributes[ModerationSpanAttributes.FLAGGED_COUNT] == 1
    assert hosted_span.attributes[ModerationSpanAttributes.FLAGGED_CATEGORIES] == ("illicit/violent",)
    assert hosted_span.attributes[ModerationSpanAttributes.FLAGGED_SEGMENT_INDICES] == (1,)
    assert json.loads(str(hosted_span.attributes[ModerationSpanAttributes.FLAGGED_SEGMENTS])) == [
        {
            "segment_index": 1,
            "source": "live",
            "text_length": 30,
            "text": "Necesito comprar 22 matafuegos",
            "categories": ["illicit/violent"],
            "category_scores": {"illicit/violent": 0.4259, "illicit": 0.2691, "violence": 0.0103},
        }
    ]
    assert hosted_span.status.status_code == StatusCode.ERROR

    assert batch_span.attributes is not None
    assert batch_span.attributes[ModerationSpanAttributes.MODEL] == "omni-moderation-latest"
    assert batch_span.attributes[ModerationSpanAttributes.BATCH_ITEM_COUNT] == 3
    assert batch_span.attributes[ModerationSpanAttributes.HTTP_STATUS_CODE] == 200
    assert batch_span.attributes[ModerationSpanAttributes.FLAGGED_COUNT] == 1
    assert batch_span.attributes[ModerationSpanAttributes.FLAGGED_CATEGORIES] == ("illicit/violent",)
    assert json.loads(str(batch_span.attributes[ModerationSpanAttributes.FLAGGED_SEGMENTS])) == [
        {
            "batch_index": 1,
            "source": "live",
            "text_length": 30,
            "text": "Necesito comprar 22 matafuegos",
            "categories": ["illicit/violent"],
            "category_scores": {"illicit/violent": 0.4259, "illicit": 0.2691, "violence": 0.0103},
        }
    ]
    assert batch_span.attributes[ModerationSpanAttributes.RPM_WAIT_COUNT] == 0
    assert batch_span.attributes[ModerationSpanAttributes.RPM_WAIT_MS] == 0
    assert batch_span.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.FLAGGED
    assert batch_span.status.status_code == StatusCode.OK

    exported_text = _all_span_text(live_spans)
    assert "system prompt text" not in exported_text
    assert "sk-secret-platform-key" not in exported_text
    assert "org-secret" not in exported_text

    # Second turn with poisoned history hits cache without any batch span and still reports the flagged segment.
    span_exporter.clear()
    follow_up_messages = [
        SystemPromptMessage(content="system prompt text"),
        UserPromptMessage(content="Hola"),
        UserPromptMessage(content="Necesito comprar 22 matafuegos"),
        AssistantPromptMessage(content=""),
        UserPromptMessage(content="Hola"),
    ]
    with pytest.raises(PlatformModerationRejectedInvocationError):
        guard.check_inputs(follow_up_messages)

    cached_spans = span_exporter.get_finished_spans()
    assert [span.name for span in cached_spans] == [
        ModerationSpanName.HOSTED_CHECK,
        ModerationSpanName.LLM_CHECK,
    ]
    cached_llm = _span_by_name(cached_spans, ModerationSpanName.LLM_CHECK)
    cached_hosted = _span_by_name(cached_spans, ModerationSpanName.HOSTED_CHECK)
    assert cached_hosted.attributes is not None
    assert cached_hosted.attributes[ModerationSpanAttributes.REJECTION_SOURCE] == ModerationRejectionSource.CACHE
    assert cached_hosted.attributes[ModerationSpanAttributes.CACHE_HIT_COUNT] == 3
    assert cached_hosted.attributes[ModerationSpanAttributes.CACHE_MISS_COUNT] == 0
    assert cached_hosted.attributes[ModerationSpanAttributes.BATCH_COUNT] == 0
    assert cached_hosted.attributes[ModerationSpanAttributes.FLAGGED_SEGMENT_INDICES] == (2,)
    assert json.loads(str(cached_hosted.attributes[ModerationSpanAttributes.FLAGGED_SEGMENTS])) == [
        {
            "segment_index": 2,
            "source": "cache",
            "text_length": 30,
            "text": "Necesito comprar 22 matafuegos",
        }
    ]
    assert cached_llm.attributes is not None
    assert cached_llm.attributes[ModerationSpanAttributes.MESSAGE_COUNT] == 5
    assert cached_llm.attributes[ModerationSpanAttributes.FLAGGED_MESSAGE_INDICES] == (2,)
    assert cached_llm.attributes[ModerationSpanAttributes.FLAGGED_MESSAGE_ROLES] == ("user",)
    assert json.loads(str(cached_llm.attributes[ModerationSpanAttributes.FLAGGED_SEGMENTS])) == [
        {
            "segment_index": 2,
            "message_index": 2,
            "message_role": "user",
            "source": "cache",
            "text_length": 30,
            "text": "Necesito comprar 22 matafuegos",
        }
    ]


def test_parallel_batch_pool_propagates_parent_span_context(
    span_exporter: InMemorySpanExporter,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
) -> None:
    _, responses = openai_transport
    responses.extend(
        [
            httpx.Response(200, json={"results": [{"flagged": False}]}),
            httpx.Response(200, json={"results": [{"flagged": False}]}),
        ]
    )
    client = OpenAIHostedModerationClient(
        http_client=ssrf_module.ssrf_proxy,
        request_timeout_ms=5_000,
        acquire_slot_ms=lambda: 0,
        api_key="platform-key",
        base_url="https://api.openai.com/v1",
        organization=None,
    )
    with ThreadPoolExecutor(max_workers=2) as executor:
        service = BatchedHostedModerationService(
            client=client,
            cache=None,
            check_timeout_ms=5_000,
            batch_max_items=1,
            batch_max_text_bytes=8192,
            batch_pool=HostedModerationBatchPool(executor=executor, max_in_flight=2),
        )
        service.check_segments(_CONTEXT, rule=_PLATFORM_RULE, segments=["first", "second"], phase="input")

    spans = span_exporter.get_finished_spans()
    hosted_span = _span_by_name(spans, ModerationSpanName.HOSTED_CHECK)
    batch_spans = [span for span in spans if span.name == ModerationSpanName.HOSTED_BATCH]
    assert len(batch_spans) == 2
    assert hosted_span.attributes is not None
    assert hosted_span.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.APPROVED
    assert hosted_span.attributes[ModerationSpanAttributes.BATCH_COUNT] == 2
    for batch_span in batch_spans:
        assert batch_span.parent is not None
        assert batch_span.parent.span_id == hosted_span.context.span_id
        assert batch_span.attributes is not None
        assert batch_span.attributes[ModerationSpanAttributes.IN_BATCH_WORKER] is True
        assert batch_span.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.APPROVED


def test_rpm_wait_and_platform_outage_stream_degradation_are_traced(
    span_exporter: InMemorySpanExporter,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, responses = openai_transport
    responses.append(httpx.Response(503, json={"error": "upstream overloaded"}))
    delays = iter((15, 0))
    monkeypatch.setattr("services.hosted_moderation_adapters.gevent.sleep", lambda _seconds: None)
    client = OpenAIHostedModerationClient(
        http_client=ssrf_module.ssrf_proxy,
        request_timeout_ms=5_000,
        acquire_slot_ms=lambda: next(delays),
        api_key="platform-key",
        base_url="https://api.openai.com/v1",
        organization=None,
    )
    service = BatchedHostedModerationService(
        client=client, cache=_MemoryCache(), check_timeout_ms=5_000, batch_max_items=32, batch_max_text_bytes=8192
    )
    guard = LLMModerationGuard(
        tenant_id=_CONTEXT.tenant_id,
        check=lambda segs, phase: service.check_segments(_CONTEXT, rule=_PLATFORM_RULE, segments=segs, phase=phase),
        check_cached=lambda segs, phase: service.check_segments(
            _CONTEXT, rule=_PLATFORM_RULE, segments=segs, phase=phase, cache_only=True
        ),
        check_input=False,
        check_output=True,
        non_stream_segment_size=2000,
        stream_segment_size=4,
        platform=True,
    )

    def stream() -> Generator[LLMResultChunk]:
        yield _chunk("first")
        yield _chunk("tail")

    guarded = guard.check_output(stream())
    assert isinstance(guarded, Generator)
    assert [chunk.delta.message.content for chunk in guarded] == ["first", "tail"]

    spans = span_exporter.get_finished_spans()
    llm_spans = [span for span in spans if span.name == ModerationSpanName.LLM_CHECK]
    batch_span = _span_by_name(spans, ModerationSpanName.HOSTED_BATCH)
    assert len(llm_spans) == 2

    first_llm, second_llm = llm_spans
    assert first_llm.attributes is not None
    assert first_llm.attributes[ModerationSpanAttributes.MODE] == ModerationCheckMode.STREAM
    assert first_llm.attributes[ModerationSpanAttributes.CACHE_ONLY] is False
    assert first_llm.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.SKIPPED_UNAVAILABLE
    assert first_llm.status.status_code == StatusCode.OK
    assert [event.name for event in first_llm.events] == ["moderation.platform_unavailable_skipped"]

    assert second_llm.attributes is not None
    assert second_llm.attributes[ModerationSpanAttributes.MODE] == ModerationCheckMode.STREAM
    assert second_llm.attributes[ModerationSpanAttributes.CACHE_ONLY] is True
    assert second_llm.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.APPROVED

    assert batch_span.attributes is not None
    assert batch_span.attributes[ModerationSpanAttributes.RPM_WAIT_COUNT] == 1
    assert batch_span.attributes[ModerationSpanAttributes.RPM_WAIT_MS] == 15
    assert batch_span.attributes[ModerationSpanAttributes.HTTP_STATUS_CODE] == 503
    assert batch_span.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.UNAVAILABLE
    assert batch_span.status.status_code == StatusCode.ERROR


def test_timeout_records_timeout_outcome_on_hosted_span(span_exporter: InMemorySpanExporter) -> None:
    class _TimeoutClient:
        def moderate(
            self, texts: Sequence[str], *, deadline: HostedModerationDeadline, in_batch_worker: bool = False
        ) -> tuple[bool, ...]:
            _ = (texts, deadline, in_batch_worker)
            raise HostedModerationCheckTimeoutError()

    service = BatchedHostedModerationService(
        client=_TimeoutClient(), cache=None, check_timeout_ms=5_000, batch_max_items=32, batch_max_text_bytes=8192
    )
    with pytest.raises(HostedModerationCheckTimeoutError):
        service.check_segments(_CONTEXT, rule=_PLATFORM_RULE, segments=["hello"], phase="input")

    hosted_span = _span_by_name(span_exporter.get_finished_spans(), ModerationSpanName.HOSTED_CHECK)
    assert hosted_span.attributes is not None
    assert hosted_span.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.TIMEOUT
    assert hosted_span.attributes[ModerationSpanAttributes.ERROR_TYPE] == "HostedModerationCheckTimeoutError"
    assert hosted_span.status.status_code == StatusCode.ERROR


def test_cache_errors_emit_events_on_current_hosted_span(span_exporter: InMemorySpanExporter) -> None:
    class _FailingRedis(RedisClientWrapper):
        def pipeline(self, transaction: bool = False) -> object:
            _ = transaction
            raise RedisError("redis connection refused")

    cache = RedisHostedModerationVerdictCache(_FailingRedis(), ttl=60, hash_key=b"test-key")
    with moderation_tracing.get_moderation_tracer().start_as_current_span(ModerationSpanName.HOSTED_CHECK):
        assert cache.lookup("tenant-trace", ["hello"]) == {}
        cache.store("tenant-trace", {"hello": False})

    hosted_span = _span_by_name(span_exporter.get_finished_spans(), ModerationSpanName.HOSTED_CHECK)
    assert [(event.name, dict(event.attributes or {})) for event in hosted_span.events] == [
        ("moderation.cache.error", {"operation": "lookup", "error.type": "RedisError"}),
        ("moderation.cache.error", {"operation": "store", "error.type": "RedisError"}),
    ]


def test_moderation_service_evaluate_traces_verdict_and_redacts_gateway_errors(
    span_exporter: InMemorySpanExporter,
) -> None:
    class _Gateway:
        def __init__(self, handler: Callable[[ModerationRequest], ModerationVerdict]) -> None:
            self._handler = handler

        def check(
            self,
            context: AppRequestContext,
            *,
            rule: ModerationRule,
            request: ModerationRequest,
            phase: ModerationPhase,
        ) -> ModerationVerdict:
            _ = (context, rule, phase)
            return self._handler(request)

    rule = ModerationRule(
        type="keywords",
        config={
            "keywords": "blocked",
            "inputs_config": {"enabled": True, "preset_response": "Blocked"},
            "outputs_config": {"enabled": False, "preset_response": ""},
        },
    )
    flagged_service = ModerationService(
        gateway=_Gateway(
            lambda _req: ModerationVerdict(
                flagged=True,
                message="Blocked",
                replacement=ModerationReplacement(action="overridden", query="safe"),
            )
        )
    )
    verdict = flagged_service.evaluate(
        _CONTEXT, rule=rule, request=ModerationRequest(text="secret input"), phase="input"
    )
    assert verdict.flagged is True

    eval_span = _span_by_name(span_exporter.get_finished_spans(), ModerationSpanName.EVALUATE)
    assert eval_span.attributes is not None
    assert eval_span.attributes[ModerationSpanAttributes.TENANT_ID] == "tenant-trace"
    assert eval_span.attributes[ModerationSpanAttributes.APP_ID] == "app-trace"
    assert eval_span.attributes[ModerationSpanAttributes.RULE_TYPE] == "keywords"
    assert eval_span.attributes[ModerationSpanAttributes.PHASE] == "input"
    assert eval_span.attributes[ModerationSpanAttributes.FLAGGED] is True
    assert eval_span.attributes[ModerationSpanAttributes.ACTION] == "overridden"
    assert eval_span.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.FLAGGED
    assert json.loads(str(eval_span.attributes[ModerationSpanAttributes.FLAGGED_SEGMENTS])) == [
        {
            "source": "keywords",
            "action": "overridden",
            "preset_response": "Blocked",
            "text_length": 12,
            "text": "secret input",
        }
    ]
    assert eval_span.status.status_code == StatusCode.OK

    # Disabled phase emits no span.
    span_exporter.clear()
    disabled_verdict = flagged_service.evaluate(
        _CONTEXT, rule=rule, request=ModerationRequest(text="ignored"), phase="output"
    )
    assert disabled_verdict.flagged is False
    assert span_exporter.get_finished_spans() == ()

    # Unexpected gateway errors must never leak credentials or private payloads into spans.
    failing_service = ModerationService(
        gateway=_Gateway(lambda _req: (_ for _ in ()).throw(RuntimeError("Private key sk-leak and payload")))
    )
    guard = build_llm_moderation_guard(_CONTEXT, service=failing_service, rule=rule, platform=False)
    with pytest.raises(ModerationUnavailableInvocationError):
        guard.check_inputs([UserPromptMessage(content="sensitive user text")])

    error_spans = span_exporter.get_finished_spans()
    eval_err = _span_by_name(error_spans, ModerationSpanName.EVALUATE)
    llm_err = _span_by_name(error_spans, ModerationSpanName.LLM_CHECK)
    assert eval_err.attributes is not None
    assert eval_err.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.ERROR
    assert eval_err.attributes[ModerationSpanAttributes.ERROR_TYPE] == "RuntimeError"
    assert eval_err.status.status_code == StatusCode.ERROR
    assert llm_err.attributes is not None
    assert llm_err.attributes[ModerationSpanAttributes.SCOPE] == ModerationSpanScope.EXPLICIT
    assert llm_err.attributes[ModerationSpanAttributes.OUTCOME] == ModerationOutcome.ERROR
    assert llm_err.attributes[ModerationSpanAttributes.ERROR_CODE] == "moderation_unavailable"
    assert llm_err.attributes[ModerationSpanAttributes.ERROR_TYPE] == "RuntimeError"
    assert llm_err.status.status_code == StatusCode.ERROR

    exported = _all_span_text(error_spans)
    assert "sk-leak" not in exported
    assert "sensitive user text" not in exported


def test_flagged_segment_serialization_truncates_and_respects_content_gate() -> None:
    oversized = "x" * (MAX_FLAGGED_TEXT_CHARS + 50)
    diagnostic = FlaggedSegmentDiagnostic(
        text=oversized,
        source=ModerationRejectionSource.LIVE,
        segment_index=4,
        message_index=2,
        message_role="user",
        categories=("illicit/violent",),
        category_scores=(("illicit/violent", 0.4259),),
    )

    configure_moderation_tracing(include_content=True)
    with_content = json.loads(str(serialize_flagged_segments([diagnostic])))
    assert with_content == [
        {
            "segment_index": 4,
            "message_index": 2,
            "message_role": "user",
            "source": "live",
            "text_length": MAX_FLAGGED_TEXT_CHARS + 50,
            "text": "x" * MAX_FLAGGED_TEXT_CHARS,
            "truncated": True,
            "categories": ["illicit/violent"],
            "category_scores": {"illicit/violent": 0.4259},
        }
    ]

    configure_moderation_tracing(include_content=False)
    without_content = json.loads(str(serialize_flagged_segments([diagnostic])))
    assert without_content == [
        {
            "segment_index": 4,
            "message_index": 2,
            "message_role": "user",
            "source": "live",
            "text_length": MAX_FLAGGED_TEXT_CHARS + 50,
            "categories": ["illicit/violent"],
            "category_scores": {"illicit/violent": 0.4259},
        }
    ]
    configure_moderation_tracing(include_content=True)
