"""Detached Call-owned observations from the authorized BYOA Invocation."""

from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated, Literal, NotRequired, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue, with_config
from typing_extensions import TypedDict

from .contracts import DispatchInput, ParentScope


class ExternalCallState(StrEnum):
    WORKING = "working"
    INPUT_REQUIRED = "input-required"
    AUTH_REQUIRED = "auth-required"
    SUCCEEDED = "completed"
    FAILED = "failed"
    CANCELLED = "canceled"
    UNKNOWN = "unknown"


@with_config(ConfigDict(strict=True, extra="forbid"))
class ExternalInputAction(TypedDict):
    """A provider question without any authorization path."""

    question: str


@with_config(ConfigDict(strict=True, extra="forbid"))
class ExternalAuthorizationAction(TypedDict):
    """The optional path is only present for a validated provider URL."""

    question: str
    path_available: bool
    authorization_url: NotRequired[str]


type ExternalAction = ExternalInputAction | ExternalAuthorizationAction


class ExternalInputRequired(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="ignore")

    kind: Literal["input_required"]
    question: str


class ExternalInputUnavailable(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="ignore")

    kind: Literal["input_unavailable"]
    question: str


class ExternalAuthorizationRequired(BaseModel):
    """Older handoffs without a path carry only their authorization question."""

    model_config = ConfigDict(strict=True, frozen=True, extra="ignore")

    kind: Literal["authorization_required"]
    question: str
    path_available: bool = False
    authorization_url: str | None = None


type ExternalActionMessage = Annotated[
    ExternalInputRequired | ExternalInputUnavailable | ExternalAuthorizationRequired, Field(discriminator="kind")
]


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
    action: ExternalAction | None = None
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
