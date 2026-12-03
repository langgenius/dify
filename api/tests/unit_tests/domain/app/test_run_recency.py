"""Domain contract tests for canonical quota recency ranking."""

from datetime import UTC, datetime, timedelta

import pytest

from domain.app.run_recency import QuotaCandidate, ResourceKey, ResourceKind, RunStart, rank_candidates

T0 = datetime(2026, 12, 1, 10, 0, 0)


def _candidate(
    kind: ResourceKind,
    resource_id: str,
    *,
    status: str = "normal",
    last_run_at: datetime | None = None,
    updated_at: datetime = T0,
    created_at: datetime = T0,
) -> QuotaCandidate:
    return QuotaCandidate(
        resource=ResourceKey(kind, resource_id),
        status=status,
        last_run_at=last_run_at,
        updated_at=updated_at,
        created_at=created_at,
    )


def test_rank_candidates_orders_by_effective_recency_nulls_last_then_tie_breakers() -> None:
    """Verify full ordering: last_run_at DESC NULLS LAST, updated_at DESC, created_at DESC, id ASC, kind ASC."""
    t_recent = T0 + timedelta(minutes=10)
    t_older = T0 + timedelta(minutes=5)

    # All distinct tie-breaker tiers in scrambled input order.
    c_never_edited_old = _candidate(
        ResourceKind.APP, "app-z", last_run_at=None, updated_at=T0, created_at=T0 - timedelta(hours=2)
    )
    c_never_edited_new = _candidate(
        ResourceKind.APP,
        "app-y",
        last_run_at=None,
        updated_at=T0 + timedelta(hours=5),
        created_at=T0 + timedelta(hours=5),
    )
    c_run_older_micro = _candidate(
        ResourceKind.APP, "app-micro-older", last_run_at=t_older + timedelta(microseconds=100)
    )
    c_run_newer_micro = _candidate(
        ResourceKind.APP, "app-micro-newer", last_run_at=t_older + timedelta(microseconds=101)
    )
    c_tie_id_b = _candidate(ResourceKind.APP, "id-b", last_run_at=t_recent, updated_at=T0, created_at=T0)
    c_tie_id_a_app = _candidate(ResourceKind.APP, "id-a", last_run_at=t_recent, updated_at=T0, created_at=T0)
    c_tie_id_a_agent = _candidate(
        ResourceKind.ROSTER_AGENT, "id-a", status="active", last_run_at=t_recent, updated_at=T0, created_at=T0
    )
    c_tie_created_newer = _candidate(
        ResourceKind.APP, "id-z", last_run_at=t_recent, updated_at=T0, created_at=T0 + timedelta(seconds=1)
    )
    c_tie_updated_newer = _candidate(
        ResourceKind.APP, "id-w", last_run_at=t_recent, updated_at=T0 + timedelta(seconds=1), created_at=T0
    )

    ranked = rank_candidates(
        [
            c_never_edited_old,
            c_never_edited_new,
            c_run_older_micro,
            c_run_newer_micro,
            c_tie_id_b,
            c_tie_id_a_app,
            c_tie_id_a_agent,
            c_tie_created_newer,
            c_tie_updated_newer,
        ],
        pending={},
    )

    assert [item.resource for item in ranked] == [
        c_tie_updated_newer.resource,
        c_tie_created_newer.resource,
        c_tie_id_a_agent.resource,  # "agent" < "app" for equal id
        c_tie_id_a_app.resource,
        c_tie_id_b.resource,
        c_run_newer_micro.resource,
        c_run_older_micro.resource,
        c_never_edited_new.resource,
        c_never_edited_old.resource,
    ]


def test_rank_candidates_merges_pending_monotonically_and_ignores_unknown_keys() -> None:
    """Pending starts advance None or older persisted times, never downgrade newer ones, and never add unknowns."""
    t1 = T0 + timedelta(minutes=1)
    t2 = T0 + timedelta(minutes=2)
    t3 = T0 + timedelta(minutes=3)

    unrun_agent = _candidate(ResourceKind.ROSTER_AGENT, "agent-1", status="active", last_run_at=None)
    persisted_app = _candidate(ResourceKind.APP, "app-1", last_run_at=t2)
    stale_pending_app = _candidate(ResourceKind.APP, "app-2", last_run_at=t3)

    ranked = rank_candidates(
        [persisted_app, unrun_agent, stale_pending_app],
        pending={
            unrun_agent.resource: t3 + timedelta(seconds=5),
            persisted_app.resource: t3 + timedelta(seconds=1),
            stale_pending_app.resource: t1,
            ResourceKey(ResourceKind.ROSTER_AGENT, "external-not-in-pool"): t3 + timedelta(hours=1),
        },
    )

    assert [(c.resource, c.last_run_at) for c in ranked] == [
        (unrun_agent.resource, t3 + timedelta(seconds=5)),
        (persisted_app.resource, t3 + timedelta(seconds=1)),
        (stale_pending_app.resource, t3),
    ]


def test_domain_rejects_timezone_aware_datetimes() -> None:
    aware = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
    key = ResourceKey(ResourceKind.APP, "app-1")

    with pytest.raises(ValueError, match="started_at"):
        RunStart("tenant-1", key, aware)
    with pytest.raises(ValueError, match="last_run_at"):
        QuotaCandidate(key, "normal", aware, T0, T0)
    with pytest.raises(ValueError, match="updated_at"):
        QuotaCandidate(key, "normal", None, aware, T0)
    with pytest.raises(ValueError, match="created_at"):
        QuotaCandidate(key, "normal", None, T0, aware)
    with pytest.raises(ValueError, match="pending timestamp"):
        rank_candidates([_candidate(ResourceKind.APP, "app-1")], {key: aware})
