"""Application service for throttled App and Roster Agent recency tracking and quota ranking.

Invariants:
- Recording a production run is best-effort and must never abort execution.
- Redis throttle failures skip database writes rather than causing unthrottled
  write amplification against PostgreSQL and downstream CDC consumers.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Protocol

from domain.app.run_recency import QuotaCandidate, ResourceKey, ResourceKind, rank_candidates

logger = logging.getLogger(__name__)


class AppRunRecencyRecorder(Protocol):
    def record_app(self, tenant_id: str, app_id: str) -> None: ...

    def record_roster_agent(self, tenant_id: str, agent_id: str) -> None: ...


class RunRecencyThrottle(Protocol):
    def acquire(self, tenant_id: str, resource: ResourceKey) -> bool:
        """Return True when the caller should persist ``last_run_at`` for this resource."""


class RunRecencyStore(Protocol):
    def touch(self, tenant_id: str, resource: ResourceKey, started_at: datetime) -> None:
        """Advance ``last_run_at`` monotonically for one eligible resource without changing ``updated_at``."""

    def candidates(self, tenant_id: str) -> list[QuotaCandidate]:
        """Return all eligible workspace Apps and native Roster Agents."""


class AppRunRecencyService:
    """Coordinate throttled recency updates and canonical workspace quota ranking."""

    def __init__(
        self,
        *,
        throttle: RunRecencyThrottle,
        store: RunRecencyStore,
        now: Callable[[], datetime],
        enabled: Callable[[], bool] | bool = True,
    ) -> None:
        self._throttle = throttle
        self._store = store
        self._now = now
        self._enabled = enabled

    def _is_enabled(self) -> bool:
        return self._enabled() if callable(self._enabled) else self._enabled

    def record(self, tenant_id: str, resource: ResourceKey, started_at: datetime | None = None) -> None:
        """Record a production run if outside the throttle window.

        Best-effort: Redis or SQL errors are logged and suppressed so recency
        tracking never degrades execution availability.
        """
        if not self._is_enabled():
            return
        try:
            if not self._throttle.acquire(tenant_id, resource):
                return
            self._store.touch(tenant_id, resource, started_at if started_at is not None else self._now())
        except Exception:
            logger.warning("Failed to record run recency for %s %s", resource.kind.value, resource.id, exc_info=True)

    def record_app(self, tenant_id: str, app_id: str) -> None:
        """Record a production run for an ordinary App."""
        self.record(tenant_id, ResourceKey(ResourceKind.APP, app_id))

    def record_roster_agent(self, tenant_id: str, agent_id: str) -> None:
        """Record a production run for a native Roster Agent."""
        self.record(tenant_id, ResourceKey(ResourceKind.ROSTER_AGENT, agent_id))

    def rank(self, tenant_id: str) -> list[QuotaCandidate]:
        """Return all eligible workspace resources in canonical quota order."""
        return rank_candidates(self._store.candidates(tenant_id))
