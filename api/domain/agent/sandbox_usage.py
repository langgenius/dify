"""Accounting rules for accepted sandbox usage and collector evidence."""

from datetime import datetime
from typing import Any


def enrich_usage(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any] | None:
    """Accept absent-field enrichment; never silently choose contradictory facts."""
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
    activation_start: datetime,
    window_start: datetime | None,
    window_end: datetime | None,
    scan_started_at: datetime | None,
    now: datetime,
    pages: object,
    events: object,
) -> bool:
    """Allow a completed scan with a valid window and counts to advance the checkpoint."""
    return (
        completed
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
    """Accept a nonempty uncovered interval within the active period at reporting time."""
    return (
        uncovered_start is not None
        and uncovered_end is not None
        and reported_at is not None
        and activation_start <= uncovered_start < uncovered_end <= reported_at
    )
