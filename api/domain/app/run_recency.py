"""Pure domain model and canonical ranking order for workspace quota recency.

Invariants:
- All timestamps in this module are naive UTC (``tzinfo is None``).
- Ranking never substitutes an edit timestamp for an actual production run:
  unrun resources keep ``last_run_at=None`` and sort after run resources.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


def _require_naive_utc(value: datetime, *, field_name: str) -> None:
    if value.tzinfo is not None:
        raise ValueError(f"{field_name} must be a naive UTC datetime")


class ResourceKind(StrEnum):
    """Logical quota-pool resource discriminator."""

    APP = "app"
    ROSTER_AGENT = "agent"


@dataclass(frozen=True, slots=True)
class ResourceKey:
    """Stable identifier for one logical quota-pool resource."""

    kind: ResourceKind
    id: str


@dataclass(frozen=True, slots=True)
class QuotaCandidate:
    """Persisted quota candidate for deterministic ordering.

    Precondition: ``updated_at``, ``created_at``, and any non-None ``last_run_at``
    are naive UTC datetimes.
    """

    resource: ResourceKey
    status: str
    last_run_at: datetime | None
    updated_at: datetime
    created_at: datetime

    def __post_init__(self) -> None:
        if self.last_run_at is not None:
            _require_naive_utc(self.last_run_at, field_name="last_run_at")
        _require_naive_utc(self.updated_at, field_name="updated_at")
        _require_naive_utc(self.created_at, field_name="created_at")


def rank_candidates(candidates: Sequence[QuotaCandidate]) -> list[QuotaCandidate]:
    """Return eligible candidates in canonical workspace quota order.

    Precondition: ``candidates`` contains only eligible workspace resources
    (External Agents, Universal Apps, workflow-only Agents, and ``mode=agent``
    runtime rows are excluded upstream).

    Postcondition: Returns a new list with the exact same membership ordered by
    ``last_run_at DESC NULLS LAST, updated_at DESC, created_at DESC, id ASC``
    (with ``kind ASC`` as final deterministic tie-breaker).
    """
    return sorted(
        candidates,
        key=lambda c: (
            c.last_run_at is None,
            datetime.max - (c.last_run_at or datetime.min),
            datetime.max - c.updated_at,
            datetime.max - c.created_at,
            c.resource.id,
            c.resource.kind,
        ),
    )
