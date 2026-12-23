from __future__ import annotations

import json
import logging
from collections.abc import Callable, Generator, Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, PropertyMock, patch

import pytest
from psycopg2.errors import UniqueViolation
from pymysql.err import IntegrityError as MySQLIntegrityError
from sqlalchemy import Engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from constants import HIDDEN_VALUE
from core.entities import provider_configuration as provider_configuration_module
from core.entities.model_entities import ModelStatus, ProviderModelWithStatusEntity
from core.entities.provider_configuration import ProviderConfiguration, ProviderConfigurations
from core.entities.provider_configuration import (
    SystemConfigurationStatus as _provider_configuration_SystemConfigurationStatus,
)
from core.entities.provider_entities import (
    CredentialConfiguration,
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
from core.entities.provider_entities import (
    SystemConfigurationStatus as _entities_provider_configuration_SystemConfigurationStatus,
)
from core.helper.model_provider_cache import ProviderCredentialsCacheType
from core.plugin.impl.model_runtime_factory import PluginModelAssembly, create_model_type_instance
from enums.provider import ProviderQuotaType
from extensions.ext_database import db
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import AIModelEntity, FetchFrom, ModelType
from graphon.model_runtime.entities.provider_entities import (
    ConfigurateMethod,
    CredentialFormSchema,
    FieldModelSchema,
    FormOption,
    FormType,
    ModelCredentialSchema,
    ProviderCredentialSchema,
    ProviderEntity,
)
from graphon.model_runtime.model_providers.base.large_language_model import LargeLanguageModel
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


@pytest.mark.parametrize(
    ("original", "expected"),
    [
        pytest.param(UniqueViolation(), False, id="postgres-unknown-constraint"),
        pytest.param(
            MySQLIntegrityError(1062, "Duplicate entry for key 'providers.unique_provider_name_type_quota'"),
            True,
            id="mysql-matching-constraint",
        ),
        pytest.param(
            MySQLIntegrityError(1062, "Duplicate entry for key 'providers.PRIMARY'"),
            False,
            id="mysql-unrelated-constraint",
        ),
        pytest.param(MySQLIntegrityError(1048, "Column cannot be null"), False, id="mysql-not-duplicate"),
        pytest.param(ValueError("Unknown driver error"), False, id="unknown-driver"),
    ],
)
def test_activation_insert_conflict_is_scoped_to_the_target_constraint(original: Exception, expected: bool) -> None:
    """Only a duplicate target record is safe to reconcile as a concurrent activation."""
    error = IntegrityError(None, None, original)
    assert (
        provider_configuration_module._is_activation_insert_conflict(
            error,
            table="providers",
            constraint="unique_provider_name_type_quota",
            columns=("tenant_id", "provider_name", "provider_type", "quota_type"),
        )
        is expected
    )


def _build_provider_configuration(*, provider_name: str = "openai") -> ProviderConfiguration:
    provider_entity = ProviderEntity(
        provider=provider_name,
        label=I18nObject(en_US="OpenAI"),
        supported_model_types=[ModelType.LLM],
        configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
    )
    system_configuration = SystemConfiguration(
        enabled=True,
        credentials={"api_key": "test-key"},
        current_quota_type=ProviderQuotaType.TRIAL,
        quota_configurations=[
            QuotaConfiguration(
                quota_type=ProviderQuotaType.TRIAL,
                quota_unit=QuotaUnit.TOKENS,
                quota_limit=1_000,
                quota_used=0,
                is_valid=True,
                restrict_models=[],
            )
        ],
    )
    with patch("core.entities.provider_configuration.original_provider_configurate_methods", dict[str, object]()):
        return ProviderConfiguration(
            tenant_id="tenant-1",
            provider=provider_entity,
            preferred_provider_type=ProviderType.SYSTEM,
            using_provider_type=ProviderType.SYSTEM,
            system_configuration=system_configuration,
            custom_configuration=CustomConfiguration(provider=None, models=[]),
            model_settings=[],
        )


def _build_ai_model(name: str, *, model_type: ModelType = ModelType.LLM) -> AIModelEntity:
    return AIModelEntity(
        model=name,
        label=I18nObject(en_US=name),
        model_type=model_type,
        fetch_from=FetchFrom.PREDEFINED_MODEL,
        model_properties={},
    )


def _build_provider_model(name: str) -> ProviderModelWithStatusEntity:
    return ProviderModelWithStatusEntity(**_build_ai_model(name).model_dump(), status=ModelStatus.ACTIVE)


def _build_secret_provider_schema() -> ProviderCredentialSchema:
    return ProviderCredentialSchema(
        credential_form_schemas=[
            CredentialFormSchema(
                variable="openai_api_key",
                label=I18nObject(en_US="API Key"),
                type=FormType.SECRET_INPUT,
            )
        ]
    )


def _build_secret_model_schema() -> ModelCredentialSchema:
    return ModelCredentialSchema(
        model=FieldModelSchema(label=I18nObject(en_US="Model")),
        credential_form_schemas=[
            CredentialFormSchema(
                variable="openai_api_key",
                label=I18nObject(en_US="API Key"),
                type=FormType.SECRET_INPUT,
            )
        ],
    )


def _provider_credential(
    session: Session,
    *,
    name: str = "API KEY 1",
    tenant_id: str = "tenant-1",
    provider_name: str = "openai",
    encrypted_config: str = "{}",
) -> ProviderCredential:
    record = ProviderCredential(
        tenant_id=tenant_id,
        provider_name=provider_name,
        credential_name=name,
        encrypted_config=encrypted_config,
    )
    session.add(record)
    session.commit()
    return record


def _provider_record(
    session: Session,
    *,
    credential_id: str | None = None,
    tenant_id: str = "tenant-1",
    provider_name: str = "openai",
) -> Provider:
    record = Provider(
        tenant_id=tenant_id,
        provider_name=provider_name,
        provider_type=ProviderType.CUSTOM,
        credential_id=credential_id,
        is_valid=True,
    )
    session.add(record)
    session.commit()
    return record


def _model_credential(
    session: Session,
    *,
    name: str = "API KEY 1",
    tenant_id: str = "tenant-1",
    provider_name: str = "openai",
    model: str = "gpt-4o",
    encrypted_config: str = "{}",
) -> ProviderModelCredential:
    record = ProviderModelCredential(
        tenant_id=tenant_id,
        provider_name=provider_name,
        model_name=model,
        model_type=ModelType.LLM,
        credential_name=name,
        encrypted_config=encrypted_config,
    )
    session.add(record)
    session.commit()
    return record


def _provider_model_record(
    session: Session,
    *,
    credential_id: str | None = None,
    tenant_id: str = "tenant-1",
    provider_name: str = "openai",
    model: str = "gpt-4o",
) -> ProviderModel:
    record = ProviderModel(
        tenant_id=tenant_id,
        provider_name=provider_name,
        model_name=model,
        model_type=ModelType.LLM,
        credential_id=credential_id,
        is_valid=True,
    )
    session.add(record)
    session.commit()
    return record


def _load_balancing_config(
    session: Session,
    *,
    credential_id: str,
    source: CredentialSourceType,
    name: str = "Old",
) -> LoadBalancingModelConfig:
    record = LoadBalancingModelConfig(
        tenant_id="tenant-1",
        provider_name="openai",
        model_name="gpt-4o",
        model_type=ModelType.LLM,
        name=name,
        encrypted_config="{}",
        credential_id=credential_id,
        credential_source_type=source,
    )
    session.add(record)
    session.commit()
    return record


@contextmanager
def _raise_on_sql(engine: Engine, table_name: str, operation: str) -> Generator[None]:
    """Fail one table operation while production still owns a real transaction."""

    def fail_target(_conn, _cursor, statement: str, _parameters, _context, _executemany) -> None:
        if statement.lstrip().upper().startswith(operation) and table_name in statement:
            raise RuntimeError(f"forced {operation} failure for {table_name}")

    event.listen(engine, "before_cursor_execute", fail_target)
    try:
        yield
    finally:
        event.remove(engine, "before_cursor_execute", fail_target)


@contextmanager
def _mock_cache_boundaries() -> Generator[tuple[Mock, Mock]]:
    with (
        patch("core.entities.provider_configuration.ProviderCredentialsCache") as credentials_cache,
        patch.object(ProviderConfiguration, "_invalidate_provider_configuration_cache") as configuration_cache,
    ):
        yield credentials_cache, configuration_cache


class TestEntitiesProviderConfigurationCases:
    @staticmethod
    def test_extract_secret_variables_returns_only_secret_inputs() -> None:
        configuration = _build_provider_configuration()
        credential_form_schemas = [
            CredentialFormSchema(
                variable="api_key",
                label=I18nObject(en_US="API Key"),
                type=FormType.SECRET_INPUT,
            ),
            CredentialFormSchema(
                variable="endpoint",
                label=I18nObject(en_US="Endpoint"),
                type=FormType.TEXT_INPUT,
            ),
        ]

        secret_variables = configuration.extract_secret_variables(credential_form_schemas)
        assert secret_variables == ["api_key"]

    @staticmethod
    def test_obfuscated_credentials_masks_only_secret_fields() -> None:
        configuration = _build_provider_configuration()
        credential_form_schemas = [
            CredentialFormSchema(
                variable="api_key",
                label=I18nObject(en_US="API Key"),
                type=FormType.SECRET_INPUT,
            ),
            CredentialFormSchema(
                variable="endpoint",
                label=I18nObject(en_US="Endpoint"),
                type=FormType.TEXT_INPUT,
            ),
        ]

        with patch(
            "core.entities.provider_configuration.encrypter.obfuscated_token",
            side_effect=lambda value: f"masked-{value[-2:]}",
        ):
            obfuscated = configuration.obfuscated_credentials(
                credentials={"api_key": "sk-test-1234", "endpoint": "https://api.example.com"},
                credential_form_schemas=credential_form_schemas,
            )

        assert obfuscated["api_key"] == "masked-34"
        assert obfuscated["endpoint"] == "https://api.example.com"

    @staticmethod
    def test_provider_configurations_behave_like_keyed_container() -> None:
        configuration = _build_provider_configuration()
        provider_key = str(ModelProviderID("openai"))
        configurations = ProviderConfigurations(tenant_id="tenant-1")

        configurations[provider_key] = configuration

        assert "openai" in configurations
        assert configurations["openai"] is configuration
        assert configurations.get("openai") is configuration
        assert configurations.to_list() == [configuration]
        assert list(configurations) == [(provider_key, configuration)]

    @staticmethod
    def test_provider_configurations_get_models_forwards_filters() -> None:
        configuration = _build_provider_configuration()
        provider_key = str(ModelProviderID("openai"))
        configurations = ProviderConfigurations(tenant_id="tenant-1")
        configurations[provider_key] = configuration
        expected_model = _build_provider_model("gpt-4o")

        with patch.object(ProviderConfiguration, "get_provider_models", return_value=[expected_model]) as mock_get:
            models = configurations.get_models(provider="openai", model_type=ModelType.LLM, only_active=True)

        mock_get.assert_called_once_with(ModelType.LLM, True)
        assert models == [expected_model]

    @staticmethod
    def test_provider_configurations_get_models_skips_non_matching_provider_filter() -> None:
        configuration = _build_provider_configuration()
        provider_key = str(ModelProviderID("openai"))
        configurations = ProviderConfigurations(tenant_id="tenant-1")
        configurations[provider_key] = configuration

        with patch.object(
            ProviderConfiguration, "get_provider_models", return_value=[_build_provider_model("gpt-4o")]
        ) as mock_get:
            models = configurations.get_models(provider="anthropic", model_type=ModelType.LLM, only_active=True)

        assert models == []
        mock_get.assert_not_called()

    @staticmethod
    def test_get_current_credentials_custom_provider_checks_current_credential() -> None:
        configuration = _build_provider_configuration()
        configuration.using_provider_type = ProviderType.CUSTOM
        configuration.custom_configuration.provider = CustomProviderConfiguration(
            credentials={"api_key": "provider-key"},
            current_credential_id="credential-1",
            current_credential_name="Primary",
            available_credentials=[],
        )

        with patch("core.helper.credential_utils.check_credential_policy_compliance") as mock_check:
            credentials = configuration.get_current_credentials(ModelType.LLM, "gpt-4o")

        assert credentials == {"api_key": "provider-key"}
        assert mock_check.call_count == 1
        assert mock_check.call_args.kwargs["credential_id"] == "credential-1"
        assert mock_check.call_args.kwargs["provider"] == "openai"

    @staticmethod
    def test_get_current_credentials_custom_provider_checks_all_available_credentials() -> None:
        configuration = _build_provider_configuration()
        configuration.using_provider_type = ProviderType.CUSTOM
        configuration.custom_configuration.provider = CustomProviderConfiguration(
            credentials={"api_key": "provider-key"},
            available_credentials=[
                CredentialConfiguration(credential_id="cred-1", credential_name="First"),
                CredentialConfiguration(credential_id="cred-2", credential_name="Second"),
            ],
        )

        with patch("core.helper.credential_utils.check_credential_policy_compliance") as mock_check:
            credentials = configuration.get_current_credentials(ModelType.LLM, "gpt-4o")

        assert credentials == {"api_key": "provider-key"}
        assert [c.kwargs["credential_id"] for c in mock_check.call_args_list] == ["cred-1", "cred-2"]
        assert all(c.kwargs["provider"] == "openai" for c in mock_check.call_args_list)

    @staticmethod
    def test_get_current_credentials_checks_the_policy_of_a_credential_once_per_configuration() -> None:
        def configuration_with_current_credential() -> ProviderConfiguration:
            configuration = _build_provider_configuration()
            configuration.using_provider_type = ProviderType.CUSTOM
            configuration.custom_configuration.provider = CustomProviderConfiguration(
                credentials={"api_key": "provider-key"},
                current_credential_id="credential-1",
                current_credential_name="Primary",
                available_credentials=[],
            )
            return configuration

        configuration = configuration_with_current_credential()
        with patch("core.helper.credential_utils.check_credential_policy_compliance") as mock_check:
            first = configuration.get_current_credentials(ModelType.LLM, "gpt-4o")
            second = configuration.get_current_credentials(ModelType.LLM, "gpt-4o")
            # Another configuration is another request's snapshot and checks for itself.
            configuration_with_current_credential().get_current_credentials(ModelType.LLM, "gpt-4o")

        assert first == second == {"api_key": "provider-key"}
        assert [c.kwargs["credential_id"] for c in mock_check.call_args_list] == ["credential-1", "credential-1"]

    @staticmethod
    def test_get_current_credentials_checks_each_available_credential_once_per_configuration() -> None:
        configuration = _build_provider_configuration()
        configuration.using_provider_type = ProviderType.CUSTOM
        configuration.custom_configuration.provider = CustomProviderConfiguration(
            credentials={"api_key": "provider-key"},
            available_credentials=[
                CredentialConfiguration(credential_id="cred-1", credential_name="First"),
                CredentialConfiguration(credential_id="cred-2", credential_name="Second"),
            ],
        )

        with patch("core.helper.credential_utils.check_credential_policy_compliance") as mock_check:
            configuration.get_current_credentials(ModelType.LLM, "gpt-4o")
            configuration.get_current_credentials(ModelType.LLM, "gpt-4o")

        assert [c.kwargs["credential_id"] for c in mock_check.call_args_list] == ["cred-1", "cred-2"]

    @staticmethod
    def test_get_current_credentials_checks_a_credential_again_after_its_policy_check_failed() -> None:
        configuration = _build_provider_configuration()
        configuration.using_provider_type = ProviderType.CUSTOM
        configuration.custom_configuration.provider = CustomProviderConfiguration(
            credentials={"api_key": "provider-key"},
            current_credential_id="credential-1",
            current_credential_name="Primary",
            available_credentials=[],
        )

        with patch(
            "core.helper.credential_utils.check_credential_policy_compliance",
            side_effect=[ValueError("not allowed"), None],
        ) as mock_check:
            with pytest.raises(ValueError, match="not allowed"):
                configuration.get_current_credentials(ModelType.LLM, "gpt-4o")
            credentials = configuration.get_current_credentials(ModelType.LLM, "gpt-4o")
            configuration.get_current_credentials(ModelType.LLM, "gpt-4o")

        assert credentials == {"api_key": "provider-key"}
        assert mock_check.call_count == 2

    @staticmethod
    def test_get_system_configuration_status_returns_none_when_current_quota_missing() -> None:
        configuration = _build_provider_configuration()
        configuration.system_configuration.current_quota_type = ProviderQuotaType.FREE

        status = configuration.get_system_configuration_status()
        assert status is None

    @staticmethod
    def test_get_provider_names_supports_legacy_and_full_plugin_id() -> None:
        configuration = _build_provider_configuration()
        configuration.provider.provider = "langgenius/openai/openai"

        provider_names = configuration._get_provider_names()
        assert provider_names == ["langgenius/openai/openai", "openai"]

    @staticmethod
    def test_get_model_type_instance_and_schema_delegate_to_factory() -> None:
        configuration = _build_provider_configuration()
        assembly = PluginModelAssembly(tenant_id="tenant-1")
        schema = _build_ai_model("gpt-4o")

        with (
            patch(
                "core.entities.provider_configuration.create_plugin_model_assembly", return_value=assembly
            ) as builder,
            patch(
                "core.entities.provider_configuration.create_model_type_instance", wraps=create_model_type_instance
            ) as model_builder,
            patch.object(assembly.model_runtime, "get_model_schema", return_value=schema) as get_schema,
        ):
            model_type_instance = configuration.get_model_type_instance(ModelType.LLM)
            model_schema = configuration.get_model_schema(ModelType.LLM, "gpt-4o", {"api_key": "x"})

        assert isinstance(model_type_instance, LargeLanguageModel)
        assert model_schema is schema
        assert builder.call_count == 2
        model_builder.assert_called_once_with(
            runtime=assembly.model_runtime,
            provider_schema=configuration.provider,
            model_type=ModelType.LLM,
        )
        get_schema.assert_called_once_with(
            provider="openai", model_type=ModelType.LLM, model="gpt-4o", credentials={"api_key": "x"}
        )

    @staticmethod
    def test_get_model_type_instance_and_schema_reuse_bound_runtime_factory() -> None:
        configuration = _build_provider_configuration()
        bound_runtime = PluginModelAssembly(tenant_id="tenant-1").model_runtime
        schema = _build_ai_model("gpt-4o")
        configuration.bind_model_runtime(bound_runtime)

        with (
            patch("core.entities.provider_configuration.ModelProviderFactory") as factory_cls,
            patch("core.entities.provider_configuration.create_plugin_model_assembly") as assembly_builder,
            patch(
                "core.entities.provider_configuration.create_model_type_instance", wraps=create_model_type_instance
            ) as model_builder,
            patch.object(bound_runtime, "get_model_schema", return_value=schema) as get_schema,
        ):
            model_type_instance = configuration.get_model_type_instance(ModelType.LLM)
            model_schema = configuration.get_model_schema(ModelType.LLM, "gpt-4o", {"api_key": "x"})

        assert isinstance(model_type_instance, LargeLanguageModel)
        assert model_schema is schema
        factory_cls.assert_not_called()
        assembly_builder.assert_not_called()
        model_builder.assert_called_once_with(
            runtime=bound_runtime,
            provider_schema=configuration.provider,
            model_type=ModelType.LLM,
        )
        get_schema.assert_called_once_with(
            provider="openai", model_type=ModelType.LLM, model="gpt-4o", credentials={"api_key": "x"}
        )

    @staticmethod
    def test_get_provider_model_returns_none_when_model_not_found() -> None:
        configuration = _build_provider_configuration()
        other_model = _build_provider_model("other-model")

        with patch.object(ProviderConfiguration, "get_provider_models", return_value=[other_model]):
            selected = configuration.get_provider_model(ModelType.LLM, "gpt-4o")

        assert selected is None

    @staticmethod
    def test_get_provider_models_system_deduplicates_sorts_and_filters_active() -> None:
        configuration = _build_provider_configuration()
        configuration.provider.position = {"llm": ["b-model", "a-model"]}
        configuration.model_settings = [
            ModelSettings(model="a-model", model_type=ModelType.LLM, enabled=False, load_balancing_configs=[])
        ]
        provider_schema = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            models=[_build_ai_model("a-model"), _build_ai_model("b-model"), _build_ai_model("a-model")],
        )
        assembly = PluginModelAssembly(tenant_id="tenant-1")

        with (
            patch("core.entities.provider_configuration.create_plugin_model_assembly", return_value=assembly),
            patch.object(assembly.model_provider_factory, "get_model_provider", return_value=provider_schema),
        ):
            all_models = configuration.get_provider_models(model_type=ModelType.LLM, only_active=False)
            active_models = configuration.get_provider_models(model_type=ModelType.LLM, only_active=True)

        assert [model.model for model in all_models] == ["b-model", "a-model"]
        assert [model.status for model in all_models] == [ModelStatus.ACTIVE, ModelStatus.DISABLED]
        assert [model.model for model in active_models] == ["b-model"]

    @staticmethod
    @pytest.mark.parametrize("restricted", [False, True])
    def test_zero_credit_catalog_keeps_model_restrictions_with_an_exhausted_pool(
        config_overrides: Callable[..., None], restricted: bool
    ) -> None:
        """Even without a usable custom key, list free hosted models but never grant disabled or unoffered ones."""
        config_overrides(HOSTED_MODEL_CREDIT_CONFIG="free:0,disabled:0,other:0")
        configuration = _build_provider_configuration()
        configuration.preferred_provider_type = configuration.using_provider_type = ProviderType.CUSTOM
        configuration.provider.models = [_build_ai_model(name) for name in ("free", "paid", "disabled", "other")]
        configuration.model_settings = [ModelSettings(model="disabled", model_type=ModelType.LLM, enabled=False)]
        quota = configuration.system_configuration.quota_configurations[0]
        quota.quota_unit = QuotaUnit.CREDITS
        quota.quota_used = quota.quota_limit
        quota.is_valid = False
        if restricted:
            quota.restrict_models = [
                RestrictModel(model=name, model_type=ModelType.LLM) for name in ("free", "disabled")
            ]

        active = {model.model for model in configuration.get_provider_models(only_active=True)}
        assert active == ({"free"} if restricted else {"free", "other"})

    @staticmethod
    def test_hosted_overlay_preserves_the_default_model_order(config_overrides: Callable[..., None]) -> None:
        """Replacing the route must not move an unpositioned model behind a billable fallback."""
        config_overrides(HOSTED_MODEL_CREDIT_CONFIG="free:0")
        config = _build_provider_configuration()
        config.using_provider_type = ProviderType.CUSTOM
        config.custom_configuration.provider = CustomProviderConfiguration(credentials={"api_key": "workspace"})
        config.provider.models = [_build_ai_model("free"), _build_ai_model("metered")]
        quota = config.system_configuration.quota_configurations[0]
        quota.quota_unit = QuotaUnit.CREDITS
        quota.quota_used = quota.quota_limit
        quota.is_valid = False

        assert [entry.model for entry in config.get_provider_models(only_active=True)] == ["free", "metered"]

    @staticmethod
    def test_get_provider_models_system_filters_requested_model() -> None:
        configuration = _build_provider_configuration()
        provider_schema = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            models=[_build_ai_model("a-model"), _build_ai_model("target-model"), _build_ai_model("b-model")],
        )
        assembly = PluginModelAssembly(tenant_id="tenant-1")

        with (
            patch("core.entities.provider_configuration.create_plugin_model_assembly", return_value=assembly),
            patch.object(assembly.model_provider_factory, "get_model_provider", return_value=provider_schema),
        ):
            models = configuration.get_provider_models(
                model_type=ModelType.LLM,
                only_active=False,
                model="target-model",
            )

        assert [model.model for model in models] == ["target-model"]

    @staticmethod
    @pytest.mark.parametrize(
        ("schema_reply", "expected_models"),
        [
            pytest.param(_build_ai_model("target-model"), ["target-model"], id="available"),
            pytest.param(None, [], id="missing-deployment"),
            pytest.param(RuntimeError("plugin unavailable"), [], id="schema-lookup-failed"),
            pytest.param(_build_ai_model("target-model", model_type=ModelType.TEXT_EMBEDDING), [], id="wrong-type"),
        ],
    )
    def test_system_catalog_requires_a_matching_hosted_deployment_schema(
        config_overrides: Callable[..., None],
        schema_reply: AIModelEntity | RuntimeError | None,
        expected_models: list[str],
    ) -> None:
        """A bucket can name a deployment, but its hosted schema must actually provide the requested model type."""
        config_overrides(HOSTED_MODEL_CREDIT_CONFIG="target-model:0")
        configuration = ProviderConfiguration(
            tenant_id="tenant-1",
            provider=ProviderEntity(
                provider="langgenius/example/example",
                label=I18nObject(en_US="Example"),
                supported_model_types=[ModelType.LLM, ModelType.TEXT_EMBEDDING],
                configurate_methods=[ConfigurateMethod.CUSTOMIZABLE_MODEL],
            ),
            preferred_provider_type=ProviderType.SYSTEM,
            using_provider_type=ProviderType.SYSTEM,
            system_configuration=SystemConfiguration(
                enabled=True,
                credentials={"api_key": "hosted"},
                current_quota_type=ProviderQuotaType.TRIAL,
                quota_configurations=[
                    QuotaConfiguration(
                        quota_type=ProviderQuotaType.TRIAL,
                        quota_unit=QuotaUnit.CREDITS,
                        quota_limit=1,
                        quota_used=1,
                        is_valid=False,
                        restrict_models=[
                            RestrictModel(model="target-model", base_model_name="base-model", model_type=ModelType.LLM),
                            RestrictModel(model="other-model", model_type=ModelType.LLM),
                        ],
                    )
                ],
            ),
            custom_configuration=CustomConfiguration(provider=None),
            model_settings=[],
        )
        runtime = PluginModelAssembly(tenant_id=configuration.tenant_id).model_runtime
        configuration.bind_model_runtime(runtime)
        with patch.object(runtime, "get_model_schema", side_effect=[schema_reply]) as resolve:
            models = configuration.get_provider_models(ModelType.LLM, only_active=True, model="target-model")

        assert [entry.model for entry in models] == expected_models
        resolve.assert_called_once_with(
            provider=configuration.provider.provider,
            model_type=ModelType.LLM,
            model="target-model",
            credentials={"api_key": "hosted", "base_model_name": "base-model"},
        )

    @staticmethod
    def test_get_custom_provider_models_sets_status_for_removed_credentials_and_invalid_lb_configs() -> None:
        configuration = _build_provider_configuration()
        configuration.using_provider_type = ProviderType.CUSTOM
        configuration.custom_configuration.provider = CustomProviderConfiguration(
            credentials={"api_key": "provider-key"}
        )
        configuration.custom_configuration.models = [
            CustomModelConfiguration(
                model="custom-model",
                model_type=ModelType.LLM,
                credentials=None,
                available_model_credentials=[CredentialConfiguration(credential_id="c-1", credential_name="first")],
            )
        ]
        provider_schema = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            models=[_build_ai_model("base-model")],
        )
        model_setting_map = {
            ModelType.LLM: {
                "base-model": ModelSettings(
                    model="base-model",
                    model_type=ModelType.LLM,
                    enabled=True,
                    load_balancing_enabled=True,
                    load_balancing_configs=[
                        ModelLoadBalancingConfiguration(
                            id="lb-base",
                            name="LB Base",
                            credentials={},
                            credential_source_type=CredentialSourceType.PROVIDER,
                        )
                    ],
                ),
                "custom-model": ModelSettings(
                    model="custom-model",
                    model_type=ModelType.LLM,
                    enabled=True,
                    load_balancing_enabled=True,
                    load_balancing_configs=[
                        ModelLoadBalancingConfiguration(
                            id="lb-custom",
                            name="LB Custom",
                            credentials={},
                            credential_source_type=CredentialSourceType.CUSTOM_MODEL,
                        )
                    ],
                ),
            }
        }

        with patch.object(ProviderConfiguration, "get_model_schema", return_value=_build_ai_model("custom-model")):
            models = configuration._get_custom_provider_models(
                model_types=[ModelType.LLM],
                provider_schema=provider_schema,
                model_setting_map=model_setting_map,
            )

        status_map = {model.model: model.status for model in models}
        invalid_lb_map = {model.model: model.has_invalid_load_balancing_configs for model in models}
        assert status_map["base-model"] == ModelStatus.ACTIVE
        assert status_map["custom-model"] == ModelStatus.CREDENTIAL_REMOVED
        assert invalid_lb_map["base-model"] is True
        assert invalid_lb_map["custom-model"] is True

    @staticmethod
    def test_get_custom_provider_models_does_not_flag_invalid_lb_when_plan_is_not_entitled() -> None:
        configuration = _build_provider_configuration()
        configuration.using_provider_type = ProviderType.CUSTOM
        configuration.custom_configuration.provider = CustomProviderConfiguration(
            credentials={"api_key": "provider-key"}
        )
        configuration.custom_configuration.models = [
            CustomModelConfiguration(
                model="custom-model",
                model_type=ModelType.LLM,
                credentials={"api_key": "custom-key"},
                available_model_credentials=[CredentialConfiguration(credential_id="c-1", credential_name="first")],
            )
        ]
        provider_schema = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            models=[_build_ai_model("base-model")],
        )
        model_setting_map = {
            ModelType.LLM: {
                "base-model": ModelSettings(
                    model="base-model",
                    model_type=ModelType.LLM,
                    enabled=True,
                    load_balancing_enabled=True,
                    load_balancing_entitled=False,
                    load_balancing_configs=[],
                ),
                "custom-model": ModelSettings(
                    model="custom-model",
                    model_type=ModelType.LLM,
                    enabled=True,
                    load_balancing_enabled=True,
                    load_balancing_entitled=False,
                    load_balancing_configs=[],
                ),
            }
        }

        with patch.object(ProviderConfiguration, "get_model_schema", return_value=_build_ai_model("custom-model")):
            models = configuration._get_custom_provider_models(
                model_types=[ModelType.LLM],
                provider_schema=provider_schema,
                model_setting_map=model_setting_map,
            )

        invalid_lb_map = {model.model: model.has_invalid_load_balancing_configs for model in models}
        assert invalid_lb_map["base-model"] is False
        assert invalid_lb_map["custom-model"] is False

    @staticmethod
    def test_get_custom_provider_models_filters_requested_base_model() -> None:
        configuration = _build_provider_configuration()
        configuration.using_provider_type = ProviderType.CUSTOM
        configuration.custom_configuration.provider = CustomProviderConfiguration(
            credentials={"api_key": "provider-key"}
        )
        provider_schema = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            models=[_build_ai_model("base-model"), _build_ai_model("target-model")],
        )

        models = configuration._get_custom_provider_models(
            model_types=[ModelType.LLM],
            provider_schema=provider_schema,
            model_setting_map={},
            model="target-model",
        )

        assert [model.model for model in models] == ["target-model"]

    @staticmethod
    def test_get_provider_models_reuses_cached_provider_schema() -> None:
        configuration = _build_provider_configuration()
        provider_schema = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            models=[_build_ai_model("a-model"), _build_ai_model("b-model")],
        )
        configuration.provider = provider_schema

        with patch(
            "core.entities.provider_configuration.create_plugin_model_assembly",
        ) as mock_assembly_builder:
            configuration.get_provider_models(model_type=ModelType.LLM, model="a-model")
            configuration.get_provider_models(model_type=ModelType.LLM, model="b-model")

        mock_assembly_builder.assert_not_called()

    @staticmethod
    def test_validator_adds_predefined_model_for_customizable_provider_with_restrictions() -> None:
        provider = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.CUSTOMIZABLE_MODEL],
        )
        system_configuration = SystemConfiguration(
            enabled=True,
            credentials={"api_key": "test-key"},
            current_quota_type=ProviderQuotaType.TRIAL,
            quota_configurations=[
                QuotaConfiguration(
                    quota_type=ProviderQuotaType.TRIAL,
                    quota_unit=QuotaUnit.TOKENS,
                    quota_limit=100,
                    quota_used=0,
                    is_valid=True,
                    restrict_models=[
                        RestrictModel(model="restricted", base_model_name="base-model", model_type=ModelType.LLM)
                    ],
                )
            ],
        )
        with patch("core.entities.provider_configuration.original_provider_configurate_methods", dict[str, object]()):
            configuration = ProviderConfiguration(
                tenant_id="tenant-1",
                provider=provider,
                preferred_provider_type=ProviderType.SYSTEM,
                using_provider_type=ProviderType.SYSTEM,
                system_configuration=system_configuration,
                custom_configuration=CustomConfiguration(provider=None, models=[]),
                model_settings=[],
            )

        assert ConfigurateMethod.PREDEFINED_MODEL in configuration.provider.configurate_methods

    @staticmethod
    def test_get_current_credentials_system_handles_disable_and_restricted_base_model() -> None:
        configuration = _build_provider_configuration()
        configuration.model_settings = [
            ModelSettings(model="gpt-4o", model_type=ModelType.LLM, enabled=False, load_balancing_configs=[])
        ]

        with pytest.raises(ValueError, match="Model gpt-4o is disabled"):
            configuration.get_current_credentials(ModelType.LLM, "gpt-4o")

        configuration.model_settings = []
        configuration.system_configuration.quota_configurations[0].restrict_models = [
            RestrictModel(model="gpt-4o", base_model_name="base-model", model_type=ModelType.LLM)
        ]
        credentials = configuration.get_current_credentials(ModelType.LLM, "gpt-4o")
        assert credentials is not None
        assert credentials["base_model_name"] == "base-model"

    @staticmethod
    def test_get_current_credentials_prefers_model_specific_custom_credentials() -> None:
        configuration = _build_provider_configuration()
        configuration.using_provider_type = ProviderType.CUSTOM
        configuration.custom_configuration.models = [
            CustomModelConfiguration(
                model="gpt-4o",
                model_type=ModelType.LLM,
                credentials={"api_key": "model-key"},
            )
        ]
        configuration.custom_configuration.provider = CustomProviderConfiguration(
            credentials={"api_key": "provider-key"}
        )

        credentials = configuration.get_current_credentials(ModelType.LLM, "gpt-4o")
        assert credentials == {"api_key": "model-key"}

    @staticmethod
    def test_get_system_configuration_status_falsey_quota_returns_unsupported() -> None:
        class _FalseyQuota:
            quota_type = ProviderQuotaType.TRIAL
            is_valid = True

            def __bool__(self) -> bool:
                return False

        configuration = _build_provider_configuration()
        configuration.system_configuration.quota_configurations = [_FalseyQuota()]  # type: ignore[list-item]
        assert (
            configuration.get_system_configuration_status()
            == _entities_provider_configuration_SystemConfigurationStatus.UNSUPPORTED
        )

    @staticmethod
    def test_get_custom_provider_models_skips_schema_models_with_mismatched_type() -> None:
        configuration = _build_provider_configuration()
        provider_schema = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM, ModelType.TEXT_EMBEDDING],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            models=[
                _build_ai_model("llm-model", model_type=ModelType.LLM),
                _build_ai_model("embed-model", model_type=ModelType.TEXT_EMBEDDING),
            ],
        )

        models = configuration._get_custom_provider_models(
            model_types=[ModelType.LLM],
            provider_schema=provider_schema,
            model_setting_map={},
        )

        assert any(model.model == "llm-model" for model in models)
        assert all(model.model != "embed-model" for model in models)

    @staticmethod
    def test_get_custom_provider_models_skips_custom_models_on_schema_error_or_none(
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        configuration = _build_provider_configuration()
        configuration.custom_configuration.models = [
            CustomModelConfiguration(model="error-custom", model_type=ModelType.LLM, credentials={"k": "v"}),
            CustomModelConfiguration(model="none-custom", model_type=ModelType.LLM, credentials={"k": "v"}),
            CustomModelConfiguration(model="ok-custom", model_type=ModelType.LLM, credentials={"k": "v"}),
        ]
        provider_schema = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI"),
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            models=[],
        )

        def _schema(
            *, model_type: ModelType, model: str, credentials: dict[str, object] | None
        ) -> AIModelEntity | None:
            if model == "error-custom":
                raise RuntimeError("boom")
            if model == "none-custom":
                return None
            return _build_ai_model(model)

        with caplog.at_level(logging.WARNING, logger="core.entities.provider_configuration"):
            with patch.object(ProviderConfiguration, "get_model_schema", side_effect=_schema):
                models = configuration._get_custom_provider_models(
                    model_types=[ModelType.LLM],
                    provider_schema=provider_schema,
                    model_setting_map={},
                )

        assert "get custom model schema failed, boom" in caplog.messages
        assert any(model.model == "ok-custom" for model in models)
        assert all(model.model != "none-custom" for model in models)

    @staticmethod
    @pytest.fixture
    def sqlite_provider_session(
        sqlite_session: Session,
        sqlite_engine: Engine,
    ) -> Iterator[Session]:
        """Bind provider-owned sessions to the same isolated SQLite database as the test."""
        with patch.object(type(db), "engine", new_callable=PropertyMock, return_value=sqlite_engine):
            yield sqlite_session

    @staticmethod
    def test_generate_credential_names_from_real_rows_and_tenant_isolation(
        sqlite_provider_session: Session,
    ) -> None:
        configuration = _build_provider_configuration()
        _provider_credential(sqlite_provider_session, name="API KEY 9")
        _provider_credential(sqlite_provider_session, name="legacy")
        _provider_credential(sqlite_provider_session, name="API KEY 50", tenant_id="other-tenant")
        _model_credential(sqlite_provider_session, name="API KEY 4")
        assert configuration._generate_provider_credential_name(sqlite_provider_session) == "API KEY 10"
        assert (
            configuration._generate_custom_model_credential_name("gpt-4o", ModelType.LLM, sqlite_provider_session)
            == "API KEY 5"
        )

    @staticmethod
    def test_validate_provider_credentials_reuses_hidden_secret(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        configuration.provider.provider_credential_schema = _build_secret_provider_schema()
        credential = _provider_credential(sqlite_provider_session, encrypted_config='{"openai_api_key":"enc-old"}')
        assembly = PluginModelAssembly(tenant_id="tenant-1")
        with (
            patch("core.entities.provider_configuration.create_plugin_model_assembly", return_value=assembly),
            patch.object(assembly.model_provider_factory, "get_model_provider", return_value=configuration.provider),
            patch.object(assembly.model_runtime, "validate_provider_credentials", new=lambda **_kwargs: None),
            patch("core.entities.provider_configuration.encrypter.decrypt_token", return_value="raw"),
            patch("core.entities.provider_configuration.encrypter.encrypt_token", return_value="enc-new"),
        ):
            result = configuration.validate_provider_credentials(
                {"openai_api_key": HIDDEN_VALUE}, credential_id=credential.id
            )
        assert result == {"openai_api_key": "enc-new"}

    @staticmethod
    def test_preferred_provider_state_updates_and_is_tenant_scoped(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        configuration.preferred_provider_type = ProviderType.CUSTOM
        other = TenantPreferredModelProvider(
            tenant_id="other-tenant", provider_name="openai", preferred_provider_type=ProviderType.CUSTOM
        )
        current = TenantPreferredModelProvider(
            tenant_id="tenant-1", provider_name="openai", preferred_provider_type=ProviderType.CUSTOM
        )
        sqlite_provider_session.add_all([other, current])
        sqlite_provider_session.commit()
        assert configuration.switch_preferred_provider_type(ProviderType.SYSTEM, session=sqlite_provider_session)
        sqlite_provider_session.refresh(current)
        sqlite_provider_session.refresh(other)
        assert current.preferred_provider_type == ProviderType.SYSTEM
        assert other.preferred_provider_type == ProviderType.CUSTOM

    @staticmethod
    def test_provider_record_duplicate_and_setting_helpers_use_real_session(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        provider = _provider_record(sqlite_provider_session)
        _provider_record(sqlite_provider_session, tenant_id="other-tenant")
        credential = _provider_credential(sqlite_provider_session, name="Main")
        _provider_credential(sqlite_provider_session, name="Main", tenant_id="other-tenant")
        setting = ProviderModelSetting(
            tenant_id="tenant-1",
            provider_name="openai",
            model_name="gpt-4o",
            model_type=ModelType.LLM,
        )
        sqlite_provider_session.add(setting)
        sqlite_provider_session.commit()
        provider_record = configuration._get_provider_record(sqlite_provider_session)
        assert provider_record is not None
        assert provider_record.id == provider.id
        assert configuration._check_provider_credential_name_exists("Main", sqlite_provider_session)
        assert not configuration._check_provider_credential_name_exists(
            "Main", sqlite_provider_session, exclude_id=credential.id
        )
        model_setting = configuration._get_provider_model_setting(ModelType.LLM, "gpt-4o", sqlite_provider_session)
        assert model_setting is not None
        assert model_setting.id == setting.id

    @staticmethod
    def test_create_provider_credential_persists_provider_and_rejects_duplicate(
        sqlite_provider_session: Session,
    ) -> None:
        configuration = _build_provider_configuration()
        with (
            patch.object(ProviderConfiguration, "validate_provider_credentials", return_value={"api_key": "enc"}),
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
        ):
            created_id = configuration.create_provider_credential({"api_key": "raw"}, "Main")
        credential = sqlite_provider_session.scalar(
            select(ProviderCredential).where(ProviderCredential.credential_name == "Main")
        )
        provider = sqlite_provider_session.scalar(select(Provider).where(Provider.tenant_id == "tenant-1"))
        assert credential is not None
        assert provider is not None
        assert created_id == credential.id
        assert provider.credential_id == credential.id
        credentials_cache.assert_called_once_with(
            tenant_id="tenant-1",
            identity_id=provider.id,
            cache_type=ProviderCredentialsCacheType.PROVIDER,
        )
        credentials_cache.return_value.delete.assert_called_once_with()
        configuration_cache.assert_called_once_with(
            preferred_model_providers=True,
            provider_credentials=True,
        )
        with pytest.raises(ValueError, match="already exists"):
            configuration.create_provider_credential({"api_key": "raw"}, "Main")

    @staticmethod
    def test_update_provider_credential_propagates_to_load_balancing(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        credential = _provider_credential(sqlite_provider_session, name="Old")
        provider = _provider_record(sqlite_provider_session, credential_id=credential.id)
        lb_config = _load_balancing_config(
            sqlite_provider_session, credential_id=credential.id, source=CredentialSourceType.PROVIDER
        )
        with (
            patch.object(ProviderConfiguration, "validate_provider_credentials", return_value={"api_key": "enc-new"}),
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
        ):
            configuration.update_provider_credential({"api_key": "raw"}, credential.id, "New")
        sqlite_provider_session.expire_all()
        persisted_credential = sqlite_provider_session.get(ProviderCredential, credential.id)
        persisted_lb = sqlite_provider_session.get(LoadBalancingModelConfig, lb_config.id)
        assert persisted_credential is not None
        assert persisted_credential.credential_name == "New"
        assert persisted_lb is not None
        assert persisted_lb.name == "New"
        assert persisted_lb.encrypted_config is not None
        assert json.loads(persisted_lb.encrypted_config) == {"api_key": "enc-new"}
        assert {cache_call.kwargs["identity_id"] for cache_call in credentials_cache.call_args_list} == {
            provider.id,
            lb_config.id,
        }
        assert {cache_call.kwargs["cache_type"] for cache_call in credentials_cache.call_args_list} == {
            ProviderCredentialsCacheType.PROVIDER,
            ProviderCredentialsCacheType.LOAD_BALANCING_MODEL,
        }
        assert credentials_cache.return_value.delete.call_count == 2
        configuration_cache.assert_called_once_with(
            provider_credentials=True,
            provider_load_balancing_configs=True,
        )

    @staticmethod
    def test_switch_active_provider_credential_updates_persisted_state_and_cache(
        sqlite_provider_session: Session,
    ) -> None:
        configuration = _build_provider_configuration()
        configuration.preferred_provider_type = ProviderType.CUSTOM
        first = _provider_credential(sqlite_provider_session, name="First")
        second = _provider_credential(sqlite_provider_session, name="Second")
        provider = _provider_record(sqlite_provider_session, credential_id=first.id)
        provider_id = provider.id

        with _mock_cache_boundaries() as (credentials_cache, configuration_cache):
            configuration.switch_active_provider_credential(second.id)

        sqlite_provider_session.expire_all()
        persisted_provider = sqlite_provider_session.get(Provider, provider_id)
        assert persisted_provider is not None
        assert persisted_provider.credential_id == second.id
        credentials_cache.assert_called_once_with(
            tenant_id="tenant-1",
            identity_id=provider_id,
            cache_type=ProviderCredentialsCacheType.PROVIDER,
        )
        credentials_cache.return_value.delete.assert_called_once_with()
        configuration_cache.assert_not_called()

    @staticmethod
    # spec: credential-management/ee-activate-the-first-assigned-provider-credential
    def test_activate_assigned_credential_initializes_provider(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        configuration.preferred_provider_type = ProviderType.SYSTEM
        credential = _provider_credential(sqlite_provider_session, name="Assigned")
        credential_id = credential.id

        with _mock_cache_boundaries() as (credentials_cache, configuration_cache):
            with pytest.raises(ValueError, match="Provider record not found"):
                configuration.switch_active_provider_credential(credential_id)
            configuration.switch_active_provider_credential(credential_id, initialize_if_missing=True)
            configuration.switch_active_provider_credential(credential_id, initialize_if_missing=True)

        sqlite_provider_session.expire_all()
        provider = sqlite_provider_session.scalars(select(Provider).where(Provider.tenant_id == "tenant-1")).one()
        preference = sqlite_provider_session.scalars(
            select(TenantPreferredModelProvider).where(TenantPreferredModelProvider.tenant_id == "tenant-1")
        ).one()
        assert provider.credential_id == credential_id
        assert provider.is_valid
        assert preference.preferred_provider_type == ProviderType.CUSTOM
        assert credentials_cache.return_value.delete.call_count == 2
        assert configuration_cache.call_count == 2

    @staticmethod
    # spec: credential-management/ee-activate-the-first-assigned-custom-model-credential
    def test_activate_assigned_custom_model_credential_initializes_model(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        credential_id = _model_credential(sqlite_provider_session, name="Assigned").id

        with _mock_cache_boundaries() as (credentials_cache, configuration_cache):
            with pytest.raises(ValueError, match="custom model record not found"):
                configuration.switch_custom_model_credential(ModelType.LLM, "gpt-4o", credential_id)
            configuration.switch_custom_model_credential(
                ModelType.LLM, "gpt-4o", credential_id, initialize_if_missing=True
            )
            configuration.switch_custom_model_credential(
                ModelType.LLM, "gpt-4o", credential_id, initialize_if_missing=True
            )

        model = sqlite_provider_session.scalars(select(ProviderModel)).one()
        assert model.model_name == "gpt-4o"
        assert model.tenant_id == "tenant-1"
        assert model.is_valid
        assert model.credential_id == credential_id
        assert credentials_cache.return_value.delete.call_count == 2
        assert configuration_cache.call_count == 2

    @staticmethod
    # spec: credential-management/ee-reject-activation-using-a-credential-from-another-workspace
    def test_activate_assigned_credential_rejects_other_workspace(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        credential = _provider_credential(sqlite_provider_session, name="Other workspace")
        credential.tenant_id = "tenant-2"
        sqlite_provider_session.commit()

        with (
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
            pytest.raises(ValueError, match="Credential record not found"),
        ):
            configuration.switch_active_provider_credential(credential.id, initialize_if_missing=True)

        assert sqlite_provider_session.scalars(select(Provider)).first() is None
        credentials_cache.assert_not_called()
        configuration_cache.assert_not_called()

    @staticmethod
    def test_deleting_active_provider_credential_switches_preference_to_system(
        sqlite_provider_session: Session,
    ) -> None:
        configuration = _build_provider_configuration()
        configuration.preferred_provider_type = ProviderType.CUSTOM
        first = _provider_credential(sqlite_provider_session, name="First")
        active = _provider_credential(sqlite_provider_session, name="Active")
        provider = _provider_record(sqlite_provider_session, credential_id=active.id)
        preferred_provider = TenantPreferredModelProvider(
            tenant_id="tenant-1",
            provider_name="openai",
            preferred_provider_type=ProviderType.CUSTOM,
        )
        sqlite_provider_session.add(preferred_provider)
        sqlite_provider_session.commit()
        first_id = first.id
        active_id = active.id
        provider_id = provider.id
        preferred_provider_id = preferred_provider.id

        with _mock_cache_boundaries() as (credentials_cache, configuration_cache):
            configuration.delete_provider_credential(active_id)

        sqlite_provider_session.expire_all()
        assert sqlite_provider_session.get(ProviderCredential, active_id) is None
        assert sqlite_provider_session.get(ProviderCredential, first_id) is not None
        persisted_provider = sqlite_provider_session.get(Provider, provider_id)
        persisted_preference = sqlite_provider_session.get(TenantPreferredModelProvider, preferred_provider_id)
        assert persisted_provider is not None
        assert persisted_provider.credential_id is None
        assert persisted_preference is not None
        assert persisted_preference.preferred_provider_type == ProviderType.SYSTEM
        credentials_cache.assert_called_once_with(
            tenant_id="tenant-1",
            identity_id=provider_id,
            cache_type=ProviderCredentialsCacheType.PROVIDER,
        )
        credentials_cache.return_value.delete.assert_called_once_with()
        configuration_cache.assert_called_once_with(
            preferred_model_providers=True,
            provider_credentials=True,
            provider_load_balancing_configs=False,
        )

    @staticmethod
    def test_specific_provider_credential_decrypts_and_obfuscates(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        configuration.provider.provider_credential_schema = _build_secret_provider_schema()
        credential = _provider_credential(sqlite_provider_session, encrypted_config='{"openai_api_key":"enc"}')
        with (
            patch("core.entities.provider_configuration.encrypter.decrypt_token", return_value="raw"),
            patch("core.entities.provider_configuration.encrypter.obfuscated_token", return_value="masked"),
        ):
            result = configuration._get_specific_provider_credential(credential.id)
        assert result == {"openai_api_key": "masked"}
        with pytest.raises(ValueError, match="not found"):
            configuration._get_specific_provider_credential("missing")

    @staticmethod
    def test_validate_custom_model_credentials_reuses_hidden_secret(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        configuration.provider.model_credential_schema = _build_secret_model_schema()
        credential = _model_credential(sqlite_provider_session, encrypted_config='{"openai_api_key":"enc-old"}')
        assembly = PluginModelAssembly(tenant_id="tenant-1")
        with (
            patch("core.entities.provider_configuration.create_plugin_model_assembly", return_value=assembly),
            patch.object(assembly.model_provider_factory, "get_model_provider", return_value=configuration.provider),
            patch.object(assembly.model_runtime, "validate_model_credentials", new=lambda **_kwargs: None),
            patch("core.entities.provider_configuration.encrypter.decrypt_token", return_value="raw"),
            patch("core.entities.provider_configuration.encrypter.encrypt_token", return_value="enc-new"),
        ):
            result = configuration.validate_custom_model_credentials(
                ModelType.LLM,
                "gpt-4o",
                {"openai_api_key": HIDDEN_VALUE},
                credential_id=credential.id,
            )
        assert result == {"openai_api_key": "enc-new"}

    @staticmethod
    def test_specific_custom_model_credential_preserves_secret_when_decryption_fails(
        sqlite_provider_session: Session,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        configuration = _build_provider_configuration()
        configuration.provider.model_credential_schema = _build_secret_model_schema()
        credential = _model_credential(
            sqlite_provider_session,
            name="Main",
            encrypted_config='{"openai_api_key":"enc-secret"}',
        )

        with (
            caplog.at_level(logging.ERROR, logger="core.entities.provider_configuration"),
            patch("core.entities.provider_configuration.encrypter.decrypt_token", side_effect=RuntimeError("boom")),
            patch.object(
                ProviderConfiguration,
                "obfuscated_credentials",
                side_effect=lambda credentials, credential_form_schemas: credentials,
            ),
        ):
            result = configuration._get_specific_custom_model_credential(ModelType.LLM, "gpt-4o", credential.id)

        assert result == {
            "current_credential_id": credential.id,
            "current_credential_name": "Main",
            "credentials": {"openai_api_key": "enc-secret"},
        }
        assert caplog.messages.count("Failed to decrypt model credential secret variable openai_api_key") == 1

    @staticmethod
    def test_create_update_and_delete_custom_model_credential(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        with (
            patch.object(ProviderConfiguration, "validate_custom_model_credentials", return_value={"api_key": "enc"}),
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
        ):
            created_id = configuration.create_custom_model_credential(
                ModelType.LLM, "gpt-4o", {"api_key": "raw"}, "Main"
            )
        credential = sqlite_provider_session.scalar(select(ProviderModelCredential))
        model = sqlite_provider_session.scalar(select(ProviderModel))
        assert credential is not None
        assert model is not None
        assert created_id == credential.id
        assert model.credential_id == credential.id
        credential_id = credential.id
        model_id = model.id
        lb_config = _load_balancing_config(
            sqlite_provider_session,
            credential_id=credential_id,
            source=CredentialSourceType.CUSTOM_MODEL,
        )
        lb_config_id = lb_config.id
        credentials_cache.assert_called_once_with(
            tenant_id="tenant-1",
            identity_id=model_id,
            cache_type=ProviderCredentialsCacheType.MODEL,
        )
        credentials_cache.return_value.delete.assert_called_once_with()
        configuration_cache.assert_called_once_with(
            provider_models=True,
            provider_model_credentials=True,
        )

        with (
            patch.object(ProviderConfiguration, "validate_custom_model_credentials", return_value={"api_key": "enc-2"}),
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
        ):
            configuration.update_custom_model_credential(
                ModelType.LLM, "gpt-4o", {"api_key": "raw"}, "Renamed", credential_id
            )
        sqlite_provider_session.expire_all()
        persisted_credential = sqlite_provider_session.get(ProviderModelCredential, credential_id)
        persisted_lb = sqlite_provider_session.get(LoadBalancingModelConfig, lb_config_id)
        assert persisted_credential is not None
        assert persisted_credential.credential_name == "Renamed"
        assert json.loads(persisted_credential.encrypted_config) == {"api_key": "enc-2"}
        assert persisted_lb is not None
        assert persisted_lb.name == "Renamed"
        assert persisted_lb.encrypted_config is not None
        assert json.loads(persisted_lb.encrypted_config) == {"api_key": "enc-2"}
        assert {cache_call.kwargs["identity_id"] for cache_call in credentials_cache.call_args_list} == {
            model_id,
            lb_config_id,
        }
        assert {cache_call.kwargs["cache_type"] for cache_call in credentials_cache.call_args_list} == {
            ProviderCredentialsCacheType.MODEL,
            ProviderCredentialsCacheType.LOAD_BALANCING_MODEL,
        }
        assert credentials_cache.return_value.delete.call_count == 2
        configuration_cache.assert_called_once_with(
            provider_models=True,
            provider_model_credentials=True,
            provider_load_balancing_configs=True,
        )

        with _mock_cache_boundaries() as (credentials_cache, configuration_cache):
            configuration.delete_custom_model_credential(ModelType.LLM, "gpt-4o", credential_id)
        sqlite_provider_session.expire_all()
        assert sqlite_provider_session.get(ProviderModelCredential, credential_id) is None
        assert sqlite_provider_session.get(ProviderModel, model_id) is None
        assert sqlite_provider_session.get(LoadBalancingModelConfig, lb_config_id) is None
        assert {cache_call.kwargs["identity_id"] for cache_call in credentials_cache.call_args_list} == {
            model_id,
            lb_config_id,
        }
        assert {cache_call.kwargs["cache_type"] for cache_call in credentials_cache.call_args_list} == {
            ProviderCredentialsCacheType.MODEL,
            ProviderCredentialsCacheType.LOAD_BALANCING_MODEL,
        }
        assert credentials_cache.return_value.delete.call_count == 2
        configuration_cache.assert_called_once_with(
            provider_models=True,
            provider_model_credentials=True,
            provider_load_balancing_configs=True,
        )

    @staticmethod
    def test_delete_custom_model_keeps_its_saved_credentials(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        with (
            patch.object(ProviderConfiguration, "validate_custom_model_credentials", return_value={"api_key": "enc"}),
            _mock_cache_boundaries(),
        ):
            configuration.create_custom_model_credential(ModelType.LLM, "gpt-4o", {"api_key": "raw"}, "Main")
        credential = sqlite_provider_session.scalar(select(ProviderModelCredential))
        model = sqlite_provider_session.scalar(select(ProviderModel))
        assert credential is not None
        assert model is not None
        credential_id = credential.id
        model_id = model.id

        with _mock_cache_boundaries():
            configuration.delete_custom_model(ModelType.LLM, "gpt-4o")

        sqlite_provider_session.expire_all()
        assert sqlite_provider_session.get(ProviderModel, model_id) is None
        assert sqlite_provider_session.get(ProviderModelCredential, credential_id) is not None

    @staticmethod
    def test_add_and_switch_custom_model_credential(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        first = _model_credential(sqlite_provider_session, name="First")
        second = _model_credential(sqlite_provider_session, name="Second")
        with _mock_cache_boundaries() as (credentials_cache, configuration_cache):
            configuration.add_model_credential_to_model(ModelType.LLM, "gpt-4o", first.id)
            configuration.switch_custom_model_credential(ModelType.LLM, "gpt-4o", second.id)
        model = sqlite_provider_session.scalar(select(ProviderModel))
        assert model is not None
        assert model.credential_id == second.id
        credentials_cache.assert_called_once_with(
            tenant_id="tenant-1",
            identity_id=model.id,
            cache_type=ProviderCredentialsCacheType.MODEL,
        )
        credentials_cache.return_value.delete.assert_called_once_with()
        assert configuration_cache.call_count == 2
        for cache_call in configuration_cache.call_args_list:
            assert cache_call.kwargs == {"provider_models": True}
        with pytest.raises(ValueError, match="Can't add same credential"):
            configuration.add_model_credential_to_model(ModelType.LLM, "gpt-4o", second.id)

    @staticmethod
    def test_model_settings_and_load_balancing_persist(sqlite_provider_session: Session) -> None:
        configuration = _build_provider_configuration()
        with patch.object(configuration, "_invalidate_provider_configuration_cache") as configuration_cache:
            configuration.disable_model(ModelType.LLM, "gpt-4o")
        configuration_cache.assert_called_once_with(provider_model_settings=True)
        persisted_setting = sqlite_provider_session.scalar(select(ProviderModelSetting))
        assert persisted_setting is not None
        assert persisted_setting.enabled is False
        with patch.object(configuration, "_invalidate_provider_configuration_cache") as configuration_cache:
            configuration.enable_model(ModelType.LLM, "gpt-4o")
        configuration_cache.assert_called_once_with(provider_model_settings=True)
        sqlite_provider_session.expire_all()
        refreshed_setting = sqlite_provider_session.get(ProviderModelSetting, persisted_setting.id)
        assert refreshed_setting is not None
        assert refreshed_setting.enabled is True

        first = _provider_credential(sqlite_provider_session, name="First")
        second = _provider_credential(sqlite_provider_session, name="Second")
        _load_balancing_config(sqlite_provider_session, credential_id=first.id, source=CredentialSourceType.PROVIDER)
        _load_balancing_config(sqlite_provider_session, credential_id=second.id, source=CredentialSourceType.PROVIDER)
        with patch.object(configuration, "_invalidate_provider_configuration_cache") as configuration_cache:
            configuration.enable_model_load_balancing(ModelType.LLM, "gpt-4o")
        configuration_cache.assert_called_once_with(provider_model_settings=True)
        sqlite_provider_session.expire_all()
        refreshed_setting = sqlite_provider_session.get(ProviderModelSetting, persisted_setting.id)
        assert refreshed_setting is not None
        assert refreshed_setting.load_balancing_enabled is True
        with patch.object(configuration, "_invalidate_provider_configuration_cache") as configuration_cache:
            configuration.disable_model_load_balancing(ModelType.LLM, "gpt-4o")
        configuration_cache.assert_called_once_with(provider_model_settings=True)
        sqlite_provider_session.expire_all()
        refreshed_setting = sqlite_provider_session.get(ProviderModelSetting, persisted_setting.id)
        assert refreshed_setting is not None
        assert refreshed_setting.load_balancing_enabled is False

    @staticmethod
    def test_provider_create_rolls_back_on_insert_failure(
        sqlite_provider_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        configuration = _build_provider_configuration()
        with (
            patch.object(ProviderConfiguration, "validate_provider_credentials", return_value={"api_key": "enc"}),
            _mock_cache_boundaries(),
            _raise_on_sql(sqlite_engine, "provider_credentials", "INSERT"),
            pytest.raises(RuntimeError, match="forced INSERT"),
        ):
            configuration.create_provider_credential({"api_key": "raw"}, "Main")
        assert sqlite_provider_session.scalar(select(ProviderCredential)) is None
        assert sqlite_provider_session.scalar(select(Provider)) is None

    @staticmethod
    def test_custom_model_create_rolls_back_on_insert_failure(
        sqlite_provider_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        configuration = _build_provider_configuration()
        with (
            patch.object(ProviderConfiguration, "validate_custom_model_credentials", return_value={"api_key": "enc"}),
            _mock_cache_boundaries(),
            _raise_on_sql(sqlite_engine, "provider_model_credentials", "INSERT"),
            pytest.raises(RuntimeError, match="forced INSERT"),
        ):
            configuration.create_custom_model_credential(ModelType.LLM, "gpt-4o", {"api_key": "raw"}, "Main")
        assert sqlite_provider_session.scalar(select(ProviderModelCredential)) is None
        assert sqlite_provider_session.scalar(select(ProviderModel)) is None

    @staticmethod
    def test_provider_update_rolls_back_on_update_failure(
        sqlite_provider_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        configuration = _build_provider_configuration()
        credential = _provider_credential(
            sqlite_provider_session,
            name="Old",
            encrypted_config='{"api_key":"enc-old"}',
        )
        _provider_record(sqlite_provider_session, credential_id=credential.id)

        with (
            patch.object(ProviderConfiguration, "validate_provider_credentials", return_value={"api_key": "enc-new"}),
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
            _raise_on_sql(sqlite_engine, "provider_credentials", "UPDATE"),
            pytest.raises(RuntimeError, match="forced UPDATE"),
        ):
            configuration.update_provider_credential({"api_key": "raw"}, credential.id, "New")

        sqlite_provider_session.expire_all()
        persisted = sqlite_provider_session.get(ProviderCredential, credential.id)
        assert persisted is not None
        assert persisted.credential_name == "Old"
        assert json.loads(persisted.encrypted_config) == {"api_key": "enc-old"}
        credentials_cache.assert_not_called()
        configuration_cache.assert_not_called()

    @staticmethod
    def test_provider_delete_rolls_back_on_delete_failure(
        sqlite_provider_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        configuration = _build_provider_configuration()
        credential = _provider_credential(sqlite_provider_session)
        provider = _provider_record(sqlite_provider_session, credential_id=credential.id)

        with (
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
            _raise_on_sql(sqlite_engine, "provider_credentials", "DELETE"),
            pytest.raises(RuntimeError, match="forced DELETE"),
        ):
            configuration.delete_provider_credential(credential.id)

        sqlite_provider_session.expire_all()
        assert sqlite_provider_session.get(ProviderCredential, credential.id) is not None
        persisted_provider = sqlite_provider_session.get(Provider, provider.id)
        assert persisted_provider is not None
        assert persisted_provider.credential_id == credential.id
        credentials_cache.assert_called_once_with(
            tenant_id="tenant-1",
            identity_id=provider.id,
            cache_type=ProviderCredentialsCacheType.PROVIDER,
        )
        credentials_cache.return_value.delete.assert_called_once_with()
        configuration_cache.assert_not_called()

    @staticmethod
    def test_provider_switch_rolls_back_on_update_failure(
        sqlite_provider_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        configuration = _build_provider_configuration()
        first = _provider_credential(sqlite_provider_session, name="First")
        second = _provider_credential(sqlite_provider_session, name="Second")
        provider = _provider_record(sqlite_provider_session, credential_id=first.id)

        with (
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
            _raise_on_sql(sqlite_engine, "providers", "UPDATE"),
            pytest.raises(RuntimeError, match="forced UPDATE"),
        ):
            configuration.switch_active_provider_credential(second.id)

        sqlite_provider_session.expire_all()
        persisted_provider = sqlite_provider_session.get(Provider, provider.id)
        assert persisted_provider is not None
        assert persisted_provider.credential_id == first.id
        credentials_cache.assert_not_called()
        configuration_cache.assert_not_called()

    @staticmethod
    def test_custom_model_update_rolls_back_on_update_failure(
        sqlite_provider_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        configuration = _build_provider_configuration()
        credential = _model_credential(
            sqlite_provider_session,
            name="Old",
            encrypted_config='{"api_key":"enc-old"}',
        )
        _provider_model_record(sqlite_provider_session, credential_id=credential.id)

        with (
            patch.object(
                ProviderConfiguration,
                "validate_custom_model_credentials",
                return_value={"api_key": "enc-new"},
            ),
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
            _raise_on_sql(sqlite_engine, "provider_model_credentials", "UPDATE"),
            pytest.raises(RuntimeError, match="forced UPDATE"),
        ):
            configuration.update_custom_model_credential(
                ModelType.LLM,
                "gpt-4o",
                {"api_key": "raw"},
                "New",
                credential.id,
            )

        sqlite_provider_session.expire_all()
        persisted = sqlite_provider_session.get(ProviderModelCredential, credential.id)
        assert persisted is not None
        assert persisted.credential_name == "Old"
        assert json.loads(persisted.encrypted_config) == {"api_key": "enc-old"}
        credentials_cache.assert_not_called()
        configuration_cache.assert_not_called()

    @staticmethod
    def test_custom_model_delete_rolls_back_on_delete_failure(
        sqlite_provider_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        configuration = _build_provider_configuration()
        credential = _model_credential(sqlite_provider_session)
        model = _provider_model_record(sqlite_provider_session, credential_id=credential.id)

        with (
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
            _raise_on_sql(sqlite_engine, "provider_model_credentials", "DELETE"),
            pytest.raises(RuntimeError, match="forced DELETE"),
        ):
            configuration.delete_custom_model_credential(ModelType.LLM, "gpt-4o", credential.id)

        sqlite_provider_session.expire_all()
        assert sqlite_provider_session.get(ProviderModelCredential, credential.id) is not None
        persisted_model = sqlite_provider_session.get(ProviderModel, model.id)
        assert persisted_model is not None
        assert persisted_model.credential_id == credential.id
        credentials_cache.assert_called_once_with(
            tenant_id="tenant-1",
            identity_id=model.id,
            cache_type=ProviderCredentialsCacheType.MODEL,
        )
        credentials_cache.return_value.delete.assert_called_once_with()
        configuration_cache.assert_not_called()

    @staticmethod
    def test_custom_model_switch_rolls_back_on_update_failure(
        sqlite_provider_session: Session,
        sqlite_engine: Engine,
    ) -> None:
        configuration = _build_provider_configuration()
        first = _model_credential(sqlite_provider_session, name="First")
        second = _model_credential(sqlite_provider_session, name="Second")
        model = _provider_model_record(sqlite_provider_session, credential_id=first.id)

        with (
            _mock_cache_boundaries() as (credentials_cache, configuration_cache),
            _raise_on_sql(sqlite_engine, "provider_models", "UPDATE"),
            pytest.raises(RuntimeError, match="forced UPDATE"),
        ):
            configuration.switch_custom_model_credential(ModelType.LLM, "gpt-4o", second.id)

        sqlite_provider_session.expire_all()
        persisted_model = sqlite_provider_session.get(ProviderModel, model.id)
        assert persisted_model is not None
        assert persisted_model.credential_id == first.id
        credentials_cache.assert_not_called()
        configuration_cache.assert_not_called()


"""Provider-configuration behavior with persisted SQLite credential records."""


class TestProviderConfigurationCases:
    @staticmethod
    @pytest.fixture
    def mock_provider_entity() -> ProviderEntity:
        """Mock provider entity with basic configuration"""
        provider_entity = ProviderEntity(
            provider="openai",
            label=I18nObject(en_US="OpenAI", zh_Hans="OpenAI"),
            description=I18nObject(en_US="OpenAI provider", zh_Hans="OpenAI 提供商"),
            icon_small=I18nObject(en_US="icon.png", zh_Hans="icon.png"),
            background="background.png",
            help=None,
            supported_model_types=[ModelType.LLM],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            provider_credential_schema=None,
            model_credential_schema=None,
        )

        return provider_entity

    @staticmethod
    @pytest.fixture
    def mock_system_configuration() -> SystemConfiguration:
        """Mock system configuration"""
        quota_config = QuotaConfiguration(
            quota_type=ProviderQuotaType.TRIAL,
            quota_unit=QuotaUnit.TOKENS,
            quota_limit=1000,
            quota_used=0,
            is_valid=True,
            restrict_models=[RestrictModel(model="gpt-4", reason="Experimental", model_type=ModelType.LLM)],
        )

        system_config = SystemConfiguration(
            enabled=True,
            credentials={"openai_api_key": "test_key"},
            quota_configurations=[quota_config],
            current_quota_type=ProviderQuotaType.TRIAL,
        )

        return system_config

    @staticmethod
    @pytest.fixture
    def mock_custom_configuration() -> CustomConfiguration:
        """Mock custom configuration"""
        custom_config = CustomConfiguration(provider=None, models=[])
        return custom_config

    @staticmethod
    @pytest.fixture
    def provider_configuration(
        mock_provider_entity: ProviderEntity,
        mock_system_configuration: SystemConfiguration,
        mock_custom_configuration: CustomConfiguration,
    ) -> ProviderConfiguration:
        """Create a test provider configuration instance"""
        with patch(
            "core.entities.provider_configuration.original_provider_configurate_methods",
            dict[str, list[ConfigurateMethod]](),
        ):
            return ProviderConfiguration(
                tenant_id="test_tenant",
                provider=mock_provider_entity,
                preferred_provider_type=ProviderType.SYSTEM,
                using_provider_type=ProviderType.SYSTEM,
                system_configuration=mock_system_configuration,
                custom_configuration=mock_custom_configuration,
                model_settings=[],
            )

    class TestProviderConfiguration:
        """Test cases for ProviderConfiguration class"""

        def test_get_current_credentials_system_provider_success(
            self, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test successfully getting credentials from system provider"""
            # Arrange
            provider_configuration.using_provider_type = ProviderType.SYSTEM

            # Act
            credentials = provider_configuration.get_current_credentials(ModelType.LLM, "gpt-4")

            # Assert
            assert credentials == {"openai_api_key": "test_key"}

        def test_get_current_credentials_model_disabled(self, provider_configuration: ProviderConfiguration) -> None:
            """Test getting credentials when model is disabled"""
            # Arrange
            model_setting = ModelSettings(
                model="gpt-4",
                model_type=ModelType.LLM,
                enabled=False,
                load_balancing_configs=[],
                has_invalid_load_balancing_configs=False,
            )
            provider_configuration.model_settings = [model_setting]

            # Act & Assert
            with pytest.raises(ValueError, match="Model gpt-4 is disabled"):
                provider_configuration.get_current_credentials(ModelType.LLM, "gpt-4")

        def test_get_current_credentials_custom_provider_with_models(
            self, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test getting credentials from custom provider with model configurations"""
            # Arrange
            provider_configuration.using_provider_type = ProviderType.CUSTOM

            mock_model_config = Mock()
            mock_model_config.model_type = ModelType.LLM
            mock_model_config.model = "gpt-4"
            mock_model_config.credentials = {"openai_api_key": "custom_key"}
            provider_configuration.custom_configuration.models = [mock_model_config]

            # Act
            credentials = provider_configuration.get_current_credentials(ModelType.LLM, "gpt-4")

            # Assert
            assert credentials == {"openai_api_key": "custom_key"}

        def test_get_system_configuration_status_active(self, provider_configuration: ProviderConfiguration) -> None:
            """Test getting active system configuration status"""
            # Arrange
            provider_configuration.system_configuration.enabled = True

            # Act
            status = provider_configuration.get_system_configuration_status()

            # Assert
            assert status == _provider_configuration_SystemConfigurationStatus.ACTIVE

        def test_get_system_configuration_status_unsupported(
            self, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test getting unsupported system configuration status"""
            # Arrange
            provider_configuration.system_configuration.enabled = False

            # Act
            status = provider_configuration.get_system_configuration_status()

            # Assert
            assert status == _provider_configuration_SystemConfigurationStatus.UNSUPPORTED

        def test_get_system_configuration_status_quota_exceeded(
            self, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test getting quota exceeded system configuration status"""
            # Arrange
            provider_configuration.system_configuration.enabled = True
            quota_config = provider_configuration.system_configuration.quota_configurations[0]
            quota_config.is_valid = False

            # Act
            status = provider_configuration.get_system_configuration_status()

            # Assert
            assert status == _provider_configuration_SystemConfigurationStatus.QUOTA_EXCEEDED

        def test_is_custom_configuration_available_with_provider(
            self, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test custom configuration availability with provider credentials"""
            # Arrange
            mock_provider = Mock()
            mock_provider.available_credentials = ["openai_api_key"]
            provider_configuration.custom_configuration.provider = mock_provider
            provider_configuration.custom_configuration.models = []

            # Act
            result = provider_configuration.is_custom_configuration_available()

            # Assert
            assert result is True

        def test_is_custom_configuration_available_with_models(
            self, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test custom configuration availability with model configurations"""
            # Arrange
            provider_configuration.custom_configuration.provider = None
            provider_configuration.custom_configuration.models = [Mock()]

            # Act
            result = provider_configuration.is_custom_configuration_available()

            # Assert
            assert result is True

        def test_is_custom_configuration_available_false(self, provider_configuration: ProviderConfiguration) -> None:
            """Test custom configuration not available"""
            # Arrange
            provider_configuration.custom_configuration.provider = None
            provider_configuration.custom_configuration.models = []

            # Act
            result = provider_configuration.is_custom_configuration_available()

            # Assert
            assert result is False

        @pytest.mark.parametrize("sqlite_session", [(Provider,)], indirect=True)
        def test_get_provider_record_found(
            self, provider_configuration: ProviderConfiguration, sqlite_session: Session
        ) -> None:
            """Test getting provider record successfully"""
            provider = Provider(tenant_id="test_tenant", provider_name="openai")
            sqlite_session.add(provider)
            sqlite_session.commit()

            result = provider_configuration._get_provider_record(sqlite_session)

            assert result is provider

        @pytest.mark.parametrize("sqlite_session", [(Provider,)], indirect=True)
        def test_get_provider_record_not_found(
            self, provider_configuration: ProviderConfiguration, sqlite_session: Session
        ) -> None:
            """Test getting provider record when not found"""
            sqlite_session.add(Provider(tenant_id="other_tenant", provider_name="openai"))
            sqlite_session.commit()

            result = provider_configuration._get_provider_record(sqlite_session)

            assert result is None

        def test_init_with_customizable_model_only(
            self,
            mock_provider_entity: ProviderEntity,
            mock_system_configuration: SystemConfiguration,
            mock_custom_configuration: CustomConfiguration,
        ) -> None:
            """Test initialization with customizable model only configuration"""
            # Arrange
            mock_provider_entity.configurate_methods = [ConfigurateMethod.CUSTOMIZABLE_MODEL]

            # Act
            with patch(
                "core.entities.provider_configuration.original_provider_configurate_methods",
                dict[str, list[ConfigurateMethod]](),
            ):
                config = ProviderConfiguration(
                    tenant_id="test_tenant",
                    provider=mock_provider_entity,
                    preferred_provider_type=ProviderType.SYSTEM,
                    using_provider_type=ProviderType.SYSTEM,
                    system_configuration=mock_system_configuration,
                    custom_configuration=mock_custom_configuration,
                    model_settings=[],
                )

            # Assert
            assert ConfigurateMethod.PREDEFINED_MODEL in config.provider.configurate_methods
            assert config.provider is not mock_provider_entity
            assert mock_provider_entity.configurate_methods == [ConfigurateMethod.CUSTOMIZABLE_MODEL]

        def test_get_current_credentials_with_restricted_models(
            self, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test getting credentials with model restrictions"""
            # Arrange
            provider_configuration.using_provider_type = ProviderType.SYSTEM

            # Act
            credentials = provider_configuration.get_current_credentials(ModelType.LLM, "gpt-3.5-turbo")

            # Assert
            assert credentials is not None
            assert "openai_api_key" in credentials

        @pytest.mark.parametrize("sqlite_session", [(Provider, ProviderCredential)], indirect=True)
        def test_get_specific_provider_credential_success(
            self,
            monkeypatch: pytest.MonkeyPatch,
            provider_configuration: ProviderConfiguration,
            sqlite_session: Session,
        ) -> None:
            """Test getting specific provider credential successfully"""
            credential_id = "test_credential_id"
            credential = ProviderCredential(
                tenant_id="test_tenant",
                provider_name="openai",
                credential_name="primary",
                encrypted_config='{"openai_api_key": "encrypted_key"}',
            )
            credential.id = credential_id
            sqlite_session.add_all((Provider(tenant_id="test_tenant", provider_name="openai"), credential))
            sqlite_session.commit()
            monkeypatch.setattr(
                provider_configuration_module,
                "db",
                SimpleNamespace(engine=sqlite_session.get_bind()),
            )

            result = provider_configuration._get_specific_provider_credential(credential_id)

            assert result == {"openai_api_key": "encrypted_key"}

        @pytest.mark.parametrize("sqlite_session", [(Provider, ProviderCredential)], indirect=True)
        def test_get_specific_provider_credential_with_mixed_provider_names(
            self,
            monkeypatch: pytest.MonkeyPatch,
            provider_configuration: ProviderConfiguration,
            sqlite_session: Session,
        ) -> None:
            provider_configuration.provider.provider = "langgenius/deepseek/deepseek"
            credential = ProviderCredential(
                tenant_id="test_tenant",
                provider_name="langgenius/deepseek/deepseek",
                credential_name="primary",
                encrypted_config='{"api_key": "encrypted_key"}',
            )
            sqlite_session.add_all((Provider(tenant_id="test_tenant", provider_name="deepseek"), credential))
            sqlite_session.commit()
            monkeypatch.setattr(
                provider_configuration_module,
                "db",
                SimpleNamespace(engine=sqlite_session.get_bind()),
            )

            result = provider_configuration._get_specific_provider_credential(credential.id)

            assert result == {"api_key": "encrypted_key"}

        @pytest.mark.parametrize("sqlite_session", [(Provider, ProviderCredential)], indirect=True)
        def test_get_specific_provider_credential_not_found(
            self,
            monkeypatch: pytest.MonkeyPatch,
            provider_configuration: ProviderConfiguration,
            sqlite_session: Session,
        ) -> None:
            """Test getting specific provider credential when not found"""
            credential_id = "nonexistent_credential_id"
            sqlite_session.add(Provider(tenant_id="other_tenant", provider_name="openai"))
            sqlite_session.commit()
            monkeypatch.setattr(
                provider_configuration_module,
                "db",
                SimpleNamespace(engine=sqlite_session.get_bind()),
            )

            with pytest.raises(ValueError, match=credential_id):
                provider_configuration._get_specific_provider_credential(credential_id)

        def test_extract_secret_variables_with_secret_input(
            self, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test extracting secret variables from credential form schemas"""
            # Arrange
            credential_form_schemas = [
                CredentialFormSchema(
                    variable="api_key",
                    label=I18nObject(en_US="API Key", zh_Hans="API 密钥"),
                    type=FormType.SECRET_INPUT,
                    required=True,
                ),
                CredentialFormSchema(
                    variable="model_name",
                    label=I18nObject(en_US="Model Name", zh_Hans="模型名称"),
                    type=FormType.TEXT_INPUT,
                    required=True,
                ),
                CredentialFormSchema(
                    variable="secret_token",
                    label=I18nObject(en_US="Secret Token", zh_Hans="密钥令牌"),
                    type=FormType.SECRET_INPUT,
                    required=False,
                ),
            ]

            # Act
            secret_variables = provider_configuration.extract_secret_variables(credential_form_schemas)

            # Assert
            assert len(secret_variables) == 2
            assert "api_key" in secret_variables
            assert "secret_token" in secret_variables
            assert "model_name" not in secret_variables

        def test_extract_secret_variables_no_secret_input(self, provider_configuration: ProviderConfiguration) -> None:
            """Test extracting secret variables when no secret input fields exist"""
            # Arrange
            credential_form_schemas = [
                CredentialFormSchema(
                    variable="model_name",
                    label=I18nObject(en_US="Model Name", zh_Hans="模型名称"),
                    type=FormType.TEXT_INPUT,
                    required=True,
                ),
                CredentialFormSchema(
                    variable="temperature",
                    label=I18nObject(en_US="Temperature", zh_Hans="温度"),
                    type=FormType.SELECT,
                    required=True,
                    options=[FormOption(label=I18nObject(en_US="0.1", zh_Hans="0.1"), value="0.1")],
                ),
            ]

            # Act
            secret_variables = provider_configuration.extract_secret_variables(credential_form_schemas)

            # Assert
            assert len(secret_variables) == 0

        def test_extract_secret_variables_empty_list(self, provider_configuration: ProviderConfiguration) -> None:
            """Test extracting secret variables from empty credential form schemas"""
            # Arrange
            credential_form_schemas = []

            # Act
            secret_variables = provider_configuration.extract_secret_variables(credential_form_schemas)

            # Assert
            assert len(secret_variables) == 0

        @patch("core.entities.provider_configuration.encrypter")
        def test_obfuscated_credentials_with_secret_variables(
            self, mock_encrypter: MagicMock, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test obfuscating credentials with secret variables"""
            # Arrange
            credentials = {
                "api_key": "sk-1234567890abcdef",
                "model_name": "gpt-4",
                "secret_token": "secret_value_123",
                "temperature": "0.7",
            }

            credential_form_schemas = [
                CredentialFormSchema(
                    variable="api_key",
                    label=I18nObject(en_US="API Key", zh_Hans="API 密钥"),
                    type=FormType.SECRET_INPUT,
                    required=True,
                ),
                CredentialFormSchema(
                    variable="model_name",
                    label=I18nObject(en_US="Model Name", zh_Hans="模型名称"),
                    type=FormType.TEXT_INPUT,
                    required=True,
                ),
                CredentialFormSchema(
                    variable="secret_token",
                    label=I18nObject(en_US="Secret Token", zh_Hans="密钥令牌"),
                    type=FormType.SECRET_INPUT,
                    required=False,
                ),
                CredentialFormSchema(
                    variable="temperature",
                    label=I18nObject(en_US="Temperature", zh_Hans="温度"),
                    type=FormType.TEXT_INPUT,
                    required=True,
                ),
            ]

            mock_encrypter.obfuscated_token.side_effect = lambda x: f"***{x[-4:]}"

            # Act
            obfuscated = provider_configuration.obfuscated_credentials(credentials, credential_form_schemas)

            # Assert
            assert obfuscated["api_key"] == "***cdef"
            assert obfuscated["model_name"] == "gpt-4"  # Not obfuscated
            assert obfuscated["secret_token"] == "***_123"
            assert obfuscated["temperature"] == "0.7"  # Not obfuscated

            # Verify encrypter was called for secret fields only
            assert mock_encrypter.obfuscated_token.call_count == 2
            mock_encrypter.obfuscated_token.assert_any_call("sk-1234567890abcdef")
            mock_encrypter.obfuscated_token.assert_any_call("secret_value_123")

        def test_obfuscated_credentials_no_secret_variables(
            self, provider_configuration: ProviderConfiguration
        ) -> None:
            """Test obfuscating credentials when no secret variables exist"""
            # Arrange
            credentials = {
                "model_name": "gpt-4",
                "temperature": "0.7",
                "max_tokens": "1000",
            }

            credential_form_schemas = [
                CredentialFormSchema(
                    variable="model_name",
                    label=I18nObject(en_US="Model Name", zh_Hans="模型名称"),
                    type=FormType.TEXT_INPUT,
                    required=True,
                ),
                CredentialFormSchema(
                    variable="temperature",
                    label=I18nObject(en_US="Temperature", zh_Hans="温度"),
                    type=FormType.TEXT_INPUT,
                    required=True,
                ),
                CredentialFormSchema(
                    variable="max_tokens",
                    label=I18nObject(en_US="Max Tokens", zh_Hans="最大令牌数"),
                    type=FormType.TEXT_INPUT,
                    required=True,
                ),
            ]

            # Act
            obfuscated = provider_configuration.obfuscated_credentials(credentials, credential_form_schemas)

            # Assert
            assert obfuscated == credentials  # No changes expected

        def test_obfuscated_credentials_empty_credentials(self, provider_configuration: ProviderConfiguration) -> None:
            """Test obfuscating empty credentials"""
            # Arrange
            credentials = {}
            credential_form_schemas = []

            # Act
            obfuscated = provider_configuration.obfuscated_credentials(credentials, credential_form_schemas)

            # Assert
            assert obfuscated == {}
