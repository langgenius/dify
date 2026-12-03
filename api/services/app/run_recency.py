"""Application service for throttled App and Roster Agent run recency tracking.

Invariants:
- Recording a production run is best-effort and must never abort execution.
- Redis throttle failures skip database writes rather than causing unthrottled
  write amplification against PostgreSQL and downstream CDC consumers.
"""

import logging
from collections.abc import Callable
from datetime import datetime
from enum import StrEnum
from typing import Protocol

logger = logging.getLogger(__name__)


class ResourceKind(StrEnum):
    """Quota-pool resource discriminator for recency keys and updates."""

    APP = "app"
    ROSTER_AGENT = "agent"


class AppRunRecencyRecorder(Protocol):
    def record_app(self, tenant_id: str, app_id: str) -> None: ...

    def record_roster_agent(self, tenant_id: str, agent_id: str) -> None: ...


class RunRecencyThrottle(Protocol):
    def acquire(self, tenant_id: str, kind: ResourceKind, resource_id: str) -> bool:
        """Return True when the caller should persist ``last_run_at`` for this resource."""


class RunRecencyStore(Protocol):
    def touch(self, tenant_id: str, kind: ResourceKind, resource_id: str, started_at: datetime) -> None:
        """Advance ``last_run_at`` monotonically for one eligible resource without changing ``updated_at``."""


class AppRunRecencyService:
    """Coordinate throttled recency updates for Apps and native Roster Agents."""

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

    def _record(self, tenant_id: str, kind: ResourceKind, resource_id: str) -> None:
        if not self._is_enabled():
            return
        try:
            if not self._throttle.acquire(tenant_id, kind, resource_id):
                return
            self._store.touch(tenant_id, kind, resource_id, self._now())
        except Exception:
            logger.warning("Failed to record run recency for %s %s", kind.value, resource_id, exc_info=True)

    def record_app(self, tenant_id: str, app_id: str) -> None:
        """Record a production run for an ordinary App."""
        self._record(tenant_id, ResourceKind.APP, app_id)

    def record_roster_agent(self, tenant_id: str, agent_id: str) -> None:
        """Record a production run for a native Roster Agent."""
        self._record(tenant_id, ResourceKind.ROSTER_AGENT, agent_id)
