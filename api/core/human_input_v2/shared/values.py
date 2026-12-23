"""Primitive-independent identifiers, scopes, email, and time values."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, NewType, Self, override

from pydantic import BaseModel, BeforeValidator, ConfigDict, model_validator


class RunGateway(StrEnum):
    DIFY = "dify"
    ENTERPRISE = "enterprise"


class FormInitiatorType(StrEnum):
    END_USER = "end_user"
    ACCOUNT = "account"


def _coerce_run_gateway(value: object) -> object:
    if isinstance(value, RunGateway):
        return value
    if isinstance(value, str):
        return RunGateway(value)
    return value


def _coerce_form_initiator_type(value: object) -> object:
    if isinstance(value, FormInitiatorType):
        return value
    if isinstance(value, str):
        return FormInitiatorType(value)
    return value


# Strict Pydantic models validate JSON and ORM strings, so coerce before their
# strict enum check instead of relaxing the rest of the model.
RunGatewayValue = Annotated[RunGateway, BeforeValidator(_coerce_run_gateway)]
FormInitiatorTypeValue = Annotated[FormInitiatorType, BeforeValidator(_coerce_form_initiator_type)]


class FormOwnerRef(BaseModel):
    """External execution ownership snapshot persisted on delegated forms."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    environment_id: str | None = None
    deployment_id: str | None = None
    revision_id: str | None = None
    node_id: str | None = None
    file_owner_subject: str | None = None
    initiator_type: FormInitiatorTypeValue | None = None
    initiator_id: str | None = None

    @model_validator(mode="after")
    def _validate_initiator_pair(self) -> Self:
        if (self.initiator_type is None) != (self.initiator_id is None):
            raise ValueError("initiator_type and initiator_id must either both be set or both be omitted")
        return self


def _coerce_form_owner_ref(value: object) -> object:
    if value is None or isinstance(value, FormOwnerRef):
        return value
    if isinstance(value, Mapping):
        return FormOwnerRef.model_validate(value)
    return value


FormOwnerRefValue = Annotated[FormOwnerRef, BeforeValidator(_coerce_form_owner_ref)]

AccountId = NewType("AccountId", str)
ContactId = NewType("ContactId", str)
RecipientId = NewType("RecipientId", str)
PlatformEntryId = NewType("PlatformEntryId", str)
TenantId = NewType("TenantId", str)
EmailProviderId = NewType("EmailProviderId", str)
IMIdentityId = NewType("IMIdentityId", str)
IMBindingId = NewType("IMBindingId", str)
IMReconciliationChangeId = NewType("IMReconciliationChangeId", str)
IMSyncRunId = NewType("IMSyncRunId", str)
IMSyncResultId = NewType("IMSyncResultId", str)


@dataclass(frozen=True, slots=True)
class NormalizedEmail:
    """Case-insensitive canonical email used for identity comparisons."""

    value: str

    def __post_init__(self) -> None:
        if not isinstance(self.value, str):
            raise ValueError("value must be a valid email")
        normalized = self.value.strip().casefold()
        local, separator, domain = normalized.partition("@")
        if not separator or not local or not domain or " " in normalized or "@" in domain:
            raise ValueError("value must be a valid email")
        object.__setattr__(self, "value", normalized)

    @override
    def __str__(self) -> str:
        return self.value

    def to_primitive(self) -> str:
        return self.value


@dataclass(frozen=True, slots=True)
class DeploymentScope:
    """Deployment-wide owner scope used by EE Organization contacts."""


@dataclass(frozen=True, slots=True)
class WorkspaceScope:
    """Workspace scope whose id is the corresponding Dify Tenant.id."""

    id: TenantId


type DirectoryScope = DeploymentScope | WorkspaceScope
