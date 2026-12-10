"""Domain aggregate, lifecycle transitions, and filter value objects for per-app log deletion."""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Final, Self

from .errors import (
    InvalidLogDeletionFilterError,
    InvalidLogDeletionStateTransitionError,
    LogDeletionTaskNotCancelableError,
    LogDeletionUnsupportedAppModeError,
)

MAX_LOG_DELETION_FILTER_IDS: Final[int] = 100
MAX_LOG_DELETION_CURSOR_LENGTH: Final[int] = 255
MAX_LOG_DELETION_ERROR_MESSAGE_LENGTH: Final[int] = 1000


class LogDeletionKind(StrEnum):
    CONVERSATION = "conversation"
    WORKFLOW = "workflow"
    AGENT = "agent"


class LogDeletionActorType(StrEnum):
    CONSOLE_ACCOUNT = "console_account"
    SERVICE_API_TOKEN = "service_api_token"
    RESOURCE_ACCESS_TOKEN = "resource_access_token"


class LogDeletionStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"

    @property
    def is_active(self) -> bool:
        return self in {LogDeletionStatus.PENDING, LogDeletionStatus.PROCESSING}

    @property
    def is_terminal(self) -> bool:
        return self in {LogDeletionStatus.COMPLETED, LogDeletionStatus.FAILED, LogDeletionStatus.CANCELED}


class WorkflowTerminalStatus(StrEnum):
    """Terminal workflow execution statuses eligible for deletion filters."""

    SUCCEEDED = "succeeded"
    FAILED = "failed"
    STOPPED = "stopped"
    PARTIAL_SUCCEEDED = "partial-succeeded"


class ConversationAnnotationFilter(StrEnum):
    ANNOTATED = "annotated"
    NOT_ANNOTATED = "not_annotated"
    ALL = "all"


_APP_MODE_TO_LOG_KIND: Final[dict[str, LogDeletionKind]] = {
    "completion": LogDeletionKind.CONVERSATION,
    "chat": LogDeletionKind.CONVERSATION,
    "agent-chat": LogDeletionKind.CONVERSATION,
    "advanced-chat": LogDeletionKind.CONVERSATION,
    "workflow": LogDeletionKind.WORKFLOW,
    "agent": LogDeletionKind.AGENT,
}


def log_deletion_kind_for_app_mode(app_mode: str) -> LogDeletionKind:
    """Resolve the log-deletion kind for a supported user-facing app mode."""
    kind = _APP_MODE_TO_LOG_KIND.get(app_mode)
    if kind is None:
        raise LogDeletionUnsupportedAppModeError(f"Log deletion is not supported for app mode '{app_mode}'.")
    return kind


def ensure_app_mode_matches_log_kind(app_mode: str, expected_kind: LogDeletionKind) -> None:
    """Reject requests whose target app mode does not match the requested log kind."""
    actual = log_deletion_kind_for_app_mode(app_mode)
    if actual is not expected_kind:
        raise LogDeletionUnsupportedAppModeError(
            f"App mode '{app_mode}' requires '{actual.value}' log deletion, not '{expected_kind.value}'."
        )


def normalize_aware_utc_to_naive(value: datetime, *, field_name: str) -> datetime:
    """Require a timezone-aware datetime and normalize it to naive UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise InvalidLogDeletionFilterError(f"'{field_name}' must include a timezone offset (UTC ISO-8601).")
    return value.astimezone(UTC).replace(tzinfo=None)


def ensure_naive_utc_datetime(value: datetime) -> datetime:
    """Normalize either aware UTC or already-naive UTC datetime to naive UTC."""
    if value.tzinfo is not None and value.utcoffset() is not None:
        return value.astimezone(UTC).replace(tzinfo=None)
    return value


def _validate_time_range(start: datetime, end: datetime, *, start_field: str, end_field: str) -> None:
    if start.tzinfo is not None or end.tzinfo is not None:
        raise InvalidLogDeletionFilterError("Normalized filter timestamps must be naive UTC.")
    if start > end:
        raise InvalidLogDeletionFilterError(f"'{start_field}' must be earlier than or equal to '{end_field}'.")


def _validate_uuid_tuple(values: tuple[str, ...], *, field_name: str) -> None:
    if len(values) > MAX_LOG_DELETION_FILTER_IDS:
        raise InvalidLogDeletionFilterError(
            f"'{field_name}' cannot contain more than {MAX_LOG_DELETION_FILTER_IDS} items."
        )
    seen: set[str] = set()
    for raw in values:
        try:
            canonical = str(uuid.UUID(raw))
        except ValueError as exc:
            raise InvalidLogDeletionFilterError(f"'{field_name}' contains an invalid UUID: '{raw}'.") from exc
        if raw != canonical:
            raise InvalidLogDeletionFilterError(f"'{field_name}' UUID must be canonical: '{raw}'.")
        if canonical in seen:
            raise InvalidLogDeletionFilterError(f"'{field_name}' contains duplicate UUID: '{raw}'.")
        seen.add(canonical)


def _validate_session_id_tuple(values: tuple[str, ...], *, field_name: str) -> None:
    if len(values) > MAX_LOG_DELETION_FILTER_IDS:
        raise InvalidLogDeletionFilterError(
            f"'{field_name}' cannot contain more than {MAX_LOG_DELETION_FILTER_IDS} items."
        )
    seen: set[str] = set()
    for raw in values:
        if raw == "":
            raise InvalidLogDeletionFilterError(f"'{field_name}' cannot contain empty identifiers.")
        if raw in seen:
            raise InvalidLogDeletionFilterError(f"'{field_name}' contains duplicate identifier: '{raw}'.")
        seen.add(raw)


def _normalize_uuid_tuple(values: Sequence[str], *, field_name: str) -> tuple[str, ...]:
    if len(values) > MAX_LOG_DELETION_FILTER_IDS:
        raise InvalidLogDeletionFilterError(
            f"'{field_name}' cannot contain more than {MAX_LOG_DELETION_FILTER_IDS} items."
        )
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in values:
        text = raw.strip()
        try:
            canonical = str(uuid.UUID(text))
        except ValueError as exc:
            raise InvalidLogDeletionFilterError(f"'{field_name}' contains an invalid UUID: '{raw}'.") from exc
        if canonical not in seen:
            seen.add(canonical)
            normalized.append(canonical)
    return tuple(normalized)


def _normalize_session_id_tuple(values: Sequence[str], *, field_name: str) -> tuple[str, ...]:
    if len(values) > MAX_LOG_DELETION_FILTER_IDS:
        raise InvalidLogDeletionFilterError(
            f"'{field_name}' cannot contain more than {MAX_LOG_DELETION_FILTER_IDS} items."
        )
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in values:
        if raw == "":
            raise InvalidLogDeletionFilterError(f"'{field_name}' cannot contain empty identifiers.")
        if raw not in seen:
            seen.add(raw)
            normalized.append(raw)
    return tuple(normalized)


def _format_utc_iso(value: datetime) -> str:
    return ensure_naive_utc_datetime(value).replace(tzinfo=UTC).isoformat().replace("+00:00", "Z")


def _parse_snapshot_utc(snapshot: Mapping[str, object], key: str) -> datetime:
    raw = snapshot.get(key)
    if not isinstance(raw, str):
        raise InvalidLogDeletionFilterError(f"Missing or invalid timestamp '{key}' in filter snapshot.")
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise InvalidLogDeletionFilterError(f"Malformed ISO timestamp '{key}' in filter snapshot.") from exc
    return normalize_aware_utc_to_naive(parsed, field_name=key)


def _parse_snapshot_str_list(snapshot: Mapping[str, object], key: str) -> list[str]:
    raw = snapshot.get(key, ())
    if not isinstance(raw, (list, tuple)):
        raise InvalidLogDeletionFilterError(f"Invalid list field '{key}' in filter snapshot.")
    items: list[str] = []
    for entry in raw:
        if not isinstance(entry, str):
            raise InvalidLogDeletionFilterError(f"Non-string entry in '{key}' in filter snapshot.")
        items.append(entry)
    return items


@dataclass(frozen=True, slots=True)
class ConversationLogDeletionFilters:
    """Validated, normalized filter snapshot for conversation/chatflow/completion log deletion."""

    start: datetime
    end: datetime
    annotation_status: ConversationAnnotationFilter
    end_user_ids: tuple[str, ...] = ()
    end_user_session_ids: tuple[str, ...] = ()
    account_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _validate_time_range(self.start, self.end, start_field="start", end_field="end")
        _validate_uuid_tuple(self.end_user_ids, field_name="end_user_ids")
        _validate_session_id_tuple(self.end_user_session_ids, field_name="end_user_session_ids")
        _validate_uuid_tuple(self.account_ids, field_name="account_ids")

    @classmethod
    def parse(
        cls,
        *,
        start: datetime,
        end: datetime,
        annotation_status: ConversationAnnotationFilter,
        end_user_ids: Sequence[str] = (),
        end_user_session_ids: Sequence[str] = (),
        account_ids: Sequence[str] = (),
    ) -> Self:
        """Normalize and deduplicate raw inputs before building the immutable value object."""
        return cls(
            start=start,
            end=end,
            annotation_status=annotation_status,
            end_user_ids=_normalize_uuid_tuple(end_user_ids, field_name="end_user_ids"),
            end_user_session_ids=_normalize_session_id_tuple(end_user_session_ids, field_name="end_user_session_ids"),
            account_ids=_normalize_uuid_tuple(account_ids, field_name="account_ids"),
        )

    @property
    def log_kind(self) -> LogDeletionKind:
        return LogDeletionKind.CONVERSATION

    @property
    def upper_time_bound(self) -> datetime:
        return self.end

    def to_snapshot(self) -> dict[str, object]:
        return {
            "start": _format_utc_iso(self.start),
            "end": _format_utc_iso(self.end),
            "annotation_status": self.annotation_status.value,
            "end_user_ids": list(self.end_user_ids),
            "end_user_session_ids": list(self.end_user_session_ids),
            "account_ids": list(self.account_ids),
        }

    @classmethod
    def from_snapshot(cls, snapshot: Mapping[str, object]) -> Self:
        raw_annotation = snapshot.get("annotation_status")
        if not isinstance(raw_annotation, str):
            raise InvalidLogDeletionFilterError("Missing or invalid 'annotation_status' in filter snapshot.")
        try:
            annotation_status = ConversationAnnotationFilter(raw_annotation)
        except ValueError as exc:
            raise InvalidLogDeletionFilterError(f"Invalid annotation_status '{raw_annotation}'.") from exc
        return cls.parse(
            start=_parse_snapshot_utc(snapshot, "start"),
            end=_parse_snapshot_utc(snapshot, "end"),
            annotation_status=annotation_status,
            end_user_ids=_parse_snapshot_str_list(snapshot, "end_user_ids"),
            end_user_session_ids=_parse_snapshot_str_list(snapshot, "end_user_session_ids"),
            account_ids=_parse_snapshot_str_list(snapshot, "account_ids"),
        )


@dataclass(frozen=True, slots=True)
class WorkflowLogDeletionFilters:
    """Validated, normalized filter snapshot for workflow log deletion."""

    created_at_after: datetime
    created_at_before: datetime
    status: WorkflowTerminalStatus | None
    end_user_ids: tuple[str, ...] = ()
    end_user_session_ids: tuple[str, ...] = ()
    account_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _validate_time_range(
            self.created_at_after,
            self.created_at_before,
            start_field="created_at__after",
            end_field="created_at__before",
        )
        if self.status is not None and not isinstance(self.status, WorkflowTerminalStatus):
            raise InvalidLogDeletionFilterError(f"Workflow status '{self.status}' is not eligible for deletion.")
        _validate_uuid_tuple(self.end_user_ids, field_name="end_user_ids")
        _validate_session_id_tuple(self.end_user_session_ids, field_name="end_user_session_ids")
        _validate_uuid_tuple(self.account_ids, field_name="account_ids")

    @classmethod
    def parse(
        cls,
        *,
        created_at_after: datetime,
        created_at_before: datetime,
        status: WorkflowTerminalStatus | None,
        end_user_ids: Sequence[str] = (),
        end_user_session_ids: Sequence[str] = (),
        account_ids: Sequence[str] = (),
    ) -> Self:
        """Normalize and deduplicate raw inputs before building the immutable value object."""
        return cls(
            created_at_after=created_at_after,
            created_at_before=created_at_before,
            status=status,
            end_user_ids=_normalize_uuid_tuple(end_user_ids, field_name="end_user_ids"),
            end_user_session_ids=_normalize_session_id_tuple(end_user_session_ids, field_name="end_user_session_ids"),
            account_ids=_normalize_uuid_tuple(account_ids, field_name="account_ids"),
        )

    @property
    def log_kind(self) -> LogDeletionKind:
        return LogDeletionKind.WORKFLOW

    @property
    def upper_time_bound(self) -> datetime:
        return self.created_at_before

    def to_snapshot(self) -> dict[str, object]:
        return {
            "created_at__after": _format_utc_iso(self.created_at_after),
            "created_at__before": _format_utc_iso(self.created_at_before),
            "status": self.status.value if self.status is not None else None,
            "end_user_ids": list(self.end_user_ids),
            "end_user_session_ids": list(self.end_user_session_ids),
            "account_ids": list(self.account_ids),
        }

    @classmethod
    def from_snapshot(cls, snapshot: Mapping[str, object]) -> Self:
        raw_status = snapshot.get("status")
        status: WorkflowTerminalStatus | None
        if raw_status is None:
            status = None
        elif isinstance(raw_status, str):
            try:
                status = WorkflowTerminalStatus(raw_status)
            except ValueError as exc:
                raise InvalidLogDeletionFilterError(
                    f"Workflow status '{raw_status}' is not eligible for deletion."
                ) from exc
        else:
            raise InvalidLogDeletionFilterError("Invalid 'status' in workflow filter snapshot.")
        return cls.parse(
            created_at_after=_parse_snapshot_utc(snapshot, "created_at__after"),
            created_at_before=_parse_snapshot_utc(snapshot, "created_at__before"),
            status=status,
            end_user_ids=_parse_snapshot_str_list(snapshot, "end_user_ids"),
            end_user_session_ids=_parse_snapshot_str_list(snapshot, "end_user_session_ids"),
            account_ids=_parse_snapshot_str_list(snapshot, "account_ids"),
        )


@dataclass(frozen=True, slots=True)
class AgentLogDeletionFilters:
    """Validated, normalized filter snapshot for new Agent log deletion."""

    start: datetime
    end: datetime
    end_user_ids: tuple[str, ...] = ()
    end_user_session_ids: tuple[str, ...] = ()
    account_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _validate_time_range(self.start, self.end, start_field="start", end_field="end")
        _validate_uuid_tuple(self.end_user_ids, field_name="end_user_ids")
        _validate_session_id_tuple(self.end_user_session_ids, field_name="end_user_session_ids")
        _validate_uuid_tuple(self.account_ids, field_name="account_ids")

    @classmethod
    def parse(
        cls,
        *,
        start: datetime,
        end: datetime,
        end_user_ids: Sequence[str] = (),
        end_user_session_ids: Sequence[str] = (),
        account_ids: Sequence[str] = (),
    ) -> Self:
        """Normalize and deduplicate raw inputs before building the immutable value object."""
        return cls(
            start=start,
            end=end,
            end_user_ids=_normalize_uuid_tuple(end_user_ids, field_name="end_user_ids"),
            end_user_session_ids=_normalize_session_id_tuple(end_user_session_ids, field_name="end_user_session_ids"),
            account_ids=_normalize_uuid_tuple(account_ids, field_name="account_ids"),
        )

    @property
    def log_kind(self) -> LogDeletionKind:
        return LogDeletionKind.AGENT

    @property
    def upper_time_bound(self) -> datetime:
        return self.end

    def to_snapshot(self) -> dict[str, object]:
        return {
            "start": _format_utc_iso(self.start),
            "end": _format_utc_iso(self.end),
            "end_user_ids": list(self.end_user_ids),
            "end_user_session_ids": list(self.end_user_session_ids),
            "account_ids": list(self.account_ids),
        }

    @classmethod
    def from_snapshot(cls, snapshot: Mapping[str, object]) -> Self:
        return cls.parse(
            start=_parse_snapshot_utc(snapshot, "start"),
            end=_parse_snapshot_utc(snapshot, "end"),
            end_user_ids=_parse_snapshot_str_list(snapshot, "end_user_ids"),
            end_user_session_ids=_parse_snapshot_str_list(snapshot, "end_user_session_ids"),
            account_ids=_parse_snapshot_str_list(snapshot, "account_ids"),
        )


type LogDeletionFilters = ConversationLogDeletionFilters | WorkflowLogDeletionFilters | AgentLogDeletionFilters


def deserialize_log_deletion_filters(log_kind: LogDeletionKind, snapshot: Mapping[str, object]) -> LogDeletionFilters:
    """Reconstruct the typed filter value object from a persisted JSON snapshot."""
    match log_kind:
        case LogDeletionKind.CONVERSATION:
            return ConversationLogDeletionFilters.from_snapshot(snapshot)
        case LogDeletionKind.WORKFLOW:
            return WorkflowLogDeletionFilters.from_snapshot(snapshot)
        case LogDeletionKind.AGENT:
            return AgentLogDeletionFilters.from_snapshot(snapshot)


def compute_cutoff_at(*, filter_end: datetime, submitted_at: datetime) -> datetime:
    """Freeze the upper deletion cutoff at or before submission time so newly arriving logs stay untouched."""
    normalized_end = ensure_naive_utc_datetime(filter_end)
    normalized_submitted = ensure_naive_utc_datetime(submitted_at)
    return min(normalized_end, normalized_submitted)


@dataclass(eq=False, slots=True)
class LogDeletionTaskAgg:
    """Aggregate root owning the lifecycle, lease ownership, and audit counters of one log-deletion task."""

    id: str
    tenant_id: str
    app_id: str
    log_kind: LogDeletionKind
    actor_type: LogDeletionActorType
    requested_by: str
    filters: LogDeletionFilters
    cutoff_at: datetime
    estimated_count: int | None
    status: LogDeletionStatus
    cancel_requested: bool
    deleted_log_count: int
    deleted_row_count: int
    skipped_count: int
    last_cursor: str | None
    attempt: int
    claim_token: str | None
    lease_expires_at: datetime | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime

    def __eq__(self, other: object) -> bool:
        return isinstance(other, LogDeletionTaskAgg) and other.id == self.id

    def __hash__(self) -> int:
        return hash(self.id)

    @classmethod
    def create(
        cls,
        *,
        task_id: str,
        tenant_id: str,
        app_id: str,
        actor_type: LogDeletionActorType,
        requested_by: str,
        filters: LogDeletionFilters,
        now: datetime,
        estimated_count: int | None = None,
    ) -> Self:
        """Create a new pending deletion task with a frozen submission cutoff."""
        submitted_at = ensure_naive_utc_datetime(now)
        if estimated_count is not None and estimated_count < 0:
            raise InvalidLogDeletionFilterError("'estimated_count' must be non-negative.")
        cutoff = compute_cutoff_at(filter_end=filters.upper_time_bound, submitted_at=submitted_at)
        return cls(
            id=task_id,
            tenant_id=tenant_id,
            app_id=app_id,
            log_kind=filters.log_kind,
            actor_type=actor_type,
            requested_by=requested_by,
            filters=filters,
            cutoff_at=cutoff,
            estimated_count=estimated_count,
            status=LogDeletionStatus.PENDING,
            cancel_requested=False,
            deleted_log_count=0,
            deleted_row_count=0,
            skipped_count=0,
            last_cursor=None,
            attempt=0,
            claim_token=None,
            lease_expires_at=None,
            error_code=None,
            error_message=None,
            created_at=submitted_at,
            started_at=None,
            completed_at=None,
            updated_at=submitted_at,
        )

    def can_claim(self, *, now: datetime) -> bool:
        """Return whether a worker may claim this task right now (pending or expired processing lease)."""
        current = ensure_naive_utc_datetime(now)
        if self.status is LogDeletionStatus.PENDING:
            return True
        if self.status is LogDeletionStatus.PROCESSING:
            return self.lease_expires_at is None or self.lease_expires_at <= current
        return False

    def claim(
        self,
        *,
        claim_token: str,
        now: datetime,
        lease_duration: timedelta,
        max_attempts: int,
    ) -> None:
        """Claim ownership for an execution attempt, rejecting terminal, live-leased, or exhausted tasks."""
        current = ensure_naive_utc_datetime(now)
        if not claim_token.strip():
            raise InvalidLogDeletionStateTransitionError("claim_token must be non-empty.")
        if lease_duration <= timedelta(0):
            raise InvalidLogDeletionStateTransitionError("lease_duration must be positive.")
        if self.status.is_terminal:
            raise InvalidLogDeletionStateTransitionError(f"Cannot claim task in terminal status '{self.status.value}'.")
        if not self.can_claim(now=current):
            raise InvalidLogDeletionStateTransitionError("Task is already claimed by an active worker lease.")
        if self.attempt >= max_attempts:
            raise InvalidLogDeletionStateTransitionError(
                f"Task has reached the maximum attempt limit ({max_attempts})."
            )
        self.status = LogDeletionStatus.PROCESSING
        self.attempt += 1
        self.claim_token = claim_token
        self.lease_expires_at = current + lease_duration
        if self.started_at is None:
            self.started_at = current
        self.updated_at = current

    def record_batch(
        self,
        *,
        claim_token: str,
        deleted_logs: int,
        deleted_rows: int,
        skipped: int,
        now: datetime,
        lease_duration: timedelta,
        next_cursor: str | None = None,
    ) -> None:
        """Accumulate counts from one committed deletion chunk, advance the checkpoint, and renew the lease."""
        current = ensure_naive_utc_datetime(now)
        self._require_active_owner(claim_token)
        if deleted_logs < 0 or deleted_rows < 0 or skipped < 0:
            raise InvalidLogDeletionStateTransitionError("Batch deletion counts must be non-negative.")
        if lease_duration <= timedelta(0):
            raise InvalidLogDeletionStateTransitionError("lease_duration must be positive.")
        if next_cursor is not None:
            if next_cursor == "" or len(next_cursor) > MAX_LOG_DELETION_CURSOR_LENGTH:
                raise InvalidLogDeletionStateTransitionError(
                    f"Batch cursor must be a non-empty string up to {MAX_LOG_DELETION_CURSOR_LENGTH} characters."
                )
            self.last_cursor = next_cursor
        self.deleted_log_count += deleted_logs
        self.deleted_row_count += deleted_rows
        self.skipped_count += skipped
        self.lease_expires_at = current + lease_duration
        self.updated_at = current

    def request_cancel(self, *, now: datetime) -> None:
        """Cancel a pending task immediately or request early stop before the next batch of a processing task."""
        current = ensure_naive_utc_datetime(now)
        if self.status.is_terminal:
            raise LogDeletionTaskNotCancelableError(f"Cannot cancel task in terminal status '{self.status.value}'.")
        self.cancel_requested = True
        self.updated_at = current
        if self.status is LogDeletionStatus.PENDING:
            self.status = LogDeletionStatus.CANCELED
            self.completed_at = current
            self.claim_token = None
            self.lease_expires_at = None

    def finish_canceled(self, *, claim_token: str | None, now: datetime) -> None:
        """Finalize cancellation after a worker halts, errors out, or expires while cancel was requested."""
        current = ensure_naive_utc_datetime(now)
        if self.status.is_terminal:
            raise InvalidLogDeletionStateTransitionError(
                f"Cannot finish canceled from terminal status '{self.status.value}'."
            )
        if claim_token is not None:
            self._require_active_owner(claim_token)
        if not self.cancel_requested:
            raise InvalidLogDeletionStateTransitionError("Cannot finish canceled without a cancellation request.")
        self.status = LogDeletionStatus.CANCELED
        self.completed_at = current
        self.updated_at = current
        self.claim_token = None
        self.lease_expires_at = None

    def complete(self, *, claim_token: str, now: datetime) -> None:
        """Mark a processing task as completed after all eligible batches finish."""
        current = ensure_naive_utc_datetime(now)
        self._require_active_owner(claim_token)
        if self.cancel_requested:
            raise InvalidLogDeletionStateTransitionError(
                "Cannot mark a task completed after cancellation has been requested."
            )
        self.status = LogDeletionStatus.COMPLETED
        self.completed_at = current
        self.updated_at = current
        self.claim_token = None
        self.lease_expires_at = None

    def finalize_after_batches(self, *, claim_token: str, now: datetime) -> None:
        """Finalize a processing task after its last batch, honoring any late cancellation request."""
        if self.cancel_requested:
            self.finish_canceled(claim_token=claim_token, now=now)
            return
        self.complete(claim_token=claim_token, now=now)

    def release_for_retry(self, *, claim_token: str, now: datetime) -> None:
        """Release the current worker lease for retry, or finalize cancellation if cancel was requested."""
        current = ensure_naive_utc_datetime(now)
        self._require_active_owner(claim_token)
        if self.cancel_requested:
            self.finish_canceled(claim_token=claim_token, now=current)
            return
        self.claim_token = None
        self.lease_expires_at = current
        self.updated_at = current

    def fail(
        self,
        *,
        claim_token: str | None,
        error_code: str,
        error_message: str,
        now: datetime,
    ) -> None:
        """Transition an active task to failed with a safe diagnostic code and summary."""
        current = ensure_naive_utc_datetime(now)
        if self.status.is_terminal:
            raise InvalidLogDeletionStateTransitionError(f"Cannot fail task in terminal status '{self.status.value}'.")
        if self.status is LogDeletionStatus.PROCESSING and claim_token is not None and self.claim_token != claim_token:
            raise InvalidLogDeletionStateTransitionError("Worker does not own the active claim lease.")
        if self.cancel_requested:
            raise InvalidLogDeletionStateTransitionError(
                "Cannot mark a task failed after cancellation has been requested."
            )
        self.status = LogDeletionStatus.FAILED
        self.error_code = error_code[:64]
        self.error_message = error_message[:MAX_LOG_DELETION_ERROR_MESSAGE_LENGTH]
        self.completed_at = current
        self.updated_at = current
        self.claim_token = None
        self.lease_expires_at = None

    def finalize_after_failure(
        self,
        *,
        claim_token: str | None,
        error_code: str,
        error_message: str,
        now: datetime,
    ) -> None:
        """Terminate an active task on error or retry exhaustion, honoring any accepted cancel request first."""
        if self.cancel_requested:
            self.finish_canceled(claim_token=claim_token, now=now)
            return
        self.fail(
            claim_token=claim_token,
            error_code=error_code,
            error_message=error_message,
            now=now,
        )

    def _require_active_owner(self, claim_token: str) -> None:
        if self.status is not LogDeletionStatus.PROCESSING:
            raise InvalidLogDeletionStateTransitionError(
                f"Expected task status 'processing', got '{self.status.value}'."
            )
        if self.claim_token is None or self.claim_token != claim_token:
            raise InvalidLogDeletionStateTransitionError("Worker does not own the active claim lease.")
