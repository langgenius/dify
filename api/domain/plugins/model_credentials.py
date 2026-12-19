"""Model credential lookups must respect provider ownership and declared secret fields."""

from collections.abc import Sequence

from domain.plugins.provider_id import normalize_provider_id
from graphon.model_runtime.entities.provider_entities import CredentialFormSchema, FormType


def configured_provider_names(provider: str) -> tuple[str, ...]:
    """For a configured provider, accept its stored name and only the first-party legacy short name."""
    organization, _, name = normalize_provider_id(provider).split("/")
    return (provider, name) if organization == "langgenius" and name != provider else (provider,)


def secret_variables(schemas: Sequence[CredentialFormSchema]) -> list[str]:
    """Return declared secret names in form order, preserving repeated fields and empty forms."""
    return [schema.variable for schema in schemas if schema.type == FormType.SECRET_INPUT]
