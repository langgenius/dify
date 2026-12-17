"""Sandbox usage input, detached results and store transaction requirements."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from libs.datetime_utils import ensure_naive_utc
from services.errors.agent_inner import SandboxUsageError, SandboxUsageFailure


class SandboxUsageEvent(BaseModel):
    """Validated delivery envelope for a provider or application collector event."""

    id: str = Field(min_length=1, max_length=255)
    source: Literal["application", "provider"]
    type: str = Field(min_length=1, max_length=96)
    timestamp: str | None = None
    sandbox_id: str | None = Field(default=None, max_length=128)
    execution_id: str | None = Field(default=None, max_length=128)
    payload: dict[str, JsonValue]
    model_config = ConfigDict(extra="forbid")


def parse_usage_timestamp(value: object) -> datetime | None:
    """Return an offset-aware string as naive UTC, or None when it is absent."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise SandboxUsageError(SandboxUsageFailure.INVALID_TIMESTAMP)
    try:
        result = datetime.fromisoformat(value)
    except ValueError as exc:
        raise SandboxUsageError(SandboxUsageFailure.INVALID_TIMESTAMP) from exc
    if result.tzinfo is None:
        raise SandboxUsageError(SandboxUsageFailure.TIMESTAMP_REQUIRES_TIMEZONE)
    return ensure_naive_utc(result)


@dataclass(frozen=True, slots=True)
class SandboxUsageIngestResult:
    """Classify each delivered event once after its batch commits."""

    accepted: int
    duplicates: int
    conflicts: int
    ignored: int


@dataclass(frozen=True, slots=True)
class SandboxUsageDiagnostics:
    """Count unresolved evidence and executions within one project."""

    unresolved_events: int = 0
    conflict_events: int = 0
    open_executions: int = 0
    unattributed_executions: int = 0


@dataclass(frozen=True, slots=True)
class SandboxUsageState:
    """Report activation and completed scans as UTC strings, with None for absent timestamps."""

    enabled: bool
    project_id: str
    started_at: str | None
    checkpoint_at: str | None
    full_scan_at: str | None
    diagnostics: SandboxUsageDiagnostics


class SandboxUsageStore(Protocol):
    """Persist provider-authoritative usage independently of Agent business transactions."""

    def get_state(self, *, project_id: str, start: datetime) -> SandboxUsageState:
        """Read a configured project's state, creating the initial activation if absent.

        Initialization and its state read share a transaction. With an existing
        activation, polling uses unlocked reads. Raise SandboxUsageError if the
        configured start disagrees with the persisted activation.
        """
        ...

    def ingest(
        self, *, project_id: str, start: datetime, events: Sequence[SandboxUsageEvent]
    ) -> SandboxUsageIngestResult:
        """Lock the project activation and reconcile all deliveries in one transaction.

        The store verifies immutable activation, deduplicates provider events, preserves
        conflicting evidence, and attributes usage only through the persisted ownership
        chain. Invalid input rolls back the entire batch, including any new activation.
        Return counts only after the batch commits.
        """
        ...
