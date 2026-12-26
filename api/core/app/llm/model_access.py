from __future__ import annotations

import json
from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from dify_agent.layers.dify_plugin import DifyModelModality
from sqlalchemy import and_, or_, select

from core.app.entities.app_invoke_entities import DifyRunContext, ModelConfigWithCredentialsEntity, UserFrom
from core.db.session_factory import session_factory
from core.entities.model_entities import ModelWithProviderEntity
from core.entities.provider_configuration import configuration_for_model
from core.errors.error import ProviderTokenNotInitError
from core.helper import encrypter
from core.model_manager import ModelInstance, ModelManager
from core.plugin.impl.model_runtime_factory import create_plugin_provider_manager
from core.provider_manager import ProviderManager
from graphon.model_runtime.entities.model_entities import ModelFeature, ModelPropertyKey, ModelType
from graphon.nodes.llm.entities import ModelConfig
from graphon.nodes.llm.exc import LLMModeRequiredError, ModelNotExistError
from graphon.nodes.llm.protocols import CredentialsProvider
from models.credential_permission import CredentialPermission, CredentialType
from models.enums import PermissionEnum
from models.provider import ProviderCredential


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
    user_id: str
    user_from: UserFrom
    provider_manager: ProviderManager
    credential_overrides: dict[str, str]
    credentials_cache: dict[tuple[str, str], dict[str, Any]]
    provider_model_cache: dict[tuple[str, str], ModelWithProviderEntity]

    def __init__(
        self,
        *,
        run_context: DifyRunContext,
        provider_manager: ProviderManager | None = None,
        credential_overrides: dict[str, str] | None = None,
    ) -> None:
        self.tenant_id = run_context.tenant_id
        self.user_id = run_context.user_id
        self.user_from = run_context.user_from
        self.credential_overrides = credential_overrides or {}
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
        """Cache credentials from an override or active model route, or propagate its status or credential error."""
        # Check for per-run credential override for this provider (accept provider aliases)
        override_credential_id = None
        for provider_alias in ProviderManager._get_provider_names(provider_name):
            override_credential_id = self.credential_overrides.get(provider_alias)
            if override_credential_id:
                break
        if override_credential_id:
            cache_key_override = (f"__override__{provider_name}", override_credential_id)
            if cache_key_override in self.credentials_cache:
                return deepcopy(self.credentials_cache[cache_key_override])

            credentials = self._fetch_by_credential_id(
                credential_id=override_credential_id,
                provider_name=provider_name,
            )
            self.credentials_cache[cache_key_override] = deepcopy(credentials)
            return credentials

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
        provider_model.raise_for_status()

        credentials = provider_configuration.get_current_credentials(model_type=ModelType.LLM, model=model_name)
        if credentials is None:
            raise ProviderTokenNotInitError(f"Model {model_name} credentials is not initialized.")

        self.credentials_cache[(provider_name, model_name)] = deepcopy(credentials)
        self.provider_model_cache[(provider_name, model_name)] = provider_model.model_copy(deep=True)
        return credentials

    def _fetch_by_credential_id(
        self,
        credential_id: str,
        provider_name: str,
    ) -> dict[str, Any]:
        """Resolve and decrypt credentials from a specific ProviderCredential record.

        Security: The credential must belong to the same tenant and satisfy the
        caller's visibility policy (end users may only use team/ownerless rows).
        """
        actor_id = self.user_id if self.user_from == UserFrom.ACCOUNT else None
        if actor_id is not None:
            partial_member_ids = (
                select(CredentialPermission.credential_id)
                .where(
                    CredentialPermission.tenant_id == self.tenant_id,
                    CredentialPermission.credential_type == CredentialType.PROVIDER_CREDENTIAL,
                    CredentialPermission.account_id == actor_id,
                    CredentialPermission.has_permission.is_(True),
                )
                .correlate_except(CredentialPermission)
            )
            visibility_filter = or_(
                ProviderCredential.visibility == PermissionEnum.ALL_TEAM,
                ProviderCredential.user_id.is_(None),
                ProviderCredential.user_id == actor_id,
                and_(
                    ProviderCredential.visibility == PermissionEnum.PARTIAL_TEAM,
                    ProviderCredential.id.in_(partial_member_ids),
                ),
            )
        else:
            visibility_filter = or_(
                ProviderCredential.visibility == PermissionEnum.ALL_TEAM,
                ProviderCredential.user_id.is_(None),
            )

        with session_factory.create_session() as session:
            stmt = select(ProviderCredential).where(
                ProviderCredential.id == credential_id,
                ProviderCredential.tenant_id == self.tenant_id,
                visibility_filter,
            )
            credential_record = session.scalar(stmt)

        if credential_record is None:
            raise ProviderTokenNotInitError(
                f"Credential '{credential_id}' not found or does not belong to this workspace."
            )

        if credential_record.provider_name not in ProviderManager._get_provider_names(provider_name):
            raise ValueError(
                f"Credential '{credential_id}' belongs to provider '{credential_record.provider_name}', "
                f"but was requested for provider '{provider_name}'."
            )

        # Decrypt the encrypted_config JSON blob
        try:
            credentials: dict[str, Any] = json.loads(credential_record.encrypted_config)
        except (json.JSONDecodeError, TypeError) as e:
            raise ProviderTokenNotInitError(f"Failed to parse credentials for credential '{credential_id}': {e}") from e

        # Decrypt secret fields using tenant RSA key; leave non-encrypted values (e.g. plain URLs) as-is.
        for key, value in credentials.items():
            if isinstance(value, str) and value:
                with suppress(Exception):
                    credentials[key] = encrypter.decrypt_token(tenant_id=self.tenant_id, token=value)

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


def build_dify_model_access(
    run_context: DifyRunContext,
    *,
    credential_overrides: dict[str, str] | None = None,
) -> tuple[CredentialsProvider, DifyModelFactory]:
    """Create LLM access adapters that share the same tenant-bound manager graph."""
    provider_manager = create_plugin_provider_manager(
        tenant_id=run_context.tenant_id,
        user_id=run_context.user_id,
    )
    model_manager = ModelManager(provider_manager=provider_manager, enable_credentials_cache=True)

    return (
        DifyCredentialsProvider(
            run_context=run_context,
            provider_manager=provider_manager,
            credential_overrides=credential_overrides,
        ),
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
        provider_model.raise_for_status()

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
