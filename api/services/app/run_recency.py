"""Application service for buffering, flushing, and ranking App and Roster Agent recency.

Invariants:
- Recording a start is best-effort and must never abort an executing run.
- Flushing commits database writes before acknowledging buffered entries; a crash
  on either side of commit is safe to retry without losing newer timestamps.
- Ranking reads pending buffered starts before reading a fresh primary database
  snapshot so a concurrent flush cannot hide a timestamp from both views.
"""

import logging
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from typing import Protocol

from domain.app.run_recency import QuotaCandidate, ResourceKey, RunStart, rank_candidates

logger = logging.getLogger(__name__)


class RunRecencyUnavailableError(Exception):
    """Pending starts could not be read; callers must retry rather than use DB-only order."""


class RunStartBuffer(Protocol):
    def record(self, start: RunStart) -> None:
        """Keep the newest start per owner and resource, atomically marking it dirty."""
        ...

    def pending(self, tenant_id: str) -> Mapping[ResourceKey, datetime]:
        """Return this tenant's pending snapshot or raise RunRecencyUnavailableError."""
        ...

    def batches(self) -> Iterator[Sequence[RunStart]]:
        """Yield bounded, non-destructive batches for one flush sweep."""
        ...

    def acknowledge(self, batch: Sequence[RunStart]) -> None:
        """Remove only entries at or below the committed batch timestamps."""
        ...


class RunRecencyStore(Protocol):
    def candidates(self, tenant_id: str) -> Sequence[QuotaCandidate]:
        """Read a fresh primary snapshot of eligible resources, with no limit or status cut."""
        ...

    def persist(self, batch: Sequence[RunStart]) -> None:
        """Commit monotonic, owner-scoped updates without modifying ``updated_at``."""
        ...


class AppRunRecencyService:
    """Coordinate best-effort start buffering, monotonic flushes, and effective ranking."""

    def __init__(self, buffer: RunStartBuffer, store: RunRecencyStore) -> None:
        self._buffer = buffer
        self._store = store

    def record(self, start: RunStart) -> None:
        """Buffer one observed production start without propagating storage failures.

        Precondition: ``start`` represents an actual production execution start.
        Postcondition: The buffer holds ``max(existing, start.started_at)`` when
        reachable; on error, the exception is logged and swallowed.
        """
        try:
            self._buffer.record(start)
        except Exception:
            logger.exception("Could not buffer run start for %s/%s", start.tenant_id, start.resource)

    def flush(self) -> int:
        """Persist bounded pending batches and acknowledge only committed writes.

        Precondition: Caller executes outside any request transaction.
        Postcondition: Every acknowledged entry is durably persisted at or above
        its acknowledged timestamp; any failed batch remains unacknowledged for retry.
        Returns the total number of batch entries processed.
        """
        count = 0
        for batch in self._buffer.batches():
            self._store.persist(batch)
            self._buffer.acknowledge(batch)
            count += len(batch)
        return count

    def rank(self, tenant_id: str) -> list[QuotaCandidate]:
        """Return all eligible workspace candidates in canonical quota order.

        Precondition: Callers mutating resource status must hold their workspace
        lock across ranking and status mutation.
        Postcondition: Returns the full eligible candidate pool ordered by
        effective recency before any top-N slice is applied. Raises
        ``RunRecencyUnavailableError`` if pending buffered state cannot be read.
        """
        # The flusher commits before acknowledging. Reading pending first and then
        # opening a fresh primary snapshot prevents a concurrent flush from hiding
        # a timestamp from both reads.
        pending = self._buffer.pending(tenant_id)
        return rank_candidates(self._store.candidates(tenant_id), pending)
