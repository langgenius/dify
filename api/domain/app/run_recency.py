"""Pure domain model and canonical ranking order for workspace quota recency.

Invariants:
- All timestamps in this module are naive UTC (``tzinfo is None``).
- Ranking never substitutes an edit timestamp for an actual production run start:
  unrun resources keep ``last_run_at=None`` and sort after run resources.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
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
class RunStart:
    """One observed production start for a tenant-owned resource.

    Precondition: ``started_at`` is a naive UTC datetime.
    """

    tenant_id: str
    resource: ResourceKey
    started_at: datetime

    def __post_init__(self) -> None:
        _require_naive_utc(self.started_at, field_name="started_at")


@dataclass(frozen=True, slots=True)
class QuotaCandidate:
    """Persisted or merged quota candidate for deterministic ordering.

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


def rank_candidates(
    candidates: Sequence[QuotaCandidate],
    pending: Mapping[ResourceKey, datetime],
) -> list[QuotaCandidate]:
    """Merge pending starts into eligible candidates and return canonical quota order.

    Preconditions:
    - ``candidates`` contains only eligible workspace resources (already filtered
      before ranking; External Agents, Universal Apps, workflow-only Agents, and
      ``mode=agent`` runtime rows are excluded upstream).
    - Every timestamp in ``pending`` is a naive UTC datetime.

    Postconditions:
    - Returns a new list with the exact same membership as ``candidates``; keys
      present only in ``pending`` are never added to the result.
    - Each item's ``last_run_at`` equals ``max(persisted, pending)`` ignoring
      ``None``, remaining ``None`` only when both are absent.
    - Items are ordered by
      ``last_run_at DESC NULLS LAST, updated_at DESC, created_at DESC, id ASC``
      (with ``kind ASC`` as final deterministic tie-breaker).
    """

    def effective(candidate: QuotaCandidate) -> QuotaCandidate:
        buffered = pending.get(candidate.resource)
        if buffered is None:
            return candidate
        _require_naive_utc(buffered, field_name="pending timestamp")
        if candidate.last_run_at is None or buffered > candidate.last_run_at:
            return replace(candidate, last_run_at=buffered)
        return candidate

    return sorted(
        map(effective, candidates),
        key=lambda c: (
            c.last_run_at is None,
            datetime.max - (c.last_run_at or datetime.min),
            datetime.max - c.updated_at,
            datetime.max - c.created_at,
            c.resource.id,
            c.resource.kind,
        ),
    )
