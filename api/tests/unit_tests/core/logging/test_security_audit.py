import json
import logging
from collections.abc import Callable, Generator, Iterator
from decimal import Decimal

import httpx
import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import ALWAYS_OFF
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from sqlalchemy.orm import Session

from core.entities.provider_configuration import ProviderModelBundle
from core.entities.provider_entities import (
    CustomModelConfiguration,
    CustomProviderConfiguration,
    ModelLoadBalancingConfiguration,
    ModelSettings,
)
from core.logging import security_audit as audit
from core.logging.context import workflow_logging_context
from core.logging.filters import IdentityContextFilter, TraceContextFilter
from core.logging.structured_formatter import StructuredJSONFormatter
from core.model_manager import ModelInstance, ModelManager
from core.plugin.entities.plugin_daemon import PluginBasicBooleanResponse, PluginDaemonInnerError
from core.plugin.impl import base
from core.plugin.impl.model import PluginModelClient
from core.plugin.impl.model_runtime import PluginModelRuntime
from core.rag.datasource.vdb.vector_factory import _LazyEmbeddings
from core.rag.embedding.cached_embedding import CacheEmbedding
from extensions.ext_redis import redis_client
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage, UserPromptMessage
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.entities.provider_entities import (
    CredentialFormSchema,
    FieldModelSchema,
    FormType,
    ModelCredentialSchema,
    ProviderCredentialSchema,
)
from graphon.model_runtime.entities.text_embedding_entities import EmbeddingResult, EmbeddingUsage
from graphon.model_runtime.errors.invoke import InvokeAuthorizationError, InvokeConnectionError, InvokeRateLimitError
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from graphon.model_runtime.model_providers.base.text_embedding_model import TextEmbeddingModel
from graphon.model_runtime.model_providers.model_provider_factory import ModelProviderFactory
from models.dataset import Dataset
from models.provider import ProviderType
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.core.model_moderation_fixtures import RecordingLLM, RecordingProviderManager

_SECRET = "https://private-user:private-password@example.org/test?api_key=private-query"


@pytest.fixture
def spans(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None], caplog: pytest.LogCaptureFixture
) -> Iterator[InMemorySpanExporter]:
    config_overrides(ENABLE_OTEL=True, ENTERPRISE_DISABLE_RUNTIME_CREDENTIAL_CHECK=True)
    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(audit, "get_tracer", provider.get_tracer)
    caplog.set_level(logging.INFO, logger=audit.logger.name)
    filters = (TraceContextFilter(), IdentityContextFilter())
    for log_filter in filters:
        caplog.handler.addFilter(log_filter)
    try:
        yield exporter
    finally:
        for log_filter in filters:
            caplog.handler.removeFilter(log_filter)
        provider.shutdown()


def _events(caplog: pytest.LogCaptureFixture, name: str) -> list[dict[str, str]]:
    return [vars(record)["attributes"] for record in caplog.records if record.message == name]


def _assert_safe(caplog: pytest.LogCaptureFixture, spans: InMemorySpanExporter) -> None:
    formatter = StructuredJSONFormatter()
    for record in caplog.records:
        assert "private-" not in formatter.format(record)
        assert record.exc_info is None
    for span in spans.get_finished_spans():
        assert "private-" not in span.to_json()
        assert all(event.name != "exception" for event in span.events)


def _bundle() -> ProviderModelBundle:
    bundle = make_model_config(provider="openai", model="chat", mode="chat").provider_model_bundle
    configuration = bundle.configuration
    configuration.custom_configuration.provider = CustomProviderConfiguration(
        credentials={"api_key": "private-provider"}, current_credential_id="provider-record"
    )
    template = bundle.model_type_instance
    assert isinstance(template, LargeLanguageModel)
    bundle.model_type_instance = RecordingLLM(template, parts=["private-response", "second"])
    return bundle


def test_allowlist_is_shared_by_json_and_recording_spans(
    spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture
) -> None:
    carrier = {"traceparent": "00-0123456789abcdef0123456789abcdef-0123456789abcdef-01"}
    parent = trace.get_current_span(TraceContextTextMapPropagator().extract(carrier))
    with (
        trace.use_span(parent),
        workflow_logging_context(workflow_run_id="wf", user_id="user", tenant_id="tenant", request_id="req"),
    ):
        with (
            pytest.raises(RuntimeError),
            audit.operation(
                "model.attempt",
                provider="org/plugin/provider",
                model=_SECRET,
                credential_id="record-id",
                api_key="private-api-key",
                prompt="private-input",
                response="private-response",
                token="private-token",
                authorization="Bearer private-auth",
                document_id="sk-private-key",
                task_id={"nested": "private-value"},
                app_id="bad\nprivate-id",
                attachment=b"private-file",
                plugin_id="private-key@example.org",
            ),
        ):
            raise RuntimeError(_SECRET) from ValueError("private-cause")
    (record,) = [r for r in caplog.records if r.message == "model.attempt"]
    output = json.loads(StructuredJSONFormatter().format(record))
    (span,) = spans.get_finished_spans()
    assert output["identity"] == {"tenant_id": "tenant", "user_id": "user"}
    assert output["trace_id"] == "0123456789abcdef0123456789abcdef"
    assert span.context is not None
    assert output["span_id"] == f"{span.context.span_id:016x}"
    assert output["attributes"]["request_id"] == "req"
    assert output["attributes"]["error_class"] == "RuntimeError"
    assert output["attributes"]["credential_id"] == "record-id"
    assert span.attributes == {f"dify.{k}": v for k, v in output["attributes"].items()}
    assert span.status.status_code == trace.StatusCode.ERROR
    _assert_safe(caplog, spans)


@pytest.mark.parametrize(
    ("route", "record"), [("system", None), ("provider", "provider-record"), ("model", "model-record")]
)
def test_selected_route_survives_provider_configuration_changes(
    route: str, record: str | None, spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture
) -> None:
    bundle = _bundle()
    config = bundle.configuration
    if route == "system":
        config.using_provider_type = ProviderType.SYSTEM
        config.system_configuration.credentials = {"key": "private-system"}
    elif route == "model":
        config.custom_configuration.models = [
            CustomModelConfiguration(
                model="chat",
                model_type=ModelType.LLM,
                credentials={"key": "private-model"},
                current_credential_id=record,
            )
        ]
    instance = ModelInstance(bundle, "chat")
    config.using_provider_type = ProviderType.CUSTOM
    config.custom_configuration.models.clear()
    config.custom_configuration.provider = None
    instance.invoke_llm([], stream=False)
    (selected,) = _events(caplog, "model.credential_selected")
    (terminal,) = _events(caplog, "model.attempt")
    assert selected["provider_type"] == ("system" if route == "system" else "custom")
    assert selected.get("credential_id") == record
    assert terminal["result"] == "success"
    assert terminal["attempt_id"] == selected["attempt_id"]
    (span,) = spans.get_finished_spans()
    assert span.attributes
    assert span.attributes["dify.invocation_id"] == selected["invocation_id"]
    assert span.attributes.get("dify.credential_id") == record
    _assert_safe(caplog, spans)


def test_manager_caches_selection_with_credentials(
    spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture
) -> None:
    bundle = _bundle()
    manager = ModelManager(RecordingProviderManager(bundle), enable_credentials_cache=True)
    for new_id in ("rotated", "newest"):
        instance = manager.get_model_instance(bundle.configuration.tenant_id, "openai", ModelType.LLM, "chat")
        instance.invoke_llm([], stream=False)
        provider = bundle.configuration.custom_configuration.provider
        assert provider
        provider.current_credential_id = new_id
    attempts = _events(caplog, "model.attempt")
    assert [a["credential_id"] for a in attempts] == ["provider-record", "provider-record"]
    assert len({a["invocation_id"] for a in attempts}) == 2
    _assert_safe(caplog, spans)


@pytest.mark.parametrize("explicit", [False, True])
def test_lb_retries_and_inherited_origin(
    explicit: bool, spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _bundle()
    configs = [
        ModelLoadBalancingConfiguration(
            id=f"lb-{i}", name=f"slot-{i}", credential_id=f"record-{i}", credentials={"key": f"private-key-{i}"}
        )
        for i in range(3)
    ]
    configs.append(ModelLoadBalancingConfiguration(id="lb-3", name="__inherit__", credentials={}))
    bundle.configuration.model_settings = [
        ModelSettings(model="chat", model_type=ModelType.LLM, load_balancing_configs=configs)
    ]
    index = iter(range(1, 5))
    monkeypatch.setattr(redis_client, "incr", lambda _key: next(index))
    failures = iter([InvokeRateLimitError, InvokeAuthorizationError, InvokeConnectionError, None])
    model = bundle.model_type_instance
    assert isinstance(model, RecordingLLM)
    invoke = model.invoke

    def failing_invoke(**kwargs: object) -> object:
        failure = next(failures)
        if failure:
            raise failure(_SECRET)
        assert kwargs["credentials"] == instance.credentials
        return invoke("chat", instance.credentials, [], stream=False)

    monkeypatch.setattr(model, "invoke", failing_invoke)
    instance = ModelInstance(bundle, "chat", credentials={"key": "private-manual"} if explicit else None)
    instance.invoke_llm([], stream=False)
    attempts = _events(caplog, "model.attempt")
    assert [a["load_balancing_config_id"] for a in attempts] == ["lb-0", "lb-1", "lb-2", "lb-3"]
    assert [a.get("credential_id") for a in attempts] == [
        "record-0",
        "record-1",
        "record-2",
        None if explicit else "provider-record",
    ]
    assert attempts[-1]["provider_type"] == ("unknown" if explicit else "custom")
    assert [a.get("error_class") for a in attempts] == [
        "InvokeRateLimitError",
        "InvokeAuthorizationError",
        "InvokeConnectionError",
        None,
    ]
    assert len({a["invocation_id"] for a in attempts}) == 1
    assert len({a["attempt_id"] for a in attempts}) == 4
    assert [s.attributes["dify.attempt_id"] for s in spans.get_finished_spans() if s.attributes] == [
        a["attempt_id"] for a in attempts
    ]
    assert configs[-1].credentials == {}
    _assert_safe(caplog, spans)


@pytest.mark.parametrize("mode", ["complete", "close", "unread", "error"])
def test_stream_reports_exactly_one_terminal_and_restores_span(
    mode: str, spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    bundle = _bundle()
    instance = ModelInstance(bundle, "chat")
    source = bundle.model_type_instance
    assert isinstance(source, RecordingLLM)
    if mode == "error":

        def failed_stream(**_kwargs: object) -> Generator[str]:
            yield "private-response"
            raise InvokeConnectionError(_SECRET)

        monkeypatch.setattr(source, "invoke", failed_stream)
    parent = trace.get_current_span()
    stream = instance.invoke_llm([], stream=True)
    assert not spans.get_finished_spans()
    assert not _events(caplog, "model.attempt")
    if mode != "unread":
        next(stream)
    assert trace.get_current_span() is parent
    if mode == "complete":
        assert len(list(stream)) == 1
    elif mode == "error":
        with pytest.raises(InvokeConnectionError):
            next(stream)
    stream.close()
    if mode == "close":
        assert source.stream_closed
    (terminal,) = _events(caplog, "model.attempt")
    assert terminal["result"] == {"complete": "success", "error": "exception"}.get(mode, "cancelled")
    (span,) = spans.get_finished_spans()
    assert span.attributes
    assert span.attributes["dify.result"] == terminal["result"]
    assert trace.get_current_span() is parent
    _assert_safe(caplog, spans)


@pytest.mark.parametrize(("scope", "result"), [("provider", "false"), ("model", "true"), ("model", "exception")])
def test_independent_validation_propagates_actual_plugin_result(
    scope: str,
    result: str,
    spans: InMemorySpanExporter,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = _bundle()
    config = bundle.configuration
    provider = config.provider
    form = CredentialFormSchema(variable="endpoint", label=provider.label, type=FormType.TEXT_INPUT)
    provider.provider_credential_schema = ProviderCredentialSchema(credential_form_schemas=[form])
    provider.model_credential_schema = ModelCredentialSchema(
        model=FieldModelSchema(label=provider.label), credential_form_schemas=[form]
    )
    runtime = bundle.model_type_instance.model_runtime
    assert isinstance(runtime, PluginModelRuntime)
    config.bind_model_runtime(runtime)
    runtime.user_id = "operator"
    runtime._provider_identifiers["langgenius/openai/openai"] = "langgenius/openai:1.2.3@abcdef"
    monkeypatch.setattr(ModelProviderFactory, "get_model_provider", lambda _self, **_kwargs: config.provider)

    def respond(*_args: object, **_kwargs: object) -> Iterator[PluginBasicBooleanResponse]:
        if result == "exception":
            raise RuntimeError(_SECRET)
        yield PluginBasicBooleanResponse(result=result == "true")

    monkeypatch.setattr(runtime.client, "_request_with_plugin_daemon_response_stream", respond)
    if scope == "provider":
        config.validate_provider_credentials({"endpoint": _SECRET})
    elif result == "exception":
        with pytest.raises(RuntimeError):
            config.validate_custom_model_credentials(ModelType.LLM, "chat", {"endpoint": _SECRET})
    else:
        config.validate_custom_model_credentials(ModelType.LLM, "chat", {"endpoint": _SECRET})
    (entry,) = _events(caplog, "credential.validation")
    (plugin,) = _events(caplog, "plugin.credential_validation")
    assert entry["validation_id"] == plugin["validation_id"]
    assert entry["validation_scope"] == scope
    assert entry["tenant_id"] == config.tenant_id
    assert entry["user_id"] == plugin["user_id"] == "operator"
    assert entry["result"] == plugin["result"] == result
    assert plugin["plugin_unique_identifier"] == "langgenius/openai:1.2.3@abcdef"
    assert "credential_id" not in entry
    assert "credential_id" not in plugin
    dispatch, outer = spans.get_finished_spans()
    assert dispatch.parent == outer.context
    for span in (dispatch, outer):
        assert span.attributes
        assert span.attributes["dify.validation_id"] == entry["validation_id"]
        assert span.attributes["dify.result"] == result
        assert "dify.duration_ms" in span.attributes
        if result != "true":
            assert span.status.status_code == trace.StatusCode.ERROR
            assert span.attributes["dify.error_class"] == (
                "RuntimeError" if result == "exception" else "ValidationRejected"
            )
    _assert_safe(caplog, spans)


def test_unsampled_trace_keeps_complete_logs(
    spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = TracerProvider(sampler=ALWAYS_OFF)
    provider.add_span_processor(SimpleSpanProcessor(spans))
    monkeypatch.setattr(audit, "get_tracer", provider.get_tracer)
    try:
        with audit.embedding_context(dataset_id="dataset", document_id="doc", index_task_id="task", batch_id="batch"):
            CacheEmbedding(_embedding(monkeypatch, retry=False)).embed_query("private-uncached")
        (selected,) = _events(caplog, "model.credential_selected")
        (dispatch,) = _events(caplog, "plugin.embedding")
        assert selected["attempt_id"] == dispatch["attempt_id"]
        assert selected["invocation_id"] == dispatch["invocation_id"]
        assert selected["dataset_id"] == "dataset"
        assert selected["index_task_id"] == "task"
        assert not spans.get_finished_spans()
        assert not audit.embedding_metadata(None)
        _assert_safe(caplog, spans)
    finally:
        provider.shutdown()


def _embedding(monkeypatch: pytest.MonkeyPatch, *, retry: bool) -> ModelInstance:
    bundle = _bundle()
    config = bundle.configuration
    runtime = bundle.model_type_instance.model_runtime
    assert isinstance(runtime, PluginModelRuntime)
    runtime.user_id = "account"
    bundle.model_type_instance = TextEmbeddingModel(provider_schema=config.provider, model_runtime=runtime)
    if retry:
        config.model_settings = [
            ModelSettings(
                model="embed",
                model_type=ModelType.TEXT_EMBEDDING,
                load_balancing_configs=[
                    ModelLoadBalancingConfiguration(id="lb-a", name="A", credentials={"key": "private-a"}),
                    ModelLoadBalancingConfiguration(id="lb-b", name="B", credentials={"key": "private-b"}),
                ],
            )
        ]
        indices = iter((1, 2, 3))
        monkeypatch.setattr(redis_client, "incr", lambda _key: next(indices))
    monkeypatch.setattr(runtime, "get_model_schema", lambda **_kwargs: None)
    first = True

    def respond(**kwargs: object) -> Iterator[EmbeddingResult]:
        nonlocal first
        assert "dataset_id" not in str(kwargs["data"])
        assert "attempt_id" not in str(kwargs["data"])
        if retry and first:
            first = False
            raise InvokeRateLimitError(_SECRET)
        yield EmbeddingResult(
            model="embed",
            embeddings=[[3.0, 4.0]],
            usage=EmbeddingUsage(
                tokens=1,
                total_tokens=1,
                unit_price=Decimal(1),
                price_unit=Decimal(1),
                total_price=Decimal(1),
                currency="USD",
                latency=0.1,
            ),
        )

    monkeypatch.setattr(runtime.client, "_request_with_plugin_daemon_response_stream", respond)
    return ModelInstance(
        bundle,
        "embed",
        request_metadata={"app_id": "app", "dataset_id": "stale", "token": "private-token", "attempt_id": "stale"},
    )


def test_embedding_batches_retry_and_cache_are_distinct(
    spans: InMemorySpanExporter,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    assert not sqlite_session.in_transaction()
    cache = CacheEmbedding(_embedding(monkeypatch, retry=True))
    texts = ["private-first", "private-second"]
    with audit.embedding_context(
        tenant_id="test-tenant-id", dataset_id="dataset", document_id="document", index_task_id="task", batch_id="batch"
    ):
        assert cache.embed_documents(texts) == [[0.6, 0.8], [0.6, 0.8]]
        assert cache.embed_documents(texts) == [[0.6, 0.8], [0.6, 0.8]]
    (hits,) = _events(caplog, "embedding.cache_hit")
    assert hits["input_count"] == 2
    assert "attempt_id" not in hits
    misses = _events(caplog, "embedding.cache_miss")
    assert len(misses) == 2
    attempts = _events(caplog, "model.attempt")
    dispatches = _events(caplog, "plugin.embedding")
    assert [d["result"] for d in dispatches] == ["exception", "success", "success"]
    assert dispatches[0]["error_class"] == "InvokeRateLimitError"
    assert [d["invocation_id"] for d in dispatches] == [
        misses[0]["invocation_id"],
        misses[0]["invocation_id"],
        misses[1]["invocation_id"],
    ]
    assert len({d["attempt_id"] for d in dispatches}) == 3
    assert [a["attempt_id"] for a in attempts] == [d["attempt_id"] for d in dispatches]
    assert [a["load_balancing_config_id"] for a in attempts] == ["lb-a", "lb-b", "lb-a"]
    assert all("credential_id" not in a for a in attempts)
    for dispatch in dispatches:
        assert dispatch["dataset_id"] == "dataset"
        assert dispatch["app_id"] == "app"
        assert dispatch["input_type"] == "document"
        assert dispatch["plugin_id"] == "langgenius/openai"
        assert dispatch["user_id"] == "account"
        assert dispatch["index_task_id"] == "task"
    for span in spans.get_finished_spans():
        assert span.attributes
        assert span.attributes["dify.document_id"] == "document"
        assert span.attributes["dify.batch_id"] == "batch"
        if span.name == "plugin.embedding":
            assert span.attributes["dify.attempt_id"] in {a["attempt_id"] for a in attempts}
    _assert_safe(caplog, spans)


def test_lazy_query_hit_avoids_model_resolution_and_miss_reaches_plugin(
    spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    dataset = Dataset(
        id="dataset",
        tenant_id="test-tenant-id",
        name="test",
        created_by="user",
        embedding_model_provider="openai",
        embedding_model="embed",
    )
    query = "private-question"
    cache: dict[str, str] = {}
    monkeypatch.setattr(redis_client, "get", cache.get)
    monkeypatch.setattr(redis_client, "setex", lambda key, _ttl, value: cache.__setitem__(key, value))
    proxy = _LazyEmbeddings(dataset)
    proxy._real = CacheEmbedding(_embedding(monkeypatch, retry=False))
    assert proxy.embed_query(query) == [0.6, 0.8]
    fresh = _LazyEmbeddings(dataset)
    assert fresh.embed_query(query) == [0.6, 0.8]
    assert fresh._real is None
    (hit,) = _events(caplog, "embedding.cache_hit")
    (dispatch,) = _events(caplog, "plugin.embedding")
    assert hit["dataset_id"] == dispatch["dataset_id"] == "dataset"
    assert "document_id" not in dispatch
    assert "index_task_id" not in dispatch
    assert dispatch["input_type"] == hit["input_type"] == "query"
    assert len(_events(caplog, "model.attempt")) == 1
    _assert_safe(caplog, spans)


def test_transport_error_does_not_reach_logs_or_span_events(
    spans: InMemorySpanExporter, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    def disconnect(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(_SECRET, request=request)

    with httpx.Client(transport=httpx.MockTransport(disconnect)) as client:
        monkeypatch.setattr(base, "_httpx_client", client)
        plugin = PluginModelClient(plugin_unique_identifier="org/plugin:1.0@abcdef")
        with pytest.raises(PluginDaemonInnerError):
            plugin.validate_provider_credentials("tenant", "user", "org/plugin", "provider", {"api_key": "private-key"})
    (error,) = _events(caplog, "model.dependency_error")
    assert error["error_class"] == "ConnectError"
    (event,) = _events(caplog, "plugin.credential_validation")
    assert event["result"] == "exception"
    assert event["plugin_unique_identifier"] == "org/plugin:1.0@abcdef"
    _assert_safe(caplog, spans)


def test_application_debug_does_not_enable_graphon_content_callback(
    spans: InMemorySpanExporter,
    caplog: pytest.LogCaptureFixture,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle = make_model_config(provider="openai", model="chat", mode="chat").provider_model_bundle
    runtime = bundle.model_type_instance.model_runtime
    result = LLMResult(
        model="chat",
        prompt_messages=[],
        message=AssistantPromptMessage(content="private-output"),
        usage=LLMUsage.empty_usage(),
    )
    monkeypatch.setattr(runtime, "invoke_llm", lambda **_kwargs: result)
    with caplog.at_level(logging.DEBUG):
        response = ModelInstance(bundle, "chat", credentials={"key": "private-key"}).invoke_llm(
            [UserPromptMessage(content="private-prompt")], stream=False, request_metadata={"token": "private-token"}
        )
    assert response.message.content == "private-output"
    assert "private-" not in capsys.readouterr().out
    _assert_safe(caplog, spans)


@pytest.mark.parametrize("external", [False, True])
def test_instrumentation_gate_and_metadata_projection(
    external: bool,
    spans: InMemorySpanExporter,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(ENABLE_OTEL=False)
    monkeypatch.setenv("ENABLE_OTEL_FOR_INSTRUMENT", str(external))
    metadata = {
        "dataset_id": "dataset",
        "task_id": "task",
        "app_id": "app",
        "attempt_id": "attempt",
        "invocation_id": "invocation",
        "model": _SECRET,
        "token": "private-token",
        "credential_id": "private-untrusted",
        "created_by": "knowledge",
        "document_id": "bad\nprivate-id",
    }
    before = dict(metadata)
    assert audit.embedding_metadata(metadata) == {
        "dataset_id": "dataset",
        "task_id": "task",
        "app_id": "app",
        "attempt_id": "attempt",
        "invocation_id": "invocation",
    }
    with audit.operation("plugin.embedding", **audit.embedding_metadata(metadata)):
        audit.emit("embedding.cache_hit", prompt="private-text", model=_SECRET)
    assert metadata == before
    assert len(spans.get_finished_spans()) == int(external)
    assert len(_events(caplog, "plugin.embedding")) == 1
    _assert_safe(caplog, spans)
