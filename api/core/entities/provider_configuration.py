from __future__ import annotations

import json
import logging
import re
import sqlite3
from collections import defaultdict
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from json import JSONDecodeError
from typing import Any, Self, override

from psycopg2.errors import UniqueViolation
from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationInfo, model_validator
from pymysql.err import IntegrityError as MySQLIntegrityError
from sqlalchemy import String, func, literal, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import BindParameter

from configs import dify_config
from constants import HIDDEN_VALUE
from core.entities import PluginCredentialType
from core.entities.model_entities import ModelStatus, ModelWithProviderEntity, SimpleModelProviderEntity
from core.entities.provider_entities import (
    CustomConfiguration,
    ModelSettings,
    QuotaConfiguration,
    RestrictModel,
    SystemConfiguration,
    SystemConfigurationStatus,
    current_quota_configuration,
)
from core.errors.error import CredentialActivationConflictError, ModelCurrentlyNotSupportError, QuotaExceededError
from core.helper import encrypter
from core.helper.model_provider_cache import (
    ProviderCredentialsCache,
    ProviderCredentialsCacheType,
)
from core.logging import security_audit
from core.plugin.impl.model_runtime_factory import create_model_type_instance, create_plugin_model_assembly
from graphon.model_runtime.entities.model_entities import AIModelEntity, FetchFrom, ModelType
from graphon.model_runtime.entities.provider_entities import (
    ConfigurateMethod,
    CredentialFormSchema,
    FormType,
    ProviderEntity,
)
from graphon.model_runtime.model_providers.base.ai_model import AIModel
from graphon.model_runtime.model_providers.model_provider_factory import ModelProviderFactory
from graphon.model_runtime.protocols.runtime import ModelRuntime
from libs.datetime_utils import naive_utc_now
from models.engine import db
from models.enums import CredentialSourceType
from models.provider import (
    LoadBalancingModelConfig,
    Provider,
    ProviderCredential,
    ProviderModel,
    ProviderModelCredential,
    ProviderModelSetting,
    ProviderType,
    TenantPreferredModelProvider,
)
from models.provider_ids import ModelProviderID

logger = logging.getLogger(__name__)

original_provider_configurate_methods: dict[str, list[ConfigurateMethod]] = {}


@dataclass(slots=True)
class CredentialSource:
    """Selection output owned by one model instance. None denotes unavailable provenance or no saved record."""

    provider_type: ProviderType | None = None
    credential_id: str | None = None


def _is_activation_insert_conflict(
    error: IntegrityError, *, table: str, constraint: str, columns: tuple[str, ...]
) -> bool:
    """Match the target's unique constraint in a failed initialization write."""
    original = error.orig
    if isinstance(original, UniqueViolation):
        return original.diag.constraint_name == constraint
    if isinstance(original, MySQLIntegrityError):
        if len(original.args) != 2 or original.args[0] != 1062 or not isinstance(original.args[1], str):
            return False
        key = original.args[1].rsplit(" for key ", 1)[-1].strip("'`")
        return key in (constraint, f"{table}.{constraint}")
    if isinstance(original, sqlite3.IntegrityError):
        qualified_columns = ", ".join(f"{table}.{column}" for column in columns)
        return (
            original.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE
            and str(original) == f"UNIQUE constraint failed: {qualified_columns}"
        )
    return False


class ProviderConfigurateMethodsRegistry:
    """Keep the first provider configurate-method snapshot for each provider ID.

    Production validation uses the module registry to preserve the existing catalog-level snapshot,
    while callers can supply an isolated registry through Pydantic validation context.
    """

    def __init__(self, methods_by_provider: dict[str, list[ConfigurateMethod]] | None = None) -> None:
        """Use ``methods_by_provider`` as backing storage, or create a fresh isolated mapping.

        Preconditions: supplied entries map provider IDs to their original configurate methods.
        Postconditions: the registry keeps the mapping by reference so production can preserve its
        module-level storage and tests can own a fresh mapping.
        """
        self.methods_by_provider: dict[str, list[ConfigurateMethod]] = (
            methods_by_provider if methods_by_provider is not None else {}
        )

    def register_initial_methods(self, *, provider_id: str, methods: Sequence[ConfigurateMethod]) -> None:
        """Record the first method snapshot for ``provider_id`` without replacing it.

        Preconditions: ``methods`` is the provider's original configure-method sequence.
        Postconditions: the mapping contains a copy of that sequence only if this provider has not
        already been registered; later tenant/request configurations cannot overwrite the snapshot.
        """
        if provider_id not in self.methods_by_provider:
            self.methods_by_provider[provider_id] = list(methods)


def _model_type_db_values(model_type: ModelType) -> tuple[str, ...]:
    """Return DB values that may represent ``model_type`` after pre-1.15 upgrades.

    SQL equality against the canonical value misses unmigrated rows, so legacy
    lookups need to match both the current and provider-native spellings.
    """
    values = [model_type.value]
    origin = model_type.to_origin_model_type()
    if origin not in values:
        values.append(origin)
    return tuple(values)


def _model_type_db_literals(model_type: ModelType) -> tuple[BindParameter[str], ...]:
    """Return string-typed literals for legacy-aware model type filters.

    ``EnumText`` rejects legacy spellings during normal binding so they cannot
    be written back. Explicit string literals bypass that bind processor only
    for compatibility lookups of rows that predate the canonical enum values.
    """
    return tuple(literal(value, type_=String) for value in _model_type_db_values(model_type))


def _exhausted_hosted_credit_fallback(configuration: ProviderConfiguration) -> QuotaConfiguration | None:
    """Return the exhausted credit pool when Custom is a fallback, not a workspace choice."""
    if not dify_config.HOSTED_MODEL_CREDIT_CONFIG or configuration.using_provider_type != ProviderType.CUSTOM:
        return None
    custom = configuration.custom_configuration
    if configuration.preferred_provider_type == ProviderType.CUSTOM and (custom.provider or custom.models):
        return None
    system = configuration.system_configuration
    quota = current_quota_configuration(system)
    if system.enabled and quota is not None and quota.uses_metered_hosted_credits and not quota.is_valid:
        return quota
    return None


def configuration_for_model(
    configuration: ProviderConfiguration, model_type: ModelType, model: str
) -> ProviderConfiguration:
    """Bind a concrete model without mutating the provider preference or borrowing another bucket.

    Bucket membership and credit prices use the model ID. The requested type selects a provider
    capability, not another price or allowlist. A missing hosted offer keeps the Custom route;
    a workspace-disabled hosted offer is rejected.
    """
    if not dify_config.HOSTED_MODEL_CREDIT_CONFIG or dify_config.get_model_credits(model) != 0:
        return configuration
    if configuration.using_provider_type == ProviderType.SYSTEM:
        if configuration.require_current_system_quota().uses_metered_hosted_credits:
            configuration.require_enabled_system_model(model_type, model)
        return configuration

    quota = _exhausted_hosted_credit_fallback(configuration)
    if quota is not None and configuration._system_offers_model(quota, model_type, model):
        configuration._require_model_enabled(model_type, model)
        return configuration.model_copy(update={"using_provider_type": ProviderType.SYSTEM})
    return configuration


class ProviderConfiguration(BaseModel):
    """
    Provider configuration entity for managing model provider settings.

    This class handles:
    - Provider credentials CRUD and switch
    - Custom Model credentials CRUD and switch
    - System vs custom provider switching
    - Load balancing configurations
    - Model enablement/disablement

    Request flows can bind a pre-scoped runtime via ``bind_model_runtime()`` so
    nested schema and model lookups reuse the caller scope that was already
    resolved by the composition layer.

    The ``provider`` field already contains the resolved provider schema that
    was used to build this configuration. Reuse that schema for nested model
    lookups instead of refetching the full provider catalog from the runtime on
    every request-scoped lookup.

    Original configurate methods are snapshotted per instance before schema
    normalization. Their first provider-level snapshot is retained in the
    production registry by default; explicit validation context can supply an
    isolated registry without changing the Pydantic fields or schema.

    TODO: lots of logic in a BaseModel entity should be separated, the exceptions should be classified
    """

    tenant_id: str
    provider: ProviderEntity
    preferred_provider_type: ProviderType
    using_provider_type: ProviderType
    system_configuration: SystemConfiguration
    custom_configuration: CustomConfiguration
    model_settings: list[ModelSettings]

    # pydantic configs
    model_config = ConfigDict(protected_namespaces=())
    _bound_model_runtime: ModelRuntime | None = PrivateAttr(default=None)
    _cached_provider_schema: ProviderEntity | None = PrivateAttr(default=None)
    _original_provider_configurate_methods: tuple[ConfigurateMethod, ...] = PrivateAttr(default_factory=tuple)
    _policy_checked_credential_ids: set[str] = PrivateAttr(default_factory=set)

    @classmethod
    def model_validate_with_configurate_methods_registry(
        cls,
        *,
        registry: ProviderConfigurateMethodsRegistry,
        tenant_id: str,
        provider: ProviderEntity,
        preferred_provider_type: ProviderType,
        using_provider_type: ProviderType,
        system_configuration: SystemConfiguration,
        custom_configuration: CustomConfiguration,
        model_settings: list[ModelSettings],
    ) -> Self:
        """Validate the configuration fields with a caller-owned snapshot registry."""
        return cls.model_validate(
            {
                "tenant_id": tenant_id,
                "provider": provider,
                "preferred_provider_type": preferred_provider_type,
                "using_provider_type": using_provider_type,
                "system_configuration": system_configuration,
                "custom_configuration": custom_configuration,
                "model_settings": model_settings,
            },
            context=registry,
        )

    @model_validator(mode="after")
    def _record_original_provider_configurate_methods(self, info: ValidationInfo) -> Self:
        """Snapshot provider methods per instance and register the provider's first global snapshot.

        The configuration's snapshot is taken before normalization. A registry supplied as
        validation context receives the first snapshot for each provider; otherwise the module
        registry retains the existing production behavior.
        """
        self._original_provider_configurate_methods = tuple(self.provider.configurate_methods)

        registry = info.context
        if not isinstance(registry, ProviderConfigurateMethodsRegistry):
            registry = ProviderConfigurateMethodsRegistry(original_provider_configurate_methods)
        registry.register_initial_methods(provider_id=self.provider.provider, methods=self.provider.configurate_methods)

        if list(self._original_provider_configurate_methods) == [ConfigurateMethod.CUSTOMIZABLE_MODEL]:
            if (
                any(
                    len(quota_configuration.restrict_models) > 0
                    for quota_configuration in self.system_configuration.quota_configurations
                )
                and ConfigurateMethod.PREDEFINED_MODEL not in self.provider.configurate_methods
            ):
                self.provider = self.provider.model_copy(
                    update={
                        "configurate_methods": [
                            *self.provider.configurate_methods,
                            ConfigurateMethod.PREDEFINED_MODEL,
                        ]
                    },
                )
        return self

    def bind_model_runtime(self, model_runtime: ModelRuntime) -> None:
        """Attach the already-composed runtime for request-bound call chains."""
        self._bound_model_runtime = model_runtime
        self._cached_provider_schema = self.provider

    def _get_original_provider_configurate_methods(self) -> list[ConfigurateMethod]:
        return list(self._original_provider_configurate_methods)

    def _get_provider_schema(self, *, model_provider_factory: ModelProviderFactory | None = None) -> ProviderEntity:
        """Resolve the provider schema lazily while preserving bound-runtime reuse."""
        if self._cached_provider_schema is None:
            if self.provider.models:
                self._cached_provider_schema = self.provider
            else:
                provider_factory = model_provider_factory or self.get_model_provider_factory()
                self._cached_provider_schema = provider_factory.get_provider_schema(provider=self.provider.provider)

        return self._cached_provider_schema

    def _get_model_runtime(self) -> ModelRuntime:
        """Return the runtime aligned with this request-scoped configuration."""
        if self._bound_model_runtime is not None:
            return self._bound_model_runtime

        model_assembly = create_plugin_model_assembly(tenant_id=self.tenant_id)
        return model_assembly.model_runtime

    def _get_runtime_and_provider_factory(self) -> tuple[ModelRuntime, ModelProviderFactory]:
        """Resolve a provider factory that stays aligned with the runtime used by the caller."""
        if self._bound_model_runtime is not None:
            return self._bound_model_runtime, ModelProviderFactory(runtime=self._bound_model_runtime)

        model_assembly = create_plugin_model_assembly(tenant_id=self.tenant_id)
        return model_assembly.model_runtime, model_assembly.model_provider_factory

    def get_model_provider_factory(self) -> ModelProviderFactory:
        """Return a provider factory that preserves any request-bound runtime."""
        _, model_provider_factory = self._get_runtime_and_provider_factory()
        return model_provider_factory

    def _require_model_enabled(self, model_type: ModelType, model: str) -> None:
        """Reject an administratively disabled model before returning credentials or admitting an invocation."""
        for setting in self.model_settings:
            if setting.model == model and setting.model_type == model_type and not setting.enabled:
                raise ValueError(f"Model {model} is disabled.")

    def get_current_credentials(
        self, model_type: ModelType, model: str, *, source: CredentialSource | None = None
    ) -> dict[str, Any] | None:
        """Return the enabled model's credentials, or None when unavailable.

        A caller may supply a fresh source to capture the exact selection after policy checks.
        The returned dictionary and policy behavior are unchanged. No history is consulted.
        """
        self._require_model_enabled(model_type, model)

        if self.using_provider_type == ProviderType.SYSTEM:
            quota = current_quota_configuration(self.system_configuration)
            restrict_models = quota.restrict_models if quota else []

            copy_credentials = (
                self.system_configuration.credentials.copy() if self.system_configuration.credentials else {}
            )
            if restrict_models:
                for restrict_model in restrict_models:
                    if (
                        restrict_model.model_type == model_type
                        and restrict_model.model == model
                        and restrict_model.base_model_name
                    ):
                        copy_credentials["base_model_name"] = restrict_model.base_model_name
            if source is not None:
                source.provider_type = ProviderType.SYSTEM
                source.credential_id = None
            return copy_credentials
        else:
            credentials = None
            current_credential_id = None

            if self.custom_configuration.models:
                for model_configuration in self.custom_configuration.models:
                    if model_configuration.model_type == model_type and model_configuration.model == model:
                        credentials = model_configuration.credentials
                        current_credential_id = model_configuration.current_credential_id
                        break

            if not credentials and self.custom_configuration.provider:
                credentials = self.custom_configuration.provider.credentials
                current_credential_id = self.custom_configuration.provider.current_credential_id

            if current_credential_id:
                self._check_credential_policy_once(current_credential_id)
            else:
                # no current credential id, check all available credentials
                if self.custom_configuration.provider:
                    for credential_configuration in self.custom_configuration.provider.available_credentials:
                        self._check_credential_policy_once(credential_configuration.credential_id)
            if source is not None:
                source.provider_type = ProviderType.CUSTOM
                source.credential_id = current_credential_id
            return credentials

    def _check_credential_policy_once(self, credential_id: str) -> None:
        """Check the credential policy the first time this configuration hands a credential out.

        A configuration is the snapshot of a provider's credentials that one request resolved, and a
        request asks it for the same credentials several times: once for every model instance it
        builds. In the enterprise edition each check is a round trip to the plugin manager, so only the
        first one for a credential is made; a credential that fails is checked again every time.
        """
        if credential_id in self._policy_checked_credential_ids:
            return

        from core.helper.credential_utils import runtime_check_credential_policy_compliance

        runtime_check_credential_policy_compliance(
            credential_id=credential_id,
            provider=self.provider.provider,
            credential_type=PluginCredentialType.MODEL,
        )
        self._policy_checked_credential_ids.add(credential_id)

    def get_system_configuration_status(self) -> SystemConfigurationStatus | None:
        """
        Get system configuration status.
        :return:
        """
        if self.system_configuration.enabled is False:
            return SystemConfigurationStatus.UNSUPPORTED

        quota = current_quota_configuration(self.system_configuration)
        if quota is None:
            return None
        if not quota:
            return SystemConfigurationStatus.UNSUPPORTED
        return SystemConfigurationStatus.ACTIVE if quota.is_valid else SystemConfigurationStatus.QUOTA_EXCEEDED

    def is_custom_configuration_available(self) -> bool:
        """
        Check custom configuration available.
        :return:
        """
        has_provider_credentials = (
            self.custom_configuration.provider is not None
            and len(self.custom_configuration.provider.available_credentials) > 0
        )

        has_model_configurations = len(self.custom_configuration.models) > 0
        return has_provider_credentials or has_model_configurations

    def _get_provider_record(self, session: Session) -> Provider | None:
        """
        Get custom provider record.
        """
        stmt = select(Provider).where(
            Provider.tenant_id == self.tenant_id,
            Provider.provider_type == ProviderType.CUSTOM,
            Provider.provider_name.in_(self._get_provider_names()),
        )

        return session.execute(stmt).scalar_one_or_none()

    def _get_specific_provider_credential(self, credential_id: str) -> dict[str, Any] | None:
        """
        Get a specific provider credential by ID.
        :param credential_id: Credential ID
        :return:
        """
        # Extract secret variables from provider credential schema
        credential_secret_variables = self.extract_secret_variables(
            self.provider.provider_credential_schema.credential_form_schemas
            if self.provider.provider_credential_schema
            else []
        )

        with Session(db.engine) as session:
            stmt = select(ProviderCredential).where(
                ProviderCredential.id == credential_id,
                ProviderCredential.tenant_id == self.tenant_id,
                ProviderCredential.provider_name.in_(self._get_provider_names()),
            )

            credential = session.execute(stmt).scalar_one_or_none()

        if not credential or not credential.encrypted_config:
            raise ValueError(f"Credential with id {credential_id} not found.")

        try:
            credentials = json.loads(credential.encrypted_config)
        except JSONDecodeError:
            credentials = {}

        # Decrypt secret variables
        for key in credential_secret_variables:
            if key in credentials and credentials[key] is not None:
                try:
                    credentials[key] = encrypter.decrypt_token(tenant_id=self.tenant_id, token=credentials[key])
                except Exception as exc:
                    security_audit.failure(logger, "credential.decrypt_failed", exc)

        return self.obfuscated_credentials(
            credentials=credentials,
            credential_form_schemas=self.provider.provider_credential_schema.credential_form_schemas
            if self.provider.provider_credential_schema
            else [],
        )

    def _check_provider_credential_name_exists(
        self, credential_name: str, session: Session, exclude_id: str | None = None
    ) -> bool:
        """
        not allowed same name when create or update a credential
        """
        stmt = select(ProviderCredential.id).where(
            ProviderCredential.tenant_id == self.tenant_id,
            ProviderCredential.provider_name.in_(self._get_provider_names()),
            ProviderCredential.credential_name == credential_name,
        )
        if exclude_id:
            stmt = stmt.where(ProviderCredential.id != exclude_id)
        return session.execute(stmt).scalar_one_or_none() is not None

    def get_provider_credential(self, credential_id: str | None = None) -> dict[str, Any] | None:
        """
        Get provider credentials.

        :param credential_id: if provided, return the specified credential
        :return:
        """
        if credential_id:
            return self._get_specific_provider_credential(credential_id)

        # Default behavior: return current active provider credentials
        credentials = self.custom_configuration.provider.credentials if self.custom_configuration.provider else {}

        return self.obfuscated_credentials(
            credentials=credentials,
            credential_form_schemas=self.provider.provider_credential_schema.credential_form_schemas
            if self.provider.provider_credential_schema
            else [],
        )

    def validate_provider_credentials(self, credentials: dict[str, Any], credential_id: str = ""):
        """
        Validate custom credentials.
        :param credentials: provider credentials
        :param credential_id: (Optional)If provided, can use existing credential's hidden api key to validate
        :return:
        """
        with security_audit.validation(
            "provider",
            tenant_id=self.tenant_id,
            provider=self.provider.provider,
        ) as audit:
            provider_credential_secret_variables = self.extract_secret_variables(
                self.provider.provider_credential_schema.credential_form_schemas
                if self.provider.provider_credential_schema
                else []
            )

            if credential_id:
                with Session(db.engine) as session:
                    try:
                        stmt = select(ProviderCredential).where(
                            ProviderCredential.tenant_id == self.tenant_id,
                            ProviderCredential.provider_name.in_(self._get_provider_names()),
                            ProviderCredential.id == credential_id,
                        )
                        credential_record = session.execute(stmt).scalar_one_or_none()
                        if credential_record is not None:
                            audit.enrich(credential_id=credential_record.id)
                        if credential_record and credential_record.encrypted_config:
                            if not credential_record.encrypted_config.startswith("{"):
                                original_credentials = {"openai_api_key": credential_record.encrypted_config}
                            else:
                                original_credentials = json.loads(credential_record.encrypted_config)
                        else:
                            original_credentials = {}
                    except JSONDecodeError:
                        original_credentials = {}

                for key, value in credentials.items():
                    if key in provider_credential_secret_variables:
                        if value == HIDDEN_VALUE and key in original_credentials:
                            credentials[key] = encrypter.decrypt_token(
                                tenant_id=self.tenant_id, token=original_credentials[key]
                            )

            model_provider_factory = self.get_model_provider_factory()
            validated_credentials = model_provider_factory.provider_credentials_validate(
                provider=self.provider.provider, credentials=credentials
            )

            for key, value in validated_credentials.items():
                if key in provider_credential_secret_variables and isinstance(value, str):
                    validated_credentials[key] = encrypter.encrypt_token(self.tenant_id, value)

            return validated_credentials

    def _generate_provider_credential_name(self, session) -> str:
        """
        Generate a unique credential name for provider.
        :return: credential name
        """
        return self._generate_next_api_key_name(
            session=session,
            query_factory=lambda: select(ProviderCredential).where(
                ProviderCredential.tenant_id == self.tenant_id,
                ProviderCredential.provider_name.in_(self._get_provider_names()),
            ),
        )

    def _generate_custom_model_credential_name(self, model: str, model_type: ModelType, session) -> str:
        """
        Generate a unique credential name for custom model.
        :return: credential name
        """
        return self._generate_next_api_key_name(
            session=session,
            query_factory=lambda: select(ProviderModelCredential).where(
                ProviderModelCredential.tenant_id == self.tenant_id,
                ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                ProviderModelCredential.model_name == model,
                ProviderModelCredential.model_type == model_type,
            ),
        )

    def _generate_next_api_key_name(self, session, query_factory) -> str:
        """
        Generate next available API KEY name by finding the highest numbered suffix.
        :param session: database session
        :param query_factory: function that returns the SQLAlchemy query
        :return: next available API KEY name
        """
        try:
            stmt = query_factory()
            credential_records = session.execute(stmt).scalars().all()

            if not credential_records:
                return "API KEY 1"

            # Extract numbers from API KEY pattern using list comprehension
            pattern = re.compile(r"^API KEY\s+(\d+)$")
            numbers = [
                int(match.group(1))
                for cr in credential_records
                if cr.credential_name and (match := pattern.match(cr.credential_name.strip()))
            ]

            # Return next sequential number
            next_number = max(numbers, default=0) + 1
            return f"API KEY {next_number}"

        except Exception as exc:
            security_audit.emit("credential.name_failed", error_class=type(exc).__name__)
            return "API KEY 1"

    def _get_provider_names(self):
        """
        The provider name might be stored in the database as either `openai` or `langgenius/openai/openai`.
        """
        model_provider_id = ModelProviderID(self.provider.provider)
        provider_names = [self.provider.provider]
        if model_provider_id.is_langgenius():
            provider_names.append(model_provider_id.provider_name)
        return provider_names

    def _invalidate_provider_configuration_cache(
        self,
        *,
        provider_models: bool = False,
        preferred_model_providers: bool = False,
        provider_model_settings: bool = False,
        provider_model_credentials: bool = False,
        provider_credentials: bool = False,
        provider_load_balancing_configs: bool = False,
    ) -> None:
        """Invalidate tenant-scoped provider snapshots after committing configuration writes."""
        from core.provider_manager import ProviderConfigurationCacheSource, ProviderManager

        sources: list[ProviderConfigurationCacheSource] = []
        if provider_models:
            sources.append(ProviderConfigurationCacheSource.PROVIDER_MODELS)
        if preferred_model_providers:
            sources.append(ProviderConfigurationCacheSource.PREFERRED_MODEL_PROVIDERS)
        if provider_model_settings:
            sources.append(ProviderConfigurationCacheSource.PROVIDER_MODEL_SETTINGS)
        if provider_model_credentials:
            sources.append(ProviderConfigurationCacheSource.PROVIDER_MODEL_CREDENTIALS)
        if provider_credentials:
            sources.append(ProviderConfigurationCacheSource.PROVIDER_CREDENTIALS)
        if provider_load_balancing_configs:
            sources.append(ProviderConfigurationCacheSource.PROVIDER_LOAD_BALANCING_CONFIGS)

        if not sources:
            logger.warning("No provider configuration cache source selected for invalidation")
            return

        ProviderManager.invalidate_configurations_cache(self.tenant_id, sources=sources)

    def create_provider_credential(self, credentials: dict[str, Any], credential_name: str | None) -> str:
        """
        Add custom provider credentials.
        :param credentials: provider credentials
        :param credential_name: credential name
        :return:
        """
        with Session(db.engine) as pre_session:
            if credential_name:
                if self._check_provider_credential_name_exists(credential_name=credential_name, session=pre_session):
                    raise ValueError(f"Credential with name '{credential_name}' already exists.")
            else:
                credential_name = self._generate_provider_credential_name(pre_session)

        credentials = self.validate_provider_credentials(credentials=credentials)

        preferred_model_providers_changed = False
        with Session(db.engine) as session:
            provider_record = self._get_provider_record(session)
            try:
                new_record = ProviderCredential(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    encrypted_config=json.dumps(credentials),
                    credential_name=credential_name,
                )
                session.add(new_record)
                session.flush()
                new_credential_id = new_record.id

                if not provider_record:
                    provider_record = Provider(
                        tenant_id=self.tenant_id,
                        provider_name=self.provider.provider,
                        provider_type=ProviderType.CUSTOM,
                        is_valid=True,
                        credential_id=new_record.id,
                    )
                    session.add(provider_record)

                    provider_model_credentials_cache = ProviderCredentialsCache(
                        tenant_id=self.tenant_id,
                        identity_id=provider_record.id,
                        cache_type=ProviderCredentialsCacheType.PROVIDER,
                    )
                    provider_model_credentials_cache.delete()

                    preferred_model_providers_changed = self.switch_preferred_provider_type(
                        provider_type=ProviderType.CUSTOM, session=session
                    )
                else:
                    provider_record.is_valid = True

                    if provider_record.credential_id is None:
                        provider_record.credential_id = new_record.id
                        provider_record.updated_at = naive_utc_now()

                        provider_model_credentials_cache = ProviderCredentialsCache(
                            tenant_id=self.tenant_id,
                            identity_id=provider_record.id,
                            cache_type=ProviderCredentialsCacheType.PROVIDER,
                        )
                        provider_model_credentials_cache.delete()

                        preferred_model_providers_changed = self.switch_preferred_provider_type(
                            provider_type=ProviderType.CUSTOM, session=session
                        )

                session.commit()
            except Exception:
                session.rollback()
                raise
        self._invalidate_provider_configuration_cache(
            preferred_model_providers=preferred_model_providers_changed,
            provider_credentials=True,
        )
        return new_credential_id

    def update_provider_credential(
        self,
        credentials: dict[str, Any],
        credential_id: str,
        credential_name: str | None,
    ):
        """
        update a saved provider credential (by credential_id).

        :param credentials: provider credentials
        :param credential_id: credential id
        :param credential_name: credential name
        :return:
        """
        with Session(db.engine) as pre_session:
            if credential_name and self._check_provider_credential_name_exists(
                credential_name=credential_name, session=pre_session, exclude_id=credential_id
            ):
                raise ValueError(f"Credential with name '{credential_name}' already exists.")

        credentials = self.validate_provider_credentials(credentials=credentials, credential_id=credential_id)

        load_balancing_configs_changed = False
        with Session(db.engine) as session:
            provider_record = self._get_provider_record(session)
            stmt = select(ProviderCredential).where(
                ProviderCredential.id == credential_id,
                ProviderCredential.tenant_id == self.tenant_id,
                ProviderCredential.provider_name.in_(self._get_provider_names()),
            )

            credential_record = session.execute(stmt).scalar_one_or_none()
            if not credential_record:
                raise ValueError("Credential record not found.")
            try:
                credential_record.encrypted_config = json.dumps(credentials)
                credential_record.updated_at = naive_utc_now()
                if credential_name:
                    credential_record.credential_name = credential_name
                session.commit()

                if provider_record and provider_record.credential_id == credential_id:
                    provider_model_credentials_cache = ProviderCredentialsCache(
                        tenant_id=self.tenant_id,
                        identity_id=provider_record.id,
                        cache_type=ProviderCredentialsCacheType.PROVIDER,
                    )
                    provider_model_credentials_cache.delete()

                load_balancing_configs_changed = self._update_load_balancing_configs_with_credential(
                    credential_id=credential_id,
                    credential_record=credential_record,
                    credential_source=CredentialSourceType.PROVIDER,
                    session=session,
                )
            except Exception:
                session.rollback()
                raise
        self._invalidate_provider_configuration_cache(
            provider_credentials=True,
            provider_load_balancing_configs=load_balancing_configs_changed,
        )

    def _update_load_balancing_configs_with_credential(
        self,
        credential_id: str,
        credential_record: ProviderCredential | ProviderModelCredential,
        credential_source: str,
        session: Session,
    ) -> bool:
        """
        Update load balancing configurations that reference the given credential_id.

        :param credential_id: credential id
        :param credential_record: the encrypted_config and credential_name
        :param credential_source: the credential comes from the provider_credential(`provider`)
            or the provider_model_credential(`custom_model`)
        :param session: the database session
        :return:
        """
        # Find all load balancing configs that use this credential_id
        stmt = select(LoadBalancingModelConfig).where(
            LoadBalancingModelConfig.tenant_id == self.tenant_id,
            LoadBalancingModelConfig.provider_name.in_(self._get_provider_names()),
            LoadBalancingModelConfig.credential_id == credential_id,
            LoadBalancingModelConfig.credential_source_type == credential_source,
        )
        load_balancing_configs = session.execute(stmt).scalars().all()

        if not load_balancing_configs:
            return False

        # Update each load balancing config with the new credentials
        for lb_config in load_balancing_configs:
            # Update the encrypted_config with the new credentials
            lb_config.encrypted_config = credential_record.encrypted_config
            lb_config.name = credential_record.credential_name
            lb_config.updated_at = naive_utc_now()

            # Clear cache for this load balancing config
            lb_credentials_cache = ProviderCredentialsCache(
                tenant_id=self.tenant_id,
                identity_id=lb_config.id,
                cache_type=ProviderCredentialsCacheType.LOAD_BALANCING_MODEL,
            )
            lb_credentials_cache.delete()

        session.commit()
        return True

    def delete_provider_credential(self, credential_id: str):
        """
        Delete a saved provider credential (by credential_id).

        :param credential_id: credential id
        :return:
        """
        preferred_model_providers_changed = False
        load_balancing_configs_changed = False
        with Session(db.engine) as session:
            stmt = select(ProviderCredential).where(
                ProviderCredential.id == credential_id,
                ProviderCredential.tenant_id == self.tenant_id,
                ProviderCredential.provider_name.in_(self._get_provider_names()),
            )

            # Get the credential record to update
            credential_record = session.execute(stmt).scalar_one_or_none()
            if not credential_record:
                raise ValueError("Credential record not found.")

            # Check if this credential is used in load balancing configs
            lb_stmt = select(LoadBalancingModelConfig).where(
                LoadBalancingModelConfig.tenant_id == self.tenant_id,
                LoadBalancingModelConfig.provider_name.in_(self._get_provider_names()),
                LoadBalancingModelConfig.credential_id == credential_id,
                LoadBalancingModelConfig.credential_source_type == CredentialSourceType.PROVIDER,
            )
            lb_configs_using_credential = session.execute(lb_stmt).scalars().all()
            load_balancing_configs_changed = bool(lb_configs_using_credential)
            try:
                for lb_config in lb_configs_using_credential:
                    lb_credentials_cache = ProviderCredentialsCache(
                        tenant_id=self.tenant_id,
                        identity_id=lb_config.id,
                        cache_type=ProviderCredentialsCacheType.LOAD_BALANCING_MODEL,
                    )
                    lb_credentials_cache.delete()
                    session.delete(lb_config)

                # Check if this is the currently active credential
                provider_record = self._get_provider_record(session)

                # Check available credentials count BEFORE deleting
                # if this is the last credential, we need to delete the provider record
                count_stmt = select(func.count(ProviderCredential.id)).where(
                    ProviderCredential.tenant_id == self.tenant_id,
                    ProviderCredential.provider_name.in_(self._get_provider_names()),
                )
                available_credentials_count = session.execute(count_stmt).scalar() or 0
                session.delete(credential_record)

                if provider_record and available_credentials_count <= 1:
                    # If all credentials are deleted, delete the provider record
                    session.delete(provider_record)

                    provider_model_credentials_cache = ProviderCredentialsCache(
                        tenant_id=self.tenant_id,
                        identity_id=provider_record.id,
                        cache_type=ProviderCredentialsCacheType.PROVIDER,
                    )
                    provider_model_credentials_cache.delete()
                    preferred_model_providers_changed = self.switch_preferred_provider_type(
                        provider_type=ProviderType.SYSTEM, session=session
                    )
                elif provider_record and provider_record.credential_id == credential_id:
                    provider_record.credential_id = None
                    provider_record.updated_at = naive_utc_now()

                    provider_model_credentials_cache = ProviderCredentialsCache(
                        tenant_id=self.tenant_id,
                        identity_id=provider_record.id,
                        cache_type=ProviderCredentialsCacheType.PROVIDER,
                    )
                    provider_model_credentials_cache.delete()
                    preferred_model_providers_changed = self.switch_preferred_provider_type(
                        provider_type=ProviderType.SYSTEM, session=session
                    )

                session.commit()
            except Exception:
                session.rollback()
                raise
        self._invalidate_provider_configuration_cache(
            preferred_model_providers=preferred_model_providers_changed,
            provider_credentials=True,
            provider_load_balancing_configs=load_balancing_configs_changed,
        )

    def switch_active_provider_credential(self, credential_id: str, *, initialize_if_missing: bool = False):
        """Select a credential owned by this workspace and provider.

        Enterprise assignment can save a credential before a custom provider
        record exists. Allow the trusted activation path to initialize it.
        An unknown credential fails before any provider state is written.
        Accept an equivalent concurrent initialization or report a retryable
        conflict while preserving the committed selection.
        """
        preferred_model_providers_changed = False
        with Session(db.engine) as session:
            stmt = select(ProviderCredential).where(
                ProviderCredential.id == credential_id,
                ProviderCredential.tenant_id == self.tenant_id,
                ProviderCredential.provider_name.in_(self._get_provider_names()),
            )
            credential_record = session.execute(stmt).scalar_one_or_none()
            if not credential_record:
                raise ValueError("Credential record not found.")

            provider_record = self._get_provider_record(session)
            initializing = provider_record is None
            if provider_record is None:
                if not initialize_if_missing:
                    raise ValueError("Provider record not found.")
                provider_record = Provider(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    provider_type=ProviderType.CUSTOM,
                    is_valid=True,
                )
                session.add(provider_record)

            try:
                provider_record.credential_id = credential_record.id
                provider_record.updated_at = naive_utc_now()
                if initialize_if_missing:
                    provider_record.is_valid = True
                preferred_model_providers_changed = self.switch_preferred_provider_type(
                    ProviderType.CUSTOM, session=session
                )
                session.commit()
                provider_record_id = provider_record.id
            except Exception as exc:
                session.rollback()
                if (
                    not initializing
                    or not isinstance(exc, IntegrityError)
                    or not _is_activation_insert_conflict(
                        exc,
                        table="providers",
                        constraint="unique_provider_name_type_quota",
                        columns=("tenant_id", "provider_name", "provider_type", "quota_type"),
                    )
                ):
                    raise

                provider_record = self._get_provider_record(session)
                preferences = set(
                    session.scalars(
                        select(TenantPreferredModelProvider.preferred_provider_type).where(
                            TenantPreferredModelProvider.tenant_id == self.tenant_id,
                            TenantPreferredModelProvider.provider_name.in_(self._get_provider_names()),
                        )
                    )
                )
                prefers_custom = preferences == {ProviderType.CUSTOM} or (
                    not preferences and not self.system_configuration.enabled
                )
                if (
                    provider_record is None
                    or provider_record.credential_id != credential_id
                    or not provider_record.is_valid
                    or not prefers_custom
                ):
                    raise CredentialActivationConflictError() from exc
                provider_record_id = provider_record.id

        ProviderCredentialsCache(
            tenant_id=self.tenant_id,
            identity_id=provider_record_id,
            cache_type=ProviderCredentialsCacheType.PROVIDER,
        ).delete()
        if preferred_model_providers_changed or initialize_if_missing:
            self._invalidate_provider_configuration_cache(
                preferred_model_providers=True, provider_credentials=initialize_if_missing
            )

    def _get_custom_model_record(
        self,
        model_type: ModelType,
        model: str,
        session: Session,
    ) -> ProviderModel | None:
        """
        Get custom model credentials.
        """
        # get provider model

        model_provider_id = ModelProviderID(self.provider.provider)
        provider_names = [self.provider.provider]
        if model_provider_id.is_langgenius():
            provider_names.append(model_provider_id.provider_name)

        stmt = select(ProviderModel).where(
            ProviderModel.tenant_id == self.tenant_id,
            ProviderModel.provider_name.in_(provider_names),
            ProviderModel.model_name == model,
            ProviderModel.model_type.in_(_model_type_db_literals(model_type)),
        )

        return session.execute(stmt).scalar_one_or_none()

    def _get_specific_custom_model_credential(
        self, model_type: ModelType, model: str, credential_id: str
    ) -> dict[str, Any] | None:
        """
        Get a specific provider credential by ID.
        :param credential_id: Credential ID
        :return:
        """
        model_credential_secret_variables = self.extract_secret_variables(
            self.provider.model_credential_schema.credential_form_schemas
            if self.provider.model_credential_schema
            else []
        )

        with Session(db.engine) as session:
            stmt = select(ProviderModelCredential).where(
                ProviderModelCredential.id == credential_id,
                ProviderModelCredential.tenant_id == self.tenant_id,
                ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                ProviderModelCredential.model_name == model,
                ProviderModelCredential.model_type.in_(_model_type_db_literals(model_type)),
            )

            credential_record = session.execute(stmt).scalar_one_or_none()

        if not credential_record or not credential_record.encrypted_config:
            raise ValueError(f"Credential with id {credential_id} not found.")

        try:
            credentials = json.loads(credential_record.encrypted_config)
        except JSONDecodeError:
            credentials = {}

        # Decrypt secret variables
        for key in model_credential_secret_variables:
            if key in credentials and credentials[key] is not None:
                try:
                    credentials[key] = encrypter.decrypt_token(tenant_id=self.tenant_id, token=credentials[key])
                except Exception as exc:
                    security_audit.failure(logger, "credential.decrypt_failed", exc)

        current_credential_id = credential_record.id
        current_credential_name = credential_record.credential_name

        credentials = self.obfuscated_credentials(
            credentials=credentials,
            credential_form_schemas=self.provider.model_credential_schema.credential_form_schemas
            if self.provider.model_credential_schema
            else [],
        )

        return {
            "current_credential_id": current_credential_id,
            "current_credential_name": current_credential_name,
            "credentials": credentials,
        }

    def _check_custom_model_credential_name_exists(
        self, model_type: ModelType, model: str, credential_name: str, session: Session, exclude_id: str | None = None
    ) -> bool:
        """
        not allowed same name when create or update a credential
        """
        stmt = select(ProviderModelCredential).where(
            ProviderModelCredential.tenant_id == self.tenant_id,
            ProviderModelCredential.provider_name.in_(self._get_provider_names()),
            ProviderModelCredential.model_name == model,
            ProviderModelCredential.model_type == model_type,
            ProviderModelCredential.credential_name == credential_name,
        )
        if exclude_id:
            stmt = stmt.where(ProviderModelCredential.id != exclude_id)
        return session.execute(stmt).scalar_one_or_none() is not None

    def get_custom_model_credential(
        self, model_type: ModelType, model: str, credential_id: str | None
    ) -> dict[str, Any] | None:
        """
        Get custom model credentials.

        :param model_type: model type
        :param model: model name
        :return:
        """
        # If credential_id is provided, return the specific credential
        if credential_id:
            return self._get_specific_custom_model_credential(
                model_type=model_type, model=model, credential_id=credential_id
            )

        for model_configuration in self.custom_configuration.models:
            if (
                model_configuration.model_type == model_type
                and model_configuration.model == model
                and model_configuration.credentials
            ):
                current_credential_id = model_configuration.current_credential_id
                current_credential_name = model_configuration.current_credential_name

                credentials = self.obfuscated_credentials(
                    credentials=model_configuration.credentials,
                    credential_form_schemas=self.provider.model_credential_schema.credential_form_schemas
                    if self.provider.model_credential_schema
                    else [],
                )
                return {
                    "current_credential_id": current_credential_id,
                    "current_credential_name": current_credential_name,
                    "credentials": credentials,
                }
        return None

    def validate_custom_model_credentials(
        self,
        model_type: ModelType,
        model: str,
        credentials: dict[str, Any],
        credential_id: str = "",
    ):
        """
        Validate custom model credentials.

        :param model_type: model type
        :param model: model name
        :param credentials: model credentials dict
        :param credential_id: (Optional)If provided, can use existing credential's hidden api key to validate
        :return:
        """
        with security_audit.validation(
            "model",
            tenant_id=self.tenant_id,
            provider=self.provider.provider,
            model_type=model_type,
            model=model,
        ) as audit:
            provider_credential_secret_variables = self.extract_secret_variables(
                self.provider.model_credential_schema.credential_form_schemas
                if self.provider.model_credential_schema
                else []
            )

            if credential_id:
                with Session(db.engine) as session:
                    try:
                        stmt = select(ProviderModelCredential).where(
                            ProviderModelCredential.id == credential_id,
                            ProviderModelCredential.tenant_id == self.tenant_id,
                            ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                            ProviderModelCredential.model_name == model,
                            ProviderModelCredential.model_type == model_type,
                        )
                        credential_record = session.execute(stmt).scalar_one_or_none()
                        if credential_record is not None:
                            audit.enrich(credential_id=credential_record.id)
                        original_credentials = (
                            json.loads(credential_record.encrypted_config)
                            if credential_record and credential_record.encrypted_config
                            else {}
                        )
                    except JSONDecodeError:
                        original_credentials = {}

                for key, value in credentials.items():
                    if key in provider_credential_secret_variables:
                        if value == HIDDEN_VALUE and key in original_credentials:
                            credentials[key] = encrypter.decrypt_token(
                                tenant_id=self.tenant_id, token=original_credentials[key]
                            )

            model_provider_factory = self.get_model_provider_factory()
            validated_credentials = model_provider_factory.model_credentials_validate(
                provider=self.provider.provider, model_type=model_type, model=model, credentials=credentials
            )

            for key, value in validated_credentials.items():
                if key in provider_credential_secret_variables and isinstance(value, str):
                    validated_credentials[key] = encrypter.encrypt_token(self.tenant_id, value)

            return validated_credentials

    def create_custom_model_credential(
        self, model_type: ModelType, model: str, credentials: dict[str, Any], credential_name: str | None
    ) -> str:
        """
        Create a custom model credential.

        :param model_type: model type
        :param model: model name
        :param credentials: model credentials dict
        :return:
        """
        with Session(db.engine) as pre_session:
            if credential_name:
                if self._check_custom_model_credential_name_exists(
                    model=model, model_type=model_type, credential_name=credential_name, session=pre_session
                ):
                    raise ValueError(f"Model credential with name '{credential_name}' already exists for {model}.")
            else:
                credential_name = self._generate_custom_model_credential_name(
                    model=model, model_type=model_type, session=pre_session
                )

        credentials = self.validate_custom_model_credentials(
            model_type=model_type, model=model, credentials=credentials
        )

        with Session(db.engine) as session:
            provider_model_record = self._get_custom_model_record(model_type=model_type, model=model, session=session)

            try:
                credential = ProviderModelCredential(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    model_name=model,
                    model_type=model_type,
                    encrypted_config=json.dumps(credentials),
                    credential_name=credential_name,
                )
                session.add(credential)
                session.flush()
                new_credential_id = credential.id

                if not provider_model_record:
                    provider_model_record = ProviderModel(
                        tenant_id=self.tenant_id,
                        provider_name=self.provider.provider,
                        model_name=model,
                        model_type=model_type,
                        credential_id=credential.id,
                        is_valid=True,
                    )
                    session.add(provider_model_record)

                session.commit()

                provider_model_credentials_cache = ProviderCredentialsCache(
                    tenant_id=self.tenant_id,
                    identity_id=provider_model_record.id,
                    cache_type=ProviderCredentialsCacheType.MODEL,
                )
                provider_model_credentials_cache.delete()
            except Exception:
                session.rollback()
                raise
        self._invalidate_provider_configuration_cache(
            provider_models=True,
            provider_model_credentials=True,
        )
        return new_credential_id

    def update_custom_model_credential(
        self,
        model_type: ModelType,
        model: str,
        credentials: dict[str, Any],
        credential_name: str | None,
        credential_id: str,
    ) -> None:
        """
        Update a custom model credential.

        :param model_type: model type
        :param model: model name
        :param credentials: model credentials dict
        :param credential_name: credential name
        :param credential_id: credential id
        :return:
        """
        with Session(db.engine) as pre_session:
            if credential_name and self._check_custom_model_credential_name_exists(
                model=model,
                model_type=model_type,
                credential_name=credential_name,
                session=pre_session,
                exclude_id=credential_id,
            ):
                raise ValueError(f"Model credential with name '{credential_name}' already exists for {model}.")

        credentials = self.validate_custom_model_credentials(
            model_type=model_type,
            model=model,
            credentials=credentials,
            credential_id=credential_id,
        )

        load_balancing_configs_changed = False
        with Session(db.engine) as session:
            provider_model_record = self._get_custom_model_record(model_type=model_type, model=model, session=session)

            stmt = select(ProviderModelCredential).where(
                ProviderModelCredential.id == credential_id,
                ProviderModelCredential.tenant_id == self.tenant_id,
                ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                ProviderModelCredential.model_name == model,
                ProviderModelCredential.model_type == model_type,
            )
            credential_record = session.execute(stmt).scalar_one_or_none()
            if not credential_record:
                raise ValueError("Credential record not found.")

            try:
                credential_record.encrypted_config = json.dumps(credentials)
                credential_record.updated_at = naive_utc_now()
                if credential_name:
                    credential_record.credential_name = credential_name
                session.commit()

                if provider_model_record and provider_model_record.credential_id == credential_id:
                    provider_model_credentials_cache = ProviderCredentialsCache(
                        tenant_id=self.tenant_id,
                        identity_id=provider_model_record.id,
                        cache_type=ProviderCredentialsCacheType.MODEL,
                    )
                    provider_model_credentials_cache.delete()

                load_balancing_configs_changed = self._update_load_balancing_configs_with_credential(
                    credential_id=credential_id,
                    credential_record=credential_record,
                    credential_source=CredentialSourceType.CUSTOM_MODEL,
                    session=session,
                )
            except Exception:
                session.rollback()
                raise
        self._invalidate_provider_configuration_cache(
            provider_models=True,
            provider_model_credentials=True,
            provider_load_balancing_configs=load_balancing_configs_changed,
        )

    def delete_custom_model_credential(self, model_type: ModelType, model: str, credential_id: str):
        """
        Delete a saved provider credential (by credential_id).

        :param credential_id: credential id
        :return:
        """
        load_balancing_configs_changed = False
        with Session(db.engine) as session:
            stmt = select(ProviderModelCredential).where(
                ProviderModelCredential.id == credential_id,
                ProviderModelCredential.tenant_id == self.tenant_id,
                ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                ProviderModelCredential.model_name == model,
                ProviderModelCredential.model_type.in_(_model_type_db_literals(model_type)),
            )
            credential_record = session.execute(stmt).scalar_one_or_none()
            if not credential_record:
                fallback_stmt = select(ProviderModelCredential).where(
                    ProviderModelCredential.id == credential_id,
                    ProviderModelCredential.tenant_id == self.tenant_id,
                    ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                )
                credential_record = session.execute(fallback_stmt).scalar_one_or_none()
                if not credential_record:
                    raise ValueError("Credential record not found.")

                model = credential_record.model_name
                model_type = ModelType(credential_record.model_type)

            lb_stmt = select(LoadBalancingModelConfig).where(
                LoadBalancingModelConfig.tenant_id == self.tenant_id,
                LoadBalancingModelConfig.provider_name.in_(self._get_provider_names()),
                LoadBalancingModelConfig.credential_id == credential_id,
                LoadBalancingModelConfig.credential_source_type == CredentialSourceType.CUSTOM_MODEL,
            )
            lb_configs_using_credential = session.execute(lb_stmt).scalars().all()
            load_balancing_configs_changed = bool(lb_configs_using_credential)

            try:
                for lb_config in lb_configs_using_credential:
                    lb_credentials_cache = ProviderCredentialsCache(
                        tenant_id=self.tenant_id,
                        identity_id=lb_config.id,
                        cache_type=ProviderCredentialsCacheType.LOAD_BALANCING_MODEL,
                    )
                    lb_credentials_cache.delete()
                    session.delete(lb_config)

                # Check if this is the currently active credential
                provider_model_record = self._get_custom_model_record(model_type, model, session=session)

                # Check available credentials count BEFORE deleting
                # if this is the last credential, we need to delete the custom model record
                count_stmt = select(func.count(ProviderModelCredential.id)).where(
                    ProviderModelCredential.tenant_id == self.tenant_id,
                    ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                    ProviderModelCredential.model_name == model,
                    ProviderModelCredential.model_type.in_(_model_type_db_literals(model_type)),
                )
                available_credentials_count = session.execute(count_stmt).scalar() or 0
                session.delete(credential_record)

                model_credentials_cache_identity_id: str | None = None
                if provider_model_record and (
                    available_credentials_count <= 1 or provider_model_record.credential_id == credential_id
                ):
                    model_credentials_cache_identity_id = provider_model_record.id

                if provider_model_record and available_credentials_count <= 1:
                    # If all credentials are deleted, delete the custom model record
                    session.delete(provider_model_record)
                elif provider_model_record and provider_model_record.credential_id == credential_id:
                    provider_model_record.credential_id = None
                    provider_model_record.updated_at = naive_utc_now()

                if model_credentials_cache_identity_id:
                    provider_model_credentials_cache = ProviderCredentialsCache(
                        tenant_id=self.tenant_id,
                        identity_id=model_credentials_cache_identity_id,
                        cache_type=ProviderCredentialsCacheType.MODEL,
                    )
                    provider_model_credentials_cache.delete()

                session.commit()

            except Exception:
                session.rollback()
                raise
        self._invalidate_provider_configuration_cache(
            provider_models=True,
            provider_model_credentials=True,
            provider_load_balancing_configs=load_balancing_configs_changed,
        )

    def add_model_credential_to_model(self, model_type: ModelType, model: str, credential_id: str):
        """
        if model list exist this custom model, switch the custom model credential.
        if model list not exist this custom model, use the credential to add a new custom model record.

        :param model_type: model type
        :param model: model name
        :param credential_id: credential id
        :return:
        """
        with Session(db.engine) as session:
            stmt = select(ProviderModelCredential).where(
                ProviderModelCredential.id == credential_id,
                ProviderModelCredential.tenant_id == self.tenant_id,
                ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                ProviderModelCredential.model_name == model,
                ProviderModelCredential.model_type == model_type,
            )
            credential_record = session.execute(stmt).scalar_one_or_none()
            if not credential_record:
                raise ValueError("Credential record not found.")

            # validate custom model config
            provider_model_record = self._get_custom_model_record(model_type=model_type, model=model, session=session)

            if not provider_model_record:
                # create provider model record
                provider_model_record = ProviderModel(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    model_name=model,
                    model_type=model_type,
                    is_valid=True,
                    credential_id=credential_id,
                )
            else:
                if provider_model_record.credential_id == credential_record.id:
                    raise ValueError("Can't add same credential")
                provider_model_record.credential_id = credential_record.id
                provider_model_record.updated_at = naive_utc_now()

                # clear cache
                provider_model_credentials_cache = ProviderCredentialsCache(
                    tenant_id=self.tenant_id,
                    identity_id=provider_model_record.id,
                    cache_type=ProviderCredentialsCacheType.MODEL,
                )
                provider_model_credentials_cache.delete()

            session.add(provider_model_record)
            session.commit()
        self._invalidate_provider_configuration_cache(provider_models=True)

    def switch_custom_model_credential(
        self, model_type: ModelType, model: str, credential_id: str, *, initialize_if_missing: bool = False
    ):
        """Select a saved credential scoped to this workspace, provider, and model.

        Enterprise activation may initialize a missing model. If another writer
        initializes it first, accept an identical active selection or raise a
        retryable conflict while preserving the committed selection.
        """
        with Session(db.engine) as session:
            stmt = select(ProviderModelCredential).where(
                ProviderModelCredential.id == credential_id,
                ProviderModelCredential.tenant_id == self.tenant_id,
                ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                ProviderModelCredential.model_name == model,
                ProviderModelCredential.model_type == model_type,
            )
            credential_record = session.execute(stmt).scalar_one_or_none()
            if not credential_record:
                raise ValueError("Credential record not found.")

            provider_model_record = self._get_custom_model_record(model_type=model_type, model=model, session=session)
            initializing = provider_model_record is None
            if provider_model_record is None:
                if not initialize_if_missing:
                    raise ValueError("The custom model record not found.")
                provider_model_record = ProviderModel(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    model_name=model,
                    model_type=model_type,
                    is_valid=True,
                )

            provider_model_record.credential_id = credential_record.id
            if initialize_if_missing:
                provider_model_record.is_valid = True
            provider_model_record.updated_at = naive_utc_now()
            session.add(provider_model_record)
            try:
                session.commit()
            except IntegrityError as exc:
                session.rollback()
                if not initializing or not _is_activation_insert_conflict(
                    exc,
                    table="provider_models",
                    constraint="unique_provider_model_name",
                    columns=("tenant_id", "provider_name", "model_name", "model_type"),
                ):
                    raise

                provider_model_record = self._get_custom_model_record(
                    model_type=model_type, model=model, session=session
                )
                if (
                    provider_model_record is None
                    or provider_model_record.credential_id != credential_id
                    or not provider_model_record.is_valid
                ):
                    raise CredentialActivationConflictError() from exc
            provider_model_record_id = provider_model_record.id

        ProviderCredentialsCache(
            tenant_id=self.tenant_id,
            identity_id=provider_model_record_id,
            cache_type=ProviderCredentialsCacheType.MODEL,
        ).delete()
        self._invalidate_provider_configuration_cache(provider_models=True)

    def delete_custom_model(self, model_type: ModelType, model: str):
        """
        Delete a custom model together with its model-scoped credentials and
        custom-model load-balancing configs.

        Preconditions: ``model_type`` and ``model`` are trusted internal references
        naming a custom model in this tenant's provider names; rows outside that scope
        (other models, provider-source credentials and load-balancing configs) are
        untouched. When no list record exists the call is a no-op.
        Postconditions: the ``ProviderModel`` record, every ``ProviderModelCredential``
        saved for the model, and every ``CUSTOM_MODEL`` ``LoadBalancingModelConfig``
        referencing the model are deleted in one transaction; the affected credentials
        caches are dropped and the provider configuration cache is invalidated for
        provider models and credentials, and for load-balancing configs when any were
        deleted. On failure the transaction rolls back and no cache is invalidated.

        :param model_type: model type
        :param model: model name
        :return:
        """
        provider_models_changed = False
        load_balancing_configs_changed = False
        with Session(db.engine) as session:
            # get provider model
            provider_model_record = self._get_custom_model_record(model_type=model_type, model=model, session=session)

            if provider_model_record:
                credential_records = (
                    session.execute(
                        select(ProviderModelCredential).where(
                            ProviderModelCredential.tenant_id == self.tenant_id,
                            ProviderModelCredential.provider_name.in_(self._get_provider_names()),
                            ProviderModelCredential.model_name == model,
                            ProviderModelCredential.model_type.in_(_model_type_db_literals(model_type)),
                        )
                    )
                    .scalars()
                    .all()
                )

                lb_stmt = select(LoadBalancingModelConfig).where(
                    LoadBalancingModelConfig.tenant_id == self.tenant_id,
                    LoadBalancingModelConfig.provider_name.in_(self._get_provider_names()),
                    LoadBalancingModelConfig.model_name == model,
                    LoadBalancingModelConfig.model_type.in_(_model_type_db_literals(model_type)),
                    LoadBalancingModelConfig.credential_source_type == CredentialSourceType.CUSTOM_MODEL,
                )
                lb_configs = session.execute(lb_stmt).scalars().all()
                load_balancing_configs_changed = bool(lb_configs)

                for lb_config in lb_configs:
                    lb_credentials_cache = ProviderCredentialsCache(
                        tenant_id=self.tenant_id,
                        identity_id=lb_config.id,
                        cache_type=ProviderCredentialsCacheType.LOAD_BALANCING_MODEL,
                    )
                    lb_credentials_cache.delete()
                    session.delete(lb_config)

                for credential_record in credential_records:
                    session.delete(credential_record)

                session.delete(provider_model_record)
                session.commit()
                provider_models_changed = True

                provider_model_credentials_cache = ProviderCredentialsCache(
                    tenant_id=self.tenant_id,
                    identity_id=provider_model_record.id,
                    cache_type=ProviderCredentialsCacheType.MODEL,
                )

                provider_model_credentials_cache.delete()
        if provider_models_changed:
            self._invalidate_provider_configuration_cache(
                provider_models=True,
                provider_model_credentials=True,
                provider_load_balancing_configs=load_balancing_configs_changed,
            )

    def _get_provider_model_setting(
        self, model_type: ModelType, model: str, session: Session
    ) -> ProviderModelSetting | None:
        """
        Get provider model setting.
        """
        stmt = select(ProviderModelSetting).where(
            ProviderModelSetting.tenant_id == self.tenant_id,
            ProviderModelSetting.provider_name.in_(self._get_provider_names()),
            ProviderModelSetting.model_type.in_(_model_type_db_literals(model_type)),
            ProviderModelSetting.model_name == model,
        )
        return session.execute(stmt).scalars().first()

    def enable_model(self, model_type: ModelType, model: str) -> ProviderModelSetting:
        """
        Enable model.
        :param model_type: model type
        :param model: model name
        :return:
        """
        with Session(db.engine) as session:
            model_setting = self._get_provider_model_setting(model_type=model_type, model=model, session=session)

            if model_setting:
                model_setting.enabled = True
                model_setting.updated_at = naive_utc_now()

            else:
                model_setting = ProviderModelSetting(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    model_type=model_type,
                    model_name=model,
                    enabled=True,
                )
                session.add(model_setting)
            session.commit()
        self._invalidate_provider_configuration_cache(provider_model_settings=True)

        return model_setting

    def disable_model(self, model_type: ModelType, model: str) -> ProviderModelSetting:
        """
        Disable model.
        :param model_type: model type
        :param model: model name
        :return:
        """
        with Session(db.engine) as session:
            model_setting = self._get_provider_model_setting(model_type=model_type, model=model, session=session)

            if model_setting:
                model_setting.enabled = False
                model_setting.updated_at = naive_utc_now()
            else:
                model_setting = ProviderModelSetting(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    model_type=model_type,
                    model_name=model,
                    enabled=False,
                )
                session.add(model_setting)
            session.commit()
        self._invalidate_provider_configuration_cache(provider_model_settings=True)

        return model_setting

    def get_provider_model_setting(self, model_type: ModelType, model: str) -> ProviderModelSetting | None:
        """
        Get provider model setting.
        :param model_type: model type
        :param model: model name
        :return:
        """
        with Session(db.engine) as session:
            return self._get_provider_model_setting(model_type=model_type, model=model, session=session)

    def enable_model_load_balancing(self, model_type: ModelType, model: str) -> ProviderModelSetting:
        """
        Enable model load balancing.
        :param model_type: model type
        :param model: model name
        :return:
        """

        model_provider_id = ModelProviderID(self.provider.provider)
        provider_names = [self.provider.provider]
        if model_provider_id.is_langgenius():
            provider_names.append(model_provider_id.provider_name)

        with Session(db.engine) as session:
            stmt = select(func.count(LoadBalancingModelConfig.id)).where(
                LoadBalancingModelConfig.tenant_id == self.tenant_id,
                LoadBalancingModelConfig.provider_name.in_(provider_names),
                LoadBalancingModelConfig.model_type == model_type,
                LoadBalancingModelConfig.model_name == model,
            )
            load_balancing_config_count = session.execute(stmt).scalar() or 0
            if load_balancing_config_count <= 1:
                raise ValueError("Model load balancing configuration must be more than 1.")

            model_setting = self._get_provider_model_setting(model_type=model_type, model=model, session=session)

            if model_setting:
                model_setting.load_balancing_enabled = True
                model_setting.updated_at = naive_utc_now()
            else:
                model_setting = ProviderModelSetting(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    model_type=model_type,
                    model_name=model,
                    load_balancing_enabled=True,
                )
                session.add(model_setting)
            session.commit()
        self._invalidate_provider_configuration_cache(provider_model_settings=True)

        return model_setting

    def disable_model_load_balancing(self, model_type: ModelType, model: str) -> ProviderModelSetting:
        """
        Disable model load balancing.
        :param model_type: model type
        :param model: model name
        :return:
        """

        with Session(db.engine) as session:
            model_setting = self._get_provider_model_setting(model_type=model_type, model=model, session=session)

            if model_setting:
                model_setting.load_balancing_enabled = False
                model_setting.updated_at = naive_utc_now()
            else:
                model_setting = ProviderModelSetting(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    model_type=model_type,
                    model_name=model,
                    load_balancing_enabled=False,
                )
                session.add(model_setting)
            session.commit()
        self._invalidate_provider_configuration_cache(provider_model_settings=True)

        return model_setting

    def get_model_type_instance(self, model_type: ModelType) -> AIModel:
        """
        Get current model type instance.

        :param model_type: model type
        :return:
        """
        if self._bound_model_runtime is not None:
            model_runtime = self._bound_model_runtime
        else:
            model_runtime, _ = self._get_runtime_and_provider_factory()

        provider_schema = self._cached_provider_schema or self.provider

        return create_model_type_instance(
            runtime=model_runtime,
            provider_schema=provider_schema,
            model_type=model_type,
        )

    def get_model_schema(
        self, model_type: ModelType, model: str, credentials: dict[str, Any] | None
    ) -> AIModelEntity | None:
        """Get model schema with the request-bound runtime and canonical provider id."""
        model_runtime = self._get_model_runtime()
        return model_runtime.get_model_schema(
            provider=self.provider.provider,
            model_type=model_type,
            model=model,
            credentials=credentials or {},
        )

    def switch_preferred_provider_type(self, provider_type: ProviderType, session: Session | None = None) -> bool:
        """
        Switch preferred provider type.
        :param provider_type:
        :return:
        """
        if provider_type == self.preferred_provider_type:
            return False

        if provider_type == ProviderType.SYSTEM and not self.system_configuration.enabled:
            return False

        def _switch(s: Session) -> bool:
            stmt = select(TenantPreferredModelProvider).where(
                TenantPreferredModelProvider.tenant_id == self.tenant_id,
                TenantPreferredModelProvider.provider_name.in_(self._get_provider_names()),
            )
            preferred_model_provider = s.execute(stmt).scalars().first()

            if preferred_model_provider:
                preferred_model_provider.preferred_provider_type = provider_type
            else:
                preferred_model_provider = TenantPreferredModelProvider(
                    tenant_id=self.tenant_id,
                    provider_name=self.provider.provider,
                    preferred_provider_type=provider_type,
                )
                s.add(preferred_model_provider)
            s.commit()
            return True

        if session:
            return _switch(session)
        else:
            with Session(db.engine) as session:
                changed = _switch(session)
            if changed:
                self._invalidate_provider_configuration_cache(preferred_model_providers=True)
            return changed

    def extract_secret_variables(self, credential_form_schemas: list[CredentialFormSchema]) -> list[str]:
        """
        Extract secret input form variables.

        :param credential_form_schemas:
        :return:
        """
        secret_input_form_variables = []
        for credential_form_schema in credential_form_schemas:
            if credential_form_schema.type == FormType.SECRET_INPUT:
                secret_input_form_variables.append(credential_form_schema.variable)

        return secret_input_form_variables

    def obfuscated_credentials(self, credentials: dict[str, Any], credential_form_schemas: list[CredentialFormSchema]):
        """
        Obfuscated credentials.

        :param credentials: credentials
        :param credential_form_schemas: credential form schemas
        :return:
        """
        # Get provider credential secret variables
        credential_secret_variables = self.extract_secret_variables(credential_form_schemas)

        # Obfuscate provider credentials
        copy_credentials = credentials.copy()
        for key, value in copy_credentials.items():
            if key in credential_secret_variables:
                copy_credentials[key] = encrypter.obfuscated_token(value)

        return copy_credentials

    def get_provider_model(
        self, model_type: ModelType, model: str, only_active: bool = False
    ) -> ModelWithProviderEntity | None:
        """
        Get provider model.
        :param model_type: model type
        :param model: model name
        :param only_active: return active model only
        :return:
        """
        provider_models = self.get_provider_models(model_type, only_active, model)

        for provider_model in provider_models:
            if provider_model.model == model:
                return provider_model

        return None

    def require_current_system_quota(self) -> QuotaConfiguration:
        """Return the enabled workspace bucket, regardless of balance, or reject the System route."""
        system = self.system_configuration
        quota = current_quota_configuration(system)
        if not system.enabled or quota is None:
            raise QuotaExceededError(f"Model provider {self.provider.provider} quota exceeded.")
        return quota

    def _system_offers_model(self, quota: QuotaConfiguration, model_type: ModelType, model: str) -> bool:
        """Given the selected bucket, check the exact ID before looking up the requested provider capability."""
        allowed_names = quota.allowed_model_names
        if allowed_names is not None and model not in allowed_names:
            return False
        schemas = self._system_model_schemas((model_type,), self._get_provider_schema(), {model}, quota)
        return next(schemas, None) is not None

    def require_enabled_system_model(self, model_type: ModelType, model: str) -> None:
        """Require the selected bucket to offer the requested, workspace-enabled model, regardless of balance."""
        if not self._system_offers_model(self.require_current_system_quota(), model_type, model):
            raise ModelCurrentlyNotSupportError(f"System model {model_type.value}/{model} is not allowed.")
        self._require_model_enabled(model_type, model)

    def get_provider_models(
        self, model_type: ModelType | None = None, only_active: bool = False, model: str | None = None
    ) -> list[ModelWithProviderEntity]:
        """
        Get provider models. A catalog listing includes zero-credit hosted models even
        when the rest of the provider has fallen back to Custom. Named lookups use
        the supplied route and honor the same enablement and allowlist rules.
        :param model_type: model type
        :param only_active: only active models
        :param model: model name
        :return:
        """
        provider_schema = self._get_provider_schema()

        model_types: list[ModelType] = []
        if model_type:
            model_types.append(model_type)
        else:
            model_types = list(provider_schema.supported_model_types)

        model_setting_map: defaultdict[ModelType, dict[str, ModelSettings]] = defaultdict(dict)
        for setting in self.model_settings:
            model_setting_map[setting.model_type][setting.model] = setting

        if self.using_provider_type == ProviderType.SYSTEM:
            provider_models = self._get_system_provider_models(
                model_types=model_types,
                provider_schema=provider_schema,
                model_setting_map=model_setting_map,
                model_names={model} if model else None,
                quota=current_quota_configuration(self.system_configuration),
            )
        else:
            provider_models = self._get_custom_provider_models(
                model_types=model_types,
                provider_schema=provider_schema,
                model_setting_map=model_setting_map,
                model=model,
            )
            if model is None and (quota := _exhausted_hosted_credit_fallback(self)) is not None:
                candidates = quota.allowed_model_names or {schema.model for schema in provider_schema.models}
                hosted_names = {name for name in candidates if quota.hosted_credit_cost(name) == 0}
                if hosted_names:
                    hosted = {
                        (entry.model_type, entry.model): entry
                        for entry in self._get_system_provider_models(
                            model_types, provider_schema, model_setting_map, hosted_names, quota
                        )
                    }
                    # Replace in place: an unpositioned catalog's first active model can become the workspace default.
                    custom_keys = {(entry.model_type, entry.model) for entry in provider_models}
                    provider_models = [hosted.get((entry.model_type, entry.model), entry) for entry in provider_models]
                    provider_models.extend(entry for key, entry in hosted.items() if key not in custom_keys)

        if only_active:
            provider_models = [m for m in provider_models if m.status == ModelStatus.ACTIVE]

        # resort provider_models
        # Optimize sorting logic: first sort by provider.position order, then by model_type.value
        # Get the position list for model types (retrieve only once for better performance)
        model_type_positions = {}
        if hasattr(self.provider, "position") and self.provider.position:
            model_type_positions = self.provider.position

        def get_sort_key(model: ModelWithProviderEntity):
            # Get the position list for the current model type
            positions = model_type_positions.get(model.model_type.value, [])

            # If the model name is in the position list, use its index for sorting
            # Otherwise use a large value (list length) to place undefined models at the end
            position_index = positions.index(model.model) if model.model in positions else len(positions)

            # Return composite sort key: (model_type value, model position index)
            return (model.model_type.value, position_index)

        # Deduplicate
        provider_models = list({(m.model, m.model_type, m.fetch_from): m for m in provider_models}.values())

        # Sort using the composite sort key
        return sorted(provider_models, key=get_sort_key)

    def _get_system_provider_models(
        self,
        model_types: Sequence[ModelType],
        provider_schema: ProviderEntity,
        model_setting_map: dict[ModelType, dict[str, ModelSettings]],
        model_names: set[str] | None,
        quota: QuotaConfiguration | None,
    ) -> list[ModelWithProviderEntity]:
        """Build the System catalog for the selected bucket, types, and optional exact names.

        Bucket allowlists are name-based. Model identity comes from the provider schema (or an
        explicitly hosted deployment's schema), not from a matching name in workspace credentials.
        """
        if not self.system_configuration.enabled or quota is None:
            return []
        allowed_names = quota.allowed_model_names
        entries = []
        for schema in self._system_model_schemas(model_types, provider_schema, model_names, quota):
            setting = model_setting_map.get(schema.model_type, {}).get(schema.model)
            status = ModelStatus.DISABLED if setting is not None and not setting.enabled else ModelStatus.ACTIVE
            if allowed_names is not None:
                if schema.model not in allowed_names:
                    status = ModelStatus.NO_PERMISSION
                elif not quota.is_valid and quota.hosted_credit_cost(schema.model) != 0:
                    status = ModelStatus.QUOTA_EXCEEDED
            entries.append(
                ModelWithProviderEntity(
                    model=schema.model,
                    label=schema.label,
                    model_type=schema.model_type,
                    features=schema.features,
                    fetch_from=schema.fetch_from,
                    model_properties=schema.model_properties,
                    deprecated=schema.deprecated,
                    provider=SimpleModelProviderEntity(self.provider),
                    status=status,
                )
            )
        return entries

    def _system_model_schemas(
        self,
        model_types: Sequence[ModelType],
        provider_schema: ProviderEntity,
        model_names: set[str] | None,
        quota: QuotaConfiguration,
    ) -> Iterator[AIModelEntity]:
        """Yield matching provider schemas for discovery or invocation, without using workspace credentials."""

        def matches(schema: AIModelEntity) -> bool:
            return schema.model_type in model_types and (model_names is None or schema.model in model_names)

        yield from filter(matches, provider_schema.models)
        if self._get_original_provider_configurate_methods() == [ConfigurateMethod.CUSTOMIZABLE_MODEL]:
            for deployment in quota.restrict_models:
                if model_names is None or deployment.model in model_names:
                    schema = self._get_hosted_deployment_schema(deployment)
                    if schema is not None and matches(schema):
                        yield schema

    def _get_hosted_deployment_schema(self, deployment: RestrictModel) -> AIModelEntity | None:
        """Resolve a customizable provider's declared deployment with hosted credentials; omit unavailable schemas."""
        credentials = dict(self.system_configuration.credentials or {})
        if deployment.base_model_name:
            credentials["base_model_name"] = deployment.base_model_name
        try:
            schema = self.get_model_schema(
                model_type=deployment.model_type, model=deployment.model, credentials=credentials
            )
        except Exception as ex:
            security_audit.failure(logger, "model.schema_failed", ex, level=logging.WARNING, model=deployment.model)
            return None
        return schema.model_copy(update={"fetch_from": FetchFrom.PREDEFINED_MODEL}) if schema else None

    def _get_custom_provider_models(
        self,
        model_types: Sequence[ModelType],
        provider_schema: ProviderEntity,
        model_setting_map: dict[ModelType, dict[str, ModelSettings]],
        model: str | None = None,
    ) -> list[ModelWithProviderEntity]:
        """
        Get custom provider models.

        :param model_types: model types
        :param provider_schema: provider schema
        :param model_setting_map: model setting map
        :return:
        """
        provider_models = []

        credentials = None
        if self.custom_configuration.provider:
            credentials = self.custom_configuration.provider.credentials

        requested_predefined_model = False
        if model:
            requested_predefined_model = any(
                predefined_model.model_type in model_types and predefined_model.model == model
                for predefined_model in provider_schema.models
            )

        for model_type in model_types:
            if model_type not in self.provider.supported_model_types:
                continue

            for m in provider_schema.models:
                if m.model_type != model_type:
                    continue
                if requested_predefined_model and model and m.model != model:
                    continue

                status = ModelStatus.ACTIVE if credentials else ModelStatus.NO_CONFIGURE
                load_balancing_enabled = False
                has_invalid_load_balancing_configs = False
                if m.model_type in model_setting_map and m.model in model_setting_map[m.model_type]:
                    model_setting = model_setting_map[m.model_type][m.model]
                    if model_setting.enabled is False:
                        status = ModelStatus.DISABLED

                    provider_model_lb_configs = [
                        config
                        for config in model_setting.load_balancing_configs
                        if config.credential_source_type != CredentialSourceType.CUSTOM_MODEL
                    ]

                    load_balancing_enabled = model_setting.load_balancing_enabled
                    # when the user enable load_balancing but available configs are less than 2 display warning
                    has_invalid_load_balancing_configs = load_balancing_enabled and len(provider_model_lb_configs) < 2

                provider_models.append(
                    ModelWithProviderEntity(
                        model=m.model,
                        label=m.label,
                        model_type=m.model_type,
                        features=m.features,
                        fetch_from=m.fetch_from,
                        model_properties=m.model_properties,
                        deprecated=m.deprecated,
                        provider=SimpleModelProviderEntity(self.provider),
                        status=status,
                        load_balancing_enabled=load_balancing_enabled,
                        has_invalid_load_balancing_configs=has_invalid_load_balancing_configs,
                    )
                )

        # custom models
        for model_configuration in self.custom_configuration.models:
            if model_configuration.model_type not in model_types:
                continue
            if model_configuration.unadded_to_model_list:
                continue
            if model and model != model_configuration.model:
                continue
            try:
                custom_model_schema = self.get_model_schema(
                    model_type=model_configuration.model_type,
                    model=model_configuration.model,
                    credentials=model_configuration.credentials,
                )
            except Exception as ex:
                security_audit.failure(
                    logger, "model.schema_failed", ex, level=logging.WARNING, model=model_configuration.model
                )
                continue

            if not custom_model_schema:
                continue

            status = ModelStatus.ACTIVE
            load_balancing_enabled = False
            has_invalid_load_balancing_configs = False
            if (
                custom_model_schema.model_type in model_setting_map
                and custom_model_schema.model in model_setting_map[custom_model_schema.model_type]
            ):
                model_setting = model_setting_map[custom_model_schema.model_type][custom_model_schema.model]
                if model_setting.enabled is False:
                    status = ModelStatus.DISABLED

                custom_model_lb_configs = [
                    config
                    for config in model_setting.load_balancing_configs
                    if config.credential_source_type != CredentialSourceType.PROVIDER
                ]

                load_balancing_enabled = model_setting.load_balancing_enabled
                # when the user enable load_balancing but available configs are less than 2 display warning
                has_invalid_load_balancing_configs = load_balancing_enabled and len(custom_model_lb_configs) < 2

            if len(model_configuration.available_model_credentials) > 0 and not model_configuration.credentials:
                status = ModelStatus.CREDENTIAL_REMOVED

            provider_models.append(
                ModelWithProviderEntity(
                    model=custom_model_schema.model,
                    label=custom_model_schema.label,
                    model_type=custom_model_schema.model_type,
                    features=custom_model_schema.features,
                    fetch_from=FetchFrom.CUSTOMIZABLE_MODEL,
                    model_properties=custom_model_schema.model_properties,
                    deprecated=custom_model_schema.deprecated,
                    provider=SimpleModelProviderEntity(self.provider),
                    status=status,
                    load_balancing_enabled=load_balancing_enabled,
                    has_invalid_load_balancing_configs=has_invalid_load_balancing_configs,
                )
            )

        return provider_models


class ProviderConfigurations(BaseModel):
    """
    Model class for provider configuration dict.
    """

    tenant_id: str
    configurations: dict[str, ProviderConfiguration] = Field(default_factory=dict)

    def __init__(self, tenant_id: str):
        super().__init__(tenant_id=tenant_id)

    def get_models(
        self, provider: str | None = None, model_type: ModelType | None = None, only_active: bool = False
    ) -> list[ModelWithProviderEntity]:
        """
        Get available models.

        If preferred provider type is `system`:
          Get the current **system mode** if provider supported,
          if all system modes are not available (no quota), it is considered to be the **custom credential mode**.
          If there is no model configured in custom mode, it is treated as no_configure.
        system > custom > no_configure

        If preferred provider type is `custom`:
          If custom credentials are configured, it is treated as custom mode.
          Otherwise, get the current **system mode** if supported,
          If all system modes are not available (no quota), it is treated as no_configure.
        custom > system > no_configure

        If real mode is `system`, use system credentials to get models,
          paid quotas > provider free quotas > system free quotas
          include pre-defined models (exclude GPT-4, status marked as `no_permission`).
        If real mode is `custom`, use workspace custom credentials to get models,
          include pre-defined models, custom models(manual append).
        If real mode is `no_configure`, only return pre-defined models from `model runtime`.
          (model status marked as `no_configure` if preferred provider type is `custom` otherwise `quota_exceeded`)
        model status marked as `active` is available.

        :param provider: provider name
        :param model_type: model type
        :param only_active: only active models
        :return:
        """
        all_models = []
        for provider_configuration in self.values():
            if provider and provider_configuration.provider.provider != provider:
                continue

            all_models.extend(provider_configuration.get_provider_models(model_type, only_active))

        return all_models

    def to_list(self) -> list[ProviderConfiguration]:
        """
        Convert to list.

        :return:
        """
        return list(self.values())

    def __getitem__(self, key):
        if "/" not in key:
            key = str(ModelProviderID(key))

        return self.configurations[key]

    def __setitem__(self, key, value):
        self.configurations[key] = value

    def __contains__(self, key):
        if "/" not in key:
            key = str(ModelProviderID(key))
        return key in self.configurations

    @override
    def __iter__(self):
        # Return an iterator of (key, value) tuples to match BaseModel's __iter__
        yield from self.configurations.items()

    def values(self) -> Iterator[ProviderConfiguration]:
        return iter(self.configurations.values())

    def get(self, key, default=None) -> ProviderConfiguration | None:
        if "/" not in key:
            key = str(ModelProviderID(key))

        return self.configurations.get(key, default)


class ProviderModelBundle(BaseModel):
    """
    Provider model bundle.
    """

    configuration: ProviderConfiguration
    model_type_instance: AIModel

    # pydantic configs
    model_config = ConfigDict(arbitrary_types_allowed=True, protected_namespaces=())


def bind_model_route(bundle: ProviderModelBundle, model: str) -> ProviderModelBundle:
    """Bind the named model's credential route without mutating a shared bundle or its runtime."""
    route = configuration_for_model(bundle.configuration, bundle.model_type_instance.model_type, model)
    if route is bundle.configuration:
        return bundle
    return bundle.model_copy(update={"configuration": route})
