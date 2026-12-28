"""Accounting rules for accepted sandbox usage and collector evidence."""

from datetime import datetime
from typing import Any

_VALID_CHECKPOINT_MODES = frozenset({"incremental", "full"})


def enrich_usage(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any] | None:
    """Accept absent-field enrichment; never silently choose contradictory facts.

    Preconditions: ``existing`` and ``incoming`` are canonical usage mappings.
    Postconditions: returns a new merged mapping without mutating either input,
    or ``None`` when any non-null fact (including nested mappings) contradicts
    an existing non-null fact.
    """
    merged = dict(existing)
    for key, value in incoming.items():
        old = merged.get(key)
        if isinstance(old, dict) and isinstance(value, dict):
            value = enrich_usage(old, value)
            if value is None:
                return None
        elif old is not None and value is not None and old != value:
            return None
        if value is not None:
            merged[key] = value
    return merged


def collector_checkpoint_is_valid(
    *,
    completed: bool,
    mode: object,
    activation_start: datetime,
    window_start: datetime | None,
    window_end: datetime | None,
    scan_started_at: datetime | None,
    now: datetime,
    pages: object,
    events: object,
) -> bool:
    """Allow a completed scan with a valid mode, window, and counts to advance the checkpoint.

    Preconditions: non-null timestamps share the same naive-UTC convention.
    Postconditions: pure predicate with no side effects or input mutation; returns
    ``True`` only when the scan completed in a supported mode within
    ``activation_start <= window_start <= window_end <= scan_started_at <= now``
    with exact-int counts (excluding ``bool``).
    """
    return (
        completed
        and isinstance(mode, str)
        and mode in _VALID_CHECKPOINT_MODES
        and window_start is not None
        and window_end is not None
        and scan_started_at is not None
        and activation_start <= window_start <= window_end <= scan_started_at <= now
        and type(pages) is int
        and pages >= 1
        and type(events) is int
        and events >= 0
    )


def collector_retention_gap_is_valid(
    *,
    activation_start: datetime,
    uncovered_start: datetime | None,
    uncovered_end: datetime | None,
    reported_at: datetime | None,
) -> bool:
    """Accept a nonempty uncovered interval within the active period at reporting time.

    Preconditions: non-null timestamps share the same naive-UTC convention.
    Postconditions: pure predicate with no side effects or input mutation.
    """
    return (
        uncovered_start is not None
        and uncovered_end is not None
        and reported_at is not None
        and activation_start <= uncovered_start < uncovered_end <= reported_at
    )
