"""Pure accounting rules for sandbox usage enrichment and collector evidence."""

from datetime import datetime

import pytest

from domain.agent.sandbox_usage import (
    collector_checkpoint_is_valid,
    collector_retention_gap_is_valid,
    enrich_usage,
)

T0 = datetime(2026, 9, 20, 0, 0, 0)
T1 = datetime(2026, 9, 20, 0, 5, 0)
T2 = datetime(2026, 9, 20, 0, 10, 0)
NOW = datetime(2026, 9, 21, 0, 0, 0)


def _checkpoint_is_valid(
    *,
    completed: bool = True,
    mode: object = "incremental",
    activation_start: datetime = T0,
    window_start: datetime | None = T0,
    window_end: datetime | None = T1,
    scan_started_at: datetime | None = T2,
    now: datetime = NOW,
    pages: object = 1,
    events: object = 0,
) -> bool:
    return collector_checkpoint_is_valid(
        completed=completed,
        mode=mode,
        activation_start=activation_start,
        window_start=window_start,
        window_end=window_end,
        scan_started_at=scan_started_at,
        now=now,
        pages=pages,
        events=events,
    )


def test_enrich_usage_fills_absent_and_nested_fields_without_mutating_inputs() -> None:
    existing: dict[str, object] = {
        "duration_ms": None,
        "vcpu_count": 2,
        "nested": {"a": 1, "b": None},
    }
    incoming: dict[str, object] = {
        "duration_ms": 12345,
        "vcpu_count": None,
        "nested": {"a": 1, "b": 2, "c": 3},
    }

    merged = enrich_usage(existing, incoming)

    assert merged == {
        "duration_ms": 12345,
        "vcpu_count": 2,
        "nested": {"a": 1, "b": 2, "c": 3},
    }
    assert existing == {"duration_ms": None, "vcpu_count": 2, "nested": {"a": 1, "b": None}}
    assert incoming == {"duration_ms": 12345, "vcpu_count": None, "nested": {"a": 1, "b": 2, "c": 3}}


@pytest.mark.parametrize(
    ("existing", "incoming"),
    [
        ({"duration_ms": 100}, {"duration_ms": 200}),
        ({"nested": {"a": 1}}, {"nested": {"a": 2}}),
    ],
)
def test_enrich_usage_rejects_contradictory_flat_or_nested_facts(
    existing: dict[str, object], incoming: dict[str, object]
) -> None:
    assert enrich_usage(existing, incoming) is None


@pytest.mark.parametrize("mode", ["incremental", "full"])
def test_collector_checkpoint_accepts_completed_supported_modes(mode: str) -> None:
    assert _checkpoint_is_valid(mode=mode) is True


def test_collector_checkpoint_rejects_invalid_evidence() -> None:
    assert _checkpoint_is_valid(completed=False) is False
    assert _checkpoint_is_valid(mode="unsupported") is False
    assert _checkpoint_is_valid(mode=["full"]) is False
    assert _checkpoint_is_valid(window_start=None) is False
    assert _checkpoint_is_valid(window_end=None) is False
    assert _checkpoint_is_valid(scan_started_at=None) is False
    assert _checkpoint_is_valid(window_start=datetime(2026, 9, 19, 23, 59, 59)) is False
    assert _checkpoint_is_valid(window_start=T2, window_end=T1) is False
    assert _checkpoint_is_valid(scan_started_at=datetime(2026, 9, 22, 0, 0, 0)) is False
    assert _checkpoint_is_valid(pages=0) is False
    assert _checkpoint_is_valid(pages=True) is False
    assert _checkpoint_is_valid(events=-1) is False
    assert _checkpoint_is_valid(events=False) is False


def test_collector_retention_gap_requires_nonempty_interval_within_active_period() -> None:
    assert (
        collector_retention_gap_is_valid(
            activation_start=T0,
            uncovered_start=T0,
            uncovered_end=T1,
            reported_at=T2,
        )
        is True
    )
    assert (
        collector_retention_gap_is_valid(
            activation_start=T0,
            uncovered_start=T1,
            uncovered_end=T1,
            reported_at=T2,
        )
        is False
    )
    assert (
        collector_retention_gap_is_valid(
            activation_start=T0,
            uncovered_start=datetime(2026, 9, 19, 23, 59, 59),
            uncovered_end=T1,
            reported_at=T2,
        )
        is False
    )
    assert (
        collector_retention_gap_is_valid(
            activation_start=T0,
            uncovered_start=T0,
            uncovered_end=T2,
            reported_at=T1,
        )
        is False
    )
    assert (
        collector_retention_gap_is_valid(
            activation_start=T0,
            uncovered_start=None,
            uncovered_end=T1,
            reported_at=T2,
        )
        is False
    )
