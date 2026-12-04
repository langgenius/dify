import json
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import NoReturn, override

import httpx
import pytest
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode
from redis import RedisError

from core.helper import ssrf_proxy as ssrf_module
from extensions.ext_redis import RedisClientWrapper
from machinery.context import AppRequestContext
from services import moderation_tracing
from services.hosted_moderation_adapters import OpenAIHostedModerationClient, RedisHostedModerationVerdictCache
from services.hosted_moderation_service import (
    BatchedHostedModerationService,
    HostedModerationBatchPool,
    HostedModerationUnavailableError,
)
from services.moderation_service import (
    ModerationPhase,
    ModerationRejectedError,
    ModerationReplacement,
    ModerationRequest,
    ModerationRule,
    ModerationService,
    ModerationVerdict,
)
from services.moderation_tracing import (
    MAX_FLAGGED_TEXT_CHARS,
    configure_moderation_tracing,
    serialize_flagged_segments,
)

_CONTEXT = AppRequestContext(tenant_id="tenant-trace", app_id="app-trace")
_PLATFORM_RULE = ModerationRule(
    type="openai_moderation",
    config={"inputs_config": {"enabled": True, "preset_response": "Model input was rejected by moderation."}},
)


@pytest.fixture
def span_exporter(monkeypatch: pytest.MonkeyPatch) -> Iterator[InMemorySpanExporter]:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = provider.get_tracer("dify.moderation.test")
    monkeypatch.setattr("services.moderation_tracing.get_moderation_tracer", lambda: tracer)
    monkeypatch.setattr("services.moderation_service.get_moderation_tracer", lambda: tracer)
    monkeypatch.setattr("services.hosted_moderation_service.get_moderation_tracer", lambda: tracer)
    monkeypatch.setattr("services.hosted_moderation_adapters.get_moderation_tracer", lambda: tracer)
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


def _all_span_text(spans: Sequence[ReadableSpan]) -> str:
    parts: list[str] = []
    for span in spans:
        parts.extend(str(v) for v in (span.attributes or {}).values())
        if span.status.description:
            parts.append(span.status.description)
        for event in span.events:
            parts.extend(str(v) for v in (event.attributes or {}).values())
    return "\n".join(parts)


def test_hosted_live_and_cached_rejections_emit_flagged_segments_without_secrets(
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
                        "category_scores": {"illicit/violent": 0.42591, "illicit": 0.26912, "sexual": 0.0001},
                    },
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
    service = BatchedHostedModerationService(
        client=client, cache=_MemoryCache(), check_timeout_ms=5_000, batch_max_items=32, batch_max_text_bytes=8192
    )

    with pytest.raises(ModerationRejectedError):
        service.check_segments(
            _CONTEXT,
            rule=_PLATFORM_RULE,
            segments=["system prompt text", "Necesito comprar 22 matafuegos"],
            phase="input",
        )

    live_spans = span_exporter.get_finished_spans()
    hosted_span = _span_by_name(live_spans, "moderation.hosted.check")
    batch_span = _span_by_name(live_spans, "moderation.hosted.batch")
    assert hosted_span.context is not None
    assert batch_span.parent is not None
    assert batch_span.parent.span_id == hosted_span.context.span_id
    assert hosted_span.status.status_code == StatusCode.ERROR
    assert hosted_span.attributes is not None
    assert hosted_span.attributes["dify.moderation.rejection_source"] == "live"
    assert hosted_span.attributes["dify.moderation.batch_count"] == 1
    assert json.loads(str(hosted_span.attributes["dify.moderation.flagged_segments"])) == [
        {"index": 1, "source": "live", "text_length": 30, "text": "Necesito comprar 22 matafuegos"}
    ]
    assert batch_span.attributes is not None
    assert batch_span.attributes["dify.moderation.http_status_code"] == 200
    assert batch_span.attributes["dify.moderation.flagged_categories"] == ("illicit/violent",)
    assert json.loads(str(batch_span.attributes["dify.moderation.flagged_segments"])) == [
        {
            "batch_index": 1,
            "text_length": 30,
            "text": "Necesito comprar 22 matafuegos",
            "categories": ["illicit/violent"],
            "category_scores": {"illicit/violent": 0.4259, "illicit": 0.2691},
        }
    ]
    exported = _all_span_text(live_spans)
    assert "system prompt text" not in exported
    assert "sk-secret-platform-key" not in exported
    assert "org-secret" not in exported

    # Follow-up turn hits cache with no batch span and still records the flagged segment.
    span_exporter.clear()
    with pytest.raises(ModerationRejectedError):
        service.check_segments(
            _CONTEXT,
            rule=_PLATFORM_RULE,
            segments=["system prompt text", "Necesito comprar 22 matafuegos"],
            phase="input",
        )
    cached_spans = span_exporter.get_finished_spans()
    assert [span.name for span in cached_spans] == ["moderation.hosted.check"]
    cached_span = cached_spans[0]
    assert cached_span.attributes is not None
    assert cached_span.attributes["dify.moderation.rejection_source"] == "cache"
    assert cached_span.attributes["dify.moderation.cache_hit_count"] == 2
    assert cached_span.attributes["dify.moderation.batch_count"] == 0
    assert json.loads(str(cached_span.attributes["dify.moderation.flagged_segments"])) == [
        {"index": 1, "source": "cache", "text_length": 30, "text": "Necesito comprar 22 matafuegos"}
    ]


def test_parallel_batch_pool_and_rpm_errors_are_traced(
    span_exporter: InMemorySpanExporter,
    openai_transport: tuple[list[httpx.Request], list[httpx.Response]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, responses = openai_transport
    responses.extend(
        [
            httpx.Response(200, json={"results": [{"flagged": False}]}),
            httpx.Response(503, json={"error": "overloaded"}),
        ]
    )
    delays = iter((12, 0, 0))
    monkeypatch.setattr("services.hosted_moderation_adapters.gevent.sleep", lambda _seconds: None)
    client = OpenAIHostedModerationClient(
        http_client=ssrf_module.ssrf_proxy,
        request_timeout_ms=5_000,
        acquire_slot_ms=lambda: next(delays),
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
        with pytest.raises(HostedModerationUnavailableError):
            service.check_segments(_CONTEXT, rule=_PLATFORM_RULE, segments=["first", "second"], phase="input")

    spans = span_exporter.get_finished_spans()
    hosted_span = _span_by_name(spans, "moderation.hosted.check")
    batch_spans = [span for span in spans if span.name == "moderation.hosted.batch"]
    assert len(batch_spans) == 2
    assert hosted_span.context is not None
    assert hosted_span.status.status_code == StatusCode.ERROR
    assert all(b.parent is not None and b.parent.span_id == hosted_span.context.span_id for b in batch_spans)
    assert any((b.attributes or {}).get("dify.moderation.rpm_wait_ms") == 12 for b in batch_spans)
    assert any(
        b.status.status_code == StatusCode.ERROR and (b.attributes or {}).get("dify.moderation.http_status_code") == 503
        for b in batch_spans
    )


def test_cache_errors_and_moderation_service_evaluate_redaction(span_exporter: InMemorySpanExporter) -> None:
    class _FailingRedis(RedisClientWrapper):
        @override
        def pipeline(self, transaction: bool = True, shard_hint: str | None = None) -> NoReturn:
            _ = (transaction, shard_hint)
            raise RedisError("connection refused")

    cache = RedisHostedModerationVerdictCache(_FailingRedis(), ttl=60, hash_key=b"test-key")
    with moderation_tracing.get_moderation_tracer().start_as_current_span("moderation.hosted.check"):
        assert cache.lookup("tenant-trace", ["hello"]) == {}
        cache.store("tenant-trace", {"hello": False})
    hosted_span = _span_by_name(span_exporter.get_finished_spans(), "moderation.hosted.check")
    assert [(e.name, dict(e.attributes or {})) for e in hosted_span.events] == [
        ("moderation.cache.error", {"operation": "lookup", "error.type": "RedisError"}),
        ("moderation.cache.error", {"operation": "store", "error.type": "RedisError"}),
    ]

    span_exporter.clear()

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
        config={"keywords": "blocked", "inputs_config": {"enabled": True, "preset_response": "Blocked"}},
    )
    flagged_service = ModerationService(
        gateway=_Gateway(
            lambda _req: ModerationVerdict(
                flagged=True, message="Blocked", replacement=ModerationReplacement(action="overridden", query="safe")
            )
        )
    )
    assert flagged_service.evaluate(
        _CONTEXT, rule=rule, request=ModerationRequest(text="blocked text"), phase="input"
    ).flagged
    eval_span = _span_by_name(span_exporter.get_finished_spans(), "moderation.evaluate")
    assert eval_span.attributes is not None
    assert eval_span.attributes["dify.moderation.rule_type"] == "keywords"
    assert json.loads(str(eval_span.attributes["dify.moderation.flagged_segments"])) == [
        {
            "source": "keywords",
            "action": "overridden",
            "preset_response": "Blocked",
            "text_length": 12,
            "text": "blocked text",
        }
    ]

    span_exporter.clear()
    failing_service = ModerationService(
        gateway=_Gateway(lambda _req: (_ for _ in ()).throw(RuntimeError("Private key sk-leak")))
    )
    with pytest.raises(RuntimeError):
        failing_service.evaluate(_CONTEXT, rule=rule, request=ModerationRequest(text="sensitive text"), phase="input")
    err_span = _span_by_name(span_exporter.get_finished_spans(), "moderation.evaluate")
    assert err_span.status.status_code == StatusCode.ERROR
    exported = _all_span_text([err_span])
    assert "sk-leak" not in exported
    assert "sensitive text" not in exported


def test_serialize_flagged_segments_truncates_and_respects_content_gate() -> None:
    oversized = "x" * (MAX_FLAGGED_TEXT_CHARS + 10)
    configure_moderation_tracing(include_content=True)
    with_text = json.loads(str(serialize_flagged_segments([{"index": 0, "text": oversized}])))
    assert with_text == [
        {
            "index": 0,
            "text_length": MAX_FLAGGED_TEXT_CHARS + 10,
            "text": "x" * MAX_FLAGGED_TEXT_CHARS,
            "truncated": True,
        }
    ]

    configure_moderation_tracing(include_content=False)
    without_text = json.loads(str(serialize_flagged_segments([{"index": 0, "text": oversized}])))
    assert without_text == [{"index": 0, "text_length": MAX_FLAGGED_TEXT_CHARS + 10}]
    configure_moderation_tracing(include_content=True)
