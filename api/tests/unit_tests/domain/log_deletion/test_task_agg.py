"""Pure domain unit tests for LogDeletionTaskAgg and filter value objects."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from domain.log_deletion import (
    MAX_LOG_DELETION_FILTER_IDS,
    AgentLogDeletionFilters,
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    InvalidLogDeletionFilterError,
    InvalidLogDeletionStateTransitionError,
    LogDeletionKind,
    LogDeletionStatus,
    LogDeletionTaskAgg,
    LogDeletionTaskNotCancelableError,
    LogDeletionUnsupportedAppModeError,
    WorkflowLogDeletionFilters,
    WorkflowTerminalStatus,
    compute_cutoff_at,
    deserialize_log_deletion_filters,
    ensure_app_mode_matches_log_kind,
    log_deletion_kind_for_app_mode,
    normalize_aware_utc_to_naive,
)

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_APP_ID = "22222222-2222-2222-2222-222222222222"
_TASK_ID = "33333333-3333-3333-3333-333333333333"
_ACCOUNT_ID = "44444444-4444-4444-4444-444444444444"
_USER_UUID = "aaaaaaaa-5555-5555-5555-555555555555"


@pytest.mark.parametrize(
    ("app_mode", "expected_kind"),
    [
        ("completion", LogDeletionKind.CONVERSATION),
        ("chat", LogDeletionKind.CONVERSATION),
        ("agent-chat", LogDeletionKind.CONVERSATION),
        ("advanced-chat", LogDeletionKind.CONVERSATION),
        ("workflow", LogDeletionKind.WORKFLOW),
        ("agent", LogDeletionKind.AGENT),
    ],
)
def test_app_mode_mapping_and_matching(app_mode: str, expected_kind: LogDeletionKind) -> None:
    assert log_deletion_kind_for_app_mode(app_mode) is expected_kind
    ensure_app_mode_matches_log_kind(app_mode, expected_kind)


# spec: app-log-deletion/reject-an-unsupported-mode-or-mismatched-log-kind
def test_app_mode_mapping_rejects_unsupported_and_mismatched_kinds() -> None:
    with pytest.raises(LogDeletionUnsupportedAppModeError):
        log_deletion_kind_for_app_mode("rag-pipeline")
    with pytest.raises(LogDeletionUnsupportedAppModeError):
        log_deletion_kind_for_app_mode("channel")
    with pytest.raises(LogDeletionUnsupportedAppModeError):
        ensure_app_mode_matches_log_kind("workflow", LogDeletionKind.CONVERSATION)


def test_normalize_aware_utc_to_naive_rejects_naive_timestamps() -> None:
    with pytest.raises(InvalidLogDeletionFilterError):
        normalize_aware_utc_to_naive(datetime(2026, 6, 1, 12, 0, 0), field_name="start")

    aware = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)
    assert normalize_aware_utc_to_naive(aware, field_name="start") == datetime(2026, 6, 1, 12, 0, 0)


# spec: app-log-deletion/reject-an-ambiguous-scope
def test_filter_value_objects_round_trip_and_validate_invariants() -> None:
    """Round-trip a normalized scope while rejecting invalid and ambiguous inputs."""
    conv = ConversationLogDeletionFilters.parse(
        start=datetime(2026, 1, 1, 0, 0, 0),
        end=datetime(2026, 6, 1, 0, 0, 0),
        annotation_status=ConversationAnnotationFilter.ANNOTATED,
        end_user_ids=[_USER_UUID.upper(), _USER_UUID],
        account_ids=[_ACCOUNT_ID],
    )
    assert conv.end_user_ids == (_USER_UUID,)
    assert deserialize_log_deletion_filters(LogDeletionKind.CONVERSATION, conv.to_snapshot()) == conv

    # Direct construction rejects unnormalized UUIDs / exact duplicates without mutating frozen state.
    with pytest.raises(InvalidLogDeletionFilterError):
        ConversationLogDeletionFilters(
            start=datetime(2026, 1, 1, 0, 0, 0),
            end=datetime(2026, 6, 1, 0, 0, 0),
            annotation_status=ConversationAnnotationFilter.ALL,
            end_user_ids=(_USER_UUID, _USER_UUID),
        )

    wf = WorkflowLogDeletionFilters(
        created_at_after=datetime(2026, 2, 1, 0, 0, 0),
        created_at_before=datetime(2026, 3, 1, 0, 0, 0),
        status=WorkflowTerminalStatus.SUCCEEDED,
        end_user_ids=(_USER_UUID,),
    )
    assert deserialize_log_deletion_filters(LogDeletionKind.WORKFLOW, wf.to_snapshot()) == wf

    agent = AgentLogDeletionFilters(
        start=datetime(2026, 4, 1, 0, 0, 0),
        end=datetime(2026, 5, 1, 0, 0, 0),
    )
    assert deserialize_log_deletion_filters(LogDeletionKind.AGENT, agent.to_snapshot()) == agent

    # Inverted range rejected.
    with pytest.raises(InvalidLogDeletionFilterError):
        WorkflowLogDeletionFilters(
            created_at_after=datetime(2026, 6, 2, 0, 0, 0),
            created_at_before=datetime(2026, 6, 1, 0, 0, 0),
            status=None,
        )

    # Invalid persisted statuses must never fall back to all terminal runs.
    for invalid_status in ("running", "paused", 0):
        bad_snapshot = {**wf.to_snapshot(), "status": invalid_status}
        with pytest.raises(InvalidLogDeletionFilterError):
            WorkflowLogDeletionFilters.from_snapshot(bad_snapshot)

    with pytest.raises(InvalidLogDeletionFilterError, match="naive UTC"):
        AgentLogDeletionFilters(start=agent.start, end=agent.end.replace(tzinfo=UTC))
    with pytest.raises(InvalidLogDeletionFilterError, match="canonical"):
        AgentLogDeletionFilters(start=agent.start, end=agent.end, end_user_ids=(_USER_UUID.upper(),))

    # Reject invalid and excessive identity lists.
    with pytest.raises(InvalidLogDeletionFilterError):
        ConversationLogDeletionFilters(
            start=datetime(2026, 1, 1),
            end=datetime(2026, 1, 2),
            annotation_status=ConversationAnnotationFilter.ALL,
            account_ids=("not-a-uuid",),
        )
    with pytest.raises(InvalidLogDeletionFilterError):
        AgentLogDeletionFilters(
            start=datetime(2026, 1, 1),
            end=datetime(2026, 1, 2),
            end_user_ids=("",),
        )
    with pytest.raises(InvalidLogDeletionFilterError, match="cannot contain more than"):
        AgentLogDeletionFilters(
            start=datetime(2026, 1, 1),
            end=datetime(2026, 1, 2),
            end_user_ids=(_USER_UUID,) * (MAX_LOG_DELETION_FILTER_IDS + 1),
        )


@pytest.mark.parametrize(
    ("field", "invalid_value"),
    [
        ("start", None),
        ("end", "yesterday"),
        ("annotation_status", None),
        ("annotation_status", "unknown"),
        ("end_user_ids", _USER_UUID),
        ("end_user_ids", [_USER_UUID, None]),
        ("account_ids", [_ACCOUNT_ID, "invalid"]),
        ("account_ids", [_ACCOUNT_ID] * (MAX_LOG_DELETION_FILTER_IDS + 1)),
    ],
)
# spec: app-log-deletion/reject-an-ambiguous-scope
def test_reject_corrupt_snapshot_instead_of_widening_deletion(field: str, invalid_value: object) -> None:
    """A worker resuming a saved selection must reject the entire scope if any constraint is invalid."""
    snapshot = ConversationLogDeletionFilters(
        start=datetime(2026, 1, 1),
        end=datetime(2026, 1, 2),
        annotation_status=ConversationAnnotationFilter.ANNOTATED,
    ).to_snapshot()
    snapshot[field] = invalid_value
    with pytest.raises(InvalidLogDeletionFilterError, match=field):
        deserialize_log_deletion_filters(LogDeletionKind.CONVERSATION, snapshot)


# spec: app-log-deletion/a-future-end-time-does-not-extend-a-running-task
def test_compute_cutoff_at_freezes_at_earlier_of_filter_end_and_submission() -> None:
    """Compare UTC instants even when a local end time crosses the calendar boundary."""
    submitted = datetime(2026, 6, 1, 10, 0, 0)
    local_end = datetime.fromisoformat("2026-06-01T01:00:00+08:00")
    assert compute_cutoff_at(filter_end=local_end, submitted_at=submitted) == datetime(2026, 5, 31, 17)
    assert compute_cutoff_at(filter_end=datetime(2026, 6, 10, 0, 0, 0), submitted_at=submitted) == submitted
    earlier = datetime(2026, 5, 15, 0, 0, 0)
    assert compute_cutoff_at(filter_end=earlier, submitted_at=submitted) == earlier


def _make_pending_task(
    *, now: datetime, filter_end: datetime | None = None, estimated_count: int | None = None
) -> LogDeletionTaskAgg:
    """Build an unclaimed workflow deletion with a cutoff bounded by submission time."""
    filters = WorkflowLogDeletionFilters(
        created_at_after=datetime(2026, 1, 1, 0, 0, 0),
        created_at_before=filter_end or datetime(2026, 12, 31, 0, 0, 0),
        status=WorkflowTerminalStatus.SUCCEEDED,
    )
    return LogDeletionTaskAgg.create(
        task_id=_TASK_ID,
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        requested_by=_ACCOUNT_ID,
        filters=filters,
        estimated_count=estimated_count,
        now=now,
    )


def test_invalid_estimate_or_lease_cannot_start_a_deletion() -> None:
    """Reject invalid counts and leases without consuming an attempt or assigning ownership."""
    now = datetime(2026, 6, 1)
    with pytest.raises(InvalidLogDeletionFilterError, match="estimated_count"):
        _make_pending_task(now=now, estimated_count=-1)

    task = _make_pending_task(now=now)
    for token, duration in ((" ", timedelta(minutes=1)), ("worker", timedelta(0))):
        with pytest.raises(InvalidLogDeletionStateTransitionError):
            task.claim(claim_token=token, now=now, lease_duration=duration, max_attempts=1)
        assert task.status is LogDeletionStatus.PENDING
        assert (task.attempt, task.claim_token, task.started_at) == (0, None, None)


# spec: app-log-deletion/log-deletion-fails-partway-through
def test_exhausted_retry_preserves_committed_progress_and_final_result() -> None:
    """The last attempt can release its lease but cannot restart or overwrite a terminal failure."""
    now = datetime(2026, 6, 1)
    lease = timedelta(minutes=1)
    task = _make_pending_task(now=now)
    task.claim(claim_token="worker", now=now, lease_duration=lease, max_attempts=1)
    with pytest.raises(InvalidLogDeletionStateTransitionError):
        task.finish_canceled(claim_token="worker", now=now)
    task.record_batch(
        claim_token="worker",
        deleted_logs=10,
        deleted_rows=10,
        skipped=1,
        next_cursor="last",
        now=now,
        lease_duration=lease,
    )
    task.release_for_retry(claim_token="worker", now=now)
    assert not task.can_claim(now=now)
    now += timedelta(seconds=5)
    with pytest.raises(InvalidLogDeletionStateTransitionError, match="attempt limit"):
        task.claim(claim_token="retry", now=now, lease_duration=lease, max_attempts=1)

    task.fail(claim_token=None, error_code="max_attempts_exceeded", error_message="Retries exhausted", now=now)
    assert not task.status.is_active
    assert not task.can_claim(now=now)
    with pytest.raises(InvalidLogDeletionStateTransitionError):
        task.claim(claim_token="late", now=now, lease_duration=lease, max_attempts=2)
    with pytest.raises(InvalidLogDeletionStateTransitionError):
        task.complete(claim_token="worker", now=now)
    with pytest.raises(InvalidLogDeletionStateTransitionError):
        task.finish_canceled(claim_token=None, now=now)
    with pytest.raises(InvalidLogDeletionStateTransitionError):
        task.fail(claim_token=None, error_code="late_error", error_message="Late update", now=now)

    assert task.status is LogDeletionStatus.FAILED
    assert (task.error_code, task.error_message) == ("max_attempts_exceeded", "Retries exhausted")
    assert (task.deleted_log_count, task.deleted_row_count, task.skipped_count, task.last_cursor) == (10, 10, 1, "last")


def test_task_lifecycle_claim_progress_and_complete() -> None:
    """Reject invalid progress and preserve the checkpoint when a new worker takes over."""
    t0 = datetime(2026, 6, 1, 10, 0, 0)
    task = _make_pending_task(now=t0)
    assert task.status == LogDeletionStatus.PENDING
    assert task.cutoff_at == t0

    t1 = t0 + timedelta(seconds=5)
    task.claim(claim_token="lease-1", now=t1, lease_duration=timedelta(seconds=60), max_attempts=3)
    assert task.status == LogDeletionStatus.PROCESSING
    assert task.attempt == 1
    assert task.started_at == t1
    assert task.lease_expires_at == t1 + timedelta(seconds=60)

    # Active lease blocks another worker claim.
    with pytest.raises(InvalidLogDeletionStateTransitionError):
        task.claim(
            claim_token="lease-2",
            now=t1 + timedelta(seconds=30),
            lease_duration=timedelta(seconds=60),
            max_attempts=3,
        )

    # Progress updates require matching claim token and non-negative counts.
    with pytest.raises(InvalidLogDeletionStateTransitionError):
        task.record_batch(
            claim_token="wrong-lease",
            deleted_logs=1,
            deleted_rows=1,
            skipped=0,
            now=t1 + timedelta(seconds=10),
            lease_duration=timedelta(seconds=60),
        )

    t2 = t1 + timedelta(seconds=10)
    task.record_batch(
        claim_token="lease-1",
        deleted_logs=5,
        deleted_rows=12,
        skipped=1,
        next_cursor="2026-05-01T00:00:00|id-5",
        now=t2,
        lease_duration=timedelta(seconds=60),
    )
    assert (task.deleted_log_count, task.deleted_row_count, task.skipped_count) == (5, 12, 1)
    assert task.last_cursor == "2026-05-01T00:00:00|id-5"

    # Recording a final empty-cursor batch does not erase the last persisted checkpoint.
    task.record_batch(
        claim_token="lease-1",
        deleted_logs=0,
        deleted_rows=0,
        skipped=0,
        next_cursor=None,
        now=t2 + timedelta(seconds=1),
        lease_duration=timedelta(seconds=60),
    )
    assert task.last_cursor == "2026-05-01T00:00:00|id-5"

    for skipped, seconds, cursor in ((0, 60, ""), (-1, 60, "next"), (0, 0, "next")):
        with pytest.raises(InvalidLogDeletionStateTransitionError):
            task.record_batch(
                claim_token="lease-1",
                deleted_logs=1,
                deleted_rows=1,
                skipped=skipped,
                next_cursor=cursor,
                now=t2 + timedelta(seconds=2),
                lease_duration=timedelta(seconds=seconds),
            )
        assert (task.deleted_log_count, task.deleted_row_count, task.skipped_count) == (5, 12, 1)
        assert task.last_cursor == "2026-05-01T00:00:00|id-5"
        assert task.lease_expires_at == t2 + timedelta(seconds=61)

    # Expired lease allows a takeover attempt while preserving original started_at and last_cursor.
    t3 = t2 + timedelta(seconds=65)
    task.claim(claim_token="lease-2", now=t3, lease_duration=timedelta(seconds=60), max_attempts=3)
    assert task.attempt == 2
    assert task.started_at == t1
    assert task.claim_token == "lease-2"
    assert task.last_cursor == "2026-05-01T00:00:00|id-5"

    t4 = t3 + timedelta(seconds=5)
    task.complete(claim_token="lease-2", now=t4)
    assert task.status == LogDeletionStatus.COMPLETED
    assert task.completed_at == t4
    assert (task.claim_token, task.lease_expires_at) == (None, None)


def test_task_cancel_pending_processing_and_terminal() -> None:
    t0 = datetime(2026, 6, 1, 10, 0, 0)
    pending = _make_pending_task(now=t0)
    pending.request_cancel(now=t0 + timedelta(seconds=2))
    assert pending.status is LogDeletionStatus.CANCELED
    assert pending.cancel_requested is True
    assert pending.completed_at == t0 + timedelta(seconds=2)

    with pytest.raises(LogDeletionTaskNotCancelableError):
        pending.request_cancel(now=t0 + timedelta(seconds=3))

    processing = _make_pending_task(now=t0)
    processing.claim(
        claim_token="lease-1", now=t0 + timedelta(seconds=1), lease_duration=timedelta(seconds=60), max_attempts=3
    )
    processing.record_batch(
        claim_token="lease-1",
        deleted_logs=3,
        deleted_rows=3,
        skipped=0,
        now=t0 + timedelta(seconds=2),
        lease_duration=timedelta(seconds=60),
    )
    processing.request_cancel(now=t0 + timedelta(seconds=3))
    assert processing.status == LogDeletionStatus.PROCESSING
    assert processing.cancel_requested is True

    # Completing a cancel-requested task transitions atomically to CANCELED rather than COMPLETED.
    processing.complete(claim_token="lease-1", now=t0 + timedelta(seconds=4))
    assert processing.status == LogDeletionStatus.CANCELED
    assert processing.deleted_log_count == 3
    assert processing.completed_at == t0 + timedelta(seconds=4)

    # Failing / exhaustion finalization and release_for_retry also honor an accepted cancel request.
    failing_after_cancel = _make_pending_task(now=t0)
    failing_after_cancel.claim(
        claim_token="lease-1", now=t0 + timedelta(seconds=1), lease_duration=timedelta(seconds=60), max_attempts=3
    )
    failing_after_cancel.record_batch(
        claim_token="lease-1",
        deleted_logs=2,
        deleted_rows=4,
        skipped=0,
        now=t0 + timedelta(seconds=2),
        lease_duration=timedelta(seconds=60),
    )
    failing_after_cancel.request_cancel(now=t0 + timedelta(seconds=3))
    failing_after_cancel.fail(
        claim_token=None,
        error_code="max_attempts_exceeded",
        error_message="exhausted",
        now=t0 + timedelta(seconds=4),
    )
    assert failing_after_cancel.status is LogDeletionStatus.CANCELED
    assert failing_after_cancel.deleted_log_count == 2
    assert failing_after_cancel.error_code is None

    retrying_after_cancel = _make_pending_task(now=t0)
    retrying_after_cancel.claim(
        claim_token="lease-1", now=t0 + timedelta(seconds=1), lease_duration=timedelta(seconds=60), max_attempts=3
    )
    retrying_after_cancel.request_cancel(now=t0 + timedelta(seconds=2))
    retrying_after_cancel.release_for_retry(claim_token="lease-1", now=t0 + timedelta(seconds=3))
    assert retrying_after_cancel.status is LogDeletionStatus.CANCELED
