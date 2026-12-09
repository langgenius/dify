"""Internal contract for a committed Cloud Apps entitlement change."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Protocol


@dataclass(frozen=True, slots=True)
class CapacityChange:
    """A Billing revision scoped to one tenant. Times are naive UTC; None means unlimited."""

    tenant_id: str
    transition_id: str
    revision: int
    effective_at: datetime
    target_limit: int | None
    disable_excess: bool

    def __post_init__(self) -> None:
        """Reject invalid entitlement commands before they can acquire a database lock."""
        if self.effective_at.microsecond:
            raise ValueError("Expected a whole-second Stripe entitlement timestamp")
        if self.effective_at.tzinfo is not None or self.revision <= 0:
            raise ValueError("Expected a positive revision and naive UTC effective time")
        if self.target_limit is None and self.disable_excess:
            raise ValueError("Cannot disable resources with unlimited capacity")
        if self.target_limit is not None and self.target_limit <= 0:
            raise ValueError("Disablement requires a finite positive capacity")


class ChangeOutcome(StrEnum):
    APPLIED = "applied"
    PREVIEW = "preview"
    SUPERSEDED = "superseded"


@dataclass(frozen=True, slots=True)
class CapacityResult:
    outcome: ChangeOutcome
    disabled_apps: int
    disabled_agents: int
    effective_at: datetime

    @property
    def adjustment_deadline(self) -> datetime | None:
        """Only an applied disablement has a window; redelivery time never enters this calculation."""
        if self.outcome == ChangeOutcome.APPLIED and self.disabled_apps + self.disabled_agents > 0:
            return self.effective_at + timedelta(days=7)
        return None


class ChangeConflictError(Exception):
    """An immutable receipt disagrees with a command's identity or facts."""


class WorkspaceNotFoundError(Exception):
    """There is no workspace row to lock."""


class ChangeUnavailableError(Exception):
    """The command cannot be applied in the current deployment or before its effective time."""


class CapacityStore(Protocol):
    def reconcile(self, change: CapacityChange, *, preview: bool) -> CapacityResult:
        """Under the tenant lock, apply once and store the result atomically; previews never mutate state."""
        ...


class AppQuotaTransitionService:
    def __init__(
        self, store: CapacityStore, cloud: Callable[[], bool], writes: Callable[[], bool], now: Callable[[], datetime]
    ) -> None:
        self._store = store
        self._cloud = cloud
        self._writes = writes
        self._now = now

    def reconcile(self, change: CapacityChange, *, preview: bool) -> CapacityResult:
        """Accept only effective Cloud changes. Refuse disabled writes rather than acknowledging delivery."""
        if not self._cloud() or (not preview and not self._writes()) or self._now() < change.effective_at:
            raise ChangeUnavailableError
        return self._store.reconcile(change, preview=preview)
