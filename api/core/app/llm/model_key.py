"""Canonical hosted model identity, independent of credential payloads."""

from core.entities.provider_configuration import ProviderConfiguration
from core.entities.provider_entities import current_quota_configuration
from core.model_manager import ModelInstance
from graphon.model_runtime.entities.model_entities import ModelType
from models.provider import ProviderType
from models.provider_ids import ModelProviderID


def canonical_model_key(
    configuration: ProviderConfiguration, *, model_type: ModelType, model_name: str
) -> tuple[str, str]:
    """Resolve a normalized provider and model from a bound configuration.

    Use the selected SYSTEM quota's typed deployment mapping, matching
    get_current_credentials' last matching nonempty base_model_name rule.
    Custom routes and unmapped deployments retain the requested model ID.
    Never read credential dictionaries or borrow another quota bucket.
    """
    canonical_name = model_name
    if configuration.using_provider_type == ProviderType.SYSTEM:
        quota = current_quota_configuration(configuration.system_configuration)
        if quota is not None:
            for deployment in quota.restrict_models:
                if (
                    deployment.model_type == model_type
                    and deployment.model == model_name
                    and deployment.base_model_name
                ):
                    canonical_name = deployment.base_model_name

    return str(ModelProviderID(configuration.provider.provider)), canonical_name


def canonical_model_key_for_instance(instance: ModelInstance) -> tuple[str, str]:
    """Resolve identity using the actual instance route, without fetching credentials."""
    return canonical_model_key(
        instance.provider_model_bundle.configuration,
        model_type=instance.model_type_instance.model_type,
        model_name=instance.model_name,
    )
