"""Trusted AppRunner requests carry exact credential IDs. Their results stay in memory."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from services.credentials.query import ToolRuntimeCredential


@dataclass(frozen=True, slots=True)
class RuntimeCredentialRequest:
    credential_id: str
    provider: str
    kind: str


@dataclass(frozen=True, slots=True)
class ResolvedRuntimeCredential(RuntimeCredentialRequest):
    values: Mapping[str, object] = field(repr=False)


@dataclass(frozen=True, slots=True)
class ModelCredentialSchema:
    provider_names: tuple[str, ...]
    secret_fields: tuple[str, ...]


type ModelSchemaLookup = Callable[[str], ModelCredentialSchema | None]
type ToolDecryptor = Callable[[ToolRuntimeCredential], Mapping[str, object]]


class RuntimeCredentialError(Exception):
    """An expected failure with a message safe for the trusted caller."""


class InvalidRuntimeCredentialError(RuntimeCredentialError):
    """Unsupported kind, malformed configuration or failed decryption."""


class RuntimeCredentialNotFoundError(RuntimeCredentialError):
    """The provider or scoped credential is unavailable."""
