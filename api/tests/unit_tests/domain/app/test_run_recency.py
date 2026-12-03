"""Unit tests for pure workspace quota recency ranking invariants."""

from datetime import UTC, datetime, timedelta

import pytest

from domain.app.run_recency import QuotaCandidate, ResourceKey, ResourceKind, rank_candidates

T0 = datetime(2026, 12, 1, 12, 0, 0)


def _candidate(
    kind: ResourceKind,
    resource_id: str,
    *,
    status: str = "normal",
    last_run_at: datetime | None = None,
    updated_at: datetime = T0,
    created_at: datetime = T0 - timedelta(days=1),
) -> QuotaCandidate:
    return QuotaCandidate(
        resource=ResourceKey(kind, resource_id),
        status=status,
        last_run_at=last_run_at,
        updated_at=updated_at,
        created_at=created_at,
    )


def test_rank_candidates_orders_by_last_run_at_nulls_last_then_edit_created_id() -> None:
    """Canonical order: last_run_at DESC NULLS LAST, updated_at DESC, created_at DESC, id ASC, kind ASC."""
    newest_run = _candidate(
        ResourceKind.ROSTER_AGENT,
        "z-agent",
        status="active",
        last_run_at=T0 + timedelta(minutes=10),
        updated_at=T0 - timedelta(days=30),
        created_at=T0 - timedelta(days=60),
    )
    older_run_newer_edit = _candidate(
        ResourceKind.APP,
        "a-app",
        last_run_at=T0 + timedelta(minutes=5),
        updated_at=T0 + timedelta(hours=1),
        created_at=T0 - timedelta(days=10),
    )
    older_run_older_edit = _candidate(
        ResourceKind.APP,
        "b-app",
        last_run_at=T0 + timedelta(minutes=5),
        updated_at=T0,
        created_at=T0 - timedelta(days=10),
    )
    unrun_recent_edit = _candidate(
        ResourceKind.APP,
        "unrun-edited",
        last_run_at=None,
        updated_at=T0 + timedelta(days=1),
        created_at=T0 - timedelta(days=5),
    )
    unrun_tie_newer_created = _candidate(
        ResourceKind.ROSTER_AGENT,
        "tie-z",
        status="active",
        last_run_at=None,
        updated_at=T0,
        created_at=T0 - timedelta(hours=1),
    )
    unrun_tie_id_a = _candidate(
        ResourceKind.APP,
        "tie-a",
        last_run_at=None,
        updated_at=T0,
        created_at=T0 - timedelta(hours=2),
    )
    unrun_tie_id_b = _candidate(
        ResourceKind.APP,
        "tie-b",
        last_run_at=None,
        updated_at=T0,
        created_at=T0 - timedelta(hours=2),
    )

    ranked = rank_candidates(
        [
            unrun_tie_id_b,
            unrun_recent_edit,
            older_run_older_edit,
            unrun_tie_id_a,
            newest_run,
            unrun_tie_newer_created,
            older_run_newer_edit,
        ]
    )

    assert [c.resource for c in ranked] == [
        newest_run.resource,
        older_run_newer_edit.resource,
        older_run_older_edit.resource,
        unrun_recent_edit.resource,
        unrun_tie_newer_created.resource,
        unrun_tie_id_a.resource,
        unrun_tie_id_b.resource,
    ]


def test_unrun_recent_edit_never_outranks_actual_run() -> None:
    """Editing an unrun resource never substitutes updated_at for last_run_at."""
    old_run = _candidate(
        ResourceKind.APP,
        "ran-once",
        last_run_at=T0 - timedelta(days=180),
        updated_at=T0 - timedelta(days=180),
        created_at=T0 - timedelta(days=180),
    )
    freshly_edited_unrun = _candidate(
        ResourceKind.APP,
        "never-ran",
        last_run_at=None,
        updated_at=T0 + timedelta(days=10),
        created_at=T0 + timedelta(days=10),
    )

    ranked = rank_candidates([freshly_edited_unrun, old_run])
    assert [c.resource.id for c in ranked] == ["ran-once", "never-ran"]
    assert ranked[1].last_run_at is None


def test_tie_breaker_uses_kind_asc_when_all_other_keys_match() -> None:
    agent = _candidate(ResourceKind.ROSTER_AGENT, "same-id", last_run_at=T0, updated_at=T0, created_at=T0)
    app = _candidate(ResourceKind.APP, "same-id", last_run_at=T0, updated_at=T0, created_at=T0)

    ranked = rank_candidates([app, agent])
    assert [c.resource.kind for c in ranked] == [ResourceKind.ROSTER_AGENT, ResourceKind.APP]


def test_quota_candidate_rejects_timezone_aware_timestamps() -> None:
    aware = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="last_run_at"):
        _candidate(ResourceKind.APP, "a", last_run_at=aware)
    with pytest.raises(ValueError, match="updated_at"):
        _candidate(ResourceKind.APP, "a", updated_at=aware)
    with pytest.raises(ValueError, match="created_at"):
        _candidate(ResourceKind.APP, "a", created_at=aware)
