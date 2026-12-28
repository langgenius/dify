"""Console log deletion selections, confirmation and durable progress."""

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, BeforeValidator, ConfigDict, Field, field_validator

from domain.log_deletion import (
    MAX_LOG_DELETION_FILTER_IDS,
    AgentLogDeletionFilters,
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    LogDeletionFilters,
    LogDeletionKind,
    LogDeletionStatus,
    WorkflowLogDeletionFilters,
    WorkflowTerminalStatus,
    deserialize_log_deletion_filters,
)
from fields.base import ResponseModel
from services.log_deletion import DEFAULT_LIST_LIMIT, MAX_LIST_LIMIT


def _iso_timestamp(value: object) -> datetime:
    """Do not interpret an incomplete date or a number as seconds since the Unix epoch."""
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise ValueError("Expected an ISO 8601 timestamp with a timezone.")
    return datetime.fromisoformat(value)


_Timestamp = Annotated[AwareDatetime, BeforeValidator(_iso_timestamp)]


class _LogDeletionSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    end_user_ids: list[UUID] = Field(max_length=MAX_LOG_DELETION_FILTER_IDS)
    account_ids: list[UUID] = Field(max_length=MAX_LOG_DELETION_FILTER_IDS)

    def to_filters(self) -> LogDeletionFilters:
        """Normalize the same explicit selection format used in task history."""
        snapshot = self.model_dump(mode="json")
        return deserialize_log_deletion_filters(LogDeletionKind(snapshot.pop("log_kind")), snapshot)


class ConversationLogDeletionSelection(_LogDeletionSelection):
    log_kind: Literal["conversation"]
    start: _Timestamp
    end: _Timestamp
    annotation_status: ConversationAnnotationFilter


class WorkflowLogDeletionSelection(_LogDeletionSelection):
    log_kind: Literal["workflow"]
    created_at__after: _Timestamp
    created_at__before: _Timestamp
    status: WorkflowTerminalStatus | None = Field(description="Null selects all terminal statuses.")


class AgentLogDeletionSelection(_LogDeletionSelection):
    log_kind: Literal["agent"]
    start: _Timestamp
    end: _Timestamp


class AppLogDeletionPreviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filters: Annotated[ConversationLogDeletionSelection | WorkflowLogDeletionSelection, Field(discriminator="log_kind")]


class AgentLogDeletionPreviewPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filters: AgentLogDeletionSelection


class LogDeletionPreviewResponse(ResponseModel):
    target_name: str = Field(description="Type this exact application or Agent name to confirm deletion.")
    log_count: int | None = Field(description="Eligible conversations or workflow runs. Null if counting timed out.")
    row_count: int | None = Field(description="Eligible messages or workflow runs. Null if counting timed out.")
    preview_id: UUID | None = Field(
        description="Single-use confirmation for this selection. Null for a timeout or no eligible logs."
    )


class LogDeletionCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preview_id: UUID
    confirmation_name: str = Field(min_length=1)


class LogDeletionTaskListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(default=1, ge=1, le=99999)
    limit: int = Field(default=DEFAULT_LIST_LIMIT, ge=1, le=MAX_LIST_LIMIT)


class LogDeletionTaskResponse(ResponseModel):
    task_id: UUID
    requested_by: UUID = Field(description="Workspace account that submitted the deletion.")
    status: LogDeletionStatus
    cancel_requested: bool
    filters: Annotated[
        ConversationLogDeletionSelection | WorkflowLogDeletionSelection | AgentLogDeletionSelection,
        Field(discriminator="log_kind"),
    ]
    cutoff_at: datetime
    estimated_count: int | None
    deleted_log_count: int
    deleted_row_count: int
    skipped_count: int
    error_code: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    updated_at: datetime

    @field_validator("filters", mode="before")
    @classmethod
    def selection(cls, value: object) -> object:
        if isinstance(value, (ConversationLogDeletionFilters, WorkflowLogDeletionFilters, AgentLogDeletionFilters)):
            return {"log_kind": value.log_kind.value, **value.to_snapshot()}
        return value

    @field_validator("cutoff_at", "created_at", "started_at", "completed_at", "updated_at")
    @classmethod
    def in_utc(cls, value: datetime | None) -> datetime | None:
        return value.replace(tzinfo=UTC) if value is not None and value.tzinfo is None else value


class LogDeletionLatestResponse(ResponseModel):
    task: LogDeletionTaskResponse | None = Field(description="Latest task for this target, including terminal tasks.")


class LogDeletionTaskListResponse(ResponseModel):
    items: list[LogDeletionTaskResponse]
    total: int
    page: int
    limit: int
    has_more: bool
