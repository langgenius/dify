"""Detached read results shared by dataset and document query ports."""

from datetime import datetime
from typing import NotRequired, TypedDict


class IndexingStatusRecord(TypedDict):
    id: str
    indexing_status: str
    processing_started_at: datetime | None
    parsing_completed_at: datetime | None
    cleaning_completed_at: datetime | None
    splitting_completed_at: datetime | None
    completed_at: datetime | None
    paused_at: datetime | None
    error: str | None
    stopped_at: datetime | None
    completed_segments: NotRequired[int]
    total_segments: NotRequired[int]
    display_status: NotRequired[str]
    _processing_error: NotRequired[str | None]
    error_code: NotRequired[str | None]
    estimated_vector_space_mb: NotRequired[int | None]
    vector_space_limit_mb: NotRequired[int | None]


class IndexingStatuses(TypedDict):
    data: list[IndexingStatusRecord]


class ErrorDocuments(IndexingStatuses):
    total: int


class QueryAttachment(TypedDict):
    id: str
    name: str
    size: int
    extension: str
    mime_type: str | None
    source_url: NotRequired[str]


class QueryContent(TypedDict):
    content_type: str
    content: str
    file_info: QueryAttachment | None


class QueryRecord(TypedDict):
    id: str
    queries: list[QueryContent]
    source: str
    source_app_id: str | None
    created_by_role: str
    created_by: str
    created_at: datetime


class QueryPage(TypedDict):
    data: list[QueryRecord]
    has_more: bool
    total: int
    page: int
    limit: int


class ProcessRuleResult(TypedDict):
    mode: str
    rules: dict[str, object] | None
    limits: NotRequired[dict[str, int]]


class SummaryEntryDict(TypedDict):
    segment_id: str
    segment_position: int
    status: str
    summary_preview: str | None
    error: str | None
    created_at: int | None
    updated_at: int | None


class DocumentSummaryStatusDetailDict(TypedDict):
    total_segments: int
    summary_status: dict[str, int]
    summaries: list[SummaryEntryDict]
