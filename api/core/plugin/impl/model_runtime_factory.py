from __future__ import annotations

from typing import TYPE_CHECKING

from core.db.session_factory import session_factory
from core.plugin.impl.model import PluginModelClient
from core.plugin.plugin_service import PluginService
from graphon.model_runtime.entities.model_entities import ModelType
from graphon.model_runtime.entities.provider_entities import ProviderEntity
from graphon.model_runtime.model_providers.base.ai_model import AIModel
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
from graphon.model_runtime.model_providers.base.moderation_model import ModerationModel
from graphon.model_runtime.model_providers.base.rerank_model import RerankModel
from graphon.model_runtime.model_providers.base.speech2text_model import Speech2TextModel
from graphon.model_runtime.model_providers.base.text_embedding_model import TextEmbeddingModel
from graphon.model_runtime.model_providers.base.tts_model import TTSModel
from graphon.model_runtime.model_providers.model_provider_factory import ModelProviderFactory
from graphon.model_runtime.protocols.runtime import ModelRuntime

if TYPE_CHECKING:
    from core.entities.provider_configuration import ProviderModelBundle
    from core.model_manager import LLMModerationPolicy, ModelManager
    from core.plugin.impl.model_runtime import PluginModelRuntime
    from core.provider_manager import ProviderManager

_MODEL_CLASS_BY_TYPE: dict[ModelType, type[AIModel]] = {
    ModelType.LLM: LargeLanguageModel,
    ModelType.TEXT_EMBEDDING: TextEmbeddingModel,
    ModelType.RERANK: RerankModel,
    ModelType.SPEECH2TEXT: Speech2TextModel,
    ModelType.MODERATION: ModerationModel,
    ModelType.TTS: TTSModel,
}


def bind_model_moderation_policy(
    bundle: ProviderModelBundle, policy: LLMModerationPolicy | None
) -> LLMModerationPolicy | None:
    """Delegate policy composition while keeping application dependencies out of model invocation.

    The composition root gates automatic moderation on the Cloud edition and its
    switch, then selects AI-credit LLMs. Other models retain the explicit policy.
    Binding never invokes a provider or reserves user credits.
    """
    from extensions.application_services.moderation import bind_hosted_llm_moderation

    return bind_hosted_llm_moderation(bundle, policy=policy)


def bind_native_model_moderation_policy(
    bundle: ProviderModelBundle, *, credential_id: str | None, policy: LLMModerationPolicy | None = None
) -> LLMModerationPolicy | None:
    """Select native moderation only after the exact custom credential has been chosen."""
    from extensions.application_services.moderation import bind_hosted_llm_moderation
    from models.provider import ProviderType

    if bundle.configuration.using_provider_type != ProviderType.CUSTOM:
        return policy
    return bind_hosted_llm_moderation(bundle, policy=policy, credential_id=credential_id)


def create_model_type_instance(
    *,
    runtime: ModelRuntime,
    provider_schema: ProviderEntity,
    model_type: ModelType,
) -> AIModel:
    """Build the graphon model wrapper explicitly against the request runtime."""
    model_class = _MODEL_CLASS_BY_TYPE.get(model_type)
    if model_class is None:
        raise ValueError(f"Unsupported model type: {model_type}")

    from core.plugin.impl.model_runtime import PluginModelRuntime

    if isinstance(runtime, PluginModelRuntime):
        runtime.bind_provider_schema(provider_schema)

    return model_class(provider_schema=provider_schema, model_runtime=runtime)


class PluginModelAssembly:
    """Compose request-scoped model views on top of a single plugin runtime."""

    tenant_id: str
    user_id: str | None
    _model_runtime: PluginModelRuntime | None
    _model_provider_factory: ModelProviderFactory | None
    _provider_manager: ProviderManager | None
    _model_manager: ModelManager | None

    def __init__(
        self, *, tenant_id: str, user_id: str | None = None, moderation: LLMModerationPolicy | None = None
    ) -> None:
        """Bind runtime identity and an optional LLM policy; reject cross-tenant policies before I/O.

        None permits automatic platform moderation during model construction.
        Every manager-created LLM inherits the explicit policy when supplied;
        raw runtime capabilities remain infrastructure.
        """
        if moderation is not None and moderation.tenant_id != tenant_id:
            raise ValueError("Moderation policy tenant does not match the model tenant.")
        self.tenant_id = tenant_id
        self.user_id = user_id
        self._model_runtime = None
        self._model_provider_factory = None
        self._provider_manager = None
        self._model_manager = None
        self._moderation = moderation

    @property
    def model_runtime(self) -> PluginModelRuntime:
        if self._model_runtime is None:
            self._model_runtime = create_plugin_model_runtime(tenant_id=self.tenant_id, user_id=self.user_id)
        return self._model_runtime

    @property
    def model_provider_factory(self) -> ModelProviderFactory:
        if self._model_provider_factory is None:
            self._model_provider_factory = ModelProviderFactory(runtime=self.model_runtime)
        return self._model_provider_factory

    def create_model_type_instance(
        self,
        *,
        provider: str,
        model_type: ModelType,
    ) -> AIModel:
        provider_schema = self.model_provider_factory.get_provider_schema(provider=provider)
        return create_model_type_instance(
            runtime=self.model_runtime,
            provider_schema=provider_schema,
            model_type=model_type,
        )

    @property
    def provider_manager(self) -> ProviderManager:
        if self._provider_manager is None:
            from core.provider_manager import ProviderManager

            self._provider_manager = ProviderManager(
                model_runtime=self.model_runtime,
                session_maker=session_factory.get_session_maker(),
            )
        return self._provider_manager

    @property
    def model_manager(self) -> ModelManager:
        if self._model_manager is None:
            from core.model_manager import ModelManager

            self._model_manager = ModelManager(provider_manager=self.provider_manager, moderation=self._moderation)
        return self._model_manager


def create_plugin_model_assembly(
    *, tenant_id: str, user_id: str | None = None, moderation: LLMModerationPolicy | None = None
) -> PluginModelAssembly:
    """Create a request-scoped runtime assembly with an optional tenant-matched LLM policy.

    All manager-created LLMs inherit the explicit policy in addition to enabled
    platform moderation. Tenant mismatches fail before runtime construction.
    """
    return PluginModelAssembly(tenant_id=tenant_id, user_id=user_id, moderation=moderation)


def create_plugin_model_runtime(*, tenant_id: str, user_id: str | None = None) -> PluginModelRuntime:
    """Create a plugin runtime with its client dependency fully composed."""
    from core.plugin.impl.model_runtime import PluginModelRuntime

    return PluginModelRuntime(
        tenant_id=tenant_id,
        user_id=user_id,
        client=PluginModelClient(),
        plugin_service=PluginService,
    )


def create_plugin_model_provider_factory(*, tenant_id: str, user_id: str | None = None) -> ModelProviderFactory:
    """Create a tenant-bound model provider factory for service flows."""
    return create_plugin_model_assembly(tenant_id=tenant_id, user_id=user_id).model_provider_factory


def create_plugin_provider_manager(*, tenant_id: str, user_id: str | None = None) -> ProviderManager:
    """Create a tenant-bound provider manager for service flows."""
    return create_plugin_model_assembly(tenant_id=tenant_id, user_id=user_id).provider_manager


def create_plugin_model_manager(
    *, tenant_id: str, user_id: str | None = None, moderation: LLMModerationPolicy | None = None
) -> ModelManager:
    """Create a tenant-bound manager whose LLM instances inherit the supplied policy.

    None permits automatic platform moderation; cross-tenant explicit
    policies fail before runtime I/O.
    """
    return create_plugin_model_assembly(tenant_id=tenant_id, user_id=user_id, moderation=moderation).model_manager
