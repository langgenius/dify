from core.app.llm.model_key import canonical_model_key, canonical_model_key_for_instance
from core.entities.provider_entities import (
    QuotaConfiguration,
    QuotaUnit,
    RestrictModel,
    SystemConfiguration,
)
from core.model_manager import ModelInstance
from enums.provider import ProviderQuotaType
from graphon.model_runtime.entities.model_entities import ModelType
from models.provider import ProviderType
from tests.helpers.unit.core.model_fixtures import make_model_config


def test_m1_model_key_resolves_legacy_provider_alias() -> None:
    config = make_model_config(provider="openai", model="gpt-4o-mini", mode="chat")
    instance = ModelInstance(
        provider_model_bundle=config.provider_model_bundle, model="gpt-4o-mini", credentials={"api_key": "secret"}
    )
    assert canonical_model_key_for_instance(instance) == ("langgenius/openai/openai", "gpt-4o-mini")


def test_hosted_deployment_uses_only_selected_typed_base_model_mapping() -> None:
    config = make_model_config(provider="openai", model="deployment", mode="chat")
    configuration = config.provider_model_bundle.configuration
    configuration.using_provider_type = ProviderType.SYSTEM
    configuration.system_configuration = SystemConfiguration(
        enabled=True,
        current_quota_type=ProviderQuotaType.PAID,
        credentials={"base_model_name": "not-the-canonical-model", "api_key": "secret"},
        quota_configurations=[
            QuotaConfiguration(
                quota_type=ProviderQuotaType.TRIAL,
                quota_unit=QuotaUnit.CREDITS,
                quota_limit=100,
                quota_used=0,
                is_valid=True,
                restrict_models=[RestrictModel(model="deployment", model_type=ModelType.LLM, base_model_name="other")],
            ),
            QuotaConfiguration(
                quota_type=ProviderQuotaType.PAID,
                quota_unit=QuotaUnit.CREDITS,
                quota_limit=100,
                quota_used=100,
                is_valid=False,
                restrict_models=[
                    RestrictModel(model="deployment", model_type=ModelType.LLM, base_model_name="gpt-4o-mini"),
                    RestrictModel(model="deployment", model_type=ModelType.TEXT_EMBEDDING, base_model_name="embedding"),
                ],
            ),
        ],
    )
    assert canonical_model_key(configuration, model_type=ModelType.LLM, model_name="deployment") == (
        "langgenius/openai/openai",
        "gpt-4o-mini",
    )
    configuration.using_provider_type = ProviderType.CUSTOM
    assert canonical_model_key(configuration, model_type=ModelType.LLM, model_name="deployment") == (
        "langgenius/openai/openai",
        "deployment",
    )


def test_duplicate_hosted_deployments_select_last_nonempty_base_model() -> None:
    config = make_model_config(provider="openai", model="deployment", mode="chat")
    configuration = config.provider_model_bundle.configuration
    configuration.using_provider_type = ProviderType.SYSTEM
    configuration.system_configuration = SystemConfiguration(
        enabled=True,
        current_quota_type=ProviderQuotaType.PAID,
        quota_configurations=[
            QuotaConfiguration(
                quota_type=ProviderQuotaType.PAID,
                quota_unit=QuotaUnit.CREDITS,
                quota_limit=100,
                quota_used=0,
                is_valid=True,
                restrict_models=[
                    RestrictModel(model="deployment", model_type=ModelType.LLM, base_model_name="previous"),
                    RestrictModel(model="deployment", model_type=ModelType.LLM, base_model_name="gpt-4o-mini"),
                    RestrictModel(model="deployment", model_type=ModelType.LLM, base_model_name=""),
                ],
            ),
        ],
    )
    assert canonical_model_key(configuration, model_type=ModelType.LLM, model_name="deployment") == (
        "langgenius/openai/openai",
        "gpt-4o-mini",
    )
