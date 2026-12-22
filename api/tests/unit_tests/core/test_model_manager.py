import json
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass, field
from io import BytesIO
from typing import TypedDict
from unittest.mock import MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
import redis
from pydantic import ValidationError
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session, sessionmaker

from core.app.app_config.easy_ui_based_app.model_config.converter import ModelConfigConverter
from core.app.apps.agent_chat.app_runner import AgentChatAppRunner
from core.app.apps.chat.app_config_manager import ChatAppConfig
from core.app.apps.chat.app_runner import ChatAppRunner
from core.app.apps.completion.app_config_manager import CompletionAppConfig
from core.app.apps.completion.app_runner import CompletionAppRunner
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import (
    AgentChatAppGenerateEntity,
    ChatAppGenerateEntity,
    CompletionAppGenerateEntity,
    CreditUsageCreatedBy,
    DifyRunContext,
    InvokeFrom,
    UserFrom,
    build_dify_run_context,
)
from core.app.entities.queue_entities import QueueLLMChunkEvent, QueueMessageEndEvent
from core.app.llm.model_access import DifyCredentialsProvider
from core.app.llm.quota import HostedMeteredInvocationManager, reserve_model_quota_for_configuration
from core.credit_usage import CreditUsageAppType
from core.entities.model_entities import DefaultModelEntity, DefaultModelProviderEntity, ModelStatus
from core.entities.provider_configuration import ProviderConfiguration, ProviderConfigurations, ProviderModelBundle
from core.entities.provider_entities import (
    CustomConfiguration,
    CustomModelConfiguration,
    CustomProviderConfiguration,
    ModelLoadBalancingConfiguration,
    ModelSettings,
    QuotaConfiguration,
    QuotaUnit,
    RestrictModel,
    SystemConfiguration,
)
from core.errors.error import (
    InsufficientHostedCreditsError,
    ModelCurrentlyNotSupportError,
    ProviderTokenNotInitError,
    QuotaExceededError,
)
from core.hosting_configuration import HostingConfiguration
from core.llm_generator.entities import RuleGeneratePayload
from core.llm_generator.llm_generator import LLMGenerator
from core.logging.structured_formatter import StructuredJSONFormatter
from core.memory.token_buffer_memory import PreparedHistory
from core.model_context import use_credit_usage_metadata
from core.model_manager import (
    HostedCreditFallbackModelInstance,
    LBModelManager,
    ModelInstance,
    ModelManager,
    QuotaManagedModelInstance,
)
from core.plugin.backwards_invocation.model import PluginModelBackwardsInvocation
from core.plugin.entities.request import RequestInvokeLLM, RequestInvokeLLMWithStructuredOutput
from core.plugin.impl.model import PluginModelClient
from core.plugin.impl.model_runtime import PluginModelRuntime
from core.plugin.impl.model_runtime_factory import create_plugin_model_assembly, create_plugin_model_runtime
from core.plugin.plugin_service import PluginService
from core.provider_manager import ProviderManager
from core.workflow.node_factory import DifyNodeFactory
from core.workflow.node_runtime import DifyPreparedLLM, DifyPreparedPollingLLM
from enums import DeploymentEdition
from enums.provider import ProviderQuotaType
from events.event_handlers import update_provider_when_message_created
from events.message_event import message_was_created
from extensions.ext_redis import redis_client
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.llm_entities import (
    LLMPollingResult,
    LLMPollingStatus,
    LLMResult,
    LLMResultChunk,
    LLMResultChunkDelta,
    LLMUsage,
)
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage, PromptMessageTool, UserPromptMessage
from graphon.model_runtime.entities.model_entities import AIModelEntity, FetchFrom, ModelFeature, ModelType
from graphon.model_runtime.entities.provider_entities import ConfigurateMethod, ProviderEntity
from graphon.model_runtime.entities.rerank_entities import RerankResult
from graphon.model_runtime.entities.text_embedding_entities import EmbeddingResult
from graphon.model_runtime.errors.invoke import InvokeError
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from graphon.model_runtime.model_providers.base.rerank_model import RerankModel
from graphon.model_runtime.model_providers.base.speech2text_model import Speech2TextModel
from graphon.model_runtime.model_providers.base.text_embedding_model import TextEmbeddingModel
from graphon.model_runtime.model_providers.base.tts_model import TTSModel
from graphon.model_runtime.protocols.tts_runtime import TTSChunk
from graphon.nodes.llm.node import LLMNode
from graphon.nodes.parameter_extractor import ParameterExtractorNode
from graphon.nodes.question_classifier import QuestionClassifierNode
from graphon.runtime import InitParams, RuntimeState, VariablePool
from models.account import Tenant
from models.model import App, AppMode, Conversation, Message
from models.provider import Provider, ProviderType
from models.provider_ids import ModelProviderID
from services.agent.llm_inner_service import AgentLLMInnerService
from services.app_definition_query_service import AppRuntimeIdentity
from services.billing_client import billing, transport
from services.billing_service import BillingService
from services.conversation_name_generator import DefaultModelConversationNameGenerator
from services.entities.agent_llm_inner import AgentLLMInvokeCaller, AgentLLMInvokeRequest, AgentLLMInvokeTarget
from services.entities.message_entities import MessageEndUser
from services.errors.billing import BillingUpstreamInvalidResponseError, BillingUpstreamUnavailableError
from services.file_adapters import build_file_service
from services.message_suggested_questions_generator import SuggestedQuestionsGenerator
from services.message_suggested_questions_service import SuggestedQuestionsContext
from services.workflow_run_agg import WorkflowRunAgg
from tests.helpers.unit.core.model_fixtures import make_model_config
from tests.helpers.unit.core.model_moderation_fixtures import (
    RecordingLLM,
    RecordingProviderManager,
    make_tenant_moderation_provider,
)
from tests.helpers.unit.services.tracing_ports import untraced_scopes
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


@pytest.fixture
def lb_model_manager(monkeypatch: pytest.MonkeyPatch) -> LBModelManager:
    load_balancing_configs = [
        ModelLoadBalancingConfiguration(id="id1", name="__inherit__", credentials={}),
        ModelLoadBalancingConfiguration(id="id2", name="first", credentials={"openai_api_key": "fake_key"}),
        ModelLoadBalancingConfiguration(id="id3", name="second", credentials={"openai_api_key": "fake_key"}),
    ]

    lb_model_manager = LBModelManager(
        tenant_id="tenant_id",
        provider="openai",
        model_type=ModelType.LLM,
        model="gpt-4",
        load_balancing_configs=load_balancing_configs,
        managed_credentials={"openai_api_key": "fake_key"},
    )

    monkeypatch.setattr(lb_model_manager, "cooldown", MagicMock(return_value=None))

    def is_cooldown(config: ModelLoadBalancingConfiguration) -> bool:
        return config.id == "id1"

    monkeypatch.setattr(lb_model_manager, "in_cooldown", MagicMock(side_effect=is_cooldown))

    return lb_model_manager


def test_model_manager_with_cache_enabled_reuses_stored_credentials() -> None:
    """With ``enable_credentials_cache=True``, later calls for the same key return cached creds."""
    provider_manager = MagicMock()
    bundle = MagicMock()
    bundle.configuration.provider.provider = "openai"
    bundle.configuration.tenant_id = "tenant-1"
    bundle.configuration.model_settings = list[object]()
    bundle.model_type_instance.model_type = ModelType.LLM
    get_creds = MagicMock(return_value={"api_key": "first"})
    bundle.configuration.get_current_credentials = get_creds
    provider_manager.get_provider_model_bundle.return_value = bundle

    manager = ModelManager(provider_manager, enable_credentials_cache=True)
    first = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4")
    assert first.credentials == {"api_key": "first"}
    get_creds.assert_called_once()

    get_creds.return_value = {"api_key": "second"}
    second = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4")
    assert second.credentials == {"api_key": "first"}
    get_creds.assert_called_once()


def test_tenant_only_model_does_not_reuse_system_credentials_from_cache() -> None:
    provider, _ = make_tenant_moderation_provider()
    manager = ModelManager(provider, enable_credentials_cache=True)
    tenant_id = provider.bundle.configuration.tenant_id
    model = "omni-moderation-latest"
    system_instance = manager.get_model_instance(tenant_id, "openai", ModelType.MODERATION, model)
    tenant_instance = manager.get_model_instance(
        tenant_id, "openai", ModelType.MODERATION, model, require_custom_credentials=True
    )

    assert isinstance(system_instance, QuotaManagedModelInstance)
    assert system_instance.credentials == {"openai_api_key": "system-key"}
    assert type(tenant_instance) is ModelInstance
    assert tenant_instance.credentials == {"openai_api_key": "tenant-key"}
    assert provider.bundle.configuration.using_provider_type == ProviderType.SYSTEM


def test_tenant_only_model_requires_an_explicit_provider() -> None:
    provider, _ = make_tenant_moderation_provider()
    manager = ModelManager(provider)

    with pytest.raises(ValueError, match="explicit provider"):
        manager.get_model_instance(
            provider.bundle.configuration.tenant_id,
            "",
            ModelType.MODERATION,
            "omni-moderation-latest",
            require_custom_credentials=True,
        )
    assert provider.lookups == 0


def test_missing_tenant_credentials_do_not_fall_back_to_system() -> None:
    provider, client = make_tenant_moderation_provider()
    config = provider.bundle.configuration
    config.custom_configuration.provider = None
    manager = ModelManager(provider)

    with pytest.raises(ProviderTokenNotInitError):
        manager.get_model_instance(
            config.tenant_id, "openai", ModelType.MODERATION, "omni-moderation-latest", require_custom_credentials=True
        )
    assert not client.calls


def _build_model_manager_bundle(
    *,
    provider_type: ProviderType,
    restrict_models: list[RestrictModel],
    model_type: ModelType = ModelType.LLM,
    quota_type: ProviderQuotaType = ProviderQuotaType.TRIAL,
) -> tuple[ModelManager, MagicMock]:
    provider_manager = MagicMock()
    bundle = MagicMock()
    bundle.configuration.provider.provider = "openai"
    bundle.configuration.tenant_id = "tenant-1"
    bundle.configuration.model_settings = list[object]()
    bundle.configuration.using_provider_type = provider_type
    bundle.configuration.system_configuration.current_quota_type = quota_type
    bundle.configuration.system_configuration.quota_configurations = [
        QuotaConfiguration(
            quota_type=quota_type,
            quota_unit=QuotaUnit.CREDITS,
            quota_limit=200,
            quota_used=0,
            is_valid=True,
            restrict_models=restrict_models,
        )
    ]
    bundle.configuration.get_current_credentials.return_value = {"api_key": "hosted"}
    bundle.model_type_instance.model_type = model_type
    provider_manager.get_provider_model_bundle.return_value = bundle
    return ModelManager(provider_manager), bundle


def test_model_manager_wraps_allowlisted_system_llm() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="gpt-4", model_type=ModelType.LLM)],
    )

    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4")

    assert isinstance(model_instance, HostedCreditFallbackModelInstance)


def test_model_manager_uses_quota_only_for_hosted_free_models() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[],
        quota_type=ProviderQuotaType.FREE,
    )

    instance = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4")

    assert type(instance) is QuotaManagedModelInstance


@pytest.mark.parametrize("model_type", list(ModelType))
def test_model_manager_wraps_every_system_model_type(model_type: ModelType) -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="hosted-model", model_type=model_type)],
        model_type=model_type,
    )

    model_instance = manager.get_model_instance("tenant-1", "openai", model_type, "hosted-model")

    assert isinstance(model_instance, QuotaManagedModelInstance)


def test_model_manager_does_not_wrap_custom_non_llm_model() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.CUSTOM,
        restrict_models=[],
        model_type=ModelType.TEXT_EMBEDDING,
    )

    model_instance = manager.get_model_instance(
        "tenant-1", "openai", ModelType.TEXT_EMBEDDING, "text-embedding-3-small"
    )

    assert type(model_instance) is ModelInstance


def test_model_manager_rejects_system_model_by_exact_name() -> None:
    manager, bundle = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="gpt-4", model_type=ModelType.LLM)],
    )

    with pytest.raises(ModelCurrentlyNotSupportError, match="llm/gpt-4o is not allowed"):
        manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4o")

    bundle.configuration.get_current_credentials.assert_not_called()


def test_model_manager_matches_allowlist_name_across_model_types() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="shared-model", model_type=ModelType.TEXT_EMBEDDING)],
    )

    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "shared-model")

    assert isinstance(model_instance, QuotaManagedModelInstance)


def _make_hosted_credit_model(quota_type: ProviderQuotaType) -> tuple[HostedCreditFallbackModelInstance, RecordingLLM]:
    config = make_model_config(provider="openai", model="gpt-4", mode="chat")
    bundle = config.provider_model_bundle
    configuration = bundle.configuration
    configuration.provider.models = [config.model_schema]
    configuration.preferred_provider_type = ProviderType.SYSTEM
    configuration.using_provider_type = ProviderType.SYSTEM
    configuration.system_configuration = SystemConfiguration(
        enabled=True,
        current_quota_type=quota_type,
        credentials={"api_key": "hosted"},
        quota_configurations=[
            QuotaConfiguration(
                quota_type=quota_type, quota_unit=QuotaUnit.CREDITS, quota_limit=100, quota_used=99, is_valid=True
            )
        ],
    )
    template = bundle.model_type_instance
    assert isinstance(template, LargeLanguageModel)
    runtime = template.model_runtime
    assert isinstance(runtime, PluginModelRuntime)
    configuration.bind_model_runtime(runtime)
    llm = RecordingLLM(template, parts=["ok"])
    manager = ModelManager(
        RecordingProviderManager(ProviderModelBundle(configuration=configuration, model_type_instance=llm))
    )
    instance = manager.get_model_instance(configuration.tenant_id, config.provider, ModelType.LLM, config.model)
    assert isinstance(instance, HostedCreditFallbackModelInstance)
    return instance, llm


def test_exhausted_hosted_pool_keeps_only_zero_credit_models_on_system(config_overrides: Callable[..., None]) -> None:
    """Free models keep hosted credentials; paid, unoffered, and explicitly custom routes do not."""
    config_overrides(HOSTED_MODEL_CREDIT_CONFIG="gpt-4:0,custom-only:0")
    hosted, llm = _make_hosted_credit_model(ProviderQuotaType.TRIAL)
    bundle = hosted.provider_model_bundle
    configuration = bundle.configuration
    quota = configuration.system_configuration.quota_configurations[0]
    quota.quota_used = quota.quota_limit
    quota.is_valid = False
    quota.restrict_models = [RestrictModel(model=name, model_type=ModelType.LLM) for name in ("gpt-4", "gpt-4o")]
    schema = configuration.provider.models[0]
    configuration.provider.models.extend(
        schema.model_copy(update={"model": name}) for name in ("gpt-4o", "custom-only")
    )
    assert [m.model for m in configuration.get_provider_models(only_active=True)] == ["gpt-4"]

    configuration.using_provider_type = ProviderType.CUSTOM
    configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    manager = ModelManager(RecordingProviderManager(bundle), enable_credentials_cache=True)
    for name in ("gpt-4", "gpt-4o", "custom-only"):
        instance = manager.get_model_instance(configuration.tenant_id, hosted.provider, ModelType.LLM, name)
        assert instance.invoke_llm([], stream=False).message.content == "ok"
    custom = manager.get_model_instance(
        configuration.tenant_id, hosted.provider, ModelType.LLM, "gpt-4", require_custom_credentials=True
    )
    assert custom.credentials == {"api_key": "custom"}
    assert llm.credential_calls == [{"api_key": "hosted"}, {"api_key": "custom"}, {"api_key": "custom"}]
    assert configuration.using_provider_type == ProviderType.CUSTOM

    configuration.preferred_provider_type = ProviderType.CUSTOM
    preferred = manager.get_model_instance(configuration.tenant_id, hosted.provider, ModelType.LLM, "gpt-4")
    assert preferred.credentials == custom.credentials


@pytest.mark.parametrize("bucket", [ProviderQuotaType.TRIAL, ProviderQuotaType.PAID])
@pytest.mark.parametrize("remaining", [0, 1])
def test_zero_credit_access_uses_only_the_selected_bucket(
    config_overrides: Callable[..., None], bucket: ProviderQuotaType, remaining: int
) -> None:
    """Neither a zero price nor another bucket's offer grants hosted access."""
    config_overrides(
        HOSTED_OPENAI_TRIAL_ENABLED=True,
        HOSTED_OPENAI_TRIAL_MODELS="gpt-4o-mini",
        HOSTED_OPENAI_PAID_ENABLED=True,
        HOSTED_OPENAI_PAID_MODELS="gpt-4o",
        HOSTED_MODEL_CREDIT_CONFIG="gpt-4o-mini:0,gpt-4o:0",
    )
    instance, llm = _make_hosted_credit_model(bucket)
    bundle = instance.provider_model_bundle
    config = bundle.configuration
    schema = config.provider.models[0]
    offers = {ProviderQuotaType.TRIAL: "gpt-4o-mini", ProviderQuotaType.PAID: "gpt-4o"}
    config.provider.models = [schema.model_copy(update={"model": name}) for name in offers.values()]
    config.system_configuration.quota_configurations = [
        QuotaConfiguration(
            quota_type=offer.quota_type,
            quota_unit=QuotaUnit.CREDITS,
            quota_limit=1,
            quota_used=1 - remaining,
            is_valid=bool(remaining),
            restrict_models=offer.restrict_models,
        )
        for offer in HostingConfiguration().init_openai().quotas
    ]
    manager = ModelManager(RecordingProviderManager(bundle))
    for quota_type, name in offers.items():
        entry = config.get_provider_model(ModelType.LLM, name)
        assert entry is not None
        if quota_type == bucket:
            assert entry.status == ModelStatus.ACTIVE
            allowed = manager.get_model_instance(config.tenant_id, instance.provider, ModelType.LLM, name)
            assert allowed.invoke_llm([], stream=False).message.content == "ok"
        else:
            assert entry.status == ModelStatus.NO_PERMISSION
            with pytest.raises(ModelCurrentlyNotSupportError, match=name):
                manager.get_model_instance(config.tenant_id, instance.provider, ModelType.LLM, name)
    assert llm.credential_calls == [{"api_key": "hosted"}]


@pytest.mark.parametrize("route", [ProviderType.SYSTEM, ProviderType.CUSTOM])
def test_disabled_zero_credit_offer_cannot_use_cached_credentials(
    config_overrides: Callable[..., None], route: ProviderType
) -> None:
    config_overrides(HOSTED_MODEL_CREDIT_CONFIG="gpt-4:0")
    instance, llm = _make_hosted_credit_model(ProviderQuotaType.TRIAL)
    bundle = instance.provider_model_bundle
    config = bundle.configuration
    config.using_provider_type = route
    config.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "workspace"})
    quota = config.system_configuration.quota_configurations[0]
    quota.is_valid = False
    quota.quota_used = quota.quota_limit
    manager = ModelManager(RecordingProviderManager(bundle), enable_credentials_cache=True)
    args = (config.tenant_id, instance.provider, ModelType.LLM, instance.model_name)
    assert manager.get_model_instance(*args).credentials == {"api_key": "hosted"}
    assert manager.get_model_instance(*args, require_custom_credentials=True).credentials == {"api_key": "workspace"}

    config.model_settings = [ModelSettings(model=instance.model_name, model_type=ModelType.LLM, enabled=False)]
    with pytest.raises(ValueError, match="disabled"):
        manager.get_model_instance(*args)
    assert not llm.credential_calls


@pytest.mark.usefixtures("unbound_session_factory")
@pytest.mark.parametrize("hosted_embedding", [False, True])
def test_zero_credit_fallback_requires_the_requested_hosted_model_type(
    config_overrides: Callable[..., None], hosted_embedding: bool
) -> None:
    """A name-only bucket entry covers actual hosted types, never a workspace-only namesake."""
    name = "shared"
    provider = "langgenius/example/example"
    config_overrides(HOSTED_MODEL_CREDIT_CONFIG=f"{name}:0")
    llm = AIModelEntity(
        model=name,
        label=I18nObject(en_US=name),
        model_type=ModelType.LLM,
        fetch_from=FetchFrom.PREDEFINED_MODEL,
        model_properties={},
    )
    embedding = llm.model_copy(update={"model_type": ModelType.TEXT_EMBEDDING})
    config = ProviderConfiguration(
        tenant_id="tenant-1",
        provider=ProviderEntity(
            provider=provider,
            label=llm.label,
            supported_model_types=[ModelType.LLM, ModelType.TEXT_EMBEDDING],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL, ConfigurateMethod.CUSTOMIZABLE_MODEL],
            models=[llm, embedding] if hosted_embedding else [llm],
        ),
        preferred_provider_type=ProviderType.SYSTEM,
        using_provider_type=ProviderType.CUSTOM,
        system_configuration=SystemConfiguration(
            enabled=True,
            credentials={"api_key": "hosted"},
            current_quota_type=ProviderQuotaType.PAID,
            quota_configurations=[
                QuotaConfiguration(
                    quota_type=ProviderQuotaType.PAID,
                    quota_unit=QuotaUnit.CREDITS,
                    quota_limit=1,
                    quota_used=1,
                    is_valid=False,
                    restrict_models=[RestrictModel(model=name, model_type=ModelType.LLM)],
                )
            ],
        ),
        custom_configuration=CustomConfiguration(
            provider=None,
            models=[
                CustomModelConfiguration(
                    model=name, model_type=ModelType.TEXT_EMBEDDING, credentials={"api_key": "workspace"}
                )
            ],
        ),
        model_settings=[],
    )
    assembly = create_plugin_model_assembly(tenant_id=config.tenant_id)
    runtime = assembly.model_runtime
    config.bind_model_runtime(runtime)
    catalog = ProviderConfigurations(tenant_id=config.tenant_id)
    catalog[provider] = config
    providers = assembly.provider_manager
    providers._configurations_cache[config.tenant_id] = catalog
    manager = ModelManager(providers, enable_credentials_cache=True)
    result = EmbeddingResult.model_validate(
        {
            "model": name,
            "embeddings": [[1.0]],
            "usage": {
                "tokens": 1,
                "total_tokens": 1,
                "unit_price": 0,
                "price_unit": 1,
                "total_price": 0,
                "currency": "USD",
                "latency": 0,
            },
        }
    )
    with (
        patch.object(runtime, "get_model_schema", return_value=embedding),
        patch.object(runtime, "invoke_text_embedding", return_value=result) as invoke,
    ):
        entries = catalog.get_models(model_type=ModelType.TEXT_EMBEDDING, only_active=True)
        assert [(entry.model, entry.fetch_from) for entry in entries] == [
            (name, FetchFrom.PREDEFINED_MODEL if hosted_embedding else FetchFrom.CUSTOMIZABLE_MODEL)
        ]
        chat = manager.get_model_instance(config.tenant_id, provider, ModelType.LLM, name)
        assert chat.credentials == {"api_key": "hosted"}
        embed = manager.get_model_instance(config.tenant_id, provider, ModelType.TEXT_EMBEDDING, name)
        assert embed.invoke_text_embedding(["text"]) is result
        assert invoke.call_args.kwargs["credentials"] == {"api_key": "hosted" if hosted_embedding else "workspace"}
    assert config.using_provider_type == ProviderType.CUSTOM


def test_hosted_credit_denial_uses_custom_only_for_this_invocation(config_overrides: Callable[..., None]) -> None:
    instance, llm = _make_hosted_credit_model(ProviderQuotaType.TRIAL)
    configuration = instance.provider_model_bundle.configuration
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, HOSTED_MODEL_CREDIT_CONFIG="gpt-4:2")
    configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})

    first_id, second_id = str(uuid4()), str(uuid4())
    with (
        patch(
            "core.app.llm.quota._get_provider_configuration",
            return_value=configuration.model_copy(update={"using_provider_type": ProviderType.CUSTOM}),
        ) as fresh_provider_lookup,
        patch.object(
            BillingService,
            "quota_reserve",
            side_effect=[
                billing.QuotaReserveReply(reservation_id="", available=1, reserved=0),
                billing.QuotaReserveReply(reservation_id="reserved", available=8, reserved=2),
            ],
        ) as billing_reserve,
        patch.object(BillingService, "quota_commit") as commit,
        patch.object(BillingService, "quota_release") as release,
    ):
        assert (
            instance.invoke_llm([], stream=False, request_metadata={"invocation_id": first_id}).message.content == "ok"
        )
        commit.assert_not_called()
        assert llm.credential_calls == [{"api_key": "custom"}]
        assert instance.credentials == {"api_key": "hosted"}
        assert configuration.using_provider_type == configuration.preferred_provider_type == ProviderType.SYSTEM

        assert (
            instance.invoke_llm([], stream=False, request_metadata={"invocation_id": second_id}).message.content == "ok"
        )
        commit.assert_called_once()
        assert commit.call_args.kwargs["actual_amount"] == 2
        assert llm.credential_calls == [{"api_key": "custom"}, {"api_key": "hosted"}]
        release.assert_not_called()

    fresh_provider_lookup.assert_not_called()
    assert [call.kwargs["amount"] for call in billing_reserve.call_args_list] == [2, 2]
    assert [call.kwargs["bucket"] for call in billing_reserve.call_args_list] == ["trial", "trial"]
    assert [call.kwargs["request_id"] for call in billing_reserve.call_args_list] == [first_id, second_id]


def test_paid_hosted_stream_uses_model_level_custom_credentials(config_overrides: Callable[..., None]) -> None:
    instance, llm = _make_hosted_credit_model(ProviderQuotaType.PAID)
    configuration = instance.provider_model_bundle.configuration
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, HOSTED_MODEL_CREDIT_CONFIG="gpt-4:2")
    configuration.custom_configuration.models = [
        CustomModelConfiguration(model="gpt-4", model_type=ModelType.LLM, credentials={"api_key": "custom"})
    ]

    with (
        patch.object(
            BillingService,
            "quota_reserve",
            return_value=billing.QuotaReserveReply(reservation_id="", available=1, reserved=0),
        ) as reserve,
        patch.object(PluginModelRuntime, "get_model_schema", return_value=configuration.provider.models[0]),
    ):
        assert [chunk.delta.message.content for chunk in instance.invoke_llm([], stream=True)] == ["ok"]

    assert reserve.call_args.kwargs["bucket"] == "paid"
    assert llm.credential_calls == [{"api_key": "custom"}]


def test_quota_only_model_does_not_replace_executor_on_reservation_denial(
    config_overrides: Callable[..., None],
) -> None:
    decorated, llm = _make_hosted_credit_model(ProviderQuotaType.TRIAL)
    bundle = decorated.provider_model_bundle
    bundle.configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    instance = QuotaManagedModelInstance(bundle, decorated.model_name)
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, HOSTED_MODEL_CREDIT_CONFIG="gpt-4:2")

    with (
        patch("core.app.llm.quota._get_provider_configuration", return_value=bundle.configuration) as provider_lookup,
        patch.object(
            BillingService,
            "quota_reserve",
            return_value=billing.QuotaReserveReply(reservation_id="", available=1, reserved=0),
        ),
        pytest.raises(InsufficientHostedCreditsError, match="Insufficient credits remaining"),
    ):
        instance.invoke_llm(prompt_messages=[], stream=False)

    provider_lookup.assert_called_once_with(tenant_id=bundle.configuration.tenant_id, provider=decorated.provider)
    assert not llm.credential_calls


@pytest.mark.parametrize("custom_state", ["missing", "empty", "unrelated"])
def test_hosted_credit_denial_without_eligible_custom_preserves_quota_error(
    config_overrides: Callable[..., None], custom_state: str
) -> None:
    instance, llm = _make_hosted_credit_model(ProviderQuotaType.TRIAL)
    configuration = instance.provider_model_bundle.configuration
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD, HOSTED_MODEL_CREDIT_CONFIG="gpt-4:2")
    if custom_state == "empty":
        configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={})
    if custom_state == "unrelated":
        configuration.custom_configuration.models = [
            CustomModelConfiguration(model="gpt-4o", model_type=ModelType.LLM, credentials={"api_key": "custom"})
        ]

    with (
        patch.object(
            BillingService,
            "quota_reserve",
            return_value=billing.QuotaReserveReply(reservation_id="", available=1, reserved=0),
        ) as billing_reserve,
        pytest.raises(InsufficientHostedCreditsError, match="Insufficient credits remaining"),
    ):
        instance.invoke_llm(prompt_messages=[], stream=False)

    billing_reserve.assert_called_once()
    assert not llm.credential_calls


@pytest.mark.parametrize("failure", [TimeoutError("billing timeout"), QuotaExceededError("other quota failure")])
def test_hosted_credit_fallback_does_not_catch_other_reservation_errors(
    config_overrides: Callable[..., None], failure: Exception
) -> None:
    instance, llm = _make_hosted_credit_model(ProviderQuotaType.PAID)
    configuration = instance.provider_model_bundle.configuration
    configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    with patch.object(BillingService, "quota_reserve", side_effect=failure), pytest.raises(type(failure)) as raised:
        instance.invoke_llm(prompt_messages=[], stream=False)

    assert raised.value is failure
    assert not llm.credential_calls


@pytest.mark.parametrize("failure", [TimeoutError("commit timeout"), InsufficientHostedCreditsError("late denial")])
def test_hosted_credit_fallback_does_not_retry_after_model_invocation(
    config_overrides: Callable[..., None], failure: Exception
) -> None:
    instance, llm = _make_hosted_credit_model(ProviderQuotaType.PAID)
    configuration = instance.provider_model_bundle.configuration
    configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
    with (
        patch.object(
            BillingService,
            "quota_reserve",
            return_value=billing.QuotaReserveReply(reservation_id="reserved", available=0, reserved=1),
        ),
        patch.object(BillingService, "quota_commit", side_effect=failure),
        patch.object(BillingService, "quota_release") as release,
        pytest.raises(type(failure)) as raised,
    ):
        instance.invoke_llm(prompt_messages=[], stream=False)

    assert raised.value is failure
    assert llm.credential_calls == [{"api_key": "hosted"}]
    release.assert_called_once()


def test_quota_managed_non_streaming_invocation_finalizes_reservation() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="gpt-4", model_type=ModelType.LLM)],
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4")
    usage = LLMUsage.empty_usage().model_copy(update={"total_tokens": 12})
    result = LLMResult(model="gpt-4", prompt_messages=[], message=AssistantPromptMessage(content="answer"), usage=usage)
    reservation = MagicMock(commit_before_delivery=True)

    invocation_id = str(uuid4())
    with (
        patch.object(model_instance, "reserve_quota", return_value=reservation) as reserve_quota,
        patch.object(ModelInstance, "_invoke_llm", return_value=result) as invoke,
    ):
        response = model_instance.invoke_llm(
            prompt_messages=[],
            stream=False,
            request_metadata={"invocation_id": invocation_id, "created_by": CreditUsageCreatedBy.APP.value},
        )

    assert response is result
    reserve_quota.assert_called_once_with(
        request_id=invocation_id,
        created_by=CreditUsageCreatedBy.APP.value,
    )
    invoke.assert_called_once()
    reservation.commit.assert_called_once_with(usage)
    reservation.release.assert_called_once_with()


def test_quota_managed_stream_commits_before_first_chunk() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="gpt-4", model_type=ModelType.LLM)],
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4")
    chunk = LLMResultChunk(
        model="gpt-4",
        prompt_messages=[],
        delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="hello")),
    )
    reservation = MagicMock(commit_before_delivery=True)
    events: list[str] = []
    reservation.commit.side_effect = lambda _usage: events.append("commit")

    invocation_id = str(uuid4())
    with (
        patch.object(model_instance, "reserve_quota", return_value=reservation) as reserve_quota,
        patch.object(ModelInstance, "_invoke_llm", return_value=(item for item in [chunk])),
    ):
        response = model_instance.invoke_llm(
            prompt_messages=[],
            stream=True,
            request_metadata={"invocation_id": invocation_id},
        )
        assert next(response) is chunk
        events.append("delivered")
        with pytest.raises(StopIteration):
            next(response)

    assert events == ["commit", "delivered"]
    reserve_quota.assert_called_once_with(request_id=invocation_id)
    reservation.release.assert_called_once_with()


def test_quota_managed_stream_releases_when_provider_fails_before_first_chunk() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="gpt-4", model_type=ModelType.LLM)],
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4")
    reservation = MagicMock(commit_before_delivery=True)

    def failing_stream() -> Iterator[LLMResultChunk]:
        raise RuntimeError("provider failed")
        yield

    with (
        patch.object(model_instance, "reserve_quota", return_value=reservation),
        patch.object(ModelInstance, "_invoke_llm", return_value=failing_stream()),
        pytest.raises(RuntimeError, match="provider failed"),
    ):
        list(model_instance.invoke_llm(prompt_messages=[], stream=True))

    reservation.commit.assert_not_called()
    reservation.release.assert_called_once_with()


def test_quota_managed_usage_stream_commits_before_delivering_buffered_chunks() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="gpt-4", model_type=ModelType.LLM)],
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4")
    usage = LLMUsage.empty_usage().model_copy(update={"total_tokens": 12})
    chunks = [
        LLMResultChunk(
            model="gpt-4",
            prompt_messages=[],
            delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="hello")),
        ),
        LLMResultChunk(
            model="gpt-4",
            prompt_messages=[],
            delta=LLMResultChunkDelta(index=1, message=AssistantPromptMessage(content=" world"), usage=usage),
        ),
    ]
    reservation = MagicMock(commit_before_delivery=False)
    events: list[str] = []
    reservation.commit.side_effect = lambda _usage: events.append("commit")

    def provider_stream() -> Iterator[LLMResultChunk]:
        for index, chunk in enumerate(chunks):
            events.append(f"provider-{index}")
            yield chunk

    with (
        patch.object(model_instance, "reserve_quota", return_value=reservation),
        patch.object(ModelInstance, "_invoke_llm", return_value=provider_stream()),
    ):
        response = model_instance.invoke_llm(prompt_messages=[], stream=True)
        assert next(response) is chunks[0]
        events.append("delivered")
        assert list(response) == [chunks[1]]

    assert events == ["provider-0", "provider-1", "commit", "delivered"]
    reservation.commit.assert_called_once_with(usage)
    reservation.release.assert_called_once_with()


def test_quota_managed_usage_stream_does_not_deliver_when_settlement_fails() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="gpt-4", model_type=ModelType.LLM)],
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.LLM, "gpt-4")
    chunk = LLMResultChunk(
        model="gpt-4",
        prompt_messages=[],
        delta=LLMResultChunkDelta(index=0, message=AssistantPromptMessage(content="hello")),
    )
    reservation = MagicMock(commit_before_delivery=False)
    reservation.commit.side_effect = ValueError("terminal usage is required")

    with (
        patch.object(model_instance, "reserve_quota", return_value=reservation),
        patch.object(ModelInstance, "_invoke_llm", return_value=(item for item in [chunk])),
        pytest.raises(ValueError, match="terminal usage is required"),
    ):
        next(model_instance.invoke_llm(prompt_messages=[], stream=True))

    reservation.release.assert_called_once_with()


@pytest.mark.parametrize(
    ("model_type", "method_name", "invoke_model"),
    [
        (
            ModelType.TEXT_EMBEDDING,
            "invoke_text_embedding",
            lambda model_instance: model_instance.invoke_text_embedding(texts=["hello"]),
        ),
        (
            ModelType.TEXT_EMBEDDING,
            "invoke_multimodal_embedding",
            lambda model_instance: model_instance.invoke_multimodal_embedding(
                multimodel_documents=[{"content": "image"}]
            ),
        ),
        (
            ModelType.RERANK,
            "invoke_rerank",
            lambda model_instance: model_instance.invoke_rerank(query="hello", docs=["document"]),
        ),
        (
            ModelType.RERANK,
            "invoke_multimodal_rerank",
            lambda model_instance: model_instance.invoke_multimodal_rerank(query=MagicMock(), docs=[MagicMock()]),
        ),
        (
            ModelType.MODERATION,
            "invoke_moderation",
            lambda model_instance: model_instance.invoke_moderation(text="hello"),
        ),
        (
            ModelType.SPEECH2TEXT,
            "invoke_speech2text",
            lambda model_instance: model_instance.invoke_speech2text(file=BytesIO(b"audio")),
        ),
    ],
)
def test_quota_managed_non_llm_invocation_finalizes_reservation(
    model_type: ModelType,
    method_name: str,
    invoke_model: Callable[[ModelInstance], object],
) -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="hosted-model", model_type=model_type)],
        model_type=model_type,
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", model_type, "hosted-model")
    result = MagicMock()
    reservation = MagicMock()

    with (
        patch.object(model_instance, "reserve_quota", return_value=reservation),
        patch.object(ModelInstance, method_name, return_value=result) as invoke,
    ):
        response = invoke_model(model_instance)

    assert response is result
    invoke.assert_called_once()
    reservation.commit.assert_called_once_with()
    reservation.release.assert_called_once_with()


def test_quota_managed_non_llm_invocation_releases_when_provider_fails() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="embedding-model", model_type=ModelType.TEXT_EMBEDDING)],
        model_type=ModelType.TEXT_EMBEDDING,
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.TEXT_EMBEDDING, "embedding-model")
    reservation = MagicMock()

    with (
        patch.object(model_instance, "reserve_quota", return_value=reservation),
        patch.object(ModelInstance, "invoke_text_embedding", side_effect=RuntimeError("provider failed")),
        pytest.raises(RuntimeError, match="provider failed"),
    ):
        model_instance.invoke_text_embedding(texts=["hello"])

    reservation.commit.assert_not_called()
    reservation.release.assert_called_once_with()


def test_quota_managed_tts_commits_before_first_chunk() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="tts-model", model_type=ModelType.TTS)],
        model_type=ModelType.TTS,
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.TTS, "tts-model")
    reservation = MagicMock()
    events: list[str] = []
    reservation.commit.side_effect = lambda: events.append("commit")

    def provider_stream() -> Iterator[bytes]:
        events.append("provider")
        yield b"audio"

    with (
        patch.object(model_instance, "reserve_quota", return_value=reservation),
        patch.object(ModelInstance, "invoke_tts", return_value=provider_stream()),
    ):
        response = iter(model_instance.invoke_tts(content_text="hello", voice="voice"))
        assert next(response) == b"audio"
        events.append("delivered")
        with pytest.raises(StopIteration):
            next(response)

    assert events == ["provider", "commit", "delivered"]
    reservation.commit.assert_called_once_with()
    reservation.release.assert_called_once_with()


def test_model_instance_adapts_tts_chunks_to_audio_bytes() -> None:
    manager, bundle = _build_model_manager_bundle(
        provider_type=ProviderType.CUSTOM,
        restrict_models=[],
        model_type=ModelType.TTS,
    )
    tts_model = TTSModel(
        provider_schema=ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.TTS],
            configurate_methods=[],
        ),
        model_runtime=create_plugin_model_runtime(tenant_id="tenant-1"),
    )
    bundle.model_type_instance = tts_model
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.TTS, "tts-model")

    with patch.object(
        tts_model.model_runtime, "invoke_tts", return_value=iter([TTSChunk(data=b"audio", mime_type="audio/wav")])
    ):
        assert list(model_instance.invoke_tts(content_text="hello", voice="voice")) == [b"audio"]


def test_quota_managed_tts_releases_when_provider_fails_before_first_chunk() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="tts-model", model_type=ModelType.TTS)],
        model_type=ModelType.TTS,
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.TTS, "tts-model")
    reservation = MagicMock()

    def failing_stream() -> Iterator[bytes]:
        raise RuntimeError("provider failed")
        yield b""

    with (
        patch.object(model_instance, "reserve_quota", return_value=reservation),
        patch.object(ModelInstance, "invoke_tts", return_value=failing_stream()),
        pytest.raises(RuntimeError, match="provider failed"),
    ):
        list(model_instance.invoke_tts(content_text="hello"))

    reservation.commit.assert_not_called()
    reservation.release.assert_called_once_with()


def test_quota_managed_non_inference_helper_does_not_reserve_quota() -> None:
    manager, _ = _build_model_manager_bundle(
        provider_type=ProviderType.SYSTEM,
        restrict_models=[RestrictModel(model="embedding-model", model_type=ModelType.TEXT_EMBEDDING)],
        model_type=ModelType.TEXT_EMBEDDING,
    )
    model_instance = manager.get_model_instance("tenant-1", "openai", ModelType.TEXT_EMBEDDING, "embedding-model")

    with (
        patch.object(model_instance, "reserve_quota") as reserve,
        patch.object(ModelInstance, "get_text_embedding_num_tokens", return_value=[1]) as count_tokens,
    ):
        result = model_instance.get_text_embedding_num_tokens(["hello"])

    assert result == [1]
    count_tokens.assert_called_once_with(["hello"])
    reserve.assert_not_called()


def test_lb_model_manager_fetch_next(mocker: MockerFixture, lb_model_manager: LBModelManager) -> None:
    # initialize redis client
    redis_client.initialize(redis.Redis())

    assert len(lb_model_manager._load_balancing_configs) == 3

    config1 = lb_model_manager._load_balancing_configs[0]
    config2 = lb_model_manager._load_balancing_configs[1]
    config3 = lb_model_manager._load_balancing_configs[2]

    assert lb_model_manager.in_cooldown(config1) is True
    assert lb_model_manager.in_cooldown(config2) is False
    assert lb_model_manager.in_cooldown(config3) is False

    start_index = 0

    def incr(key: str) -> int:
        nonlocal start_index
        start_index += 1
        return start_index

    with (
        patch.object(redis_client, "incr", side_effect=incr),
        patch.object(redis_client, "set", return_value=None),
        patch.object(redis_client, "expire", return_value=None),
    ):
        config = lb_model_manager.fetch_next()
        assert config == config2

        config = lb_model_manager.fetch_next()
        assert config == config3


# Metered Hosted Credits integration exercises the real ModelManager, Graphon,
# raw plugin observer, generated client and HTTP transport. Only plugin I/O and
# the remote Billing endpoint are replaced by deterministic local boundaries.
_METERED_TENANT = "80554f0f-33ea-47b2-bc90-1279f861fce3"
_METERED_APP = "71d41fbf-95df-4ae1-bba4-3926b8334512"
_METERED_PROVIDER = "langgenius/openai/openai"
_METERED_MODEL = "gpt-4o-mini"
_PRICE_NOT_FOUND = "HOSTED_CREDITS_PRICE_NOT_FOUND"


@dataclass
class _HostedBillingHTTP:
    paths: list[str] = field(default_factory=list)
    prepares: list[dict[str, object]] = field(default_factory=list)
    finishes: list[dict[str, object]] = field(default_factory=list)
    legacy_reserves: list[dict[str, object]] = field(default_factory=list)
    legacy_commits: list[dict[str, object]] = field(default_factory=list)
    denied: bool = False
    prepare_timeout: bool = False
    prepare_status: int = 200
    prepare_reason: str = "UNKNOWN"
    prepare_overrides: dict[str, object] = field(default_factory=dict)
    finish_status: int = 200
    finish_reason: str = "UNKNOWN"
    finish_overrides: dict[str, object] = field(default_factory=dict)
    finish_timeouts: int = 0
    before_finish: Callable[[], None] | None = None

    @property
    def prepare_meta(self) -> list[dict[str, str]]:
        """Validate the captured HTTP requests and expose the metadata received by Billing."""
        return [billing.PrepareHostedModelInvocationReq.model_validate(body).meta for body in self.prepares]

    @property
    def finish_meta(self) -> list[dict[str, str]]:
        """Validate the captured settlements and expose their billing metadata."""
        return [billing.FinishHostedModelInvocationReq.model_validate(body).meta for body in self.finishes]

    def handle(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["Billing-Api-Secret-Key"] == "local-billing-test-secret"
        assert request.url.host == "quota.test"
        path = request.url.path
        body: dict[str, object] = json.loads(request.content)
        self.paths.append(path)
        if path == "/v1/hosted-credits/prepare":
            self.prepares.append(body)
            if self.prepare_timeout:
                raise httpx.ReadTimeout("prepare timed out", request=request)
            if self.prepare_status != 200:
                return httpx.Response(
                    self.prepare_status,
                    json={
                        "code": self.prepare_status,
                        "message": "prepare failed",
                        "reason": self.prepare_reason,
                        "metadata": {},
                    },
                )
            assert isinstance(body["est_input_tokens"], str)
            assert isinstance(body["output_token_cap"], str)
            return httpx.Response(
                200,
                json={
                    "admitted": not self.denied,
                    "denial_reason": "insufficient_credits" if self.denied else "",
                    "invocation_id": body["invocation_id"],
                    "reservation_id": None if self.denied else "9cc9043e-02b1-49d0-b718-8141806fa9eb",
                    "cycle_id": "0a75ef33-e07d-4b9b-8de3-99ea32655515",
                    "price_version_id": "dacfdf52-23e7-4c94-9219-f332269f181e",
                    "unit_version": "v2_micro_1e6",
                    "reserved_amount": "150",
                    "signed_balance": "1000000",
                    "available_for_reserve": "999850",
                    "display_reserved_credits": "0.000150",
                    "display_available_credits": "0.999850",
                    **self.prepare_overrides,
                },
            )
        if path == "/v1/hosted-credits/finish":
            if self.before_finish is not None:
                self.before_finish()
            self.finishes.append(body)
            if self.finish_timeouts:
                self.finish_timeouts -= 1
                raise httpx.ReadTimeout("simulated transport timeout", request=request)
            if self.finish_status != 200:
                return httpx.Response(
                    self.finish_status,
                    json={
                        "code": self.finish_status,
                        "reason": self.finish_reason,
                        "message": "finish failed",
                        "metadata": {},
                    },
                )
            missing = body["usage_missing"]
            tokens = (
                {}
                if missing
                else {
                    "actual_input_tokens": body["actual_input_tokens"],
                    "actual_output_tokens": body["actual_output_tokens"],
                    "actual_tier_index": 0,
                }
            )
            if missing:
                assert "actual_input_tokens" not in body
                assert "actual_output_tokens" not in body
            else:
                assert isinstance(body["actual_input_tokens"], str)
                assert isinstance(body["actual_output_tokens"], str)
            return httpx.Response(
                200,
                json={
                    "invocation_id": body["invocation_id"],
                    "reservation_id": "9cc9043e-02b1-49d0-b718-8141806fa9eb",
                    "cycle_id": "0a75ef33-e07d-4b9b-8de3-99ea32655515",
                    "price_version_id": "dacfdf52-23e7-4c94-9219-f332269f181e",
                    "unit_version": "v2_micro_1e6",
                    "status": "released" if missing else "committed",
                    "usage_status": "missing" if missing else "reported",
                    "reserved_amount": "150",
                    "calculated_amount": "0",
                    "actual_amount": "0",
                    "released_amount": "150",
                    "settled_balance_after": "1000000",
                    "display_actual_credits": "0.000000",
                    "display_released_credits": "0.000150",
                    "display_signed_credits": "1.000000",
                    "pricing_breakdown": {},
                    **tokens,
                    **self.finish_overrides,
                },
            )
        if path == "/v1/quota/reserve":
            self.legacy_reserves.append(body)
            return httpx.Response(
                200, json={"reservation_id": "legacy-reservation", "available": 99, "reserved": body["amount"]}
            )
        if path == "/v1/quota/commit":
            self.legacy_commits.append(body)
            return httpx.Response(200, json={"available": 99, "reserved": 0, "refunded": 0})
        if path == "/v1/quota/release":
            return httpx.Response(200, json={"available": 100, "reserved": 0, "released": 1})
        if path == "/v1/quota/consume-capped":
            return httpx.Response(200, json={"available": 99, "reserved": 0, "deducted": 1, "quota": 100, "usage": 1})
        raise AssertionError(f"Unexpected request path {path}")


class _HostedPluginCall(TypedDict):
    model: str
    credentials: dict[str, object]
    model_parameters: dict[str, object]


@dataclass
class _HostedRawPlugin:
    usages: list[LLMUsage | None] = field(
        default_factory=lambda: [None, LLMUsage.from_metadata({"prompt_tokens": 100, "completion_tokens": 50})]
    )
    failure_after: int | None = None
    dispatch_failure: bool = False
    calls: list[_HostedPluginCall] = field(default_factory=list)
    closed: int = 0
    # Keep an external reference so close is not satisfied by CPython GC.
    raw_sources: list[Generator[LLMResultChunk]] = field(default_factory=list)

    def invoke(
        self, *, model: str, credentials: dict[str, object], model_parameters: dict[str, object], **_kwargs: object
    ) -> Generator[LLMResultChunk]:
        self.calls.append({"model": model, "credentials": credentials, "model_parameters": model_parameters})
        if self.dispatch_failure:
            raise TimeoutError("provider dispatch timed out")

        def chunks() -> Generator[LLMResultChunk]:
            try:
                for index, usage in enumerate(self.usages):
                    if self.failure_after == index:
                        raise TimeoutError("provider stream timed out")
                    yield LLMResultChunk(
                        model=model,
                        delta=LLMResultChunkDelta(
                            index=index, message=AssistantPromptMessage(content=f"part-{index}"), usage=usage
                        ),
                    )
                if self.failure_after == len(self.usages):
                    raise TimeoutError("provider stream timed out")
            finally:
                self.closed += 1

        result = chunks()
        self.raw_sources.append(result)
        return result


@dataclass
class _HostedMeteredHarness:
    instance: HostedCreditFallbackModelInstance
    manager: ModelManager
    billing: _HostedBillingHTTP
    plugin: _HostedRawPlugin
    runtime: PluginModelRuntime


@pytest.fixture
def metered_target() -> tuple[str, str]:
    return _METERED_PROVIDER, _METERED_MODEL


@pytest.fixture
def metered_harness(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None], metered_target: tuple[str, str]
) -> Iterator[_HostedMeteredHarness]:
    provider, name = metered_target
    config_overrides(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        HOSTED_MODERATION_ENABLED=False,
        HOSTED_CREDITS_METERED_TENANT_IDS=_METERED_TENANT,
        HOSTED_CREDITS_METERED_MODELS=f"{ModelProviderID(provider)}:{name}",
        HOSTED_CREDITS_UNPRICED_FALLBACK_TO_LEGACY=False,
        HOSTED_MODEL_CREDIT_CONFIG=f"{name}:1",
        BILLING_API_URL="http://billing.test/v1",
        BILLING_QUOTA_API_URL="http://quota.test/v1",
        BILLING_API_SECRET_KEY="local-billing-test-secret",
    )
    config = make_model_config(provider=provider, model=name, mode="chat")
    schema = AIModelEntity.model_validate(
        {
            "model": name,
            "label": {"en_US": name},
            "model_type": "llm",
            "fetch_from": "predefined-model",
            "model_properties": {"context_size": 128000, "mode": "chat"},
            "parameter_rules": [{"name": "max_tokens", "label": {"en_US": "Output"}, "type": "int", "max": 16384}],
        }
    )
    configuration = config.provider_model_bundle.configuration
    configuration.tenant_id = _METERED_TENANT
    configuration.provider.models = [schema]
    configuration.using_provider_type = configuration.preferred_provider_type = ProviderType.SYSTEM
    configuration.system_configuration = SystemConfiguration(
        enabled=True,
        current_quota_type=ProviderQuotaType.PAID,
        credentials={"api_key": "hosted", "nested": {"unchanged": True}},
        quota_configurations=[
            QuotaConfiguration(
                quota_type=ProviderQuotaType.PAID,
                quota_unit=QuotaUnit.CREDITS,
                quota_limit=100,
                quota_used=0,
                is_valid=True,
                restrict_models=[RestrictModel(model=name, model_type=ModelType.LLM)],
            )
        ],
    )
    provider_client = PluginModelClient()
    plugin = _HostedRawPlugin()
    monkeypatch.setattr(provider_client, "invoke_llm", plugin.invoke)
    runtime = PluginModelRuntime(
        tenant_id=_METERED_TENANT, user_id="test-user", client=provider_client, plugin_service=PluginService
    )
    monkeypatch.setattr(runtime, "get_model_schema", lambda **_kwargs: schema)
    configuration.bind_model_runtime(runtime)
    llm = LargeLanguageModel(provider_schema=configuration.provider, model_runtime=runtime)
    bundle = ProviderModelBundle(configuration=configuration, model_type_instance=llm)
    manager = ModelManager(RecordingProviderManager(bundle))
    instance = manager.get_model_instance(_METERED_TENANT, provider, ModelType.LLM, name)
    assert isinstance(instance, HostedCreditFallbackModelInstance)
    billing_http = _HostedBillingHTTP()
    with httpx.Client(transport=httpx.MockTransport(billing_http.handle)) as http_client:
        monkeypatch.setattr(transport, "_http_client", http_client)
        yield _HostedMeteredHarness(instance, manager, billing_http, plugin, runtime)


@pytest.fixture
def unified_rollout(
    metered_harness: _HostedMeteredHarness, config_overrides: Callable[..., None]
) -> _HostedMeteredHarness:
    config_overrides(
        HOSTED_CREDITS_METERED_TENANT_IDS="*",
        HOSTED_CREDITS_METERED_MODELS="*",
        HOSTED_CREDITS_UNPRICED_FALLBACK_TO_LEGACY=True,
        HOSTED_MODEL_CREDIT_CONFIG=f"{metered_harness.instance.model_name}:7",
    )
    return metered_harness


def _bind_exhausted_unpriced_model(
    harness: _HostedMeteredHarness, *, missing_rule: bool, byok: bool
) -> HostedCreditFallbackModelInstance:
    """Rebind an exhausted, System-preferred catalog to hosted metering before testing fixed-credit denial."""
    config = harness.instance.provider_model_bundle.configuration
    config.using_provider_type = ProviderType.CUSTOM
    assert config.preferred_provider_type == ProviderType.SYSTEM
    quota = config.system_configuration.quota_configurations[0]
    quota.is_valid = False
    quota.quota_used = quota.quota_limit
    if byok:
        config.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    if missing_rule:
        harness.instance.get_model_schema().parameter_rules.clear()
    else:
        harness.billing.prepare_status = 404
        harness.billing.prepare_reason = _PRICE_NOT_FOUND
    instance = harness.manager.get_model_instance(_METERED_TENANT, _METERED_PROVIDER, ModelType.LLM, _METERED_MODEL)
    assert isinstance(instance, HostedCreditFallbackModelInstance)
    assert instance.provider_model_bundle.configuration.using_provider_type == ProviderType.SYSTEM
    assert config.using_provider_type == ProviderType.CUSTOM
    return instance


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("missing_rule", [False, True])
@pytest.mark.parametrize("byok", [False, True])
def test_exhausted_unpriced_llm_uses_only_available_custom_credentials(
    unified_rollout: _HostedMeteredHarness, stream: bool, missing_rule: bool, byok: bool
) -> None:
    harness = unified_rollout
    instance = _bind_exhausted_unpriced_model(harness, missing_rule=missing_rule, byok=byok)
    if byok:
        _consume_metered(instance, stream=stream)
        (call,) = harness.plugin.calls
        assert call["credentials"] == {"api_key": "custom"}
    else:
        with pytest.raises(QuotaExceededError) as denied:
            _consume_metered(instance, stream=stream)
        assert str(denied.value) == f"Model provider {_METERED_PROVIDER} quota exceeded."
        assert not harness.plugin.calls
    assert instance.credentials["api_key"] == "hosted"
    assert harness.billing.paths == ([] if missing_rule else ["/v1/hosted-credits/prepare"])


def test_exhausted_times_quota_does_not_select_byok(unified_rollout: _HostedMeteredHarness) -> None:
    harness = unified_rollout
    config = harness.instance.provider_model_bundle.configuration
    config.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    quota = config.system_configuration.quota_configurations[0]
    quota.quota_unit = QuotaUnit.TIMES
    quota.is_valid = False
    quota.quota_used = quota.quota_limit
    with pytest.raises(QuotaExceededError) as denied:
        harness.instance.invoke_llm([], stream=False)
    assert type(denied.value) is QuotaExceededError
    assert not harness.plugin.calls
    assert not harness.billing.paths


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("metered_target", "reason"),
    [((_METERED_PROVIDER, _METERED_MODEL), _PRICE_NOT_FOUND), (("x", "grok-4.5"), "missing_output_token_rule")],
)
def test_unpriced_llm_reserves_fixed_weight_and_commits_once_before_delivery(
    unified_rollout: _HostedMeteredHarness,
    metered_target: tuple[str, str],
    reason: str,
    stream: bool,
    caplog: pytest.LogCaptureFixture,
) -> None:
    harness = unified_rollout
    provider, name = metered_target
    paths = []
    if reason == _PRICE_NOT_FOUND:
        harness.billing.prepare_status = 404
        harness.billing.prepare_reason = reason
        paths.append("/v1/hosted-credits/prepare")
    else:
        harness.instance.get_model_schema().parameter_rules.clear()
    paths.extend(["/v1/quota/reserve", "/v1/quota/commit"])
    metadata = {"invocation_id": str(uuid4())}
    parameters = {"max_tokens": 20000}
    if stream:
        chunks = harness.instance.invoke_llm([], model_parameters=parameters, request_metadata=metadata, stream=True)
        assert harness.billing.paths == []
        next(chunks)
        assert harness.billing.paths == paths
        assert len(list(chunks)) == 1
    else:
        harness.instance.invoke_llm([], model_parameters=parameters, request_metadata=metadata, stream=False)
    assert harness.billing.paths == paths
    (reserve,) = harness.billing.legacy_reserves
    (commit,) = harness.billing.legacy_commits
    assert reserve["feature_key"] == "credit_pool"
    assert reserve["bucket"] == "paid"
    assert reserve["amount"] == commit["actual_amount"] == 7
    assert reserve["request_id"] == metadata["invocation_id"]
    (call,) = harness.plugin.calls
    assert call["credentials"]["api_key"] == "hosted"
    assert "__dify_strict_actual_usage__" not in call["credentials"]
    assert call["model_parameters"] == {"max_tokens": 20000}
    (warning,) = [record for record in caplog.records if "fallback_reason=" in record.getMessage()]
    log = json.loads(StructuredJSONFormatter().format(warning))
    assert log["severity"] == "WARN"
    assert log["attributes"] == {
        "tenant_id": _METERED_TENANT,
        "provider": str(ModelProviderID(provider)),
        "model": name,
        "fallback_reason": reason,
    }


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("failure_after", [0, 1])
def test_unpriced_failure_releases_only_before_commit(
    unified_rollout: _HostedMeteredHarness, stream: bool, failure_after: int
) -> None:
    harness = unified_rollout
    harness.billing.prepare_status = 404
    harness.billing.prepare_reason = _PRICE_NOT_FOUND
    harness.plugin.failure_after = failure_after
    with pytest.raises(InvokeError):
        _consume_metered(harness.instance, stream=stream)
    terminal = "commit" if stream and failure_after else "release"
    assert harness.billing.paths == ["/v1/hosted-credits/prepare", "/v1/quota/reserve", f"/v1/quota/{terminal}"]


@pytest.mark.parametrize("stream", [False, True])
def test_missing_price_at_finish_never_replays_an_admitted_call(
    unified_rollout: _HostedMeteredHarness, stream: bool
) -> None:
    harness = unified_rollout
    harness.billing.finish_status = 404
    harness.billing.finish_reason = _PRICE_NOT_FOUND
    with pytest.raises(BillingUpstreamInvalidResponseError):
        _consume_metered(harness.instance, stream=stream)
    assert harness.billing.paths == ["/v1/hosted-credits/prepare", "/v1/hosted-credits/finish"]
    assert len(harness.plugin.calls) == 1


@pytest.mark.parametrize("status", [400, 401, 402, 403, 404, 500, 503])
def test_unified_rollout_rejects_other_prepare_errors(unified_rollout: _HostedMeteredHarness, status: int) -> None:
    harness = unified_rollout
    harness.billing.prepare_status = status
    harness.billing.prepare_reason = "HOSTED_CREDITS_CYCLE_NOT_FOUND" if status == 404 else _PRICE_NOT_FOUND
    with pytest.raises(BillingUpstreamUnavailableError if status >= 500 else BillingUpstreamInvalidResponseError):
        harness.instance.invoke_llm([], stream=False)
    assert harness.billing.paths == ["/v1/hosted-credits/prepare"]
    assert not harness.plugin.calls


def test_unified_rollout_rejects_prepare_timeout(unified_rollout: _HostedMeteredHarness) -> None:
    harness = unified_rollout
    harness.billing.prepare_timeout = True
    with pytest.raises(BillingUpstreamUnavailableError):
        harness.instance.invoke_llm([], stream=False)
    assert set(harness.billing.paths) == {"/v1/hosted-credits/prepare"}
    assert not harness.plugin.calls


def test_unavailable_schema_does_not_count_as_a_missing_rule(
    unified_rollout: _HostedMeteredHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = unified_rollout
    monkeypatch.setattr(harness.runtime, "get_model_schema", lambda **_kwargs: None)
    with pytest.raises(ValueError, match="model schema not found"):
        harness.instance.invoke_llm([], stream=False)
    assert not harness.billing.paths
    assert not harness.plugin.calls


def test_unpriced_trial_resumes_metering_when_priced(unified_rollout: _HostedMeteredHarness) -> None:
    harness = unified_rollout
    system = harness.instance.provider_model_bundle.configuration.system_configuration
    system.current_quota_type = system.quota_configurations[0].quota_type = ProviderQuotaType.TRIAL
    harness.billing.prepare_status = 404
    harness.billing.prepare_reason = _PRICE_NOT_FOUND
    harness.instance.invoke_llm([], stream=False)
    harness.billing.prepare_status = 200
    harness.instance.invoke_llm([], stream=False)
    assert harness.billing.paths == [
        "/v1/hosted-credits/prepare",
        "/v1/quota/reserve",
        "/v1/quota/commit",
        "/v1/hosted-credits/prepare",
        "/v1/hosted-credits/finish",
    ]
    assert harness.billing.legacy_reserves[0]["bucket"] == harness.billing.prepares[1]["bucket"] == "trial"
    assert len(harness.plugin.calls) == 2


@pytest.mark.parametrize(
    ("metered_target", "canonical", "parameter", "maximum", "expected"),
    [
        (("openai", "gpt-5-mini"), _METERED_PROVIDER, "max_tokens", 128000, 20000),
        (("anthropic", "claude-opus-4-8"), "langgenius/anthropic/anthropic", "max_tokens", 128000, 20000),
        (("anthropic", "claude-opus-4-8"), "langgenius/anthropic/anthropic", "max_tokens_to_sample", 64000, 20000),
        (("google", "gemini-2.5-flash"), "langgenius/gemini/google", "max_output_tokens", 65536, 20000),
        (
            ("langgenius/gemini/google", "gemini-2.5-flash"),
            "langgenius/gemini/google",
            "max_output_tokens",
            65536,
            20000,
        ),
        (("tongyi", "qwen-max"), "langgenius/tongyi/tongyi", "max_tokens", 8192, 8192),
        (("x", "grok-4.5"), "langgenius/x/x", "max_tokens", None, 20000),
        (("deepseek", "deepseek-chat"), "langgenius/deepseek/deepseek", "max_tokens", None, 20000),
    ],
)
def test_metered_providers_prepare_and_dispatch_the_same_cap(
    metered_harness: _HostedMeteredHarness,
    metered_target: tuple[str, str],
    canonical: str,
    parameter: str,
    maximum: int | None,
    expected: int,
) -> None:
    harness = metered_harness
    _, name = metered_target
    rule = harness.instance.get_model_schema().parameter_rules[0]
    rule.name = parameter
    rule.max = maximum
    if parameter == "max_output_tokens":
        rule.use_template = "max_tokens"

    harness.instance.invoke_llm(
        [UserPromptMessage(content="Please summarize the report.")],
        model_parameters={"max_completion_tokens": 20000},
        stream=False,
    )

    assert harness.billing.paths == ["/v1/hosted-credits/prepare", "/v1/hosted-credits/finish"]
    (prepare,) = harness.billing.prepares
    assert (prepare["provider"], prepare["model_name"], prepare["bucket"]) == (canonical, name, "paid")
    assert prepare["output_token_cap"] == str(expected)
    (call,) = harness.plugin.calls
    assert call["model"] == name
    assert call["model_parameters"] == {parameter: expected}
    assert call["credentials"]["__dify_strict_actual_usage__"] is True
    (finish,) = harness.billing.finishes
    assert finish["invocation_id"] == prepare["invocation_id"]
    assert (finish["actual_input_tokens"], finish["actual_output_tokens"]) == ("100", "50")


@pytest.mark.parametrize("metered_target", [("anthropic", "claude-opus-4-8")])
def test_trial_cannot_borrow_paid_only_anthropic_model(
    metered_harness: _HostedMeteredHarness, metered_target: tuple[str, str]
) -> None:
    system = metered_harness.instance.provider_model_bundle.configuration.system_configuration
    trial = system.quota_configurations[0].model_copy(deep=True)
    trial.quota_type = system.current_quota_type = ProviderQuotaType.TRIAL
    trial.restrict_models = [RestrictModel(model="trial-only", model_type=ModelType.LLM)]
    system.quota_configurations.append(trial)
    provider, name = metered_target
    with pytest.raises(ModelCurrentlyNotSupportError, match="not allowed"):
        metered_harness.manager.get_model_instance(_METERED_TENANT, provider, ModelType.LLM, name)
    assert not metered_harness.billing.paths
    assert not metered_harness.plugin.calls


@pytest.mark.parametrize("metered_target", [("x", "grok-4.5")])
@pytest.mark.parametrize("stream", [False, True])
def test_metered_grok_without_output_rule_fails_before_prepare(
    metered_harness: _HostedMeteredHarness, stream: bool
) -> None:
    metered_harness.instance.get_model_schema().parameter_rules.clear()
    with pytest.raises(ValueError, match="must declare an output token parameter"):
        _consume_metered(metered_harness.instance, stream=stream)
    assert not metered_harness.billing.paths
    assert not metered_harness.plugin.calls


def test_allowlisted_llm_in_free_token_pool_stays_on_local_quota(metered_harness: _HostedMeteredHarness) -> None:
    configuration = metered_harness.instance.provider_model_bundle.configuration
    system = configuration.system_configuration
    system.current_quota_type = system.quota_configurations[0].quota_type = ProviderQuotaType.FREE
    system.quota_configurations[0].quota_unit = QuotaUnit.TOKENS
    instance = metered_harness.manager.get_model_instance(
        _METERED_TENANT, _METERED_PROVIDER, ModelType.LLM, _METERED_MODEL
    )
    assert type(instance) is QuotaManagedModelInstance
    assert HostedMeteredInvocationManager.for_instance(instance) is None
    reservation = reserve_model_quota_for_configuration(
        configuration, model_type=ModelType.LLM, model=_METERED_MODEL, request_id=None, app_type=None, created_by=None
    )
    assert reservation.requires_settlement
    assert reservation.credit_pool_reservation is None
    assert not metered_harness.billing.paths


def test_metered_stream_integrates_prepare_incremental_delivery_finish_and_uuid(
    metered_harness: _HostedMeteredHarness,
) -> None:
    harness = metered_harness
    invocation_id = uuid4()
    params = {"max_completion_tokens": 20000, "temperature": 0.2}
    prompts = [UserPromptMessage(content="hello")]
    tool = PromptMessageTool(name="search", description="Search", parameters={"type": "object", "properties": {}})
    stream = harness.instance.invoke_llm(
        prompts,
        model_parameters=params,
        tools=[tool],
        stream=True,
        request_metadata={"invocation_id": invocation_id.hex.upper(), "app_type": "workflow"},
    )
    assert not harness.billing.paths
    assert next(stream).delta.message.content == "part-0"
    assert harness.billing.paths == ["/v1/hosted-credits/prepare"]
    prepare = harness.billing.prepares[0]
    assert prepare["invocation_id"] == str(invocation_id)
    assert prepare["tenant_id"] == _METERED_TENANT
    assert prepare["bucket"] == "paid"
    assert prepare["provider"] == _METERED_PROVIDER
    assert prepare["model_name"] == _METERED_MODEL
    estimated = prepare["est_input_tokens"]
    assert isinstance(estimated, str)
    assert int(estimated) > len("hello")
    assert prepare["output_token_cap"] == "16384"
    assert harness.plugin.calls[0]["model_parameters"] == {"max_tokens": 16384, "temperature": 0.2}
    assert harness.plugin.calls[0]["credentials"]["__dify_strict_actual_usage__"] is True
    assert harness.plugin.calls[0]["credentials"] is not harness.instance.credentials
    assert harness.instance.credentials == {"api_key": "hosted", "nested": {"unchanged": True}}
    assert params == {"max_completion_tokens": 20000, "temperature": 0.2}
    assert next(stream).delta.message.content == "part-1"
    assert not harness.billing.finishes
    assert list(stream) == []
    assert harness.plugin.closed == 1
    assert len(harness.billing.finishes) == 1
    finish = harness.billing.finishes[0]
    assert finish["invocation_id"] == str(invocation_id)
    assert finish["usage_missing"] is False
    assert (finish["actual_input_tokens"], finish["actual_output_tokens"]) == ("100", "50")
    stream.close()
    assert len(harness.billing.finishes) == 1


@pytest.mark.parametrize("has_usage", [False, True])
def test_metered_non_stream_distinguishes_synthetic_and_explicit_zero(
    metered_harness: _HostedMeteredHarness, has_usage: bool
) -> None:
    harness = metered_harness
    harness.plugin.usages = [None, LLMUsage.empty_usage() if has_usage else None]
    response = harness.instance.invoke_llm([UserPromptMessage(content="hello")], stream=False)
    assert response.usage == LLMUsage.empty_usage()
    finish = harness.billing.finishes[0]
    assert finish["usage_missing"] is not has_usage
    if has_usage:
        assert (finish["actual_input_tokens"], finish["actual_output_tokens"]) == ("0", "0")
    else:
        assert "actual_input_tokens" not in finish
        assert "actual_output_tokens" not in finish
    assert len(harness.billing.prepares) == len(harness.billing.finishes) == 1
    assert harness.plugin.closed == 1
    assert harness.plugin.calls[0]["model_parameters"] == {"max_tokens": 16384}


def _consume_metered(instance: ModelInstance, *, stream: bool) -> None:
    if stream:
        list(instance.invoke_llm([], stream=True))
    else:
        instance.invoke_llm([], stream=False)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("failure_after", [0, 1, 2])
def test_metered_failure_settles_latest_raw_usage_and_preserves_invoke_error(
    metered_harness: _HostedMeteredHarness, stream: bool, failure_after: int
) -> None:
    harness = metered_harness
    harness.plugin.failure_after = failure_after
    with pytest.raises(InvokeError, match="provider stream timed out"):
        _consume_metered(harness.instance, stream=stream)
    assert harness.plugin.closed == 1
    assert len(harness.billing.finishes) == 1
    finish = harness.billing.finishes[0]
    assert finish["usage_missing"] is (failure_after < 2)
    if failure_after == 2:
        assert (finish["actual_input_tokens"], finish["actual_output_tokens"]) == ("100", "50")


@pytest.mark.parametrize("with_usage", [False, True])
def test_metered_explicit_close_finishes_once_after_raw_source_closes(
    metered_harness: _HostedMeteredHarness, with_usage: bool
) -> None:
    harness = metered_harness
    harness.plugin.usages = [LLMUsage.empty_usage() if with_usage else None, None]

    def finish() -> None:
        assert harness.plugin.closed == 1

    harness.billing.before_finish = finish
    stream = harness.instance.invoke_llm([], stream=True)
    next(stream)
    assert not harness.billing.finishes
    stream.close()
    stream.close()
    assert harness.plugin.closed == 1
    assert len(harness.billing.finishes) == 1
    assert harness.billing.finishes[0]["usage_missing"] is not with_usage


def test_metered_unstarted_stream_never_prepares_or_finishes(metered_harness: _HostedMeteredHarness) -> None:
    stream = metered_harness.instance.invoke_llm([], stream=True)
    stream.close()
    assert not metered_harness.billing.paths
    assert not metered_harness.plugin.calls


@pytest.mark.parametrize("stream", [False, True])
def test_metered_dispatch_failure_releases_before_first_chunk(
    metered_harness: _HostedMeteredHarness, stream: bool
) -> None:
    harness = metered_harness
    harness.plugin.dispatch_failure = True
    with pytest.raises(InvokeError, match="provider dispatch timed out"):
        _consume_metered(harness.instance, stream=stream)
    assert len(harness.billing.finishes) == 1
    assert harness.billing.finishes[0]["usage_missing"] is True


@pytest.mark.parametrize("stream", [False, True])
def test_metered_prepare_denial_falls_back_only_to_custom(unified_rollout: _HostedMeteredHarness, stream: bool) -> None:
    harness = unified_rollout
    harness.billing.denied = True
    configuration = harness.instance.provider_model_bundle.configuration
    configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    if stream:
        assert len(list(harness.instance.invoke_llm([], stream=True))) == 2
    else:
        assert harness.instance.invoke_llm([], stream=False).message.content == "part-0part-1"
    assert harness.billing.paths == ["/v1/hosted-credits/prepare"]
    assert len(harness.plugin.calls) == 1
    assert harness.plugin.calls[0]["credentials"] == {"api_key": "custom"}
    assert harness.instance.credentials["api_key"] == "hosted"
    assert configuration.using_provider_type == ProviderType.SYSTEM


def test_metered_denial_without_custom_propagates(unified_rollout: _HostedMeteredHarness) -> None:
    harness = unified_rollout
    harness.billing.denied = True
    with pytest.raises(InsufficientHostedCreditsError):
        harness.instance.invoke_llm([], stream=False)
    assert harness.billing.paths == ["/v1/hosted-credits/prepare"]
    assert not harness.plugin.calls


@pytest.mark.parametrize(
    ("status", "reason", "error"),
    [
        (503, "UNKNOWN", BillingUpstreamUnavailableError),
        (404, "HOSTED_CREDITS_PRICE_NOT_FOUND", BillingUpstreamInvalidResponseError),
        (404, "HOSTED_CREDITS_CYCLE_NOT_FOUND", BillingUpstreamInvalidResponseError),
    ],
)
def test_metered_prepare_errors_fail_closed_without_byok(
    metered_harness: _HostedMeteredHarness, status: int, reason: str, error: type[Exception]
) -> None:
    harness = metered_harness
    harness.billing.prepare_status = status
    harness.billing.prepare_reason = reason
    harness.instance.provider_model_bundle.configuration.custom_configuration.provider = CustomProviderConfiguration(
        credentials={"api_key": "custom"}
    )
    with pytest.raises(error):
        harness.instance.invoke_llm([], stream=False)
    assert harness.billing.paths == ["/v1/hosted-credits/prepare"]
    assert not harness.plugin.calls


@pytest.mark.parametrize("overrides", [{"admitted": "false"}, {"reservation_id": str(uuid4())}])
def test_metered_malformed_prepare_is_not_a_definitive_denial(
    unified_rollout: _HostedMeteredHarness, overrides: dict[str, object]
) -> None:
    harness = unified_rollout
    harness.billing.denied = True
    harness.billing.prepare_overrides = overrides
    harness.instance.provider_model_bundle.configuration.custom_configuration.provider = CustomProviderConfiguration(
        credentials={"api_key": "custom"}
    )
    with pytest.raises(BillingUpstreamInvalidResponseError):
        harness.instance.invoke_llm([], stream=False)
    assert not harness.plugin.calls
    assert harness.billing.paths == ["/v1/hosted-credits/prepare"]


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("provider_fails", [False, True])
def test_metered_finish_failure_propagates_only_without_original_error(
    metered_harness: _HostedMeteredHarness, caplog: pytest.LogCaptureFixture, stream: bool, provider_fails: bool
) -> None:
    harness = metered_harness
    harness.billing.finish_status = 503
    if provider_fails:
        harness.plugin.failure_after = 2
    with pytest.raises(InvokeError if provider_fails else BillingUpstreamUnavailableError):
        _consume_metered(harness.instance, stream=stream)
    assert len(harness.billing.finishes) == 1
    invocation_id = harness.billing.prepares[0]["invocation_id"]
    assert isinstance(invocation_id, str)
    assert invocation_id in caplog.text
    assert "Failed to finish hosted model invocation" in caplog.text


def test_metered_finish_retries_same_body_after_transient_network_failure(
    metered_harness: _HostedMeteredHarness,
) -> None:
    harness = metered_harness
    harness.billing.finish_timeouts = 1
    harness.instance.invoke_llm([], stream=False)
    assert len(harness.billing.prepares) == 1
    assert len(harness.billing.finishes) == 2
    assert harness.billing.finishes[0] == harness.billing.finishes[1]
    assert harness.billing.finishes[0]["invocation_id"] == harness.billing.prepares[0]["invocation_id"]


def test_metered_expired_finish_keeps_ttl_abandon_semantics(metered_harness: _HostedMeteredHarness) -> None:
    harness = metered_harness
    harness.billing.finish_overrides = {"status": "expired", "actual_amount": "0", "calculated_amount": "100"}
    harness.instance.invoke_llm([], stream=False)
    assert len(harness.billing.finishes) == 1


def test_metered_trial_uses_trial_bucket(metered_harness: _HostedMeteredHarness) -> None:
    harness = metered_harness
    system = harness.instance.provider_model_bundle.configuration.system_configuration
    system.current_quota_type = ProviderQuotaType.TRIAL
    system.quota_configurations[0].quota_type = ProviderQuotaType.TRIAL
    harness.instance.invoke_llm([], stream=False)
    assert harness.billing.prepares[0]["bucket"] == "trial"


@pytest.mark.parametrize("disabled_by", ["tenant", "model"])
def test_metered_rollout_excluded_llm_keeps_legacy_fixed_credits(
    metered_harness: _HostedMeteredHarness, config_overrides: Callable[..., None], disabled_by: str
) -> None:
    harness = metered_harness
    if disabled_by == "tenant":
        config_overrides(HOSTED_CREDITS_METERED_TENANT_IDS="unrelated")
    else:
        config_overrides(HOSTED_CREDITS_METERED_MODELS=f"{_METERED_PROVIDER}:other")
    stream = harness.instance.invoke_llm([], stream=True)
    next(stream)
    assert harness.billing.paths == ["/v1/quota/reserve", "/v1/quota/commit"]
    assert "__dify_strict_actual_usage__" not in harness.plugin.calls[0]["credentials"]
    assert len(list(stream)) == 1


def test_metered_byok_is_unmetered_even_with_wildcards(unified_rollout: _HostedMeteredHarness) -> None:
    harness = unified_rollout
    configuration = harness.instance.provider_model_bundle.configuration
    configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    custom = harness.manager.get_model_instance(
        _METERED_TENANT, _METERED_PROVIDER, ModelType.LLM, _METERED_MODEL, require_custom_credentials=True
    )
    custom.invoke_llm([], stream=False)
    assert not harness.billing.paths
    assert harness.plugin.calls[0]["credentials"] == {"api_key": "custom"}


@pytest.mark.parametrize(
    ("quota_type", "unit", "limit"),
    [
        (ProviderQuotaType.FREE, QuotaUnit.CREDITS, 100),
        (ProviderQuotaType.PAID, QuotaUnit.CREDITS, -1),
        (ProviderQuotaType.TRIAL, QuotaUnit.TIMES, 100),
        (ProviderQuotaType.PAID, QuotaUnit.TOKENS, 100),
    ],
)
def test_metered_only_uses_finite_paid_or_trial_credits(
    unified_rollout: _HostedMeteredHarness, quota_type: ProviderQuotaType, unit: QuotaUnit, limit: int
) -> None:
    system = unified_rollout.instance.provider_model_bundle.configuration.system_configuration
    quota = system.quota_configurations[0]
    system.current_quota_type = quota.quota_type = quota_type
    quota.quota_unit = unit
    quota.quota_limit = limit
    assert HostedMeteredInvocationManager.for_instance(unified_rollout.instance) is None


@pytest.mark.parametrize(
    "model_type", [ModelType.TEXT_EMBEDDING, ModelType.RERANK, ModelType.SPEECH2TEXT, ModelType.TTS]
)
def test_metered_non_llm_keeps_fixed_credits(
    unified_rollout: _HostedMeteredHarness, monkeypatch: pytest.MonkeyPatch, model_type: ModelType
) -> None:
    harness = unified_rollout
    configuration = harness.instance.provider_model_bundle.configuration
    schema = AIModelEntity.model_validate(
        {
            "model": _METERED_MODEL,
            "label": {"en_US": "test"},
            "model_type": model_type,
            "fetch_from": "predefined-model",
            "model_properties": {},
        }
    )
    configuration.provider.models = [schema]
    configuration.provider.supported_model_types = [model_type]
    configuration.system_configuration.quota_configurations[0].restrict_models = [
        RestrictModel(model=_METERED_MODEL, model_type=model_type)
    ]
    model_class = {
        ModelType.TEXT_EMBEDDING: TextEmbeddingModel,
        ModelType.RERANK: RerankModel,
        ModelType.SPEECH2TEXT: Speech2TextModel,
        ModelType.TTS: TTSModel,
    }[model_type]
    model = HostedCreditFallbackModelInstance(
        ProviderModelBundle(
            configuration=configuration,
            model_type_instance=model_class(provider_schema=configuration.provider, model_runtime=harness.runtime),
        ),
        _METERED_MODEL,
        credentials={"api_key": "hosted"},
    )
    assert HostedMeteredInvocationManager.for_instance(model) is None
    if model_type == ModelType.TEXT_EMBEDDING:
        embedding = EmbeddingResult.model_validate(
            {
                "model": _METERED_MODEL,
                "embeddings": [[0.1]],
                "usage": {
                    "tokens": 1,
                    "total_tokens": 1,
                    "unit_price": 0,
                    "price_unit": 0,
                    "total_price": 0,
                    "currency": "USD",
                    "latency": 0,
                },
            }
        )
        monkeypatch.setattr(harness.runtime.client, "invoke_text_embedding", lambda **_kwargs: embedding)
        assert model.invoke_text_embedding(["text"]) == embedding
    elif model_type == ModelType.RERANK:
        result = RerankResult(model=_METERED_MODEL, docs=[])
        monkeypatch.setattr(harness.runtime.client, "invoke_rerank", lambda **_kwargs: result)
        assert model.invoke_rerank("question", ["document"]) == result
    elif model_type == ModelType.SPEECH2TEXT:
        monkeypatch.setattr(harness.runtime.client, "invoke_speech_to_text", lambda **_kwargs: "transcript")
        assert model.invoke_speech2text(BytesIO(b"audio")) == "transcript"
    else:
        monkeypatch.setattr(harness.runtime.client, "invoke_tts", lambda **_kwargs: iter([b"audio"]))
        assert list(model.invoke_tts("text")) == [b"audio"]
    assert harness.billing.paths == ["/v1/quota/reserve", "/v1/quota/commit"]


@pytest.mark.parametrize(
    ("metadata", "expected"),
    [
        ({"app_id": f"  {_METERED_APP.upper()}\t"}, _METERED_APP),
        ({"app_id": UUID(_METERED_APP)}, _METERED_APP),
        (None, None),
        ({}, None),
        ({"app_id": None}, None),
        ({"app_id": ""}, None),
        ({"app_id": "   "}, None),
        ({"app_id": str(UUID(int=0))}, None),
        ({"app_id": UUID(int=0)}, None),
        ({"app_id": "invalid"}, None),
        ({"app_id": 42}, None),
    ],
)
def test_metered_optional_app_attribution(
    metered_harness: _HostedMeteredHarness, metadata: dict[str, object] | None, expected: str | None
) -> None:
    metered_harness.instance.invoke_llm([], stream=False, request_metadata=metadata)
    (meta,) = metered_harness.billing.prepare_meta
    if expected is None:
        assert "app_id" not in meta
    else:
        assert meta["app_id"] == expected
    assert metered_harness.billing.paths == ["/v1/hosted-credits/prepare", "/v1/hosted-credits/finish"]


def test_metered_fresh_physical_calls_get_distinct_ids_when_metadata_invalid(
    metered_harness: _HostedMeteredHarness,
) -> None:
    harness = metered_harness
    for _ in range(2):
        harness.instance.invoke_llm([], stream=False, request_metadata={"invocation_id": "not-a-uuid"})
    ids = [UUID(str(request["invocation_id"])) for request in harness.billing.prepares]
    assert ids[0] != ids[1]
    assert all(invocation_id.version == 4 for invocation_id in ids)
    assert [request["invocation_id"] for request in harness.billing.finishes] == [str(item) for item in ids]


@pytest.fixture
def metered_app_entity(
    metered_harness: _HostedMeteredHarness,
    agent_generate_entity: AgentChatAppGenerateEntity,
    agent_records: tuple[Conversation, Message],
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> AgentChatAppGenerateEntity:
    instance = metered_harness.instance
    conversation, message = agent_records
    app = sqlite_session.get(App, conversation.app_id)
    assert app is not None
    app.id = conversation.app_id = message.app_id = agent_generate_entity.app_config.app_id = _METERED_APP
    app.tenant_id = _METERED_TENANT
    sqlite_session.commit()
    agent_generate_entity.app_config.tenant_id = _METERED_TENANT
    model = agent_generate_entity.model_conf
    model.model = _METERED_MODEL
    model.model_schema = instance.get_model_schema()
    model.provider_model_bundle = instance.provider_model_bundle
    model.credentials = instance.credentials
    monkeypatch.setattr(metered_harness.runtime, "get_llm_num_tokens", lambda **_kwargs: 1)
    monkeypatch.setattr(update_provider_when_message_created, "_get_last_update_timestamp", lambda _key: None)
    monkeypatch.setattr(update_provider_when_message_created, "_set_last_update_timestamp", lambda *_args: None)
    return agent_generate_entity


@pytest.fixture
def provider_record(sqlite_session: Session) -> Provider:
    provider = Provider(tenant_id=_METERED_TENANT, provider_name=_METERED_PROVIDER)
    sqlite_session.add(provider)
    sqlite_session.commit()
    return provider


@pytest.mark.usefixtures("agent_runtime_app")
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "route",
    [
        "hosted",
        "fallback",
        "byok",
        "legacy_tenant",
        "legacy_model",
        "unpriced",
        "no_rule",
        "unpriced_byok",
        "no_rule_byok",
    ],
)
def test_legacy_chat_uses_one_billing_owner_and_updates_last_used(
    unified_rollout: _HostedMeteredHarness,
    metered_app_entity: AgentChatAppGenerateEntity,
    agent_records: tuple[Conversation, Message],
    agent_queue_manager: MessageBasedAppQueueManager,
    sqlite_session: Session,
    provider_record: Provider,
    config_overrides: Callable[..., None],
    stream: bool,
    route: str,
) -> None:
    harness = unified_rollout
    if route == "legacy_tenant":
        config_overrides(HOSTED_CREDITS_METERED_TENANT_IDS="another-tenant")
    elif route == "legacy_model":
        config_overrides(HOSTED_CREDITS_METERED_MODELS=f"{_METERED_PROVIDER}:other-model")
    elif route in {"unpriced_byok", "no_rule_byok"}:
        instance = _bind_exhausted_unpriced_model(harness, missing_rule=route == "no_rule_byok", byok=True)
        metered_app_entity.model_conf.provider_model_bundle = instance.provider_model_bundle
    elif route == "unpriced":
        harness.billing.prepare_status = 404
        harness.billing.prepare_reason = _PRICE_NOT_FOUND
    elif route == "no_rule":
        harness.instance.get_model_schema().parameter_rules.clear()
    elif route in {"fallback", "byok"}:
        configuration = harness.instance.provider_model_bundle.configuration
        configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
        if route == "byok":
            configuration.using_provider_type = ProviderType.CUSTOM
        else:
            harness.billing.denied = True
    agent_config = metered_app_entity.app_config
    config = ChatAppConfig(
        app_id=agent_config.app_id,
        tenant_id=agent_config.tenant_id,
        app_mode=AppMode.CHAT,
        app_model_config_from=agent_config.app_model_config_from,
        app_model_config_dict={},
        model=agent_config.model,
        prompt_template=agent_config.prompt_template,
    )
    entity = ChatAppGenerateEntity(
        app_config=config,
        model_conf=metered_app_entity.model_conf,
        invoke_from=metered_app_entity.invoke_from,
        task_id=metered_app_entity.task_id,
        user_id=metered_app_entity.user_id,
        inputs={},
        query="",
        files=[],
        stream=stream,
    )
    runner = ChatAppRunner(knowledge_retrieval=make_knowledge_retriever())
    conversation, message = agent_records
    runner.run(entity, agent_queue_manager, conversation, message, sqlite_session)
    events = [item.event for item in agent_queue_manager.listen()]
    assert isinstance(events[-1], QueueMessageEndEvent)
    assert events[-1].llm_result is not None
    assert events[-1].llm_result.message.content == "part-0part-1"
    assert any(isinstance(event, QueueLLMChunkEvent) for event in events) is stream
    message_was_created.send(message, application_generate_entity=entity)
    saved_provider = sqlite_session.get(Provider, provider_record.id)
    assert saved_provider is not None
    assert saved_provider.last_used is not None
    match route:
        case "hosted":
            assert harness.billing.paths == ["/v1/hosted-credits/prepare", "/v1/hosted-credits/finish"]
            (meta,) = harness.billing.prepare_meta
            assert (meta["app_id"], meta["app_type"], meta["created_by"]) == (_METERED_APP, "chatbot", "app")
            assert harness.billing.finishes[0]["actual_output_tokens"] == "50"
        case "fallback":
            assert harness.billing.paths == ["/v1/hosted-credits/prepare"]
            assert harness.plugin.calls[0]["credentials"]["api_key"] == "custom"
        case "byok":
            assert harness.billing.paths == []
        case "unpriced_byok" | "no_rule_byok":
            assert harness.billing.paths == (["/v1/hosted-credits/prepare"] if route == "unpriced_byok" else [])
            (call,) = harness.plugin.calls
            assert call["credentials"] == {"api_key": "custom"}
        case "unpriced" | "no_rule":
            prefix = ["/v1/hosted-credits/prepare"] if route == "unpriced" else []
            assert harness.billing.paths == [*prefix, "/v1/quota/reserve", "/v1/quota/commit"]
            assert harness.billing.legacy_commits[0]["actual_amount"] == 7
        case _:
            assert harness.billing.paths == ["/v1/quota/consume-capped"]


@pytest.mark.usefixtures("agent_runtime_app")
@pytest.mark.parametrize("stream", [False, True])
def test_completion_attributes_metered_invocation_to_app(
    metered_harness: _HostedMeteredHarness,
    metered_app_entity: AgentChatAppGenerateEntity,
    agent_records: tuple[Conversation, Message],
    agent_queue_manager: MessageBasedAppQueueManager,
    sqlite_session: Session,
    monkeypatch: pytest.MonkeyPatch,
    stream: bool,
) -> None:
    monkeypatch.setattr(
        ProviderManager,
        "get_provider_model_bundle",
        metered_harness.manager._provider_manager.get_provider_model_bundle,
    )
    config = metered_app_entity.app_config
    entity = CompletionAppGenerateEntity(
        app_config=CompletionAppConfig(
            app_id=config.app_id,
            tenant_id=config.tenant_id,
            app_mode=AppMode.COMPLETION,
            app_model_config_from=config.app_model_config_from,
            app_model_config_dict={},
            model=config.model,
            prompt_template=config.prompt_template,
        ),
        model_conf=metered_app_entity.model_conf,
        invoke_from=metered_app_entity.invoke_from,
        task_id=metered_app_entity.task_id,
        user_id=metered_app_entity.user_id,
        inputs={},
        query="hello",
        files=[],
        stream=stream,
    )
    runner = CompletionAppRunner(knowledge_retrieval=make_knowledge_retriever())
    runner.run(entity, agent_queue_manager, agent_records[1], sqlite_session)
    (meta,) = metered_harness.billing.prepare_meta
    assert (meta["app_id"], meta["app_type"], meta["created_by"]) == (_METERED_APP, "completion", "app")
    assert len(metered_harness.billing.finishes) == 1


@pytest.mark.usefixtures("agent_runtime_app")
@pytest.mark.parametrize("function_calling", [False, True])
@pytest.mark.parametrize("route", ["hosted", "unpriced", "no_rule", "unpriced_byok", "no_rule_byok"])
def test_legacy_agent_settles_each_physical_step_before_message_save(
    unified_rollout: _HostedMeteredHarness,
    metered_app_entity: AgentChatAppGenerateEntity,
    agent_records: tuple[Conversation, Message],
    agent_queue_manager: MessageBasedAppQueueManager,
    sqlite_session: Session,
    provider_record: Provider,
    monkeypatch: pytest.MonkeyPatch,
    function_calling: bool,
    route: str,
) -> None:
    harness = unified_rollout
    byok = route in {"unpriced_byok", "no_rule_byok"}
    if byok:
        instance = _bind_exhausted_unpriced_model(harness, missing_rule=route == "no_rule_byok", byok=True)
        metered_app_entity.model_conf.provider_model_bundle = instance.provider_model_bundle
    elif route == "unpriced":
        harness.billing.prepare_status = 404
        harness.billing.prepare_reason = _PRICE_NOT_FOUND
    elif route == "no_rule":
        harness.instance.get_model_schema().parameter_rules.clear()
    if function_calling:
        metered_app_entity.model_conf.model_schema.features = [ModelFeature.TOOL_CALL, ModelFeature.STREAM_TOOL_CALL]
    step_tokens = [10, 21]
    calls: list[int] = []

    def dispatch(*, credentials: dict[str, object], **_kwargs: object) -> Generator[LLMResultChunk]:
        step = len(calls)
        if byok:
            assert credentials == {"api_key": "custom"}
        else:
            assert len(harness.billing.finishes) + len(harness.billing.legacy_commits) == step
        calls.append(step)
        if function_calling:
            message = (
                AssistantPromptMessage(
                    content="",
                    tool_calls=[
                        AssistantPromptMessage.ToolCall(
                            id="tool-1",
                            type="function",
                            function=AssistantPromptMessage.ToolCall.ToolCallFunction(
                                name="unavailable", arguments="{}"
                            ),
                        )
                    ],
                )
                if step == 0
                else AssistantPromptMessage(content="answer")
            )
        else:
            message = AssistantPromptMessage(
                content=(
                    'Action: {"action": "unavailable", "action_input": {}}'
                    if step == 0
                    else 'Action: {"action": "Final Answer", "action_input": "answer"}'
                )
            )
        yield LLMResultChunk(
            model=_METERED_MODEL,
            delta=LLMResultChunkDelta(
                index=0,
                message=message,
                usage=LLMUsage.from_metadata({"prompt_tokens": step_tokens[step], "completion_tokens": 3}),
            ),
        )

    monkeypatch.setattr(harness.runtime.client, "invoke_llm", dispatch)
    runner = AgentChatAppRunner(execution_driver=WorkflowRunAgg.run, knowledge_retrieval=make_knowledge_retriever())
    conversation, message = agent_records
    runner.run(metered_app_entity, agent_queue_manager, conversation, message, sqlite_session)
    events = [item.event for item in agent_queue_manager.listen()]
    assert isinstance(events[-1], QueueMessageEndEvent)
    message_was_created.send(message, application_generate_entity=metered_app_entity)
    saved_provider = sqlite_session.get(Provider, provider_record.id)
    assert saved_provider is not None
    assert saved_provider.last_used is not None
    if byok:
        assert calls == [0, 1]
        assert harness.billing.paths == (["/v1/hosted-credits/prepare"] * 2 if route == "unpriced_byok" else [])
        return
    if route != "hosted":
        prefix = ["/v1/hosted-credits/prepare"] if route == "unpriced" else []
        assert harness.billing.paths == [*prefix, "/v1/quota/reserve", "/v1/quota/commit"] * 2
        assert len({reserve["request_id"] for reserve in harness.billing.legacy_reserves}) == 2
        assert [commit["actual_amount"] for commit in harness.billing.legacy_commits] == [7, 7]
        return
    assert harness.billing.paths == ["/v1/hosted-credits/prepare", "/v1/hosted-credits/finish"] * 2
    assert [meta["app_id"] for meta in harness.billing.prepare_meta] == [_METERED_APP] * 2
    assert all(meta["app_type"] == "agent" for meta in harness.billing.prepare_meta)
    ids = [UUID(str(payload["invocation_id"])) for payload in harness.billing.prepares]
    assert len(set(ids)) == 2
    assert [payload["invocation_id"] for payload in harness.billing.finishes] == [str(item) for item in ids]
    assert [payload["actual_input_tokens"] for payload in harness.billing.finishes] == ["10", "21"]


@pytest.mark.parametrize("app_type", [CreditUsageAppType.WORKFLOW, CreditUsageAppType.CHATFLOW])
@pytest.mark.parametrize(
    ("node_type", "options"),
    [
        (
            "llm",
            {
                "prompt_template": [{"role": "user", "text": "hello"}],
                "context": {"enabled": False, "variable_selector": []},
            },
        ),
        ("parameter-extractor", {"query": ["sys", "query"], "parameters": [], "reasoning_mode": "prompt"}),
        ("question-classifier", {"query_variable_selector": ["sys", "query"], "classes": []}),
    ],
)
def test_workflow_llm_attributes_metered_invocation_to_app(
    metered_harness: _HostedMeteredHarness,
    app_type: CreditUsageAppType,
    node_type: str,
    options: dict[str, object],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    context = build_dify_run_context(
        tenant_id=_METERED_TENANT,
        app_id=_METERED_APP,
        user_id="user",
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.DEBUGGER,
        app_type=app_type,
    )
    factory = DifyNodeFactory(
        init_params=InitParams(workflow_id="workflow", graph_config={}, run_context=context, call_depth=0),
        runtime_state=RuntimeState(workflow_id="workflow", variable_pool=VariablePool(), start_at=0),
        knowledge_retrieval=make_knowledge_retriever(),
        knowledge_index_files=build_file_service(session_factory=sqlite_session_factory),
    )
    monkeypatch.setattr(factory, "_build_model_instance_for_llm_node", lambda _data: metered_harness.instance)
    node = factory.create_node(
        {
            "id": "node",
            "data": {
                "type": node_type,
                "title": "Generation",
                "model": {
                    "provider": _METERED_PROVIDER,
                    "name": _METERED_MODEL,
                    "mode": "chat",
                    "completion_params": {},
                },
                **options,
            },
        }
    )
    assert isinstance(node, (LLMNode, ParameterExtractorNode, QuestionClassifierNode))
    prepared = node._model_instance
    assert isinstance(prepared, DifyPreparedLLM)
    prepared.invoke_llm(prompt_messages=[], model_parameters={}, tools=None, stop=None, stream=False)
    (meta,) = metered_harness.billing.prepare_meta
    assert (meta["app_id"], meta["app_type"], meta["created_by"]) == (_METERED_APP, app_type, "app")


@pytest.mark.parametrize(
    "termination", ["success", "immediate", "failure", "exception", "cancel", "partial", "fallback", "legacy"]
)
def test_workflow_polling_owns_one_admission_until_terminal(
    metered_harness: _HostedMeteredHarness,
    monkeypatch: pytest.MonkeyPatch,
    config_overrides: Callable[..., None],
    termination: str,
) -> None:
    harness = metered_harness
    if termination == "fallback":
        harness.billing.denied = True
        config = harness.instance.provider_model_bundle.configuration
        config.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    if termination == "legacy":
        config_overrides(HOSTED_CREDITS_METERED_MODELS=f"{_METERED_PROVIDER}:excluded")
    invocation_id = str(uuid4())
    prepared = DifyPreparedPollingLLM(
        harness.instance, request_metadata={"invocation_id": invocation_id, "app_id": _METERED_APP}
    )
    usage = LLMUsage.from_metadata({"prompt_tokens": 20, "completion_tokens": 0})
    result = LLMResult(model=_METERED_MODEL, message=AssistantPromptMessage(content="done"), usage=usage)
    succeeded = LLMPollingResult(status=LLMPollingStatus.SUCCEEDED, result=result)
    running = LLMPollingResult(
        status=LLMPollingStatus.RUNNING,
        plugin_state={"task": "job"},
        result=result if termination == "partial" else None,
    )
    expected_key = "custom" if termination == "fallback" else "hosted"

    def start(
        *, credentials: dict[str, object], model_parameters: dict[str, object], **_kwargs: object
    ) -> LLMPollingResult:
        assert credentials["api_key"] == expected_key
        assert model_parameters["max_tokens"] == (20000 if termination in {"fallback", "legacy"} else 16384)
        assert bool(credentials.get("__dify_strict_actual_usage__")) is (termination not in {"fallback", "legacy"})
        if termination != "legacy":
            assert harness.billing.prepares[0]["output_token_cap"] == "16384"
            assert harness.billing.prepare_meta[0]["app_id"] == _METERED_APP
        return succeeded if termination == "immediate" else running

    def check(*, credentials: dict[str, object], **_kwargs: object) -> LLMPollingResult:
        assert credentials["api_key"] == expected_key
        if termination == "exception":
            raise TimeoutError("polling transport failed")
        if termination == "failure":
            return LLMPollingResult(status=LLMPollingStatus.FAILED, error="provider failed")
        return succeeded

    monkeypatch.setattr(harness.runtime, "start_llm_polling", start)
    monkeypatch.setattr(harness.runtime, "check_llm_polling", check)
    assert prepared.start_llm_polling(
        prompt_messages=[UserPromptMessage(content="hello")],
        model_parameters={"max_tokens": 20000},
        tools=None,
        stop=None,
        json_schema=None,
    ) == (succeeded if termination == "immediate" else running)
    if termination not in {"immediate", "cancel", "partial"}:
        assert not harness.billing.finishes
        if termination == "exception":
            with pytest.raises(TimeoutError, match="polling transport failed"):
                prepared.check_llm_polling(plugin_state={"task": "job"})
        else:
            final = prepared.check_llm_polling(plugin_state={"task": "job"})
            assert final.status == (LLMPollingStatus.FAILED if termination == "failure" else LLMPollingStatus.SUCCEEDED)
    prepared.finalize_llm_polling()
    prepared.finalize_llm_polling()

    if termination == "legacy":
        assert harness.billing.paths == ["/v1/quota/reserve", "/v1/quota/commit"]
    elif termination == "fallback":
        assert harness.billing.paths == ["/v1/hosted-credits/prepare"]
    else:
        assert harness.billing.paths == ["/v1/hosted-credits/prepare", "/v1/hosted-credits/finish"]
        assert harness.billing.prepares[0]["invocation_id"] == invocation_id
        finish = harness.billing.finishes[0]
        assert finish["invocation_id"] == invocation_id
        missing_usage = termination in {"cancel", "failure", "exception"}
        assert finish["usage_missing"] is missing_usage
        if not missing_usage:
            assert finish["actual_input_tokens"] == "20"
            assert finish["actual_output_tokens"] == "0"


@pytest.mark.parametrize("id_kind", ["retry", "missing", "invalid"])
def test_agent_v2_gateway_bills_by_physical_invocation_id(metered_harness: _HostedMeteredHarness, id_kind: str) -> None:
    harness = metered_harness
    explicit_id = str(uuid4()) if id_kind == "retry" else "invalid" if id_kind == "invalid" else None
    caller = AgentLLMInvokeCaller(
        agent_run_id=str(uuid4()),
        call_index=1,
        tenant_id=_METERED_TENANT,
        user_id="user",
        user_from="account",
        app_id=_METERED_APP,
        invoke_from="debugger",
        agent_mode="agent_app",
    )
    if explicit_id is not None:
        caller.invocation_id = explicit_id
    request = AgentLLMInvokeRequest(
        caller=caller,
        target=AgentLLMInvokeTarget(
            provider=_METERED_PROVIDER,
            model=_METERED_MODEL,
            prompt_messages=[{"role": "user", "content": [{"type": "text", "data": "hello"}]}],
        ),
    )
    service = AgentLLMInnerService(
        get_app_identity=lambda _app_id: AppRuntimeIdentity(_METERED_TENANT, AppMode.AGENT),
        resolve_model=lambda req: harness.manager.get_model_instance(
            req.caller.tenant_id, req.target.provider, ModelType.LLM, req.target.model
        ),
        resolve_prompt_messages=lambda req: req.target.prompt_messages,
    )
    for _ in range(2):
        assert len(list(service.invoke(service.prepare(request)))) == 2
    assert [meta["app_id"] for meta in harness.billing.prepare_meta] == [_METERED_APP] * 2
    ids = [UUID(str(payload["invocation_id"])) for payload in harness.billing.prepares]
    assert len(set(ids)) == (1 if id_kind == "retry" else 2)
    if id_kind == "retry":
        assert [str(item) for item in ids] == [explicit_id, explicit_id]
    assert [payload["invocation_id"] for payload in harness.billing.finishes] == [str(item) for item in ids]


@pytest.mark.parametrize("attribution", ["payload", "context", "absent", "invalid"])
@pytest.mark.parametrize("structured", [False, True])
@pytest.mark.parametrize("retry", [False, True])
def test_plugin_backwards_invocation_bills_by_physical_invocation_id(
    metered_harness: _HostedMeteredHarness,
    monkeypatch: pytest.MonkeyPatch,
    structured: bool,
    retry: bool,
    attribution: str,
) -> None:
    harness = metered_harness
    monkeypatch.setattr(
        ProviderManager, "get_provider_model_bundle", harness.manager._provider_manager.get_provider_model_bundle
    )
    tenant = Tenant(name="Hosted workspace")
    tenant.id = _METERED_TENANT
    invocation_id = uuid4() if retry else None
    data: dict[str, object] = {
        "provider": _METERED_PROVIDER,
        "model": _METERED_MODEL,
        "mode": "chat",
        "invocation_id": invocation_id,
    }
    if attribution == "payload":
        data["app_id"] = _METERED_APP
    elif attribution == "invalid":
        data["app_id"] = 42
    with pytest.raises(ValidationError, match="invocation_id"):
        RequestInvokeLLM.model_validate({**data, "invocation_id": "not-a-uuid"})
    with use_credit_usage_metadata({"app_id": _METERED_APP} if attribution == "context" else None):
        for _ in range(2):
            if structured:
                payload = RequestInvokeLLMWithStructuredOutput.model_validate(
                    {**data, "structured_output_schema": {"type": "object"}, "stream": True}
                )
                with pytest.raises(ValueError, match="parse"):
                    list(PluginModelBackwardsInvocation.invoke_llm_with_structured_output("user", tenant, payload))
            else:
                payload = RequestInvokeLLM.model_validate(data)
                response = PluginModelBackwardsInvocation.invoke_llm("user", tenant, payload)
                assert isinstance(response, Generator)
                assert len(list(response)) == 1
    expected_app = _METERED_APP if attribution in {"payload", "context"} else None
    assert [meta.get("app_id") for meta in harness.billing.prepare_meta] == [expected_app] * 2
    ids = [UUID(str(payload["invocation_id"])) for payload in harness.billing.prepares]
    assert len(set(ids)) == (1 if retry else 2)
    if retry:
        assert ids == [invocation_id, invocation_id]
    assert [payload["invocation_id"] for payload in harness.billing.finishes] == [str(item) for item in ids]
    assert all(meta["created_by"] == "plugin_api" for meta in harness.billing.finish_meta)


@pytest.mark.parametrize("app_id", [None, _METERED_APP])
def test_prompt_generator_only_attributes_an_associated_app(
    metered_harness: _HostedMeteredHarness, monkeypatch: pytest.MonkeyPatch, app_id: str | None
) -> None:
    monkeypatch.setattr(
        ProviderManager,
        "get_provider_model_bundle",
        metered_harness.manager._provider_manager.get_provider_model_bundle,
    )
    args = RuleGeneratePayload.model_validate(
        {
            "instruction": "write a prompt",
            "no_variable": True,
            "model_config": {"provider": _METERED_PROVIDER, "name": _METERED_MODEL, "mode": "chat"},
        }
    )
    LLMGenerator.generate_rule_config(_METERED_TENANT, args, app_id=app_id)
    (meta,) = metered_harness.billing.prepare_meta
    assert meta["created_by"] == "rule_config"
    assert meta.get("app_id") == app_id


@pytest.mark.usefixtures("agent_runtime_app")
def test_title_and_suggested_questions_are_separate_auxiliary_invocations(
    metered_harness: _HostedMeteredHarness, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness = metered_harness
    monkeypatch.setattr(
        ProviderManager, "get_provider_model_bundle", harness.manager._provider_manager.get_provider_model_bundle
    )
    schema = harness.instance.provider_model_bundle.configuration.provider
    default_model = DefaultModelEntity(
        model=_METERED_MODEL,
        model_type=ModelType.LLM,
        provider=DefaultModelProviderEntity(provider=_METERED_PROVIDER, label=schema.label),
    )
    monkeypatch.setattr(ProviderManager, "get_default_model", lambda *_args, **_kwargs: default_model)
    assert (
        LLMGenerator.generate_conversation_name(_METERED_TENANT, "hello", app_id=_METERED_APP, trace_scope=None)
        == "hello"
    )
    scopes = untraced_scopes()
    DefaultModelConversationNameGenerator(trace_scopes=scopes)(
        tenant_id=_METERED_TENANT, app_id=_METERED_APP, conversation_id="conv", query="hello", app_mode="chat"
    )
    context = SuggestedQuestionsContext(
        tenant_id=_METERED_TENANT,
        app_id=_METERED_APP,
        app_mode="chat",
        message_id="msg",
        conversation_id="conv",
        actor=MessageEndUser(end_user_id="user"),
        invoke_from="service-api",
        config={},
    )
    with SuggestedQuestionsGenerator(trace_scopes=scopes).prepare(
        context=context, instruction_prompt=None, model_config=None
    ) as generate:
        assert generate is not None
        generate(PreparedHistory(prompts=()))
    assert harness.billing.paths == ["/v1/hosted-credits/prepare", "/v1/hosted-credits/finish"] * 3
    assert len({payload["invocation_id"] for payload in harness.billing.prepares}) == 3
    assert [meta["app_id"] for meta in harness.billing.prepare_meta] == [_METERED_APP] * 3
    assert [meta["created_by"] for meta in harness.billing.finish_meta] == [
        "conversation_name",
        "conversation_name",
        "suggested_questions",
    ]


def test_metered_preflight_leaves_cached_exhaustion_to_prepare(
    metered_harness: _HostedMeteredHarness,
    metered_app_entity: AgentChatAppGenerateEntity,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    harness = metered_harness
    bundle = harness.instance.provider_model_bundle
    configuration = bundle.configuration
    configuration.using_provider_type = ProviderType.CUSTOM
    configuration.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "custom"})
    configuration.system_configuration.quota_configurations[0].is_valid = False
    metered_app_entity.app_config.model.model = _METERED_MODEL
    config = ModelConfigConverter.convert(metered_app_entity.app_config, provider_model_bundle=bundle)
    assert config.provider_model_bundle.configuration.using_provider_type == ProviderType.SYSTEM
    assert config.credentials["api_key"] == "hosted"
    catalog = ProviderConfigurations(tenant_id=_METERED_TENANT)
    catalog[_METERED_PROVIDER] = configuration
    monkeypatch.setattr(ProviderManager, "get_configurations", lambda *_args: catalog)
    credential_provider = DifyCredentialsProvider(
        run_context=DifyRunContext(
            tenant_id=_METERED_TENANT,
            app_id="app",
            user_id="user",
            user_from=UserFrom.ACCOUNT,
            invoke_from=InvokeFrom.DEBUGGER,
        ),
        provider_manager=harness.manager._provider_manager,
    )
    assert credential_provider.fetch(_METERED_PROVIDER, _METERED_MODEL)["api_key"] == "hosted"
    assert harness.billing.paths == []
