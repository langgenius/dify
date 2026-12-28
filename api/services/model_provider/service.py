import logging
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from services.credentials.query import CredentialQuery

if TYPE_CHECKING:
    from models.account import Account

from configs import dify_config
from core.db.session_factory import session_factory
from core.entities.model_entities import DefaultModelSetting, ModelWithProviderEntity, ProviderModelWithStatusEntity
from core.entities.provider_configuration import configuration_for_model
from core.entities.provider_entities import CredentialConfiguration
from core.helper.position_helper import is_filtered
from core.plugin.entities.plugin import PluginInstallationSource
from core.plugin.entities.plugin_daemon import PluginModelProviderBinding
from core.plugin.impl.model_runtime_factory import create_plugin_model_provider_factory, create_plugin_provider_manager
from core.plugin.plugin_service import PluginService
from core.provider_manager import ProviderManager
from enums import DeploymentEdition
from enums.provider import ProviderQuotaType
from extensions import ext_hosting_provider
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import ModelType, ParameterRule
from models.provider import (
    Provider,
    ProviderCredential,
    ProviderModel,
    ProviderModelCredential,
    ProviderType,
    TenantDefaultModel,
    TenantPreferredModelProvider,
)
from models.provider_ids import ModelProviderID
from services.entities.model_provider_entities import (
    CustomConfigurationResponse,
    CustomConfigurationStatus,
    DefaultModelResponse,
    ModelProviderCustomConfigurationSummaryResponse,
    ModelProviderPluginSummaryResponse,
    ModelProviderSummaryResponse,
    ModelProviderSystemConfigurationSummaryResponse,
    ModelWithProviderEntityResponse,
    ProviderResponse,
    ProviderWithModelsResponse,
    SimpleProviderEntityResponse,
    SystemConfigurationResponse,
)
from services.errors.app_model_config import ProviderNotFoundError
from services.feature_service import ProviderCatalogBilling

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class _ProviderSummaryState:
    has_free_quota: bool = False
    has_custom_provider: bool = False
    available_credentials: list[CredentialConfiguration] = field(default_factory=list)
    has_custom_models: bool = False
    current_credential_id: str | None = None
    current_credential_name: str | None = None
    current_credential_usable: bool = False
    preferred_provider_type: ProviderType | None = None


class ModelProviderService:
    """
    Model Provider Service
    """

    def __init__(self, provider_manager: ProviderManager | None = None) -> None:
        self._provider_manager = provider_manager

    def _get_provider_manager(self, tenant_id: str) -> ProviderManager:
        if self._provider_manager is not None:
            return self._provider_manager
        return create_plugin_provider_manager(tenant_id=tenant_id)

    def get_default_model_selection(
        self, tenant_id: str, model_type: ModelType, *, session: Session
    ) -> tuple[str, str] | None:
        """Resolve a workspace default without creating or committing a default-model record."""
        return self._get_saved_default_model_selection(tenant_id, model_type, session=session) or (
            self._discover_default_model_selection(tenant_id, model_type)
        )

    def resolve_default_model_selection(
        self, tenant_id: str, model_type: ModelType, *, session_factory: sessionmaker[Session]
    ) -> tuple[str, str] | None:
        """Read the saved choice in a short session, then discover a model if no choice is saved."""
        with session_factory() as session:
            saved_model = self._get_saved_default_model_selection(tenant_id, model_type, session=session)
        return saved_model or self._discover_default_model_selection(tenant_id, model_type)

    @staticmethod
    def _get_saved_default_model_selection(
        tenant_id: str, model_type: ModelType, *, session: Session
    ) -> tuple[str, str] | None:
        """Return the saved provider and model names, or None when there is no selection."""
        saved_model = session.execute(
            select(TenantDefaultModel.provider_name, TenantDefaultModel.model_name).where(
                TenantDefaultModel.tenant_id == tenant_id,
                TenantDefaultModel.model_type == model_type,
            )
        ).one_or_none()
        return (saved_model.provider_name, saved_model.model_name) if saved_model is not None else None

    def _discover_default_model_selection(self, tenant_id: str, model_type: ModelType) -> tuple[str, str] | None:
        """Return the first active provider model, or None if discovery fails or finds none."""
        try:
            configurations = self._get_provider_manager(tenant_id).get_configurations(tenant_id)
            available_models = configurations.get_models(model_type=model_type, only_active=True)
        except Exception:
            logger.warning("Could not resolve available default model, tenant_id: %s", tenant_id, exc_info=True)
            return None
        if not available_models:
            return None

        first_model = available_models[0]
        return first_model.provider.provider, first_model.model

    def _get_provider_configuration(self, tenant_id: str, provider: str):
        """
        Get provider configuration or raise exception if not found.

        Args:
            tenant_id: Workspace identifier
            provider: Provider name

        Returns:
            Provider configuration instance

        Raises:
            ProviderNotFoundError: If provider doesn't exist
        """
        # Get all provider configurations of the current workspace
        provider_configurations = self._get_provider_manager(tenant_id).get_configurations(tenant_id)
        provider_configuration = provider_configurations.get(provider)

        if not provider_configuration:
            raise ProviderNotFoundError(f"Provider {provider} does not exist.")

        return provider_configuration

    def get_provider_list(self, tenant_id: str, model_type: str | None = None) -> list[ProviderResponse]:
        """
        get provider list.

        :param tenant_id: workspace id
        :param model_type: model type
        :return:
        """
        # Get all provider configurations of the current workspace
        provider_configurations = self._get_provider_manager(tenant_id).get_configurations(tenant_id)

        provider_responses = []
        for provider_configuration in provider_configurations.values():
            if model_type:
                model_type_entity = ModelType(model_type)
                if model_type_entity not in provider_configuration.provider.supported_model_types:
                    continue

            provider_config = provider_configuration.custom_configuration.provider
            models = provider_configuration.custom_configuration.models
            can_added_models = provider_configuration.custom_configuration.can_added_models

            # IMPORTANT: Never expose decrypted credentials in the provider list API.
            # Sanitize custom model configurations by dropping the credentials payload.
            sanitized_model_config = []
            if models:
                from core.entities.provider_entities import CustomModelConfiguration  # local import to avoid cycles

                for model in models:
                    sanitized_model_config.append(
                        CustomModelConfiguration(
                            model=model.model,
                            model_type=model.model_type,
                            credentials=None,  # strip secrets from list view
                            current_credential_id=model.current_credential_id,
                            current_credential_name=model.current_credential_name,
                            available_model_credentials=model.available_model_credentials,
                            unadded_to_model_list=model.unadded_to_model_list,
                        )
                    )

            provider_response = ProviderResponse(
                tenant_id=tenant_id,
                provider=provider_configuration.provider.provider,
                label=provider_configuration.provider.label,
                description=provider_configuration.provider.description,
                icon_small=provider_configuration.provider.icon_small,
                icon_small_dark=provider_configuration.provider.icon_small_dark,
                background=provider_configuration.provider.background,
                help=provider_configuration.provider.help,
                supported_model_types=provider_configuration.provider.supported_model_types,
                configurate_methods=provider_configuration.provider.configurate_methods,
                provider_credential_schema=provider_configuration.provider.provider_credential_schema,
                model_credential_schema=provider_configuration.provider.model_credential_schema,
                preferred_provider_type=provider_configuration.preferred_provider_type,
                custom_configuration=CustomConfigurationResponse(
                    status=CustomConfigurationStatus.ACTIVE
                    if provider_configuration.is_custom_configuration_available()
                    else CustomConfigurationStatus.NO_CONFIGURE,
                    current_credential_id=getattr(provider_config, "current_credential_id", None),
                    current_credential_name=getattr(provider_config, "current_credential_name", None),
                    available_credentials=getattr(provider_config, "available_credentials", []),
                    custom_models=sanitized_model_config,
                    can_added_models=can_added_models,
                ),
                system_configuration=SystemConfigurationResponse(
                    enabled=provider_configuration.system_configuration.enabled,
                    current_quota_type=provider_configuration.system_configuration.current_quota_type,
                    quota_configurations=provider_configuration.system_configuration.quota_configurations,
                ),
            )

            provider_responses.append(provider_response)

        return provider_responses

    def get_provider(self, tenant_id: str, provider: str) -> ProviderResponse:
        """One provider as `get_provider_list` lists it; raises ProviderNotFoundError."""
        name = self._get_provider_configuration(tenant_id, provider).provider.provider
        return next(response for response in self.get_provider_list(tenant_id) if response.provider == name)

    @staticmethod
    def _load_provider_summary_states(tenant_id: str) -> dict[str, _ProviderSummaryState]:
        """Load workspace configuration metadata, including free quota row presence, without reading secrets."""
        with session_factory.create_session() as session:
            provider_rows = session.execute(
                select(
                    Provider.provider_name,
                    Provider.provider_type,
                    Provider.credential_id,
                    ProviderCredential.provider_name.label("credential_provider_name"),
                    ProviderCredential.credential_name,
                )
                .outerjoin(
                    ProviderCredential,
                    and_(
                        ProviderCredential.id == Provider.credential_id,
                        ProviderCredential.tenant_id == tenant_id,
                    ),
                )
                .where(
                    Provider.tenant_id == tenant_id,
                    Provider.is_valid.is_(True),
                    or_(
                        Provider.provider_type == ProviderType.CUSTOM,
                        and_(
                            Provider.provider_type == ProviderType.SYSTEM, Provider.quota_type == ProviderQuotaType.FREE
                        ),
                    ),
                )
            ).all()
            credential_rows = session.execute(
                select(
                    ProviderCredential.id,
                    ProviderCredential.provider_name,
                    ProviderCredential.credential_name,
                )
                .where(ProviderCredential.tenant_id == tenant_id)
                .order_by(
                    ProviderCredential.created_at.desc(),
                    ProviderCredential.id.desc(),
                )
            ).all()
            custom_model_rows = session.execute(
                select(ProviderModel.provider_name.label("provider_name"))
                .where(
                    ProviderModel.tenant_id == tenant_id,
                    ProviderModel.is_valid.is_(True),
                )
                .union(
                    select(ProviderModelCredential.provider_name.label("provider_name")).where(
                        ProviderModelCredential.tenant_id == tenant_id
                    )
                )
            ).all()
            preferred_provider_rows = session.execute(
                select(
                    TenantPreferredModelProvider.provider_name,
                    TenantPreferredModelProvider.preferred_provider_type,
                ).where(TenantPreferredModelProvider.tenant_id == tenant_id)
            ).all()

        states: defaultdict[str, _ProviderSummaryState] = defaultdict(_ProviderSummaryState)
        for credential in credential_rows:
            provider_name = str(ModelProviderID(credential.provider_name))
            states[provider_name].available_credentials.append(
                CredentialConfiguration(
                    credential_id=credential.id,
                    credential_name=credential.credential_name,
                )
            )

        for provider in provider_rows:
            provider_name = str(ModelProviderID(provider.provider_name))
            state = states[provider_name]
            if provider.provider_type == ProviderType.SYSTEM:
                state.has_free_quota = True
            elif not state.has_custom_provider or provider.provider_name == provider_name:
                state.has_custom_provider = True
                state.current_credential_id = provider.credential_id
                if (
                    provider.credential_provider_name is not None
                    and str(ModelProviderID(provider.credential_provider_name)) == provider_name
                ):
                    state.current_credential_name = provider.credential_name
                    state.current_credential_usable = True
                else:
                    state.current_credential_name = None
                    state.current_credential_usable = False

        for model in custom_model_rows:
            states[str(ModelProviderID(model.provider_name))].has_custom_models = True

        preferred_provider_priorities: dict[str, bool] = {}
        for preferred_provider in preferred_provider_rows:
            provider_name = str(ModelProviderID(preferred_provider.provider_name))
            is_canonical_row = preferred_provider.provider_name == provider_name
            if provider_name in preferred_provider_priorities and not is_canonical_row:
                continue
            preferred_provider_priorities[provider_name] = is_canonical_row
            states[provider_name].preferred_provider_type = preferred_provider.preferred_provider_type

        return dict(states)

    @staticmethod
    def _select_binding(
        current_binding: PluginModelProviderBinding | None,
        candidate_binding: PluginModelProviderBinding,
    ) -> PluginModelProviderBinding:
        """Prefer a remote-debug runtime when one shadows an installed plugin."""
        if current_binding is None:
            return candidate_binding
        if (
            candidate_binding.source == PluginInstallationSource.Remote
            and current_binding.source != PluginInstallationSource.Remote
        ):
            return candidate_binding
        return current_binding

    @staticmethod
    def _get_preferred_provider_type(
        state: _ProviderSummaryState,
        *,
        custom_present: bool,
        system_enabled: bool,
    ) -> ProviderType:
        if state.preferred_provider_type is not None:
            return state.preferred_provider_type
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD and system_enabled:
            return ProviderType.SYSTEM
        if custom_present:
            return ProviderType.CUSTOM
        if system_enabled:
            return ProviderType.SYSTEM
        return ProviderType.CUSTOM

    def get_provider_summary_list(
        self, tenant_id: str
    ) -> tuple[list[ModelProviderSummaryResponse], dict[str, ModelProviderPluginSummaryResponse]]:
        """List workspace providers without reading credit balances or decrypting credentials.

        A provider is configured if the workspace has custom configuration or is eligible for
        hosting. If Billing is unavailable, report only workspace-owned configuration.
        """
        # Read bindings first: remote-debug identity changes invalidate provider metadata
        # before the provider cache is consulted.
        bindings = PluginService.list_model_provider_bindings(tenant_id)
        provider_entities = PluginService.fetch_plugin_model_providers(tenant_id=tenant_id)
        states = self._load_provider_summary_states(tenant_id)

        bindings_by_provider: dict[str, PluginModelProviderBinding] = {}
        for binding in bindings:
            provider_name = (
                str(ModelProviderID(binding.provider))
                if binding.provider.count("/") == 2
                else str(ModelProviderID(f"{binding.plugin_id}/{binding.provider}"))
            )
            bindings_by_provider[provider_name] = self._select_binding(
                bindings_by_provider.get(provider_name),
                binding,
            )

        billing = ProviderCatalogBilling(tenant_id)
        provider_summaries: list[ModelProviderSummaryResponse] = []
        emitted_provider_names: set[str] = set()
        for provider_entity in provider_entities:
            if is_filtered(
                include_set=dify_config.POSITION_PROVIDER_INCLUDES_SET,
                exclude_set=dify_config.POSITION_PROVIDER_EXCLUDES_SET,
                data=provider_entity,
                name_func=lambda provider: provider.provider,
            ):
                continue

            provider_id = ModelProviderID(provider_entity.provider)
            provider_name = str(provider_id)
            if provider_name in emitted_provider_names:
                continue
            emitted_provider_names.add(provider_name)

            state = states.get(provider_name, _ProviderSummaryState())
            custom_configured = (
                state.has_custom_provider and bool(state.available_credentials)
            ) or state.has_custom_models
            custom_present = state.has_custom_provider or state.has_custom_models
            provider_binding = bindings_by_provider.get(provider_name)
            hosting = ext_hosting_provider.hosting_configuration.provider_map.get(provider_name)
            system_enabled = bool(
                provider_binding
                and provider_binding.source == PluginInstallationSource.Marketplace
                and provider_binding.verified
                and hosting
                and hosting.enabled
                and hosting.quotas
                and hosting.select_quota_type(billing.pool_type, has_free_quota=state.has_free_quota) is not None
            )
            preferred_provider_type = self._get_preferred_provider_type(
                state,
                custom_present=custom_present,
                system_enabled=system_enabled,
            )

            provider_summaries.append(
                ModelProviderSummaryResponse(
                    tenant_id=tenant_id,
                    provider=provider_name,
                    plugin_id=provider_id.plugin_id,
                    label=provider_entity.label,
                    description=provider_entity.description,
                    icon_small=provider_entity.icon_small,
                    icon_small_dark=provider_entity.icon_small_dark,
                    supported_model_types=provider_entity.supported_model_types,
                    configurate_methods=provider_entity.configurate_methods,
                    preferred_provider_type=preferred_provider_type,
                    is_configured=custom_configured or system_enabled,
                    custom_configuration=ModelProviderCustomConfigurationSummaryResponse(
                        status=CustomConfigurationStatus.ACTIVE
                        if custom_configured
                        else CustomConfigurationStatus.NO_CONFIGURE,
                        has_custom_models=state.has_custom_models,
                        available_credentials=state.available_credentials,
                        current_credential_id=state.current_credential_id,
                        current_credential_name=state.current_credential_name,
                        current_credential_usable=state.current_credential_usable,
                    ),
                    system_configuration=ModelProviderSystemConfigurationSummaryResponse(
                        enabled=system_enabled,
                    ),
                )
            )

        plugin_bindings: dict[str, PluginModelProviderBinding] = {}
        for binding in bindings_by_provider.values():
            plugin_bindings[binding.plugin_id] = self._select_binding(
                plugin_bindings.get(binding.plugin_id),
                binding,
            )

        plugin_summaries = {
            plugin_id: ModelProviderPluginSummaryResponse(
                installation_id=binding.installation_id,
                plugin_id=binding.plugin_id,
                plugin_unique_identifier=binding.plugin_unique_identifier,
                runtime_type=binding.runtime_type,
                source=binding.source,
                version=binding.version,
            )
            for plugin_id, binding in plugin_bindings.items()
        }
        return provider_summaries, plugin_summaries

    def list_models(
        self, tenant_id: str, *, provider: str | None = None, model_type: ModelType | None = None
    ) -> list[ModelWithProviderEntity]:
        """Models of every provider in the workspace, optionally narrowed to one provider or model type."""
        provider_configurations = self._get_provider_manager(tenant_id).get_configurations(tenant_id)
        return provider_configurations.get_models(provider=provider, model_type=model_type)

    def get_models_by_provider(self, tenant_id: str, provider: str) -> list[ModelWithProviderEntityResponse]:
        """
        get provider models.
        For the model provider page,
        only supports passing in a single provider to query the list of supported models.

        :param tenant_id: workspace id
        :param provider: provider name
        :return:
        """
        # Get all provider configurations of the current workspace
        provider_configurations = self._get_provider_manager(tenant_id).get_configurations(tenant_id)

        # Get provider available models
        return [
            ModelWithProviderEntityResponse(tenant_id=tenant_id, model=model)
            for model in provider_configurations.get_models(provider=provider)
        ]

    def get_provider_available_credentials(
        self, tenant_id: str, provider: str, user: "Account | None" = None, *, credential_query: CredentialQuery
    ) -> list[CredentialConfiguration]:
        return [
            CredentialConfiguration(credential_id=record.id, credential_name=record.name)
            for record in credential_query.list_models(
                workspace_id=tenant_id, provider=provider, actor_id=user.id if user else None
            )
        ]

    def get_provider_model_available_credentials(
        self,
        tenant_id: str,
        provider: str,
        model_type: str,
        model: str,
    ):
        return self._get_provider_manager(tenant_id).get_provider_model_available_credentials(
            tenant_id=tenant_id,
            provider_name=provider,
            model_type=model_type,
            model_name=model,
        )

    def get_provider_credential(
        self, tenant_id: str, provider: str, credential_id: str | None = None
    ) -> dict[str, Any] | None:
        """
        get provider credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param credential_id: credential id, if not provided, return current used credentials
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        return provider_configuration.get_provider_credential(credential_id=credential_id)

    def validate_provider_credentials(self, tenant_id: str, provider: str, credentials: dict[str, Any]):
        """
        validate provider credentials before saving.

        :param tenant_id: workspace id
        :param provider: provider name
        :param credentials: provider credentials dict
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.validate_provider_credentials(credentials)

    def create_provider_credential(
        self, tenant_id: str, provider: str, credentials: dict[str, Any], credential_name: str | None
    ) -> str:
        """
        Create and save new provider credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param credentials: provider credentials dict
        :param credential_name: credential name
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        return provider_configuration.create_provider_credential(credentials, credential_name)

    def update_provider_credential(
        self,
        tenant_id: str,
        provider: str,
        credentials: dict[str, Any],
        credential_id: str,
        credential_name: str | None,
    ) -> None:
        """
        update a saved provider credential (by credential_id).

        :param tenant_id: workspace id
        :param provider: provider name
        :param credentials: provider credentials dict
        :param credential_id: credential id
        :param credential_name: credential name
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.update_provider_credential(
            credential_id=credential_id,
            credentials=credentials,
            credential_name=credential_name,
        )

    def remove_provider_credential(self, tenant_id: str, provider: str, credential_id: str):
        """
        remove a saved provider credential (by credential_id).
        :param tenant_id: workspace id
        :param provider: provider name
        :param credential_id: credential id
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.delete_provider_credential(credential_id=credential_id)

    def switch_active_provider_credential(
        self,
        tenant_id: str,
        provider: str,
        credential_id: str,
        *,
        initialize_if_missing: bool = False,
    ):
        """Select a saved credential for the workspace provider.

        The Enterprise activation endpoint can initialize a custom provider
        for a credential that assignment has already saved.
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        if initialize_if_missing:
            provider_configuration.switch_active_provider_credential(
                credential_id=credential_id, initialize_if_missing=True
            )
        else:
            provider_configuration.switch_active_provider_credential(credential_id=credential_id)

    def get_model_credential(
        self, tenant_id: str, provider: str, model_type: str, model: str, credential_id: str | None
    ) -> dict[str, Any] | None:
        """
        Retrieve model-specific credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model_type: model type
        :param model: model name
        :param credential_id: Optional credential ID, uses current if not provided
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        return provider_configuration.get_custom_model_credential(
            model_type=ModelType(model_type), model=model, credential_id=credential_id
        )

    def validate_model_credentials(
        self, tenant_id: str, provider: str, model_type: str, model: str, credentials: dict[str, Any]
    ):
        """
        validate model credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model_type: model type
        :param model: model name
        :param credentials: model credentials dict
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.validate_custom_model_credentials(
            model_type=ModelType(model_type), model=model, credentials=credentials
        )

    def create_model_credential(
        self,
        tenant_id: str,
        provider: str,
        model_type: str,
        model: str,
        credentials: dict[str, Any],
        credential_name: str | None,
    ) -> str:
        """
        create and save model credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model_type: model type
        :param model: model name
        :param credentials: model credentials dict
        :param credential_name: credential name
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        return provider_configuration.create_custom_model_credential(
            model_type=ModelType(model_type),
            model=model,
            credentials=credentials,
            credential_name=credential_name,
        )

    def update_model_credential(
        self,
        tenant_id: str,
        provider: str,
        model_type: str,
        model: str,
        credentials: dict[str, Any],
        credential_id: str,
        credential_name: str | None,
    ) -> None:
        """
        update model credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model_type: model type
        :param model: model name
        :param credentials: model credentials dict
        :param credential_id: credential id
        :param credential_name: credential name
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.update_custom_model_credential(
            model_type=ModelType(model_type),
            model=model,
            credentials=credentials,
            credential_id=credential_id,
            credential_name=credential_name,
        )

    def remove_model_credential(self, tenant_id: str, provider: str, model_type: str, model: str, credential_id: str):
        """
        remove model credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model_type: model type
        :param model: model name
        :param credential_id: credential id
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.delete_custom_model_credential(
            model_type=ModelType(model_type), model=model, credential_id=credential_id
        )

    def switch_active_custom_model_credential(
        self,
        tenant_id: str,
        provider: str,
        model_type: str,
        model: str,
        credential_id: str,
        *,
        initialize_if_missing: bool = False,
    ):
        """
        switch model credentials.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model_type: model type
        :param model: model name
        :param credential_id: credential id
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        if initialize_if_missing:
            provider_configuration.switch_custom_model_credential(
                model_type=ModelType(model_type), model=model, credential_id=credential_id, initialize_if_missing=True
            )
            return
        provider_configuration.switch_custom_model_credential(
            model_type=ModelType(model_type), model=model, credential_id=credential_id
        )

    def add_model_credential_to_model_list(
        self, tenant_id: str, provider: str, model_type: str, model: str, credential_id: str
    ):
        """
        add model credentials to model list.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model_type: model type
        :param model: model name
        :param credential_id: credential id
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.add_model_credential_to_model(
            model_type=ModelType(model_type), model=model, credential_id=credential_id
        )

    def remove_model(self, tenant_id: str, provider: str, model_type: str, model: str):
        """
        Remove a custom model from the provider's model list, deleting its saved
        model-scoped credentials and custom-model load-balancing configs.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model_type: model type
        :param model: model name
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.delete_custom_model(model_type=ModelType(model_type), model=model)

    def get_models_by_model_type(self, tenant_id: str, model_type: str) -> list[ProviderWithModelsResponse]:
        """
        get models by model type.

        :param tenant_id: workspace id
        :param model_type: model type
        :return:
        """
        # Get all provider configurations of the current workspace
        provider_configurations = self._get_provider_manager(tenant_id).get_configurations(tenant_id)

        # Get provider available models
        models = provider_configurations.get_models(model_type=ModelType(model_type), only_active=True)

        # Group models by provider
        provider_models: dict[str, list[ModelWithProviderEntity]] = {}
        for model in models:
            if model.provider.provider not in provider_models:
                provider_models[model.provider.provider] = []

            if model.deprecated:
                continue

            provider_models[model.provider.provider].append(model)

        # convert to ProviderWithModelsResponse list
        providers_with_models: list[ProviderWithModelsResponse] = []
        for provider, models in provider_models.items():
            if not models:
                continue

            first_model = models[0]

            providers_with_models.append(
                ProviderWithModelsResponse(
                    tenant_id=tenant_id,
                    provider=provider,
                    label=first_model.provider.label,
                    icon_small=first_model.provider.icon_small,
                    icon_small_dark=first_model.provider.icon_small_dark,
                    status=CustomConfigurationStatus.ACTIVE,
                    models=[
                        ProviderModelWithStatusEntity(
                            model=model.model,
                            label=model.label,
                            model_type=model.model_type,
                            features=model.features,
                            fetch_from=model.fetch_from,
                            model_properties=model.model_properties,
                            status=model.status,
                            load_balancing_enabled=model.load_balancing_enabled,
                        )
                        for model in models
                    ],
                )
            )

        return providers_with_models

    def get_model_parameter_rules(self, tenant_id: str, provider: str, model: str) -> list[ParameterRule]:
        """
        Get LLM parameter rules using credentials from the same route as inference.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model: model name
        :return:
        """
        provider_configuration = configuration_for_model(
            self._get_provider_configuration(tenant_id, provider), ModelType.LLM, model
        )

        # fetch credentials
        credentials = provider_configuration.get_current_credentials(model_type=ModelType.LLM, model=model)

        if not credentials:
            return []

        model_schema = provider_configuration.get_model_schema(
            model_type=ModelType.LLM, model=model, credentials=credentials
        )

        return model_schema.parameter_rules if model_schema else []

    def get_default_model_of_model_type(self, tenant_id: str, model_type: str) -> DefaultModelResponse | None:
        """
        Get the default model, preserving saved configuration when provider resolution fails.

        :param tenant_id: workspace id
        :param model_type: model type
        :return:
        """
        model_type_enum = ModelType(model_type)

        try:
            result = self._get_provider_manager(tenant_id).get_default_model(
                tenant_id=tenant_id, model_type=model_type_enum
            )
            return (
                DefaultModelResponse(
                    model=result.model,
                    model_type=result.model_type,
                    provider=SimpleProviderEntityResponse(
                        tenant_id=tenant_id,
                        provider=result.provider.provider,
                        label=result.provider.label,
                        icon_small=result.provider.icon_small,
                        supported_model_types=result.provider.supported_model_types,
                    ),
                )
                if result
                else None
            )
        except Exception as e:
            logger.debug("get_default_model_of_model_type error: %s", e)

        # Provider metadata is optional for displaying the saved configuration.
        with session_factory.create_session() as session:
            saved_model = session.execute(
                select(TenantDefaultModel.model_name, TenantDefaultModel.provider_name).where(
                    TenantDefaultModel.tenant_id == tenant_id,
                    TenantDefaultModel.model_type == model_type_enum,
                )
            ).one_or_none()

        if saved_model is None:
            return None

        return DefaultModelResponse(
            model=saved_model.model_name,
            model_type=model_type_enum,
            provider=SimpleProviderEntityResponse(
                tenant_id=tenant_id,
                provider=saved_model.provider_name,
                label=I18nObject(en_US=saved_model.provider_name, zh_Hans=saved_model.provider_name),
                supported_model_types=[],
            ),
        )

    def initialize_default_llm(self, tenant_id: str) -> None:
        """Save the first active LLM during onboarding without replacing a configured default."""
        saved_default = select(TenantDefaultModel.id).where(
            TenantDefaultModel.tenant_id == tenant_id,
            TenantDefaultModel.model_type == ModelType.LLM,
        )
        with session_factory.create_session() as session:
            if session.scalar(saved_default) is not None:
                return

        configurations = self._get_provider_manager(tenant_id).get_configurations(tenant_id)
        available_models = configurations.get_models(model_type=ModelType.LLM, only_active=True)
        if not available_models:
            logger.info("No active LLM available for default model initialization, tenant_id: %s", tenant_id)
            return

        model = available_models[0]
        try:
            with session_factory.create_session() as session, session.begin():
                if session.scalar(saved_default) is not None:
                    return
                session.add(
                    TenantDefaultModel(
                        tenant_id=tenant_id,
                        model_type=ModelType.LLM,
                        provider_name=model.provider.provider,
                        model_name=model.model,
                    )
                )
        except IntegrityError:
            # A concurrent initializer or user selection may have saved the default first.
            with session_factory.create_session() as session:
                if session.scalar(saved_default) is None:
                    raise
            return

        logger.info(
            "Initialized default LLM for tenant %s: provider=%s model=%s",
            tenant_id,
            model.provider.provider,
            model.model,
        )

    def update_default_model_of_model_type(self, tenant_id: str, model_type: str, provider: str, model: str):
        """
        update default model of model type.

        :param tenant_id: workspace id
        :param model_type: model type
        :param provider: provider name
        :param model: model name
        :return:
        """
        model_type_enum = ModelType(model_type)
        self._get_provider_manager(tenant_id).update_default_model_record(
            tenant_id=tenant_id, model_type=model_type_enum, provider=provider, model=model
        )

    def update_default_models(self, tenant_id: str, model_settings: Sequence[DefaultModelSetting]) -> None:
        """Replace all configured default models for the workspace."""
        self._get_provider_manager(tenant_id).replace_default_model_records(
            tenant_id=tenant_id, model_settings=model_settings
        )

    def get_model_provider_icon(
        self, tenant_id: str, provider: str, icon_type: str, lang: str
    ) -> tuple[bytes | None, str | None]:
        """
        get model provider icon.

        :param tenant_id: workspace id
        :param provider: provider name
        :param icon_type: icon type (icon_small or icon_small_dark)
        :param lang: language (zh_Hans or en_US)
        :return:
        """
        model_provider_factory = create_plugin_model_provider_factory(tenant_id=tenant_id)
        byte_data, mime_type = model_provider_factory.get_provider_icon(provider, icon_type, lang)

        return byte_data, mime_type

    def switch_preferred_provider(self, tenant_id: str, provider: str, preferred_provider_type: str):
        """
        switch preferred provider.

        :param tenant_id: workspace id
        :param provider: provider name
        :param preferred_provider_type: preferred provider type
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)

        # Convert preferred_provider_type to ProviderType
        preferred_provider_type_enum = ProviderType.value_of(preferred_provider_type)

        # Switch preferred provider type
        provider_configuration.switch_preferred_provider_type(preferred_provider_type_enum)

    def enable_model(self, tenant_id: str, provider: str, model: str, model_type: str):
        """
        enable model.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model: model name
        :param model_type: model type
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.enable_model(model=model, model_type=ModelType(model_type))

    def disable_model(self, tenant_id: str, provider: str, model: str, model_type: str):
        """
        disable model.

        :param tenant_id: workspace id
        :param provider: provider name
        :param model: model name
        :param model_type: model type
        :return:
        """
        provider_configuration = self._get_provider_configuration(tenant_id, provider)
        provider_configuration.disable_model(model=model, model_type=ModelType(model_type))
