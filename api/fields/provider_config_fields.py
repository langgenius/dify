"""Response and request schema for ProviderConfig-family credential forms.

``ProviderConfigResponse`` is the public projection of ``ProviderConfig``: a union
discriminated on ``type`` in which ``options`` and ``multiple`` exist only on
``select`` fields and ``scope`` only on selector fields. Plugin manifests keep
parsing leniently into ``ProviderConfig``; only the response is narrowed.
"""

from typing import Annotated, Literal

from pydantic import Field, RootModel, field_validator

from core.entities.parameter_entities import AppSelectorScope, ModelSelectorScope, ToolSelectorScope
from core.entities.provider_entities import ProviderConfigType
from core.tools.entities.common_entities import I18nObject
from fields.base import ResponseModel

type CredentialValue = str | bool | int | float | list[str] | dict[str, object] | list[dict[str, object]] | None
"""A submitted credential field value; the object forms carry selector-field values."""

type SecretUpdatesPayload = Annotated[
    dict[str, str | None] | None,
    Field(
        description=(
            "Patch for secret fields, keyed by field name: an absent key keeps the stored secret, "
            "a string replaces it, and null clears it. When sent, credentials holds only non-secret "
            "fields and replaces them as a whole. When omitted, the legacy [__HIDDEN__] placeholder "
            "keeps a stored value."
        ),
    ),
]


class ProviderConfigOptionResponse(ResponseModel):
    value: str
    label: I18nObject


class _ProviderConfigFieldResponse(ResponseModel):
    name: str
    required: bool = False
    default: int | str | float | bool | None = None
    label: I18nObject | None = None
    help: I18nObject | None = None
    url: str | None = None
    placeholder: I18nObject | None = None


class SecretInputProviderConfigResponse(_ProviderConfigFieldResponse):
    type: Literal[ProviderConfigType.SECRET_INPUT]


class TextInputProviderConfigResponse(_ProviderConfigFieldResponse):
    type: Literal[ProviderConfigType.TEXT_INPUT]


class BooleanProviderConfigResponse(_ProviderConfigFieldResponse):
    type: Literal[ProviderConfigType.BOOLEAN]


class SelectProviderConfigResponse(_ProviderConfigFieldResponse):
    type: Literal[ProviderConfigType.SELECT]
    options: list[ProviderConfigOptionResponse]
    multiple: bool = False

    @field_validator("options", mode="before")
    @classmethod
    def _missing_options_as_empty(cls, value: object) -> object:
        return [] if value is None else value


class AppSelectorProviderConfigResponse(_ProviderConfigFieldResponse):
    type: Literal[ProviderConfigType.APP_SELECTOR]
    scope: AppSelectorScope | None = None


class ModelSelectorProviderConfigResponse(_ProviderConfigFieldResponse):
    type: Literal[ProviderConfigType.MODEL_SELECTOR]
    scope: ModelSelectorScope | None = None


class ToolsSelectorProviderConfigResponse(_ProviderConfigFieldResponse):
    type: Literal[ProviderConfigType.TOOLS_SELECTOR]
    scope: ToolSelectorScope | None = None


class ProviderConfigResponse(
    RootModel[
        Annotated[
            SecretInputProviderConfigResponse
            | TextInputProviderConfigResponse
            | BooleanProviderConfigResponse
            | SelectProviderConfigResponse
            | AppSelectorProviderConfigResponse
            | ModelSelectorProviderConfigResponse
            | ToolsSelectorProviderConfigResponse,
            Field(discriminator="type"),
        ]
    ]
):
    """One credential form field, discriminated on ``type``."""
