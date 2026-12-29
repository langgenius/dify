import json
import logging
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass, field
from typing import Literal
from unittest.mock import patch

import httpx
import pytest
from flask import Flask
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from pydantic import BaseModel

from configs import dify_config
from core.entities.embedding_type import EmbeddingInputType
from core.entities.provider_configuration import ProviderConfiguration, ProviderModelBundle
from core.entities.provider_entities import (
    CustomConfiguration,
    ProviderQuotaType,
    QuotaConfiguration,
    QuotaUnit,
    SystemConfiguration,
)
from core.logging.context import (
    IdentityContext,
    LoggingContext,
    get_logging_context,
    task_logging_context,
    use_logging_context,
)
from core.logging.filters import TraceContextFilter
from core.logging.structured_formatter import LogDict, StructuredJSONFormatter
from core.model_context import get_credit_usage_metadata
from core.model_manager import ModelInstance
from core.plugin.backwards_invocation.model import PluginModelBackwardsInvocation
from core.plugin.entities.plugin_daemon import PluginDaemonInnerError, TTSAudioChunk
from core.plugin.entities.request import (
    InvokableModelTokenLimits,
    RequestInvokeLLM,
    RequestInvokeMultimodalEmbedding,
    RequestInvokeRerank,
    RequestInvokeSummary,
    RequestInvokeTextEmbedding,
    RequestInvokeTTS,
    RequestListModels,
)
from core.plugin.impl import base
from core.plugin.impl.agent import PluginAgentClient
from core.plugin.impl.model_runtime_factory import create_plugin_model_runtime
from enums import DeploymentEdition
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.llm_entities import LLMResult, LLMResultChunk, LLMResultChunkDelta, LLMUsage
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage, UserPromptMessage
from graphon.model_runtime.entities.model_entities import (
    AIModelEntity,
    FetchFrom,
    ModelFeature,
    ModelPropertyKey,
    ModelType,
)
from graphon.model_runtime.entities.provider_entities import ProviderEntity
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from graphon.model_runtime.model_providers.base.rerank_model import RerankModel
from graphon.model_runtime.model_providers.base.text_embedding_model import TextEmbeddingModel
from graphon.model_runtime.model_providers.base.tts_model import TTSModel
from graphon.model_runtime.protocols.tts_runtime import TTSChunk
from models.account import Tenant
from models.provider import ProviderType
from services.billing_client import transport
from tests.helpers.unit.knowledge_fs_core_fakes import Marker


def _tts_model_instance() -> ModelInstance:
    provider = ProviderEntity(
        provider="provider-a",
        label=I18nObject(en_US="Test"),
        supported_model_types=[ModelType.TTS],
        configurate_methods=[],
    )
    return ModelInstance(
        provider_model_bundle=ProviderModelBundle(
            configuration=ProviderConfiguration(
                tenant_id="tenant-1",
                provider=provider,
                preferred_provider_type=ProviderType.CUSTOM,
                using_provider_type=ProviderType.CUSTOM,
                system_configuration=SystemConfiguration(enabled=False),
                custom_configuration=CustomConfiguration(provider=None),
                model_settings=[],
            ),
            model_type_instance=TTSModel(
                provider_schema=provider,
                model_runtime=create_plugin_model_runtime(tenant_id="tenant-1", user_id="user-1"),
            ),
        ),
        model="qwen3-tts-flash",
        credentials={},
    )


def _tts_schema(audio_type: str) -> AIModelEntity:
    return AIModelEntity(
        model="qwen3-tts-flash",
        label=I18nObject(en_US="Test"),
        model_type=ModelType.TTS,
        fetch_from=FetchFrom.PREDEFINED_MODEL,
        model_properties={ModelPropertyKey.AUDIO_TYPE: audio_type},
    )


def test_system_model_helpers_forward_user_id() -> None:
    with (
        patch(
            "core.plugin.backwards_invocation.model.ModelInvocationUtils.get_max_llm_context_tokens",
            return_value=4096,
        ) as mock_max_tokens,
        patch(
            "core.plugin.backwards_invocation.model.ModelInvocationUtils.calculate_tokens",
            return_value=7,
        ) as mock_prompt_tokens,
    ):
        assert PluginModelBackwardsInvocation.get_system_model_max_tokens("tenant-1", user_id="user-1") == 4096
        assert (
            PluginModelBackwardsInvocation.get_prompt_tokens(
                "tenant-1",
                [UserPromptMessage(content="hello")],
                user_id="user-1",
            )
            == 7
        )

    mock_max_tokens.assert_called_once_with(tenant_id="tenant-1", user_id="user-1")
    mock_prompt_tokens.assert_called_once_with(
        tenant_id="tenant-1",
        prompt_messages=[UserPromptMessage(content="hello")],
        user_id="user-1",
    )


def test_invoke_summary_uses_same_user_scope_for_token_helpers() -> None:
    tenant = Tenant(name="Test Workspace")
    tenant.id = "tenant-1"
    payload = RequestInvokeSummary(text="short", instruction="keep it concise")

    with (
        patch.object(
            PluginModelBackwardsInvocation,
            "get_system_model_max_tokens",
            return_value=100,
        ) as mock_max_tokens,
        patch.object(
            PluginModelBackwardsInvocation,
            "get_prompt_tokens",
            return_value=10,
        ) as mock_prompt_tokens,
    ):
        assert PluginModelBackwardsInvocation.invoke_summary("user-1", tenant, payload) == "short"

    mock_max_tokens.assert_called_once_with(tenant_id="tenant-1", user_id="user-1")
    mock_prompt_tokens.assert_called_once_with(
        tenant_id="tenant-1",
        prompt_messages=[UserPromptMessage(content="short")],
        user_id="user-1",
    )


def _backwards_invocation_model_tenant() -> Tenant:
    tenant = Tenant(name="Test Workspace")
    tenant.id = "tenant-1"
    return tenant


@dataclass
class _RecordingModelInstance:
    """Bound model instance double: returns a canned result and records invocation kwargs."""

    result: str
    calls: list[tuple[str, dict[str, object]]] = field(default_factory=list)

    def invoke_text_embedding(self, **kwargs: object) -> str:
        self.calls.append(("invoke_text_embedding", kwargs))
        return self.result

    def invoke_multimodal_embedding(self, **kwargs: object) -> str:
        self.calls.append(("invoke_multimodal_embedding", kwargs))
        return self.result

    def invoke_rerank(self, **kwargs: object) -> str:
        self.calls.append(("invoke_rerank", kwargs))
        return self.result


@dataclass(frozen=True)
class _ModelProvider:
    provider: str


@dataclass(frozen=True)
class _ActiveModel:
    deprecated: bool
    features: list[ModelFeature]
    fetch_from: str
    label: dict[str, str]
    model: str
    model_properties: dict[str, int]
    model_type: ModelType
    provider: _ModelProvider
    status: str


@dataclass
class _ProviderConfigurations:
    models: list[_ActiveModel]
    get_models_calls: list[dict[str, object]] = field(default_factory=list)

    def get_models(self, **kwargs: object) -> list[_ActiveModel]:
        self.get_models_calls.append(kwargs)
        return self.models


@dataclass(frozen=True)
class _BackwardsInvocationModelProvidermanager:
    configurations: _ProviderConfigurations

    def get_configurations(self, _tenant_id: str) -> _ProviderConfigurations:
        return self.configurations


@dataclass(frozen=True)
class _InstalledPlugin:
    plugin_id: str
    plugin_unique_identifier: str


@dataclass(frozen=True)
class _ParameterRule:
    name: str
    use_template: str | None
    max: object
    default: object = None


@dataclass(frozen=True)
class _ModelSchema:
    model_properties: dict[str, int]
    parameter_rules: list[_ParameterRule]


@dataclass(frozen=True)
class _SchemaModelInstance:
    schema: _ModelSchema

    def get_model_schema(self) -> _ModelSchema:
        return self.schema


def test_invoke_text_embedding_forwards_input_type_to_bound_model_instance() -> None:
    tenant = _backwards_invocation_model_tenant()
    payload = RequestInvokeTextEmbedding(
        provider="langgenius/openai/openai",
        model="text-embedding-3-small",
        texts=["query text"],
        input_type=EmbeddingInputType.QUERY,
    )
    model_instance = _RecordingModelInstance(result="embedding-result")

    with patch.object(
        PluginModelBackwardsInvocation,
        "_get_bound_model_instance",
        return_value=model_instance,
    ) as mock_get_model:
        result = PluginModelBackwardsInvocation.invoke_text_embedding("user-1", tenant, payload)

    assert result == "embedding-result"
    mock_get_model.assert_called_once_with(
        tenant_id="tenant-1",
        user_id="user-1",
        provider="langgenius/openai/openai",
        model_type=ModelType.TEXT_EMBEDDING,
        model="text-embedding-3-small",
        request_metadata={},
    )
    assert model_instance.calls == [
        ("invoke_text_embedding", {"texts": ["query text"], "input_type": EmbeddingInputType.QUERY})
    ]


def test_invoke_multimodal_embedding_uses_bound_model_instance() -> None:
    tenant = _backwards_invocation_model_tenant()
    documents = [{"content": "AQID", "content_type": "image", "file_id": "asset.png"}]
    payload = RequestInvokeMultimodalEmbedding(
        provider="langgenius/clip/clip",
        model="clip-multimodal",
        documents=documents,
        input_type=EmbeddingInputType.DOCUMENT,
    )
    model_instance = _RecordingModelInstance(result="embedding-result")

    with patch.object(
        PluginModelBackwardsInvocation,
        "_get_bound_model_instance",
        return_value=model_instance,
    ) as mock_get_model:
        result = PluginModelBackwardsInvocation.invoke_multimodal_embedding("user-1", tenant, payload)

    assert result == "embedding-result"
    mock_get_model.assert_called_once_with(
        tenant_id="tenant-1",
        user_id="user-1",
        provider="langgenius/clip/clip",
        model_type=ModelType.TEXT_EMBEDDING,
        model="clip-multimodal",
        request_metadata={},
    )
    assert model_instance.calls == [
        (
            "invoke_multimodal_embedding",
            {"multimodel_documents": documents, "input_type": EmbeddingInputType.DOCUMENT},
        )
    ]


def test_invoke_rerank_accepts_omitted_threshold_and_top_n() -> None:
    tenant = _backwards_invocation_model_tenant()
    payload = RequestInvokeRerank(
        provider="langgenius/cohere/cohere",
        model="rerank-v3.5",
        query="query",
        docs=["first", "second"],
    )
    model_instance = _RecordingModelInstance(result="rerank-result")

    with patch.object(
        PluginModelBackwardsInvocation,
        "_get_bound_model_instance",
        return_value=model_instance,
    ):
        result = PluginModelBackwardsInvocation.invoke_rerank("user-1", tenant, payload)

    assert result == "rerank-result"
    assert model_instance.calls == [
        (
            "invoke_rerank",
            {"query": "query", "docs": ["first", "second"], "score_threshold": None, "top_n": None},
        )
    ]


@pytest.mark.parametrize(
    ("model_type", "selected"),
    [(ModelType.TEXT_EMBEDDING, False), (ModelType.LLM, False), (ModelType.LLM, True)],
)
def test_list_models_returns_only_active_tenant_models_with_installed_identity(
    model_type: Literal[ModelType.LLM, ModelType.TEXT_EMBEDDING], selected: bool
) -> None:
    model_name = "selected-model"
    payload = RequestListModels(model_type=model_type, model=model_name if selected else None, limit=10)
    provider = _ModelProvider(provider="langgenius/openai/openai")
    active_model = _ActiveModel(
        deprecated=False,
        features=[ModelFeature.VISION],
        fetch_from="predefined-model",
        label={"en_US": "Embedding"},
        model=model_name,
        model_properties={"context_size": 8191},
        model_type=model_type,
        provider=provider,
        status="active",
    )
    configurations = _ProviderConfigurations(models=[active_model])
    provider_manager = _BackwardsInvocationModelProvidermanager(configurations=configurations)
    installed_plugin = _InstalledPlugin(
        plugin_id="langgenius/openai",
        plugin_unique_identifier="langgenius/openai:1.0.0@sha256:installed",
    )

    with (
        patch(
            "core.plugin.backwards_invocation.model.create_plugin_provider_manager",
            return_value=provider_manager,
        ),
        patch("core.plugin.backwards_invocation.model.PluginService.list", return_value=[installed_plugin]),
        patch.object(
            PluginModelBackwardsInvocation,
            "_model_token_limits",
            return_value=InvokableModelTokenLimits(
                context_tokens=32768, max_output_tokens=8192, output_parameter="maxtoken"
            ),
        ) as resolve_limits,
    ):
        result = PluginModelBackwardsInvocation.list_models("tenant-1", "user-1", payload)

    assert result.next_offset is None
    assert [item.model for item in result.items] == [model_name]
    assert result.items[0].plugin_id == "langgenius/openai"
    assert result.items[0].provider == "openai"
    assert result.items[0].plugin_unique_identifier == installed_plugin.plugin_unique_identifier
    assert result.items[0].capabilities["features"] == ["vision"]
    assert configurations.get_models_calls == [{"model_type": model_type, "only_active": True}]
    if selected:
        resolve_limits.assert_called_once_with(
            tenant_id="tenant-1", user_id="user-1", provider=provider.provider, model=model_name
        )
        assert result.items[0].model_dump()["token_limits"] == {
            "context_tokens": 32768,
            "max_output_tokens": 8192,
            "output_parameter": "maxtoken",
        }
    else:
        resolve_limits.assert_not_called()
        assert result.items[0].token_limits is None


@pytest.mark.parametrize("parameter", ["max_tokens", "max_completion_tokens", "maxtoken", "custom_limit"])
def test_model_token_limits_use_schema_maximum_not_default(parameter: str) -> None:
    schema = _ModelSchema(
        model_properties={"context_size": 131072},
        parameter_rules=[_ParameterRule(name=parameter, use_template="max_tokens", max=32768.0, default=1024)],
    )
    instance = _SchemaModelInstance(schema=schema)
    with patch.object(PluginModelBackwardsInvocation, "_get_bound_model_instance", return_value=instance) as bound:
        limits = PluginModelBackwardsInvocation._model_token_limits(
            tenant_id="tenant-1", user_id="user-1", provider="plugin/provider", model="selected-model"
        )
    assert limits is not None
    assert limits.context_tokens == 131072
    assert limits.max_output_tokens == 32768
    assert limits.output_parameter == parameter
    bound.assert_called_once_with(
        tenant_id="tenant-1",
        user_id="user-1",
        provider="plugin/provider",
        model_type=ModelType.LLM,
        model="selected-model",
    )


@pytest.mark.parametrize("maximum", [None, 0, -1, True, float("inf"), float("nan"), 10**400, 12.5, "32768"])
def test_model_token_limits_do_not_invent_unknown_output_capacity(maximum: object) -> None:
    schema = _ModelSchema(
        model_properties={"context_size": 8192},
        parameter_rules=[_ParameterRule(name="max_tokens", use_template=None, max=maximum, default=4096)],
    )
    with patch.object(
        PluginModelBackwardsInvocation,
        "_get_bound_model_instance",
        return_value=_SchemaModelInstance(schema=schema),
    ):
        limits = PluginModelBackwardsInvocation._model_token_limits(
            tenant_id="tenant-1", user_id="user-1", provider="plugin/provider", model="selected-model"
        )
    assert limits is not None
    assert limits.context_tokens == 8192
    assert limits.max_output_tokens is None


def test_model_token_limits_respect_the_tighter_declared_alias() -> None:
    schema = _ModelSchema(
        model_properties={},
        parameter_rules=[
            _ParameterRule(name="max_tokens", use_template=None, max=32768),
            _ParameterRule(name="max_output_tokens", use_template=None, max=8192),
        ],
    )
    with patch.object(
        PluginModelBackwardsInvocation,
        "_get_bound_model_instance",
        return_value=_SchemaModelInstance(schema=schema),
    ):
        limits = PluginModelBackwardsInvocation._model_token_limits(
            tenant_id="tenant-1", user_id="user-1", provider="plugin/provider", model="selected-model"
        )
    assert limits is not None
    assert limits.max_output_tokens == 8192
    assert limits.output_parameter == "max_output_tokens"


def test_invoke_tts_emits_the_verified_mime_type_for_backwards_invocation() -> None:
    tenant = Tenant(name="Test Workspace")
    tenant.id = "tenant-1"
    model_instance = _tts_model_instance()
    payload = RequestInvokeTTS(
        provider="provider-a",
        model="qwen3-tts-flash",
        content_text="hello",
        voice="Cherry",
    )

    with (
        patch.object(PluginModelBackwardsInvocation, "_get_bound_model_instance", return_value=model_instance),
        patch.object(
            model_instance.model_type_instance,
            "invoke",
            return_value=[TTSChunk(data=b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00audio-data", mime_type=None)],
        ),
        patch.object(model_instance.model_type_instance, "get_model_schema", return_value=_tts_schema("wav")),
    ):
        result = list(PluginModelBackwardsInvocation.invoke_tts("user-1", tenant, payload))

    assert result == [
        {
            "result": "524946462400000057415645666d742010000000617564696f2d64617461",
            "mime_type": "audio/wav",
        }
    ]


def test_invoke_tts_defers_provider_errors_until_the_response_generator_is_consumed() -> None:
    tenant = Tenant(name="Test Workspace")
    tenant.id = "tenant-1"
    model_instance = _tts_model_instance()
    payload = RequestInvokeTTS(
        provider="provider-a",
        model="qwen3-tts-flash",
        content_text="hello",
        voice="Cherry",
    )

    with (
        patch.object(PluginModelBackwardsInvocation, "_get_bound_model_instance", return_value=model_instance),
        patch.object(
            model_instance.model_type_instance, "invoke", side_effect=RuntimeError("provider failed")
        ) as invoke,
    ):
        response = PluginModelBackwardsInvocation.invoke_tts("user-1", tenant, payload)

        invoke.assert_not_called()
        with pytest.raises(RuntimeError, match="provider failed"):
            next(response)


def test_backwards_event_stream_serializes_a_deferred_mime_error() -> None:
    tenant = Tenant(name="Test Workspace")
    tenant.id = "tenant-1"
    model_instance = _tts_model_instance()
    payload = RequestInvokeTTS(
        provider="provider-a",
        model="qwen3-tts-flash",
        content_text="hello",
        voice="Cherry",
    )

    with (
        patch.object(PluginModelBackwardsInvocation, "_get_bound_model_instance", return_value=model_instance),
        patch.object(
            model_instance.model_type_instance,
            "invoke",
            return_value=[
                TTSChunk(
                    data=TTSAudioChunk(b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00audio-data", "audio/mpeg"),
                    mime_type="audio/mpeg",
                )
            ],
        ),
        patch.object(model_instance.model_type_instance, "get_model_schema", return_value=_tts_schema("mp3")),
    ):
        response = PluginModelBackwardsInvocation.invoke_tts("user-1", tenant, payload)
        chunks = list(PluginModelBackwardsInvocation.convert_to_event_stream(response))

    assert json.loads(chunks[0])["error"].startswith("TTS provider output MIME does not match")


"""Exercise backwards invocation through the real hosted quota owner, with no external I/O."""


_MODEL_TYPE_CLASSES: dict[ModelType, type[LargeLanguageModel] | type[TextEmbeddingModel] | type[RerankModel]] = {
    ModelType.LLM: LargeLanguageModel,
    ModelType.TEXT_EMBEDDING: TextEmbeddingModel,
    ModelType.RERANK: RerankModel,
}


@dataclass(frozen=True)
class _ModelBillingAttributionProvidermanager:
    bundle: ProviderModelBundle

    def get_provider_model_bundle(self, **_kwargs: object) -> ProviderModelBundle:
        return self.bundle

    def get_configurations(self, _tenant_id: str) -> dict[str, ProviderConfiguration]:
        return {self.bundle.configuration.provider.provider: self.bundle.configuration}


def _model_billing_attribution_tenant() -> Tenant:
    tenant = Tenant(name="Test Workspace")
    tenant.id = "tenant-1"
    return tenant


def _hosted_bundle(model_type: ModelType, *, user_id: str) -> ProviderModelBundle:
    provider = ProviderEntity(
        provider="langgenius/openai/openai",
        label=I18nObject(en_US="OpenAI"),
        supported_model_types=[model_type],
        configurate_methods=[],
    )
    configuration = ProviderConfiguration(
        tenant_id="tenant-1",
        provider=provider,
        preferred_provider_type=ProviderType.SYSTEM,
        using_provider_type=ProviderType.SYSTEM,
        system_configuration=SystemConfiguration(
            enabled=True,
            current_quota_type=ProviderQuotaType.TRIAL,
            quota_configurations=[
                QuotaConfiguration(
                    quota_type=ProviderQuotaType.TRIAL,
                    quota_unit=QuotaUnit.CREDITS,
                    quota_limit=200,
                    quota_used=0,
                    is_valid=True,
                    restrict_models=[],
                )
            ],
        ),
        custom_configuration=CustomConfiguration(provider=None),
        model_settings=[],
    )
    model_type_instance = _MODEL_TYPE_CLASSES[model_type](
        provider_schema=provider,
        model_runtime=create_plugin_model_runtime(tenant_id="tenant-1", user_id=user_id),
    )
    return ProviderModelBundle(configuration=configuration, model_type_instance=model_type_instance)


@pytest.mark.parametrize(
    ("payload_type", "invoke_method", "provider_method", "model_type", "body"),
    [
        (
            RequestInvokeLLM,
            PluginModelBackwardsInvocation.invoke_llm,
            "invoke_llm",
            ModelType.LLM,
            {"mode": "chat", "stream": True},
        ),
        (
            RequestInvokeTextEmbedding,
            PluginModelBackwardsInvocation.invoke_text_embedding,
            "invoke_text_embedding",
            ModelType.TEXT_EMBEDDING,
            {"texts": ["query"], "input_type": "query"},
        ),
        (
            RequestInvokeMultimodalEmbedding,
            PluginModelBackwardsInvocation.invoke_multimodal_embedding,
            "invoke_multimodal_embedding",
            ModelType.TEXT_EMBEDDING,
            {"documents": [{"content": "AQID", "content_type": "image"}]},
        ),
        (
            RequestInvokeRerank,
            PluginModelBackwardsInvocation.invoke_rerank,
            "invoke_rerank",
            ModelType.RERANK,
            {"query": "query", "docs": ["doc"]},
        ),
    ],
)
@pytest.mark.parametrize(
    "created_by",
    ["knowledge_indexing", "knowledge_retrieval", "app", None],
    ids=["indexing", "retrieval", "answer", "legacy-plugin"],
)
def test_model_invocation_preserves_billing_origin(
    payload_type: type[BaseModel],
    invoke_method: Callable[..., object],
    provider_method: str,
    model_type: ModelType,
    body: dict[str, object],
    created_by: str | None,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    provider_manager = _ModelBillingAttributionProvidermanager(
        bundle=_hosted_bundle(model_type, user_id="synthetic-end-user")
    )
    metadata = {"app_type": "new_rag", "created_by": created_by} if created_by else {}
    payload = payload_type.model_validate(
        {"provider": "langgenius/openai/openai", "model": "selected-model", **body, **metadata}
    )
    requests: list[tuple[str, dict[str, object]]] = []

    def billing_transport(method: str, url: str, *, json: dict[str, object], **_: object) -> httpx.Response:
        assert method == "POST"
        endpoint = url.removeprefix(transport._base_url(transport.Upstream.BILLING_QUOTA))
        requests.append((endpoint, json))
        if endpoint == "/quota/reserve":
            return httpx.Response(200, json={"reservation_id": "reservation-1", "available": 197, "reserved": 3})
        assert endpoint == "/quota/commit"
        return httpx.Response(200, json={"available": 197, "reserved": 0, "refunded": 0})

    chunk = LLMResultChunk(
        model="selected-model",
        prompt_messages=[],
        delta=LLMResultChunkDelta(
            index=0, message=AssistantPromptMessage(content="OK"), usage=LLMUsage.empty_usage(), finish_reason="stop"
        ),
    )
    provider_result = (item for item in [chunk]) if model_type == ModelType.LLM else Marker("provider-result")
    runtime_method = "_invoke_llm" if model_type == ModelType.LLM else provider_method
    with (
        patch("core.model_manager.create_plugin_provider_manager", return_value=provider_manager),
        patch("core.app.llm.quota.create_plugin_provider_manager", return_value=provider_manager),
        patch.object(type(dify_config), "get_model_credits", return_value=3),
        patch.object(ProviderConfiguration, "get_current_credentials", return_value={"api_key": "local-test-only"}),
        patch.object(ProviderConfiguration, "get_provider_model", return_value=None),
        patch.object(ModelInstance, runtime_method, return_value=provider_result),
        patch.object(transport, "_send", side_effect=billing_transport),
    ):
        response = invoke_method("synthetic-end-user", _model_billing_attribution_tenant(), payload)
        assert get_credit_usage_metadata() is None
        if model_type == ModelType.LLM:
            assert isinstance(response, Iterator)
            first_chunk = list(response)[0]
            assert isinstance(first_chunk, LLMResultChunk)
            assert first_chunk.delta.message.content == "OK"

    assert [endpoint for endpoint, _ in requests] == ["/quota/reserve", "/quota/commit"]
    expected_metadata = {
        "source": "llm.invoke" if model_type == ModelType.LLM else "model.invoke",
        "provider": "langgenius/openai/openai",
        "model": "selected-model",
        "app_type": "new_rag" if created_by else "unknown",
        "created_by": created_by or "plugin_api",
    }
    if model_type != ModelType.LLM:
        expected_metadata["model_type"] = model_type.value
    reserve, commit = requests[0][1], requests[1][1]
    assert reserve["tenant_id"] == commit["tenant_id"] == "tenant-1"
    assert reserve["bucket"] == commit["bucket"] == "trial"
    assert reserve["feature_key"] == commit["feature_key"] == "credit_pool"
    assert reserve["amount"] == commit["actual_amount"] == 3
    assert reserve["meta"] == expected_metadata
    assert commit["meta"] == {**expected_metadata, "request_id": reserve["request_id"]}


@pytest.fixture
def plugin_telemetry(
    config_overrides: Callable[..., None], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> Iterator[InMemorySpanExporter]:
    config_overrides(ENABLE_OTEL=True, LOG_OUTPUT_FORMAT="json", PLUGIN_DAEMON_KEY="secret-bridge-key")
    provider = TracerProvider()
    exporter = InMemorySpanExporter()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(trace, "get_tracer", provider.get_tracer)
    monkeypatch.setattr(caplog.handler, "filters", [TraceContextFilter()])
    caplog.set_level(logging.INFO, logger="core.plugin.impl.base")
    with task_logging_context("callback-request"), trace.use_span(trace.INVALID_SPAN):
        yield exporter
    provider.shutdown()


def _plugin_events(caplog: pytest.LogCaptureFixture) -> list[LogDict]:
    formatter = StructuredJSONFormatter()
    return [
        json.loads(formatter.format(record))
        for record in caplog.records
        if record.getMessage() in {"plugin.model.callback", "plugin.agent.dispatch"}
    ]


def _callback_model(monkeypatch: pytest.MonkeyPatch, model_type: ModelType) -> ModelInstance:
    model = ModelInstance(
        provider_model_bundle=_hosted_bundle(model_type, user_id="user-1"), model="chosen", credentials={}
    )
    monkeypatch.setattr(PluginModelBackwardsInvocation, "_get_bound_model_instance", lambda **_kwargs: model)
    return model


def test_agent_dispatch_propagates_parent_to_llm_and_embedding(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    plugin_telemetry: InMemorySpanExporter,
) -> None:
    caller = LoggingContext(
        request_id="original",
        identity=IdentityContext("tenant-1", "user-1"),
        app_id="app",
        workflow_id="workflow",
        workflow_run_id="run",
        node_id="agent",
        node_execution_id="execution",
    )
    sent: dict[str, str] = {}

    def daemon(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Dify-Node-Execution-Id"] == "execution"
        assert request.headers["X-Dify-Workflow-Run-Id"] == "run"
        assert request.headers["X-Dify-Request-Id"] == "original"
        sent.update(request.headers)
        return httpx.Response(
            200, content=b'data: {"code":0,"message":"","data":{"type":"text","message":{"text":"secret-result"}}}'
        )

    with httpx.Client(transport=httpx.MockTransport(daemon)) as client, use_logging_context(caller):
        monkeypatch.setattr(base, "_httpx_client", client)
        stream = PluginAgentClient().invoke(
            "tenant-1",
            "user-1",
            "org/plugin/provider",
            "strategy",
            {"prompt": "secret-prompt"},
            conversation_id="conversation",
            message_id="message",
        )
        next(stream)
        assert get_logging_context() is caller
        assert trace.get_current_span() is trace.INVALID_SPAN
        # A trace-aware daemon can return only the W3C headers. No shared process state is available.
        headers = {
            "traceparent": sent["traceparent"],
            "tracestate": sent["tracestate"],
            "X-Inner-Api-Key": dify_config.INNER_API_KEY_FOR_PLUGIN,
            "X-Session-Id": "session",
        }
        with (
            task_logging_context("callback", suppress_trace_correlation=True),
            app.test_request_context(headers=headers),
        ):
            model = _callback_model(monkeypatch, ModelType.LLM)
            response = LLMResult(
                model="chosen", message=AssistantPromptMessage(content="secret-reply"), usage=LLMUsage.empty_usage()
            )
            monkeypatch.setattr(model, "invoke_llm", lambda **_kwargs: response)
            parts = PluginModelBackwardsInvocation.invoke_llm(
                "user-1",
                _backwards_invocation_model_tenant(),
                RequestInvokeLLM(provider="vendor/plugin/provider", model="chosen", mode="chat"),
            )
            assert isinstance(parts, Generator)
            assert list(parts)[0].delta.message.content == "secret-reply"
            model = _callback_model(monkeypatch, ModelType.TEXT_EMBEDDING)
            monkeypatch.setattr(model, "invoke_text_embedding", lambda **_kwargs: [1.0])
            assert PluginModelBackwardsInvocation.invoke_text_embedding(
                "user-1",
                _backwards_invocation_model_tenant(),
                RequestInvokeTextEmbedding(provider="provider", model="chosen", texts=["secret-text"]),
            ) == [1.0]
            assert get_logging_context().execution_attributes() == {"request_id": "callback"}
        assert list(stream) == []
        assert get_logging_context() is caller

    events = _plugin_events(caplog)
    assert len(events) == 6
    dispatch, *children, terminal = [event["attributes"] for event in events]
    assert dispatch["invocation_id"] == sent["x-dify-invocation-id"] == terminal["invocation_id"]
    assert dispatch["conversation_id"] == "conversation"
    assert dispatch["message_id"] == "message"
    assert terminal["status"] == "succeeded"
    assert {child["parent_invocation_id"] for child in children} == {dispatch["invocation_id"]}
    assert {child["session_id"] for child in children} == {"session"}
    assert len({child["callback_attempt_id"] for child in children}) == 2
    spans = plugin_telemetry.get_finished_spans()
    assert len(spans) == 3
    dispatch_context = spans[-1].context
    assert dispatch_context is not None
    assert all(span.parent and span.parent.span_id == dispatch_context.span_id for span in spans[:2])
    assert all(event["trace_id"] == f"{dispatch_context.trace_id:032x}" for event in events)
    assert all((span.attributes or {})["dify.parent_invocation_id"] == dispatch["invocation_id"] for span in spans[:2])
    assert "secret-" not in json.dumps(events) + "".join(span.to_json() for span in spans)


@pytest.mark.parametrize("outcome", ["succeeded", "cancelled", "failed", "unstarted"])
def test_callback_stream_closes_one_span_and_restores_the_consumer(
    outcome: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    plugin_telemetry: InMemorySpanExporter,
) -> None:
    model = _callback_model(monkeypatch, ModelType.LLM)
    seen: list[LoggingContext] = []

    def chunks(**_kwargs: object) -> Generator[LLMResultChunk]:
        try:
            seen.append(get_logging_context())
            yield LLMResultChunk(
                model="chosen",
                prompt_messages=[UserPromptMessage(content="secret-prompt")],
                delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="secret-reply")),
            )
            if outcome == "failed":
                raise RuntimeError("secret-token https://secret-site/?token=secret-token")
        finally:
            seen.append(get_logging_context())

    monkeypatch.setattr(model, "invoke_llm", chunks)
    original = get_logging_context()
    response = PluginModelBackwardsInvocation.invoke_llm(
        "user-1",
        _backwards_invocation_model_tenant(),
        RequestInvokeLLM(
            provider="provider", model="https://secret-site/?token=secret-token", mode="chat", stream=True
        ),
    )
    assert isinstance(response, Generator)
    if outcome != "unstarted":
        assert next(response).prompt_messages == []
        assert get_logging_context() is original
        assert trace.get_current_span() is trace.INVALID_SPAN
    if outcome == "failed":
        with pytest.raises(RuntimeError, match="secret-token"):
            next(response)
    elif outcome == "succeeded":
        assert list(response) == []
    response.close()
    response.close()
    assert get_logging_context() is original
    assert trace.get_current_span() is trace.INVALID_SPAN
    started, finished = _plugin_events(caplog)
    attempt_id = started["attributes"]["callback_attempt_id"]
    assert all(item.callback_attempt_id == attempt_id for item in seen)
    assert len(seen) == (0 if outcome == "unstarted" else 2)
    assert finished["attributes"]["parent_invocation_id"] == "unknown"
    assert finished["attributes"]["callback_attempt_id"] == attempt_id
    assert finished["attributes"]["status"] == ("cancelled" if outcome == "unstarted" else outcome)
    assert finished["attributes"]["duration_ms"] >= 0
    (span,) = plugin_telemetry.get_finished_spans()
    assert (span.attributes or {})["dify.callback_attempt_id"] == attempt_id
    assert (span.attributes or {})["dify.status"] == finished["attributes"]["status"]
    assert "secret-" not in span.to_json() + json.dumps([started, finished])


def test_callback_retry_rejects_foreign_or_unauthenticated_parent(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    plugin_telemetry: InMemorySpanExporter,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(ENABLE_OTEL=False)
    monkeypatch.delenv("ENABLE_OTEL_FOR_INSTRUMENT", raising=False)
    model = _callback_model(monkeypatch, ModelType.TEXT_EMBEDDING)
    payload = RequestInvokeTextEmbedding(provider="provider", model="chosen", texts=["secret-prompt"])
    attempts: list[str] = []

    def embed(**_kwargs: object) -> list[float]:
        attempts.append(get_logging_context().callback_attempt_id)
        if len(attempts) == 1:
            raise ValueError("secret-error")
        return [1.0]

    monkeypatch.setattr(model, "invoke_text_embedding", embed)
    with (
        app.test_request_context(headers={"X-Dify-Invocation-Id": "forged", "X-Session-Id": "forged"}),
        use_logging_context(
            LoggingContext(identity=IdentityContext("foreign"), invocation_id="foreign", node_id="foreign")
        ),
    ):
        with pytest.raises(ValueError, match="secret-error"):
            PluginModelBackwardsInvocation.invoke_text_embedding(
                "user-1", _backwards_invocation_model_tenant(), payload
            )
        assert PluginModelBackwardsInvocation.invoke_text_embedding(
            "user-1", _backwards_invocation_model_tenant(), payload
        ) == [1.0]
    events = _plugin_events(caplog)
    assert [event["attributes"]["status"] for event in events] == ["started", "failed", "started", "succeeded"]
    assert events[1]["attributes"]["error_class"] == "ValueError"
    assert len(set(attempts)) == 2
    assert all(event["attributes"]["parent_invocation_id"] == "unknown" for event in events)
    assert all(word not in json.dumps(events) for word in ("secret-", "forged", "foreign"))
    assert not plugin_telemetry.get_finished_spans()


def test_daemon_cannot_reuse_signed_parent_across_tenants(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    plugin_telemetry: InMemorySpanExporter,
) -> None:
    headers: dict[str, str] = {}

    def dispatch(request: httpx.Request) -> httpx.Response:
        for key in ("traceparent", "tracestate", "X-Dify-Invocation-Id", "X-Dify-Node-Execution-Id"):
            if key in request.headers:
                headers[key] = request.headers[key]
        return httpx.Response(200, content=b"")

    with httpx.Client(transport=httpx.MockTransport(dispatch)) as client:
        monkeypatch.setattr(base, "_httpx_client", client)
        assert list(PluginAgentClient().invoke("other", "user-1", "org/plugin/provider", "strategy", {})) == []
    assert "X-Dify-Node-Execution-Id" not in headers
    headers["X-Inner-Api-Key"] = dify_config.INNER_API_KEY_FOR_PLUGIN
    headers["X-Dify-Node-Execution-Id"] = "foreign-node"
    headers["X-Dify-Request-Id"] = "foreign-request"
    with app.test_request_context(headers=headers), task_logging_context("callback", suppress_trace_correlation=True):
        model = _callback_model(monkeypatch, ModelType.TEXT_EMBEDDING)
        monkeypatch.setattr(model, "invoke_text_embedding", lambda **_kwargs: [])
        PluginModelBackwardsInvocation.invoke_text_embedding(
            "user-1",
            _backwards_invocation_model_tenant(),
            RequestInvokeTextEmbedding(provider="provider", model="chosen", texts=["input"]),
        )
    events = _plugin_events(caplog)
    assert "workflow_run_id" not in events[0]["attributes"]
    assert events[-1]["attributes"]["parent_invocation_id"] == "unknown"
    assert "node_execution_id" not in events[-1]["attributes"]
    assert "trace_id" not in events[-1]
    spans = plugin_telemetry.get_finished_spans()
    assert len(spans) == 2
    assert spans[-1].parent is None
    assert "parent_request_id" not in events[-1]["attributes"]
    assert "dify.parent_request_id" not in (spans[-1].attributes or {})
    assert "foreign-request" not in json.dumps(events) + spans[-1].to_json()


def test_dispatch_error_and_cancellation_are_sanitized(
    caplog: pytest.LogCaptureFixture, plugin_telemetry: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    def dispatch(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("https://secret-bridge/?token=secret-value", request=request)

    with httpx.Client(transport=httpx.MockTransport(dispatch)) as client:
        monkeypatch.setattr(base, "_httpx_client", client)
        agent = PluginAgentClient()
        first = agent.invoke("tenant-1", "user-1", "org/plugin/provider", "strategy", {})
        first.close()
        second = agent.invoke("tenant-1", "user-1", "org/plugin/provider", "strategy", {})
        with pytest.raises(PluginDaemonInnerError):
            next(second)
    events = _plugin_events(caplog)
    assert [event["attributes"]["status"] for event in events] == ["started", "cancelled", "started", "failed"]
    assert events[0]["attributes"]["invocation_id"] != events[2]["attributes"]["invocation_id"]
    spans = plugin_telemetry.get_finished_spans()
    assert len(spans) == 2
    assert "secret-" not in caplog.text + json.dumps(events) + "".join(span.to_json() for span in spans)


_SAMPLED_PARENT = f"00-{123:032x}-{456:016x}-01"


@pytest.mark.parametrize(
    ("traceparent", "tracestate"),
    [
        (None, f"difyagent=missing.{'a' * 64}"),
        ("invalid", f"vendor=one, difyagent=bad.{'b' * 64}"),
        (_SAMPLED_PARENT, "vendor=one, difyagent=forged=bad"),
        (_SAMPLED_PARENT, "difyagent="),
        (_SAMPLED_PARENT, "difyagent=bad\x01value"),
        (_SAMPLED_PARENT, "difyagent=a.b,difyagent=c.d"),
        (f"00-{123:032x}-{456:016x}-00", f"difyagent=invalid.{'c' * 64}"),
    ],
)
def test_rejected_agent_state_never_falls_back_to_unsigned_ids(
    traceparent: str | None,
    tracestate: str,
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    plugin_telemetry: InMemorySpanExporter,
) -> None:
    headers = {
        "X-Inner-Api-Key": dify_config.INNER_API_KEY_FOR_PLUGIN,
        "tracestate": tracestate,
        "X-Dify-Invocation-Id": "spoofed-invocation",
        "X-Dify-Request-Id": "spoofed-request",
        "X-Dify-Workflow-Run-Id": "spoofed-run",
        "X-Dify-Node-Execution-Id": "spoofed-node",
        "X-Dify-App-Id": "spoofed-app",
    }
    if traceparent:
        headers["traceparent"] = traceparent
    model = _callback_model(monkeypatch, ModelType.TEXT_EMBEDDING)

    def embed(**_kwargs: object) -> list[float]:
        assert trace.get_current_span().get_span_context().trace_id != 123
        return []

    monkeypatch.setattr(model, "invoke_text_embedding", embed)
    ambient = trace.NonRecordingSpan(trace.SpanContext(123, 789, False, trace.TraceFlags(1)))
    with (
        app.test_request_context(headers=headers),
        trace.use_span(ambient),
        task_logging_context("callback", suppress_trace_correlation=True),
    ):
        PluginModelBackwardsInvocation.invoke_text_embedding(
            "user-1",
            _backwards_invocation_model_tenant(),
            RequestInvokeTextEmbedding(provider="provider", model="chosen", texts=["input"]),
        )
        assert trace.get_current_span() is ambient
    events = _plugin_events(caplog)
    assert len(events) == 2
    for event in events:
        assert event["attributes"]["parent_invocation_id"] == "unknown"
        assert "parent_request_id" not in event["attributes"]
        assert "trace_id" not in event
    spans = plugin_telemetry.get_finished_spans()
    if traceparent and traceparent.endswith("-00"):
        assert not spans
    else:
        (span,) = spans
        assert span.parent is None
        assert span.context
        assert span.context.trace_id != 123
    assert "spoofed-" not in json.dumps(events) + "".join(span.to_json() for span in spans)
    assert "difyagent=" not in caplog.text


def test_authenticated_daemon_without_signed_claim_can_supply_parent_ids(
    app: Flask,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    plugin_telemetry: InMemorySpanExporter,
) -> None:
    headers = {
        "X-Inner-Api-Key": dify_config.INNER_API_KEY_FOR_PLUGIN,
        "traceparent": _SAMPLED_PARENT,
        "tracestate": "vendor=difyagent",
        "X-Dify-Invocation-Id": "accepted",
        "X-Dify-Request-Id": "upstream",
    }
    model = _callback_model(monkeypatch, ModelType.TEXT_EMBEDDING)
    monkeypatch.setattr(model, "invoke_text_embedding", lambda **_kwargs: [])
    with app.test_request_context(headers=headers):
        PluginModelBackwardsInvocation.invoke_text_embedding(
            "user-1",
            _backwards_invocation_model_tenant(),
            RequestInvokeTextEmbedding(provider="provider", model="chosen", texts=["input"]),
        )
    started, finished = _plugin_events(caplog)
    for event in (started, finished):
        assert event["attributes"]["parent_invocation_id"] == "accepted"
        assert event["attributes"]["parent_request_id"] == "upstream"
    (span,) = plugin_telemetry.get_finished_spans()
    assert span.parent is not None
    assert span.parent.span_id == 456
    assert (span.attributes or {})["dify.parent_request_id"] == "upstream"
