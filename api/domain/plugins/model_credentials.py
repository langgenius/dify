"""Model credential lookups must respect provider ownership and declared secret fields."""

from collections.abc import Sequence

from domain.plugins.provider_id import normalize_model_provider_id, normalize_provider_id
from graphon.model_runtime.entities.provider_entities import CredentialFormSchema, FormType


def configured_provider_names(provider: str) -> tuple[str, ...]:
    """Allow a legacy short name only if it resolves back to this exact configured plugin."""
    name = normalize_provider_id(provider).rsplit("/", 1)[1]
    return (provider, name) if normalize_model_provider_id(name) == provider else (provider,)


def secret_variables(schemas: Sequence[CredentialFormSchema]) -> list[str]:
    """Return declared secret names in form order, preserving repeated fields and empty forms."""
    return [schema.variable for schema in schemas if schema.type == FormType.SECRET_INPUT]
