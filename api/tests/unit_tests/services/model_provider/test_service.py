import inspect
from collections.abc import Callable, Sequence
from copy import deepcopy
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, create_autospec

import pytest
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from core.entities.model_entities import (
    ModelStatus,
    ModelWithProviderEntity,
    SimpleModelProviderEntity,
)
from core.entities.provider_configuration import ProviderConfiguration, ProviderConfigurations
from core.entities.provider_entities import (
    CredentialConfiguration,
    CustomConfiguration,
    CustomModelConfiguration,
    CustomProviderConfiguration,
    SystemConfiguration,
    UnaddedModelConfiguration,
)
from core.hosting_configuration import FreeHostingQuota, HostingConfiguration, HostingProvider, TrialHostingQuota
from core.plugin.entities.plugin import PluginInstallationSource
from core.plugin.entities.plugin_daemon import PluginModelProviderBinding
from enums import CloudPlan, DeploymentEdition
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.model_entities import (
    FetchFrom,
    ModelType,
    ParameterRule,
    ParameterType,
)
from graphon.model_runtime.entities.provider_entities import (
    ConfigurateMethod,
    ProviderEntity,
)
from models.account import Account, TenantAccountRole
from models.enums import ProviderQuotaType
from models.provider import (
    Provider,
    ProviderCredential,
    ProviderModel,
    ProviderType,
    TenantDefaultModel,
    TenantPreferredModelProvider,
)
from services.billing_client import billing
from services.billing_service import BillingService
from services.credentials.query import CredentialQuery, ModelCredentialRecord
from services.entities.model_provider_entities import CustomConfigurationResponse, CustomConfigurationStatus
from services.errors.app_model_config import ProviderNotFoundError
from services.model_provider import service as service_module
from services.model_provider.service import ModelProviderService, _ProviderSummaryState
from tests.helpers.billing_builders import subscription_info


class _RecordingConfigurations:
    """Test double for ProviderConfigurations that records get_models calls."""

    def __init__(self) -> None:
        self.models: Sequence[object] = []
        self.get_models_impl: Callable[..., Sequence[object]] | None = None
        self.get_models_calls: list[dict[str, object]] = []

    def get_models(self, **kwargs: object) -> Sequence[object]:
        self.get_models_calls.append(kwargs)
        if self.get_models_impl is not None:
            return self.get_models_impl(**kwargs)
        return self.models


class _RecordingProviderManager:
    """Test double for ProviderManager that records calls instead of using mocks."""

    def __init__(self, configurations: object | None = None) -> None:
        self.configurations: object = configurations if configurations is not None else _RecordingConfigurations()
        self.get_configurations_error: Exception | None = None
        self.get_configurations_calls: list[str] = []
        self.get_default_model_result: object | None = None
        self.get_default_model_error: Exception | None = None
        self.get_default_model_calls: list[dict[str, object]] = []
        self.update_default_model_record_calls: list[dict[str, object]] = []

    def get_configurations(self, tenant_id: str) -> object:
        self.get_configurations_calls.append(tenant_id)
        if self.get_configurations_error is not None:
            raise self.get_configurations_error
        return self.configurations

    def get_default_model(self, *, tenant_id: str, model_type: ModelType) -> object | None:
        self.get_default_model_calls.append({"tenant_id": tenant_id, "model_type": model_type})
        if self.get_default_model_error is not None:
            raise self.get_default_model_error
        return self.get_default_model_result

    def update_default_model_record(self, *, tenant_id: str, model_type: ModelType, provider: str, model: str) -> None:
        self.update_default_model_record_calls.append(
            {
                "tenant_id": tenant_id,
                "model_type": model_type,
                "provider": provider,
                "model": model,
            }
        )


def _create_service_with_fake_manager(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[ModelProviderService, _RecordingProviderManager, _RecordingConfigurations]:
    configurations = _RecordingConfigurations()
    manager = _RecordingProviderManager(configurations)
    service = ModelProviderService()
    monkeypatch.setattr(service, "_get_provider_manager", lambda _tenant_id: manager)
    return service, manager, configurations


def _build_provider_entity(
    provider: str = "langgenius/openai/openai",
    label: str = "OpenAI",
    model_type: ModelType = ModelType.LLM,
) -> ProviderEntity:
    return ProviderEntity(
        provider=provider,
        label=I18nObject(en_US=label),
        supported_model_types=[model_type],
        configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
    )


def _build_available_llm(
    model: str, *, provider: ProviderEntity | None = None, deprecated: bool = False
) -> ModelWithProviderEntity:
    return ModelWithProviderEntity(
        model=model,
        label=I18nObject(en_US=model),
        model_type=ModelType.LLM,
        fetch_from=FetchFrom.PREDEFINED_MODEL,
        model_properties={},
        deprecated=deprecated,
        status=ModelStatus.ACTIVE,
        provider=SimpleModelProviderEntity(provider or _build_provider_entity()),
    )


def _build_provider_configuration(
    provider: str,
    *,
    model_type: ModelType = ModelType.LLM,
    custom_configuration: CustomConfiguration | None = None,
) -> ProviderConfiguration:
    return ProviderConfiguration(
        tenant_id="tenant-1",
        provider=_build_provider_entity(provider, provider, model_type),
        preferred_provider_type=ProviderType.CUSTOM,
        using_provider_type=ProviderType.CUSTOM,
        system_configuration=SystemConfiguration(enabled=False),
        custom_configuration=custom_configuration or CustomConfiguration(),
        model_settings=[],
    )


def _build_model_provider_binding(
    source: PluginInstallationSource,
    *,
    provider: str = "openai",
    plugin_id: str = "langgenius/openai",
    verified: bool = True,
) -> PluginModelProviderBinding:
    return PluginModelProviderBinding(
        provider=provider,
        installation_id=f"installation-{plugin_id}",
        plugin_id=plugin_id,
        plugin_unique_identifier=f"{plugin_id}:1.0.0@checksum",
        runtime_type="remote" if source == PluginInstallationSource.Remote else "local",
        source=source,
        version="1.0.0",
        verified=verified,
    )


class TestModelProviderServiceCases:
    @staticmethod
    @pytest.mark.parametrize("has_active_models", [True, False])
    def test_initialize_default_llm_selects_first_active_model_once(
        sqlite_session: Session,
        has_active_models: bool,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        sqlite_session.add_all(
            [
                TenantDefaultModel(
                    tenant_id="other-tenant",
                    model_type=ModelType.LLM,
                    provider_name="other",
                    model_name="other-model",
                ),
                TenantDefaultModel(
                    tenant_id="tenant-1",
                    model_type=ModelType.TEXT_EMBEDDING,
                    provider_name="embedding",
                    model_name="embedding-model",
                ),
            ]
        )
        sqlite_session.commit()
        service, _manager, configurations = _create_service_with_fake_manager(monkeypatch)
        models = [_build_available_llm("gpt-4o-mini"), _build_available_llm("gpt-4o")] if has_active_models else []
        configurations.models = models

        service.initialize_default_llm("tenant-1")
        service.initialize_default_llm("tenant-1")

        expected_defaults = {
            ("other-tenant", ModelType.LLM, "other", "other-model"),
            ("tenant-1", ModelType.TEXT_EMBEDDING, "embedding", "embedding-model"),
        }
        if has_active_models:
            expected_defaults.add(("tenant-1", ModelType.LLM, "langgenius/openai/openai", "gpt-4o-mini"))
        assert {
            (
                record.tenant_id,
                record.model_type,
                record.provider_name,
                record.model_name,
            )
            for record in sqlite_session.query(TenantDefaultModel).all()
        } == expected_defaults
        assert len(configurations.get_models_calls) == (1 if has_active_models else 2)
        assert configurations.get_models_calls[-1] == {
            "model_type": ModelType.LLM,
            "only_active": True,
        }

    @staticmethod
    def test_initialize_default_llm_preserves_existing_selection(
        sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        saved_default = TenantDefaultModel(
            tenant_id="tenant-1",
            model_type=ModelType.LLM,
            provider_name="chosen-provider",
            model_name="chosen-model",
        )
        sqlite_session.add(saved_default)
        sqlite_session.commit()
        service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)

        service.initialize_default_llm("tenant-1")

        assert manager.get_configurations_calls == []
        sqlite_session.refresh(saved_default)
        assert (saved_default.provider_name, saved_default.model_name) == (
            "chosen-provider",
            "chosen-model",
        )

    @staticmethod
    @pytest.mark.parametrize("selection_time", ["discovery", "insert"])
    def test_initialize_default_llm_preserves_concurrent_selection(
        sqlite_session: Session,
        sqlite_engine: Engine,
        selection_time: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        service, _manager, configurations = _create_service_with_fake_manager(monkeypatch)
        selected = False

        def save_selection() -> None:
            nonlocal selected
            selected = True
            sqlite_session.add(
                TenantDefaultModel(
                    tenant_id="tenant-1",
                    model_type=ModelType.LLM,
                    provider_name="chosen-provider",
                    model_name="chosen-model",
                )
            )
            sqlite_session.commit()

        def discover_models(*, model_type: ModelType, only_active: bool) -> list[ModelWithProviderEntity]:
            assert model_type == ModelType.LLM
            assert only_active
            if selection_time == "discovery":
                save_selection()
            return [_build_available_llm("gpt-4o-mini")]

        configurations.get_models_impl = discover_models

        def select_before_insert(
            _connection: Any,
            _cursor: Any,
            statement: str,
            _parameters: Any,
            _context: Any,
            _executemany: bool,
        ) -> None:
            if (
                selection_time == "insert"
                and not selected
                and statement.startswith("INSERT INTO tenant_default_models")
            ):
                save_selection()

        event.listen(sqlite_engine, "before_cursor_execute", select_before_insert)
        try:
            service.initialize_default_llm("tenant-1")
        finally:
            event.remove(sqlite_engine, "before_cursor_execute", select_before_insert)

        defaults = sqlite_session.query(TenantDefaultModel).all()
        assert selected
        assert len(defaults) == 1
        assert (defaults[0].provider_name, defaults[0].model_name) == (
            "chosen-provider",
            "chosen-model",
        )

    @staticmethod
    def test_initialize_default_llm_propagates_database_failure(
        sqlite_session: Session, sqlite_engine: Engine, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        service, _manager, configurations = _create_service_with_fake_manager(monkeypatch)
        configurations.models = [_build_available_llm("gpt-4o-mini")]
        with sqlite_engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER reject_default_model BEFORE INSERT ON tenant_default_models "
                "BEGIN SELECT RAISE(ABORT, 'default model write rejected'); END"
            )

        with pytest.raises(IntegrityError, match="default model write rejected"):
            service.initialize_default_llm("tenant-1")

        assert sqlite_session.query(TenantDefaultModel).count() == 0

    @staticmethod
    def test_available_credentials_use_injected_query_for_admin_viewer(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
        user = Account(name="Admin", email="admin@example.com")
        user.id = "actor"
        user.role = TenantAccountRole.ADMIN
        query = create_autospec(CredentialQuery, instance=True, spec_set=True)
        query.list_models.return_value = [ModelCredentialRecord(id="credential", name="Shared credential")]

        result = service.get_provider_available_credentials("tenant", "openai", user=user, credential_query=query)

        query.list_models.assert_called_once_with(workspace_id="tenant", provider="openai", actor_id="actor")
        assert result == [CredentialConfiguration(credential_id="credential", credential_name="Shared credential")]
        assert manager.get_configurations_calls == []

    class TestModelProviderServiceConfiguration:
        def test_provider_configuration_is_resolved_or_rejected(self, monkeypatch: pytest.MonkeyPatch) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            configuration = _build_provider_configuration("openai")
            manager.configurations = {"openai": configuration}

            assert service._get_provider_configuration("tenant-1", "openai") is configuration
            with pytest.raises(ProviderNotFoundError, match=r"^Provider missing does not exist\.$"):
                service.get_provider_credential("tenant-1", "missing", "cred-1")

        def test_get_provider_list_should_filter_by_model_type_and_build_no_configure_status(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            manager.configurations = {
                "openai": _build_provider_configuration(
                    "openai",
                    custom_configuration=CustomConfiguration(
                        provider=CustomProviderConfiguration(
                            credentials={"api_key": "sk-provider-text"},
                            current_credential_id="cred-1",
                            current_credential_name="Credential 1",
                        )
                    ),
                ),
                "embedding": _build_provider_configuration("embedding", model_type=ModelType.TEXT_EMBEDDING),
            }

            [llm_provider] = service.get_provider_list(tenant_id="tenant-1", model_type=ModelType.LLM)
            [embedding_provider] = service.get_provider_list(tenant_id="tenant-1", model_type="text-embedding")

            assert llm_provider.provider == "openai"
            assert llm_provider.custom_configuration == CustomConfigurationResponse(
                status=CustomConfigurationStatus.NO_CONFIGURE,
                current_credential_id="cred-1",
                current_credential_name="Credential 1",
                available_credentials=[],
                custom_models=[],
                can_added_models=[],
            )
            assert embedding_provider.provider == "embedding"

        def test_get_provider_list_strips_credentials(self, monkeypatch: pytest.MonkeyPatch) -> None:
            """The list keeps credential names and IDs but never the decrypted custom model credentials."""
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            configuration = _build_provider_configuration(
                "langgenius/openai_api_compatible/openai_api_compatible",
                custom_configuration=CustomConfiguration(
                    provider=CustomProviderConfiguration(
                        credentials={"api_key": "sk-provider-text"},
                        current_credential_id="cred-1",
                        current_credential_name="API KEY 1",
                        available_credentials=[
                            CredentialConfiguration(credential_id="cred-1", credential_name="API KEY 1")
                        ],
                    ),
                    models=[
                        CustomModelConfiguration(
                            model="gpt-4o-mini",
                            model_type=ModelType.LLM,
                            credentials={"api_key": "sk-plain-text", "endpoint": "https://example.com"},
                            current_credential_id="cred-2",
                            current_credential_name="API KEY 2",
                            available_model_credentials=[
                                CredentialConfiguration(credential_id="cred-2", credential_name="API KEY 2")
                            ],
                        ),
                        CustomModelConfiguration(
                            model="embed-1",
                            model_type=ModelType.TEXT_EMBEDDING,
                            credentials={"api_key": "sk-other-text"},
                            unadded_to_model_list=True,
                        ),
                    ],
                    can_added_models=[UnaddedModelConfiguration(model="embed-1", model_type=ModelType.TEXT_EMBEDDING)],
                ),
            )
            manager.configurations = {configuration.provider.provider: configuration}

            [response] = service.get_provider_list(tenant_id="tenant-1", model_type=None)

            assert (response.tenant_id, response.provider) == ("tenant-1", configuration.provider.provider)
            assert response.custom_configuration == CustomConfigurationResponse(
                status=CustomConfigurationStatus.ACTIVE,
                current_credential_id="cred-1",
                current_credential_name="API KEY 1",
                available_credentials=[CredentialConfiguration(credential_id="cred-1", credential_name="API KEY 1")],
                custom_models=[
                    CustomModelConfiguration(
                        model="gpt-4o-mini",
                        model_type=ModelType.LLM,
                        credentials=None,
                        current_credential_id="cred-2",
                        current_credential_name="API KEY 2",
                        available_model_credentials=[
                            CredentialConfiguration(credential_id="cred-2", credential_name="API KEY 2")
                        ],
                    ),
                    CustomModelConfiguration(
                        model="embed-1",
                        model_type=ModelType.TEXT_EMBEDDING,
                        credentials=None,
                        unadded_to_model_list=True,
                    ),
                ],
                can_added_models=[UnaddedModelConfiguration(model="embed-1", model_type=ModelType.TEXT_EMBEDDING)],
            )

        @pytest.mark.parametrize(
            ("plan", "key_owner", "expected_hosted", "expected_configured"),
            [
                pytest.param(CloudPlan.SANDBOX, None, False, False, id="sandbox-without-key"),
                pytest.param(CloudPlan.SANDBOX, "tenant-1", False, True, id="sandbox-with-own-key"),
                pytest.param(CloudPlan.SANDBOX, "tenant-2", False, False, id="sandbox-with-foreign-key-reference"),
                pytest.param(CloudPlan.TEAM, None, True, True, id="paid-without-key"),
                pytest.param(None, "tenant-1", False, True, id="billing-outage-with-own-key"),
                pytest.param(None, None, False, False, id="billing-outage-without-key"),
            ],
        )
        def test_paid_only_provider_summary(
            self,
            monkeypatch: pytest.MonkeyPatch,
            sqlite_session: Session,
            config_overrides: Callable[..., None],
            plan: CloudPlan | None,
            key_owner: str | None,
            expected_hosted: bool,
            expected_configured: bool,
        ) -> None:
            """A paid-only provider counts as configured in Sandbox only with workspace credentials."""
            config_overrides(
                DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
                HOSTED_OPENAI_TRIAL_ENABLED=False,
                HOSTED_OPENAI_PAID_ENABLED=True,
            )
            provider = _build_provider_entity()
            binding = _build_model_provider_binding(PluginInstallationSource.Marketplace)
            monkeypatch.setattr(service_module.PluginService, "list_model_provider_bindings", lambda *_: [binding])
            monkeypatch.setattr(service_module.PluginService, "fetch_plugin_model_providers", lambda **_: [provider])
            monkeypatch.setitem(
                service_module.ext_hosting_provider.hosting_configuration.provider_map,
                provider.provider,
                HostingConfiguration().init_openai(),
            )

            def read_subscription(**_kwargs: object) -> billing.GetSubscriptionInfoReply:
                if plan is None:
                    raise billing.BillingSubscriptionUpstreamUnavailableError()
                return subscription_info(plan)

            monkeypatch.setattr(billing, "subscription_get_subscription_info", read_subscription)
            if key_owner is not None:
                credential = ProviderCredential(
                    tenant_id=key_owner, provider_name="openai", credential_name="Workspace", encrypted_config="opaque"
                )
                sqlite_session.add_all(
                    [
                        credential,
                        Provider(
                            tenant_id="tenant-1", provider_name="openai", credential_id=credential.id, is_valid=True
                        ),
                    ]
                )
                sqlite_session.commit()

            [summary], _ = ModelProviderService().get_provider_summary_list("tenant-1")

            assert summary.is_configured is expected_configured
            assert summary.system_configuration.enabled is expected_hosted
            assert summary.custom_configuration.current_credential_usable is (key_owner == "tenant-1")

        def test_get_provider_summary_list_uses_lightweight_state_and_plugin_bindings(
            self, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
        ) -> None:
            """An eligible hosted provider needs neither decryption nor a full provider graph."""
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            monkeypatch.setattr(BillingService, "get_info", lambda *_, **__: subscription_info("sandbox"))
            service = ModelProviderService()
            provider = SimpleNamespace(
                provider="langgenius/openai/openai",
                label=I18nObject(en_US="OpenAI"),
                description=I18nObject(en_US="OpenAI models"),
                icon_small=I18nObject(en_US="icon.svg"),
                icon_small_dark=I18nObject(en_US="icon-dark.svg"),
                supported_model_types=[ModelType.LLM],
                configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            )
            binding = SimpleNamespace(
                provider="openai",
                plugin_id="langgenius/openai",
                installation_id="installation-1",
                plugin_unique_identifier="langgenius/openai:1.2.3@checksum",
                runtime_type="local",
                source=PluginInstallationSource.Marketplace,
                version="1.2.3",
                verified=True,
            )
            state = _ProviderSummaryState(
                has_custom_provider=True,
                available_credentials=[
                    CredentialConfiguration(
                        credential_id="credential-1",
                        credential_name="Production",
                    ),
                    CredentialConfiguration(
                        credential_id="credential-2",
                        credential_name="Backup",
                    ),
                ],
                has_custom_models=True,
                current_credential_id="credential-1",
                current_credential_name="Production",
                current_credential_usable=True,
                preferred_provider_type=ProviderType.CUSTOM,
            )
            call_order: list[str] = []
            manager_constructor = MagicMock(side_effect=AssertionError("summary must not construct ProviderManager"))
            monkeypatch.setattr(service, "_get_provider_manager", manager_constructor)
            monkeypatch.setattr(
                service_module.PluginService,
                "list_model_provider_bindings",
                MagicMock(side_effect=lambda *_args, **_kwargs: call_order.append("bindings") or [binding]),
            )
            monkeypatch.setattr(
                service_module.PluginService,
                "fetch_plugin_model_providers",
                MagicMock(side_effect=lambda *_args, **_kwargs: call_order.append("providers") or [provider]),
            )
            monkeypatch.setattr(
                service,
                "_load_provider_summary_states",
                MagicMock(return_value={provider.provider: state}),
            )
            monkeypatch.setattr(
                service_module.ext_hosting_provider.hosting_configuration,
                "provider_map",
                {provider.provider: HostingProvider(enabled=True, quotas=[TrialHostingQuota()])},
            )

            providers, plugins = service.get_provider_summary_list(tenant_id="tenant-1")

            assert len(providers) == 1
            assert providers[0].provider == provider.provider
            assert providers[0].plugin_id == "langgenius/openai"
            assert providers[0].is_configured is True
            assert providers[0].custom_configuration.available_credentials == [
                CredentialConfiguration(
                    credential_id="credential-1",
                    credential_name="Production",
                ),
                CredentialConfiguration(
                    credential_id="credential-2",
                    credential_name="Backup",
                ),
            ]
            assert providers[0].custom_configuration.has_custom_models is True
            assert providers[0].custom_configuration.current_credential_name == "Production"
            assert providers[0].custom_configuration.current_credential_usable is True
            assert providers[0].system_configuration.enabled is True
            assert plugins["langgenius/openai"].installation_id == "installation-1"
            assert plugins["langgenius/openai"].version == "1.2.3"
            assert call_order == ["bindings", "providers"]
            manager_constructor.assert_not_called()

        @pytest.mark.parametrize(("tenant_id", "has_free_quota"), [("tenant-1", False), ("tenant-2", True)])
        def test_get_provider_summary_list_only_enables_eligible_hosting(
            self,
            monkeypatch: pytest.MonkeyPatch,
            config_overrides: Callable[..., None],
            sqlite_session: Session,
            tenant_id: str,
            has_free_quota: bool,
        ) -> None:
            """Check bindings and free quota ownership without a billing round trip per provider."""
            config_overrides(DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)
            plan_lookups: list[tuple[str, bool]] = []

            def read_subscription(*, tenant_id: str, exclude_vector_space: bool) -> billing.GetSubscriptionInfoReply:
                plan_lookups.append((tenant_id, exclude_vector_space))
                return subscription_info("sandbox")

            monkeypatch.setattr(billing, "subscription_get_subscription_info", read_subscription)
            marketplace_binding = _build_model_provider_binding(PluginInstallationSource.Marketplace)
            package_binding = _build_model_provider_binding(
                PluginInstallationSource.Package, plugin_id="langgenius/package"
            )
            unhosted_binding = _build_model_provider_binding(
                PluginInstallationSource.Marketplace, plugin_id="langgenius/unhosted"
            )
            remote_binding = _build_model_provider_binding(
                PluginInstallationSource.Remote, plugin_id="langgenius/remote"
            )
            unverified_binding = _build_model_provider_binding(
                PluginInstallationSource.Marketplace, plugin_id="langgenius/unverified", verified=False
            )
            free_binding = _build_model_provider_binding(
                PluginInstallationSource.Marketplace, plugin_id="langgenius/free"
            )
            free_provider_name = f"{free_binding.plugin_id}/openai"
            sqlite_session.add(
                Provider(
                    tenant_id="tenant-2",
                    provider_name=free_provider_name,
                    provider_type=ProviderType.SYSTEM,
                    quota_type=ProviderQuotaType.FREE,
                    is_valid=True,
                    quota_limit=10,
                    quota_used=10,
                )
            )
            sqlite_session.commit()
            bindings = [
                marketplace_binding,
                free_binding,
                package_binding,
                unhosted_binding,
                remote_binding,
                unverified_binding,
            ]
            provider_entities = [
                SimpleNamespace(
                    provider=f"{binding.plugin_id}/openai",
                    label=I18nObject(en_US=binding.plugin_id),
                    description=None,
                    icon_small=None,
                    icon_small_dark=None,
                    supported_model_types=[ModelType.LLM],
                    configurate_methods=[],
                )
                for binding in bindings
            ]
            monkeypatch.setattr(
                service_module.ext_hosting_provider.hosting_configuration,
                "provider_map",
                {
                    f"{binding.plugin_id}/openai": HostingProvider(enabled=True, quotas=[TrialHostingQuota()])
                    for binding in (marketplace_binding, package_binding, remote_binding, unverified_binding)
                }
                | {free_provider_name: HostingProvider(enabled=True, quotas=[FreeHostingQuota()])},
            )
            monkeypatch.setattr(
                service_module.PluginService,
                "list_model_provider_bindings",
                MagicMock(return_value=bindings),
            )
            monkeypatch.setattr(
                service_module.PluginService,
                "fetch_plugin_model_providers",
                MagicMock(return_value=provider_entities),
            )
            monkeypatch.setattr(service_module, "is_filtered", MagicMock(return_value=False))

            providers, _ = ModelProviderService().get_provider_summary_list(tenant_id)

            assert plan_lookups == [(tenant_id, True)]
            assert {provider.provider: provider.system_configuration.enabled for provider in providers} == {
                free_provider_name: has_free_quota,
                "langgenius/openai/openai": True,
                "langgenius/package/openai": False,
                "langgenius/unhosted/openai": False,
                "langgenius/remote/openai": False,
                "langgenius/unverified/openai": False,
            }

        def test_model_provider_binding_without_verified_field_fails_closed(
            self,
        ) -> None:
            binding = PluginModelProviderBinding.model_validate(
                {
                    "provider": "openai",
                    "installation_id": "installation-1",
                    "plugin_id": "langgenius/openai",
                    "plugin_unique_identifier": "langgenius/openai:1.0.0@checksum",
                    "runtime_type": "local",
                    "source": "marketplace",
                    "version": "1.0.0",
                }
            )

            assert binding.verified is False

        def test_get_provider_summary_list_returns_all_unique_provider_metadata(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service = ModelProviderService()
            llm_provider = _build_provider_entity()
            embedding_provider = _build_provider_entity(
                "langgenius/embedding/embedding", "Embedding", ModelType.TEXT_EMBEDDING
            )
            llm_binding = _build_model_provider_binding(PluginInstallationSource.Marketplace, verified=False)
            embedding_binding = _build_model_provider_binding(
                PluginInstallationSource.Marketplace,
                provider="embedding",
                plugin_id="langgenius/embedding",
                verified=False,
            )
            monkeypatch.setattr(
                service_module.PluginService,
                "list_model_provider_bindings",
                MagicMock(return_value=[llm_binding, embedding_binding]),
            )
            monkeypatch.setattr(
                service_module.PluginService,
                "fetch_plugin_model_providers",
                MagicMock(return_value=[llm_provider, llm_provider, embedding_provider]),
            )
            monkeypatch.setattr(service, "_load_provider_summary_states", MagicMock(return_value={}))
            monkeypatch.setattr(service_module, "is_filtered", MagicMock(return_value=False))

            providers, plugins = service.get_provider_summary_list(tenant_id="tenant-1")

            assert [provider.provider for provider in providers] == [
                "langgenius/openai/openai",
                "langgenius/embedding/embedding",
            ]
            assert providers[0].is_configured is False
            assert providers[0].custom_configuration.status.value == "no-configure"
            assert providers[0].custom_configuration.has_custom_models is False
            assert providers[0].custom_configuration.available_credentials == []
            assert set(plugins) == {"langgenius/openai", "langgenius/embedding"}

        def test_preferred_provider_fallback_uses_custom_presence_not_configuration_status(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            from tests.helpers.unit.config_override import apply_config_overrides

            apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
            state = _ProviderSummaryState(has_custom_provider=True)

            preferred_provider_type = ModelProviderService._get_preferred_provider_type(
                state,
                custom_present=True,
                system_enabled=True,
            )

            assert preferred_provider_type == ProviderType.CUSTOM

        def test_load_provider_summary_states_reads_only_lightweight_columns(
            self,
            sqlite_engine: Engine,
            sqlite_session: Session,
        ) -> None:
            canonical_provider = "langgenius/openai/openai"
            legacy_credential = ProviderCredential(
                tenant_id="tenant-1",
                provider_name="openai",
                credential_name="Legacy",
                encrypted_config="legacy-secret",
            )
            legacy_credential.id = "credential-legacy"
            current_credential = ProviderCredential(
                tenant_id="tenant-1",
                provider_name=canonical_provider,
                credential_name="Production",
                encrypted_config="production-secret",
            )
            current_credential.id = "credential-current"
            foreign_credential = ProviderCredential(
                tenant_id="tenant-2",
                provider_name=canonical_provider,
                credential_name="Foreign",
                encrypted_config="foreign-secret",
            )
            foreign_credential.id = "credential-foreign"
            sqlite_session.add_all(
                [
                    legacy_credential,
                    current_credential,
                    foreign_credential,
                    Provider(
                        tenant_id="tenant-1",
                        provider_name="openai",
                        provider_type=ProviderType.CUSTOM,
                        is_valid=True,
                        credential_id=legacy_credential.id,
                    ),
                    Provider(
                        tenant_id="tenant-1",
                        provider_name=canonical_provider,
                        provider_type=ProviderType.CUSTOM,
                        is_valid=True,
                        credential_id=current_credential.id,
                    ),
                    Provider(
                        tenant_id="tenant-2",
                        provider_name=canonical_provider,
                        provider_type=ProviderType.CUSTOM,
                        is_valid=True,
                        credential_id=foreign_credential.id,
                    ),
                    ProviderModel(
                        tenant_id="tenant-1",
                        provider_name="openai",
                        model_name="gpt-4o",
                        model_type=ModelType.LLM,
                        is_valid=True,
                    ),
                    ProviderModel(
                        tenant_id="tenant-2",
                        provider_name="langgenius/foreign/foreign",
                        model_name="foreign-model",
                        model_type=ModelType.LLM,
                        is_valid=True,
                    ),
                    TenantPreferredModelProvider(
                        tenant_id="tenant-1",
                        provider_name=canonical_provider,
                        preferred_provider_type=ProviderType.SYSTEM,
                    ),
                    TenantPreferredModelProvider(
                        tenant_id="tenant-2",
                        provider_name=canonical_provider,
                        preferred_provider_type=ProviderType.CUSTOM,
                    ),
                ]
            )
            sqlite_session.commit()
            statements: list[str] = []

            def capture_statement(
                _connection,
                _cursor,
                statement: str,
                _parameters,
                _context,
                _executemany,
            ) -> None:
                statements.append(statement)

            event.listen(sqlite_engine, "before_cursor_execute", capture_statement)
            try:
                states = ModelProviderService._load_provider_summary_states("tenant-1")
            finally:
                event.remove(sqlite_engine, "before_cursor_execute", capture_statement)

            state = states[canonical_provider]
            assert state.has_custom_provider is True
            assert state.available_credentials == [
                CredentialConfiguration(
                    credential_id="credential-legacy",
                    credential_name="Legacy",
                ),
                CredentialConfiguration(
                    credential_id="credential-current",
                    credential_name="Production",
                ),
            ]
            assert state.has_custom_models is True
            assert state.current_credential_id == "credential-current"
            assert state.current_credential_name == "Production"
            assert state.current_credential_usable is True
            assert state.preferred_provider_type == ProviderType.SYSTEM

            assert len(statements) == 4
            assert all("encrypted_config" not in statement for statement in statements)
            assert "count(" not in statements[1].lower()
            assert "provider_credentials.id" in statements[1]
            assert "provider_credentials.credential_name" in statements[1]
            assert "ORDER BY provider_credentials.created_at DESC, provider_credentials.id DESC" in statements[1]
            assert "provider_model_credentials" in statements[2]

        def test_list_models_should_pass_filters_through(self, monkeypatch: pytest.MonkeyPatch) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            filters: list[dict[str, object]] = []

            def get_models(_self: ProviderConfigurations, **kwargs: object) -> list[ModelWithProviderEntity]:
                filters.append(kwargs)
                return []

            monkeypatch.setattr(ProviderConfigurations, "get_models", get_models)
            manager.configurations = ProviderConfigurations(tenant_id="tenant-1")

            assert service.list_models("tenant-1", provider=None, model_type=ModelType.LLM) == []
            assert filters == [{"provider": None, "model_type": ModelType.LLM}]

        def test_get_models_by_provider_should_wrap_model_entities_with_tenant_context(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service, _manager, configurations = _create_service_with_fake_manager(monkeypatch)
            configurations.models = [_build_available_llm("gpt-4o"), _build_available_llm("gpt-4o-mini")]

            result = service.get_models_by_provider(tenant_id="tenant-1", provider="openai")

            assert [(model.model, model.provider.provider, model.provider.tenant_id) for model in result] == [
                ("gpt-4o", "langgenius/openai/openai", "tenant-1"),
                ("gpt-4o-mini", "langgenius/openai/openai", "tenant-1"),
            ]
            assert configurations.get_models_calls == [{"provider": "openai"}]

    class TestModelProviderServiceDelegation:
        """Each method reaches the requested workspace's provider with exactly the submitted values."""

        @staticmethod
        def _replace_delegate(
            monkeypatch: pytest.MonkeyPatch, delegate: Callable[..., object], result: object
        ) -> list[tuple[str, dict[str, object]]]:
            """Answer one ProviderConfiguration method with `result`; return its (provider, arguments) records.

            Binding to the real signature rejects unknown or missing arguments.
            """
            signature = inspect.signature(delegate)
            received: list[tuple[str, dict[str, object]]] = []

            def answer(configuration: ProviderConfiguration, *args: object, **kwargs: object) -> object:
                arguments = dict(signature.bind(configuration, *args, **kwargs).arguments)
                del arguments["self"]
                received.append((configuration.provider.provider, arguments))
                return result

            monkeypatch.setattr(ProviderConfiguration, delegate.__name__, answer)
            return received

        @pytest.mark.parametrize(
            ("method", "delegate", "arguments", "result"),
            [
                (
                    ModelProviderService.get_provider_credential,
                    ProviderConfiguration.get_provider_credential,
                    {"credential_id": "cred-read"},
                    {"token": "abc"},
                ),
                (
                    ModelProviderService.validate_provider_credentials,
                    ProviderConfiguration.validate_provider_credentials,
                    {"credentials": {"token": "checked"}},
                    None,
                ),
                (
                    ModelProviderService.create_provider_credential,
                    ProviderConfiguration.create_provider_credential,
                    {"credentials": {"token": "created"}, "credential_name": "A"},
                    "new-credential-id",
                ),
                (
                    ModelProviderService.update_provider_credential,
                    ProviderConfiguration.update_provider_credential,
                    {"credentials": {"token": "updated"}, "credential_id": "cred-update", "credential_name": "B"},
                    None,
                ),
                (
                    ModelProviderService.remove_provider_credential,
                    ProviderConfiguration.delete_provider_credential,
                    {"credential_id": "cred-remove"},
                    None,
                ),
                (
                    ModelProviderService.switch_active_provider_credential,
                    ProviderConfiguration.switch_active_provider_credential,
                    {"credential_id": "cred-switch"},
                    None,
                ),
                (
                    ModelProviderService.switch_active_provider_credential,
                    ProviderConfiguration.switch_active_provider_credential,
                    {"credential_id": "cred-assigned", "initialize_if_missing": True},
                    None,
                ),
            ],
        )
        def test_provider_credential_methods_should_delegate_to_provider_configuration(
            self,
            method: Callable[..., object],
            delegate: Callable[..., object],
            arguments: dict[str, object],
            result: object,
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            manager.configurations = {name: _build_provider_configuration(name) for name in ("openai", "anthropic")}
            received = self._replace_delegate(monkeypatch, delegate, result)
            expected = deepcopy(arguments)
            expected_result = deepcopy(result)

            for tenant_id, provider in (("tenant-1", "openai"), ("tenant-2", "anthropic")):
                assert method(service, tenant_id=tenant_id, provider=provider, **arguments) == expected_result

            assert manager.get_configurations_calls == ["tenant-1", "tenant-2"]
            assert received == [("openai", expected), ("anthropic", expected)]

        @pytest.mark.parametrize(
            ("method", "delegate", "arguments", "result"),
            [
                (
                    ModelProviderService.get_model_credential,
                    ProviderConfiguration.get_custom_model_credential,
                    {"credential_id": "cred-read"},
                    {"api_key": "x"},
                ),
                (
                    ModelProviderService.validate_model_credentials,
                    ProviderConfiguration.validate_custom_model_credentials,
                    {"credentials": {"api_key": "checked"}},
                    None,
                ),
                (
                    ModelProviderService.create_model_credential,
                    ProviderConfiguration.create_custom_model_credential,
                    {"credentials": {"api_key": "created"}, "credential_name": "cred-a"},
                    "new-credential-id",
                ),
                (
                    ModelProviderService.update_model_credential,
                    ProviderConfiguration.update_custom_model_credential,
                    {
                        "credentials": {"api_key": "updated"},
                        "credential_id": "cred-update",
                        "credential_name": "cred-b",
                    },
                    None,
                ),
                (
                    ModelProviderService.remove_model_credential,
                    ProviderConfiguration.delete_custom_model_credential,
                    {"credential_id": "cred-remove"},
                    None,
                ),
                (
                    ModelProviderService.switch_active_custom_model_credential,
                    ProviderConfiguration.switch_custom_model_credential,
                    {"credential_id": "cred-switch"},
                    None,
                ),
                (
                    ModelProviderService.switch_active_custom_model_credential,
                    ProviderConfiguration.switch_custom_model_credential,
                    {"credential_id": "cred-assigned", "initialize_if_missing": True},
                    None,
                ),
                (
                    ModelProviderService.add_model_credential_to_model_list,
                    ProviderConfiguration.add_model_credential_to_model,
                    {"credential_id": "cred-add"},
                    None,
                ),
                (ModelProviderService.remove_model, ProviderConfiguration.delete_custom_model, {}, None),
                (ModelProviderService.enable_model, ProviderConfiguration.enable_model, {}, None),
                (ModelProviderService.disable_model, ProviderConfiguration.disable_model, {}, None),
            ],
        )
        def test_custom_model_methods_should_convert_model_type_and_delegate(
            self,
            method: Callable[..., object],
            delegate: Callable[..., object],
            arguments: dict[str, object],
            result: object,
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            manager.configurations = {name: _build_provider_configuration(name) for name in ("openai", "anthropic")}
            received = self._replace_delegate(monkeypatch, delegate, result)
            expected = deepcopy(arguments)
            expected_result = deepcopy(result)

            for tenant_id, provider, model, model_type in (
                ("tenant-1", "openai", "gpt-4o", "llm"),
                ("tenant-2", "anthropic", "embed-1", ModelType.TEXT_EMBEDDING),
            ):
                target = {"tenant_id": tenant_id, "provider": provider, "model": model, "model_type": model_type}
                assert method(service, **target, **arguments) == expected_result

            assert manager.get_configurations_calls == ["tenant-1", "tenant-2"]
            assert received == [
                ("openai", {"model": "gpt-4o", "model_type": ModelType.LLM, **expected}),
                ("anthropic", {"model": "embed-1", "model_type": ModelType.TEXT_EMBEDDING, **expected}),
            ]
            assert all(isinstance(submitted["model_type"], ModelType) for _provider, submitted in received)

        def test_switch_preferred_provider_should_convert_enum_and_delegate(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            manager.configurations = {name: _build_provider_configuration(name) for name in ("openai", "anthropic")}
            received = self._replace_delegate(
                monkeypatch, ProviderConfiguration.switch_preferred_provider_type, result=True
            )

            service.switch_preferred_provider("tenant-1", "openai", "system")
            service.switch_preferred_provider("tenant-2", "anthropic", "custom")

            assert manager.get_configurations_calls == ["tenant-1", "tenant-2"]
            assert received == [
                ("openai", {"provider_type": ProviderType.SYSTEM}),
                ("anthropic", {"provider_type": ProviderType.CUSTOM}),
            ]
            assert all(isinstance(submitted["provider_type"], ProviderType) for _provider, submitted in received)

    class TestModelProviderServiceListingsAndDefaults:
        def test_get_models_by_model_type_should_group_active_non_deprecated_models(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service, _manager, configurations = _create_service_with_fake_manager(monkeypatch)
            openai = _build_provider_entity("openai", "OpenAI")
            anthropic = _build_provider_entity("anthropic", "Anthropic")
            mistral = _build_provider_entity("mistral", "Mistral")
            configurations.models = [
                _build_available_llm("gpt-4o", provider=openai),
                _build_available_llm("old-openai", provider=openai, deprecated=True),
                _build_available_llm("old-anthropic", provider=anthropic, deprecated=True),
                _build_available_llm("mistral-large", provider=mistral),
                _build_available_llm("gpt-4o-mini", provider=openai),
            ]

            result = service.get_models_by_model_type(tenant_id="tenant-1", model_type=ModelType.LLM)

            assert configurations.get_models_calls == [{"model_type": ModelType.LLM, "only_active": True}]
            assert [
                (group.tenant_id, group.provider, group.label.en_us, [model.model for model in group.models])
                for group in result
            ] == [
                ("tenant-1", "openai", "OpenAI", ["gpt-4o", "gpt-4o-mini"]),
                ("tenant-1", "mistral", "Mistral", ["mistral-large"]),
            ]

        @pytest.mark.parametrize(
            ("credentials", "schema", "expected_count"),
            [
                (None, None, 0),
                ({"api_key": "x"}, None, 0),
                (
                    {"api_key": "x"},
                    SimpleNamespace(
                        parameter_rules=[
                            ParameterRule(
                                name="temperature",
                                label=I18nObject(en_US="Temperature"),
                                type=ParameterType.FLOAT,
                            )
                        ]
                    ),
                    1,
                ),
            ],
        )
        def test_get_model_parameter_rules_should_handle_missing_credentials_and_schema(
            self,
            credentials: dict[str, Any] | None,
            schema: Any,
            expected_count: int,
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            service = ModelProviderService()
            provider_configuration = MagicMock()
            provider_configuration.get_current_credentials.return_value = credentials
            provider_configuration.get_model_schema.return_value = schema
            monkeypatch.setattr(
                service,
                "_get_provider_configuration",
                MagicMock(return_value=provider_configuration),
            )

            result = service.get_model_parameter_rules(tenant_id="tenant-1", provider="openai", model="gpt-4o")

            assert len(result) == expected_count
            provider_configuration.get_current_credentials.assert_called_once_with(
                model_type=ModelType.LLM,
                model="gpt-4o",
            )
            if credentials:
                provider_configuration.get_model_schema.assert_called_once_with(
                    model_type=ModelType.LLM,
                    model="gpt-4o",
                    credentials=credentials,
                )
            else:
                provider_configuration.get_model_schema.assert_not_called()

        def test_get_default_model_selection_uses_saved_workspace_choice(
            self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            sqlite_session.add(
                TenantDefaultModel(
                    tenant_id="tenant-1",
                    model_type=ModelType.LLM,
                    provider_name="langgenius/openai/openai",
                    model_name="gpt-4o",
                )
            )
            sqlite_session.commit()
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)

            result = service.get_default_model_selection("tenant-1", ModelType.LLM, session=sqlite_session)

            assert result == ("langgenius/openai/openai", "gpt-4o")
            assert manager.get_configurations_calls == []

        @pytest.mark.parametrize(
            ("model_names", "expected"),
            [(("gpt-4o",), ("langgenius/openai/openai", "gpt-4o")), ((), None)],
            ids=["first-active-model", "no-active-models"],
        )
        def test_get_default_model_selection_discovers_active_model_without_writing(
            self,
            sqlite_session: Session,
            model_names: tuple[str, ...],
            expected: tuple[str, str] | None,
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            service, _manager, configurations = _create_service_with_fake_manager(monkeypatch)
            configurations.models = [_build_available_llm(name) for name in model_names]

            result = service.get_default_model_selection("tenant-1", ModelType.LLM, session=sqlite_session)

            assert result == expected
            assert configurations.get_models_calls == [{"model_type": ModelType.LLM, "only_active": True}]
            assert sqlite_session.query(TenantDefaultModel).filter_by(tenant_id="tenant-1").first() is None

        def test_resolve_default_model_selection_releases_connection_before_fallback(
            self,
            sqlite_engine: Engine,
            sqlite_session_factory: sessionmaker[Session],
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            """With no saved choice, release the read connection before discovering the first active model."""
            tenant_id = "tenant-1"
            service, manager, configurations = _create_service_with_fake_manager(monkeypatch)
            configurations.models = [_build_available_llm("gpt-4o-mini"), _build_available_llm("gpt-4o")]
            provider_calls_at_checkin: list[tuple[str, ...]] = []

            def record_checkin(_connection: object, _connection_record: object) -> None:
                """Capture whether discovery has already started when the read connection is returned."""
                provider_calls_at_checkin.append(tuple(manager.get_configurations_calls))

            event.listen(sqlite_engine, "checkin", record_checkin)
            try:
                result = service.resolve_default_model_selection(
                    tenant_id, ModelType.LLM, session_factory=sqlite_session_factory
                )
            finally:
                event.remove(sqlite_engine, "checkin", record_checkin)

            assert provider_calls_at_checkin == [()]
            assert manager.get_configurations_calls == [tenant_id]
            assert configurations.get_models_calls == [{"model_type": ModelType.LLM, "only_active": True}]
            assert result == ("langgenius/openai/openai", "gpt-4o-mini")
            statement = select(TenantDefaultModel).where(TenantDefaultModel.tenant_id == tenant_id)
            with sqlite_session_factory() as session:
                assert session.scalar(statement) is None

        def test_get_default_model_selection_returns_none_when_provider_discovery_fails(
            self, sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            manager.get_configurations_error = RuntimeError("provider unavailable")

            result = service.get_default_model_selection("tenant-1", ModelType.LLM, session=sqlite_session)

            assert result is None

        def test_get_default_model_of_model_type_should_return_response_when_manager_returns_model(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            manager.get_default_model_result = SimpleNamespace(
                model="gpt-4o",
                model_type=ModelType.LLM,
                provider=SimpleNamespace(
                    provider="openai",
                    label=I18nObject(en_US="OpenAI"),
                    icon_small=None,
                    supported_model_types=[ModelType.LLM],
                ),
            )

            result = service.get_default_model_of_model_type(tenant_id="tenant-1", model_type=ModelType.LLM)

            assert result is not None
            assert result.model == "gpt-4o"
            assert result.provider.provider == "openai"
            assert manager.get_default_model_calls == [{"tenant_id": "tenant-1", "model_type": ModelType.LLM}]

        def test_get_default_model_of_model_type_should_return_none_when_manager_returns_none(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)

            result = service.get_default_model_of_model_type(tenant_id="tenant-1", model_type=ModelType.LLM)

            assert result is None
            assert manager.get_default_model_calls == [{"tenant_id": "tenant-1", "model_type": ModelType.LLM}]

        def test_get_default_model_of_model_type_should_return_none_when_no_configuration_is_saved(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            manager.get_default_model_error = RuntimeError("boom")

            result = service.get_default_model_of_model_type(tenant_id="tenant-1", model_type=ModelType.LLM)

            assert result is None

        @pytest.mark.parametrize(
            "error",
            [
                ValueError("Invalid provider: langgenius/openai/openai"),
                RuntimeError("Plugin daemon unavailable"),
            ],
        )
        def test_get_default_model_of_model_type_should_preserve_saved_configuration_on_provider_failure(
            self,
            sqlite_session: Session,
            error: Exception,
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            saved_model = TenantDefaultModel(
                tenant_id="tenant-1",
                model_type=ModelType.LLM,
                provider_name="langgenius/openai/openai",
                model_name="gpt-4o",
            )
            sqlite_session.add(saved_model)
            sqlite_session.commit()
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            manager.get_default_model_error = error

            result = service.get_default_model_of_model_type(tenant_id="tenant-1", model_type=ModelType.LLM)

            assert result is not None
            assert result.model == "gpt-4o"
            assert result.model_type == ModelType.LLM
            assert result.provider.provider == "langgenius/openai/openai"
            assert result.provider.tenant_id == "tenant-1"
            assert result.provider.label.en_us == "langgenius/openai/openai"
            assert result.provider.label.zh_hans == "langgenius/openai/openai"
            assert result.provider.icon_small is None
            assert result.provider.supported_model_types == []
            assert result.model_dump(mode="json")["model_type"] == "llm"
            sqlite_session.refresh(saved_model)
            assert saved_model.model_name == "gpt-4o"
            assert saved_model.provider_name == "langgenius/openai/openai"

        @pytest.mark.parametrize(
            ("tenant_id", "model_type"),
            [("other-tenant", ModelType.LLM), ("tenant-1", ModelType.TEXT_EMBEDDING)],
        )
        def test_get_default_model_of_model_type_should_not_fall_back_to_another_tenant_or_model_type(
            self,
            sqlite_session: Session,
            tenant_id: str,
            model_type: ModelType,
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            sqlite_session.add(
                TenantDefaultModel(
                    tenant_id=tenant_id,
                    model_type=model_type,
                    provider_name="langgenius/openai/openai",
                    model_name="configured-model",
                )
            )
            sqlite_session.commit()
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)
            manager.get_default_model_error = ValueError("Invalid provider: langgenius/openai/openai")

            result = service.get_default_model_of_model_type(tenant_id="tenant-1", model_type=ModelType.LLM)

            assert result is None

        def test_update_default_model_of_model_type_should_delegate_to_provider_manager(
            self, monkeypatch: pytest.MonkeyPatch
        ) -> None:
            service, manager, _configurations = _create_service_with_fake_manager(monkeypatch)

            service.update_default_model_of_model_type(
                tenant_id="tenant-1",
                model_type=ModelType.LLM,
                provider="openai",
                model="gpt-4o",
            )

            assert manager.update_default_model_record_calls == [
                {
                    "tenant_id": "tenant-1",
                    "model_type": ModelType.LLM,
                    "provider": "openai",
                    "model": "gpt-4o",
                }
            ]

        def test_get_model_provider_icon_should_fetch_icon_bytes_from_factory(
            self,
            monkeypatch: pytest.MonkeyPatch,
        ) -> None:
            service = ModelProviderService()
            factory_instance = MagicMock()
            factory_instance.get_provider_icon.return_value = (
                b"icon-bytes",
                "image/png",
            )
            factory_constructor = MagicMock(return_value=factory_instance)
            monkeypatch.setattr(
                service_module,
                "create_plugin_model_provider_factory",
                factory_constructor,
            )

            result = service.get_model_provider_icon(
                tenant_id="tenant-1",
                provider="openai",
                icon_type="icon_small",
                lang="en_US",
            )

            factory_constructor.assert_called_once_with(tenant_id="tenant-1")
            factory_instance.get_provider_icon.assert_called_once_with("openai", "icon_small", "en_US")
            assert result == (b"icon-bytes", "image/png")
