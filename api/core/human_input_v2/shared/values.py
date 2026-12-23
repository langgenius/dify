"""Primitive-independent identifiers, scopes, email, and time values."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, NewType, override

from pydantic import BeforeValidator


class RunGateway(StrEnum):
    DIFY = "dify"
    ENTERPRISE = "enterprise"


class FormVersion(StrEnum):
    V1 = "1"
    V2 = "2"


def _coerce_run_gateway(value: object) -> object:
    if isinstance(value, RunGateway):
        return value
    if isinstance(value, str):
        return RunGateway(value)
    return value


def _coerce_form_version(value: object) -> object:
    if isinstance(value, FormVersion):
        return value
    if isinstance(value, str):
        return FormVersion(value)
    return value


# Strict Pydantic models validate JSON and ORM strings, so coerce before their
# strict enum check instead of relaxing the rest of the model.
RunGatewayValue = Annotated[RunGateway, BeforeValidator(_coerce_run_gateway)]
FormVersionValue = Annotated[FormVersion, BeforeValidator(_coerce_form_version)]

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
