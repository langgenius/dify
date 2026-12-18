"""Worker scheduling contracts shared by synchronous admission and durable queue recovery."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from .contracts import CallStatus, ParentScope, TargetKind

LOCAL_TARGETS = frozenset((TargetKind.DIFY, TargetKind.TEMPORARY))
ROOT_CALL_LIMIT = 128
TERMINAL_GRACE = timedelta(minutes=1)
RECOVERY_GRACE = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class CallWork:
    """Server-resolved scheduler data; broker messages carry only a Call ID."""

    scope: ParentScope
    status: CallStatus
    dispatch_token: str | None
    execution_ref: str | None
    target_kind: TargetKind = TargetKind.DIFY
    deadline_at: datetime | None = None
    stop_requested_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class DispatchLimits:
    """A backend-supplied workspace limit and the target kinds that can currently dispatch."""

    concurrent_slots: int
    runnable_kinds: frozenset[TargetKind] = LOCAL_TARGETS


@dataclass(frozen=True, slots=True)
class ObservationLease:
    """Reserve one read turn for the actual backend run and its committed cursor."""

    call_id: str
    token: str
    cursor: str
    stop_sent: bool


class NativeCallScheduling(Protocol):
    """Recover worker loss from database state without renewing submission permission."""

    def due(self, now: datetime) -> tuple[str, ...]: ...

    def reserve_submission_lookup(self, call_id: str, now: datetime) -> bool: ...

    def claim_observation(self, call_id: str, now: datetime) -> ObservationLease | None: ...

    def finish_observation(
        self, lease: ObservationLease, now: datetime, *, cursor: str, retry_immediately: bool
    ) -> None: ...
