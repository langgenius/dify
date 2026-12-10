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
    LogDeletionActorType,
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
_USER_UUID = "55555555-5555-5555-5555-555555555555"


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


def test_filter_value_objects_round_trip_and_validate_invariants() -> None:
    conv = ConversationLogDeletionFilters.parse(
        start=datetime(2026, 1, 1, 0, 0, 0),
        end=datetime(2026, 6, 1, 0, 0, 0),
        annotation_status=ConversationAnnotationFilter.ANNOTATED,
        end_user_ids=[_USER_UUID.upper(), _USER_UUID],
        end_user_session_ids=[" demo-user", "demo-user", "demo-user", "sess-2"],
        account_ids=[_ACCOUNT_ID],
    )
    assert conv.end_user_ids == (_USER_UUID,)
    # Whitespace-significant session IDs are distinct end users and must stay verbatim.
    assert conv.end_user_session_ids == (" demo-user", "demo-user", "sess-2")
    assert deserialize_log_deletion_filters(LogDeletionKind.CONVERSATION, conv.to_snapshot()) == conv

    # Direct construction rejects unnormalized UUIDs / exact duplicates without mutating frozen state.
    with pytest.raises(InvalidLogDeletionFilterError):
        ConversationLogDeletionFilters(
            start=datetime(2026, 1, 1, 0, 0, 0),
            end=datetime(2026, 6, 1, 0, 0, 0),
            annotation_status=ConversationAnnotationFilter.ALL,
            end_user_ids=(_USER_UUID, _USER_UUID),
        )
    # Direct construction accepts leading/trailing spaces verbatim and rejects exact duplicates.
    raw_agent = AgentLogDeletionFilters(
        start=datetime(2026, 1, 1, 0, 0, 0),
        end=datetime(2026, 6, 1, 0, 0, 0),
        end_user_session_ids=(" demo-user", "demo-user"),
    )
    assert raw_agent.end_user_session_ids == (" demo-user", "demo-user")
    with pytest.raises(InvalidLogDeletionFilterError):
        AgentLogDeletionFilters(
            start=datetime(2026, 1, 1, 0, 0, 0),
            end=datetime(2026, 6, 1, 0, 0, 0),
            end_user_session_ids=(" demo-user", " demo-user"),
        )

    wf = WorkflowLogDeletionFilters(
        created_at_after=datetime(2026, 2, 1, 0, 0, 0),
        created_at_before=datetime(2026, 3, 1, 0, 0, 0),
        status=WorkflowTerminalStatus.SUCCEEDED,
        end_user_session_ids=("ext-user",),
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

    # Non-terminal workflow statuses in snapshot rejected.
    for non_terminal in ("running", "paused"):
        bad_snapshot = {**wf.to_snapshot(), "status": non_terminal}
        with pytest.raises(InvalidLogDeletionFilterError):
            WorkflowLogDeletionFilters.from_snapshot(bad_snapshot)

    # Invalid UUID, blank session ID, and excess IDs rejected.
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
            end_user_session_ids=("",),
        )
    with pytest.raises(InvalidLogDeletionFilterError):
        AgentLogDeletionFilters(
            start=datetime(2026, 1, 1),
            end=datetime(2026, 1, 2),
            end_user_session_ids=tuple(f"u-{i}" for i in range(MAX_LOG_DELETION_FILTER_IDS + 1)),
        )


def test_compute_cutoff_at_freezes_at_earlier_of_filter_end_and_submission() -> None:
    submitted = datetime(2026, 6, 1, 10, 0, 0)
    assert compute_cutoff_at(filter_end=datetime(2026, 6, 10, 0, 0, 0), submitted_at=submitted) == submitted
    earlier = datetime(2026, 5, 15, 0, 0, 0)
    assert compute_cutoff_at(filter_end=earlier, submitted_at=submitted) == earlier


def _make_pending_task(*, now: datetime, filter_end: datetime | None = None) -> LogDeletionTaskAgg:
    filters = WorkflowLogDeletionFilters(
        created_at_after=datetime(2026, 1, 1, 0, 0, 0),
        created_at_before=filter_end or datetime(2026, 12, 31, 0, 0, 0),
        status=WorkflowTerminalStatus.SUCCEEDED,
    )
    return LogDeletionTaskAgg.create(
        task_id=_TASK_ID,
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        actor_type=LogDeletionActorType.SERVICE_API_TOKEN,
        requested_by=_ACCOUNT_ID,
        filters=filters,
        now=now,
    )


def test_task_lifecycle_claim_progress_and_complete() -> None:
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

    with pytest.raises(InvalidLogDeletionStateTransitionError):
        task.record_batch(
            claim_token="lease-1",
            deleted_logs=0,
            deleted_rows=0,
            skipped=0,
            next_cursor="",
            now=t2 + timedelta(seconds=2),
            lease_duration=timedelta(seconds=60),
        )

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

    # A cancel-requested task must not be marked completed or failed; finalize helpers honor cancellation.
    with pytest.raises(InvalidLogDeletionStateTransitionError):
        processing.complete(claim_token="lease-1", now=t0 + timedelta(seconds=4))
    with pytest.raises(InvalidLogDeletionStateTransitionError):
        processing.fail(
            claim_token="lease-1",
            error_code="boom",
            error_message="boom",
            now=t0 + timedelta(seconds=4),
        )

    processing.finalize_after_batches(claim_token="lease-1", now=t0 + timedelta(seconds=4))
    assert processing.status == LogDeletionStatus.CANCELED
    assert processing.deleted_log_count == 3
    assert processing.completed_at == t0 + timedelta(seconds=4)

    # Error / exhaustion finalization and release_for_retry also honor an accepted cancel request.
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
    failing_after_cancel.finalize_after_failure(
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
