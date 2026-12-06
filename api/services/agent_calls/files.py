"""Detached records for the files an Agent Call has actually received."""

from dataclasses import dataclass
from typing import Protocol

from pydantic import JsonValue

from .contracts import AgentCallError, DispatchInput, ParentScope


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
    ) -> CallFile:
        """Persist one validated, correlated provider file before offering the result."""
        ...
