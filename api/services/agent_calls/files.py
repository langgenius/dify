"""Detached records for the files an Agent Call has actually received."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator, model_validator
from typing_extensions import TypedDict

from .contracts import AgentCallError, DispatchInput, ParentScope


class Attachment(TypedDict):
    """Canonical material delivered to a child with its transfer method."""

    transfer_method: str
    reference: str


class CallFileVariableType(StrEnum):
    FILE = "file"
    ARRAY = "array[file]"


class CallLogFileAvailability(StrEnum):
    AVAILABLE = "available"
    PERMISSION_DENIED = "permission_denied"
    DELETED = "deleted"


class CallFileSlot(BaseModel):
    """One declared position in a child output. An unnamed delivery has no slot."""

    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    variable_name: str = Field(min_length=1, max_length=128)
    variable_type: CallFileVariableType
    variable_index: int = Field(default=0, strict=True, ge=0, le=9999)

    @field_validator("variable_name")
    @classmethod
    def _valid_name(cls, value: str) -> str:
        """Reject control characters before writing the trimmed display name to the log."""
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValueError("Invalid output variable name")
        return value

    @model_validator(mode="after")
    def _valid_position(self) -> Self:
        """Require explicit array order and reserve position zero for scalar files."""
        if self.variable_type == CallFileVariableType.ARRAY and "variable_index" not in self.model_fields_set:
            raise ValueError("An array file requires a position")
        if self.variable_type == CallFileVariableType.FILE and self.variable_index != 0:
            raise ValueError("A scalar file must use position zero")
        return self


@dataclass(frozen=True, slots=True)
class FileAuthority:
    """Private launch assertions received only from the trusted Agent runtime."""

    run_id: str
    capability: str | None = field(default=None, repr=False)
    call_id: str | None = None
    dispatch_token: str | None = field(default=None, repr=False)


class FileAuthorityPayload(BaseModel):
    """Wire claims that must be matched to an actual execution before use."""

    run_id: str = Field(min_length=32, max_length=36)
    capability: str | None = Field(default=None, max_length=101, repr=False)
    call_id: str | None = Field(default=None, max_length=36)
    dispatch_token: str | None = Field(default=None, max_length=36, repr=False)

    model_config = ConfigDict(extra="forbid")

    def claims(self) -> FileAuthority:
        """Convert transport claims for subsequent authentication."""
        return FileAuthority(self.run_id, self.capability, self.call_id, self.dispatch_token)


@dataclass(frozen=True, slots=True)
class CallFile:
    """An explicit stored file reference; every read requires separate authority."""

    id: str
    reference: str
    name: str
    mime_type: str
    size: int
    source_url: str | None = None

    def visible_metadata(self) -> dict[str, JsonValue]:
        """Publish only the durable locator and stable file metadata."""
        return {
            "reference": self.reference,
            "name": self.name,
            "mime_type": self.mime_type,
            "size": self.size,
            "source_url": self.source_url,
        }


@dataclass(frozen=True, slots=True)
class RunFileOwner:
    """The real runner, determined from launch credentials or a bound Call."""

    scope: ParentScope
    run_id: str
    child_call_id: str | None = None


class CallFileError(AgentCallError):
    """A safe file denial or unavailable reason."""


class ExternalCallFileWriter(Protocol):
    def deliver_external_file(
        self,
        attempt: DispatchInput,
        *,
        delivery_key: str,
        name: str,
        mime_type: str,
        content: bytes,
        source_url: str | None,
        slot: CallFileSlot | None = None,
    ) -> CallFile:
        """Persist one validated, correlated provider file before offering the result."""
        ...
