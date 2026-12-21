from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from dify_agent.layers.dify_plugin import DifyModelModality

from core.app.entities.app_invoke_entities import DifyRunContext, ModelConfigWithCredentialsEntity
from core.app.llm.quota import HostedMeteredInvocationManager
from core.entities.model_entities import ModelStatus, ModelWithProviderEntity
from core.entities.provider_configuration import ProviderConfiguration, configuration_for_model
from core.errors.error import ProviderTokenNotInitError
from core.model_manager import ModelInstance, ModelManager
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from core.provider_manager import ProviderManager
from graphon.model_runtime.entities.model_entities import ModelFeature, ModelPropertyKey, ModelType
from graphon.nodes.llm.entities import ModelConfig
from graphon.nodes.llm.exc import LLMModeRequiredError, ModelNotExistError
from graphon.nodes.llm.protocols import CredentialsProvider


def _validate_model_status(
    configuration: ProviderConfiguration, provider_model: ModelWithProviderEntity, model_name: str
) -> None:
    """Surface catalog errors, deferring metered balance decisions to invocation admission."""
    if (
        provider_model.status != ModelStatus.QUOTA_EXCEEDED
        or HostedMeteredInvocationManager.metered_route(configuration, model_type=ModelType.LLM, model_name=model_name)
        is None
    ):
        provider_model.raise_for_status()


class DifyCredentialsProvider:
    """Resolves and returns LLM credentials for a given provider and model.

    Fetched credentials are stored in :attr:`credentials_cache` and reused for
    subsequent ``fetch`` calls for the same ``(provider_name, model_name)``.
    The matching validated provider model is cached alongside the credentials so
    follow-up workflow startup checks can reuse the earlier provider lookup
    instead of resolving the same model metadata a second time.

    Because of that cache, a single instance can return stale credentials after
    the tenant or provider configuration changes (e.g. API key rotation).

    Do **not** keep one instance for the lifetime of a process or across
    unrelated invocations. Create a new provider per request, workflow run, or
    other bounded scope where up-to-date credentials matter.
    """

    tenant_id: str
    provider_manager: ProviderManager
    credentials_cache: dict[tuple[str, str], dict[str, Any]]
    provider_model_cache: dict[tuple[str, str], ModelWithProviderEntity]

    def __init__(
        self,
        *,
        run_context: DifyRunContext,
        provider_manager: ProviderManager | None = None,
    ) -> None:
        self.tenant_id = run_context.tenant_id
        if provider_manager is None:
            provider_manager = create_plugin_provider_manager(
                tenant_id=run_context.tenant_id,
                user_id=run_context.user_id,
            )
        self.provider_manager = provider_manager
        self.credentials_cache = {}
        self.provider_model_cache = {}

    def get_cached_provider_model(self, provider_name: str, model_name: str) -> ModelWithProviderEntity | None:
        provider_model = self.provider_model_cache.get((provider_name, model_name))
        if provider_model is None:
            return None

        return provider_model.model_copy(deep=True)

    def fetch(self, provider_name: str, model_name: str) -> dict[str, Any]:
        """Cache credentials from the active model route, or propagate its status or credential error."""
        if (provider_name, model_name) in self.credentials_cache:
            return deepcopy(self.credentials_cache[(provider_name, model_name)])

        provider_configurations = self.provider_manager.get_configurations(self.tenant_id)

        provider_configuration = provider_configurations.get(provider_name)
        if not provider_configuration:
            raise ValueError(f"Provider {provider_name} does not exist.")

        provider_configuration = configuration_for_model(provider_configuration, ModelType.LLM, model_name)
        provider_model = provider_configuration.get_provider_model(model_type=ModelType.LLM, model=model_name)
        if provider_model is None:
            raise ModelNotExistError(f"Model {model_name} not exist.")
        _validate_model_status(provider_configuration, provider_model, model_name)

        credentials = provider_configuration.get_current_credentials(model_type=ModelType.LLM, model=model_name)
        if credentials is None:
            raise ProviderTokenNotInitError(f"Model {model_name} credentials is not initialized.")

        self.credentials_cache[(provider_name, model_name)] = deepcopy(credentials)
        self.provider_model_cache[(provider_name, model_name)] = provider_model.model_copy(deep=True)
        return credentials


class DifyModelFactory:
    tenant_id: str
    model_manager: ModelManager

    def __init__(
        self,
        *,
        run_context: DifyRunContext,
        model_manager: ModelManager | None = None,
    ) -> None:
        self.tenant_id = run_context.tenant_id
        if model_manager is None:
            model_manager = ModelManager(
                provider_manager=create_plugin_provider_manager(
                    tenant_id=run_context.tenant_id,
                    user_id=run_context.user_id,
                ),
                enable_credentials_cache=True,
            )
        self.model_manager = model_manager

    def init_model_instance(self, provider_name: str, model_name: str) -> ModelInstance:
        return self.model_manager.get_model_instance(
            tenant_id=self.tenant_id,
            provider=provider_name,
            model_type=ModelType.LLM,
            model=model_name,
        )


def build_dify_model_access(run_context: DifyRunContext) -> tuple[CredentialsProvider, DifyModelFactory]:
    """Create LLM access adapters that share the same tenant-bound manager graph."""
    provider_manager = create_plugin_provider_manager(
        tenant_id=run_context.tenant_id,
        user_id=run_context.user_id,
    )
    model_manager = ModelManager(provider_manager=provider_manager, enable_credentials_cache=True)

    return (
        DifyCredentialsProvider(run_context=run_context, provider_manager=provider_manager),
        DifyModelFactory(run_context=run_context, model_manager=model_manager),
    )


@dataclass(frozen=True)
class ModelRuntimeProfile:
    """Credential-bound input capabilities from one authoritative model schema."""

    context_window_tokens: int | None
    supported_modalities: list[DifyModelModality]


def resolve_model_runtime_profile(
    *,
    run_context: DifyRunContext,
    provider_name: str,
    model_name: str,
) -> ModelRuntimeProfile:
    """Resolve context size and input modalities with one schema lookup.

    Requires the current tenant/user context and a configured model. Missing or
    invalid context size becomes None; absent features become an empty list.
    Lookup errors propagate, and capabilities are never inferred from names.
    """
    model_instance = DifyModelFactory(run_context=run_context).init_model_instance(provider_name, model_name)
    schema = model_instance.get_model_schema()
    context_window = schema.model_properties.get(ModelPropertyKey.CONTEXT_SIZE)
    if isinstance(context_window, bool) or not isinstance(context_window, int) or context_window <= 0:
        context_window = None
    modalities: dict[ModelFeature, DifyModelModality] = {
        ModelFeature.VISION: "vision",
        ModelFeature.AUDIO: "audio",
        ModelFeature.VIDEO: "video",
        ModelFeature.DOCUMENT: "document",
    }
    return ModelRuntimeProfile(
        context_window_tokens=context_window,
        supported_modalities=[
            modality for feature, modality in modalities.items() if feature in (schema.features or [])
        ],
    )


def _normalize_completion_params(completion_params: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """
    Split node-level completion params into provider parameters and stop sequences.

    Workflow LLM-compatible nodes still consume runtime invocation settings from
    ``ModelInstance.parameters`` and ``ModelInstance.stop``. Keep the
    ``ModelInstance`` view and the returned config entity aligned here so callers
    do not need to duplicate normalization logic.
    """
    normalized_parameters = dict(completion_params)
    stop = normalized_parameters.pop("stop", [])
    if not isinstance(stop, list) or not all(isinstance(item, str) for item in stop):
        stop = []

    return normalized_parameters, stop


def fetch_model_config(
    *,
    node_data_model: ModelConfig,
    credentials_provider: CredentialsProvider,
    model_factory: DifyModelFactory,
) -> tuple[ModelInstance, ModelConfigWithCredentialsEntity]:
    if not node_data_model.provider or not node_data_model.name:
        raise ValueError("LLM provider and model are required.")

    if not node_data_model.mode:
        raise LLMModeRequiredError("LLM mode is required.")

    credentials = credentials_provider.fetch(node_data_model.provider, node_data_model.name)
    model_instance = model_factory.init_model_instance(node_data_model.provider, node_data_model.name)
    provider_model_bundle = model_instance.provider_model_bundle

    provider_model = None
    if isinstance(credentials_provider, DifyCredentialsProvider):
        provider_model = credentials_provider.get_cached_provider_model(
            provider_name=node_data_model.provider,
            model_name=node_data_model.name,
        )

    if provider_model is None:
        provider_model = provider_model_bundle.configuration.get_provider_model(
            model=node_data_model.name,
            model_type=ModelType.LLM,
        )
        if provider_model is None:
            raise ModelNotExistError(f"Model {node_data_model.name} does not exist.")
        _validate_model_status(provider_model_bundle.configuration, provider_model, node_data_model.name)

    model_schema = model_instance.model_type_instance.get_model_schema(node_data_model.name, credentials)
    if model_schema is None:
        raise ModelNotExistError(f"Model {node_data_model.name} schema does not exist.")

    parameters, stop = _normalize_completion_params(node_data_model.completion_params)
    model_instance.provider = node_data_model.provider
    model_instance.model_name = node_data_model.name
    model_instance.credentials = credentials
    model_instance.parameters = parameters
    model_instance.stop = tuple(stop)

    return model_instance, ModelConfigWithCredentialsEntity(
        provider=node_data_model.provider,
        model=node_data_model.name,
        model_schema=model_schema,
        mode=node_data_model.mode,
        credentials=credentials,
        parameters=parameters,
        stop=stop,
        provider_model_bundle=provider_model_bundle,
    )
