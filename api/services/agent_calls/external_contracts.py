"""Detached Call-owned observations from the authorized BYOA Invocation."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from pydantic import JsonValue

from .contracts import DispatchInput, ParentScope


class ExternalCallState(StrEnum):
    WORKING = "working"
    INPUT_REQUIRED = "input-required"
    AUTH_REQUIRED = "auth-required"
    SUCCEEDED = "completed"
    FAILED = "failed"
    CANCELLED = "canceled"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ExternalCallSnapshot:
    """The pinned Invocation's sanitized facts, without wire authority or raw files.

    A missing Task ID is allowed for direct Messages and unresolved submissions.
    `version` identifies a stable actionable update, including later input cycles.
    """

    invocation_id: str
    state: ExternalCallState
    task_id: str | None = None
    context_id: str | None = None
    output: JsonValue = None
    reason: str | None = None
    action: dict[str, JsonValue] | None = None
    can_supplement: bool = False
    version: int = 0
    execution_state: str | None = None


@dataclass(frozen=True, slots=True)
class ExternalCancelReceipt:
    """A transport acknowledgement is independent of the authoritative Task state."""

    accepted: bool
    observation: ExternalCallSnapshot | None = None
    reason: str | None = None


class ExternalCallUnavailableError(ValueError):
    """A confirmed pre-send rejection with a safe machine-readable reason."""


class ExternalCallTransport(Protocol):
    """Carry out BYOA work only on the exact durable Call and pinned revision."""

    def submit(self, attempt: DispatchInput) -> ExternalCallSnapshot: ...
    def recover(self, scope: ParentScope, call_id: str) -> ExternalCallSnapshot | None: ...
    def query(self, attempt: DispatchInput) -> ExternalCallSnapshot: ...
    def supplement(self, attempt: DispatchInput, sequence: int, payload: JsonValue) -> ExternalCallSnapshot: ...
    def cancel(self, attempt: DispatchInput) -> ExternalCancelReceipt: ...
