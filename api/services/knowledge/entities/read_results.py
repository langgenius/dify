"""Detached read results shared by dataset and document query ports."""

from datetime import datetime
from typing import NotRequired, TypedDict

from pydantic import ConfigDict, TypeAdapter, with_config

from services.knowledge.entities.processing import ParentMode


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


class _PreProcessingRule(TypedDict):
    id: str
    enabled: bool


@with_config(ConfigDict(extra="allow"))
class _StoredSegmentation(TypedDict, total=False):
    """Keep the original separator spelling on historical reads."""

    delimiter: str
    separator: str
    max_tokens: int
    chunk_overlap: int


@with_config(ConfigDict(extra="allow"))
class StoredRules(TypedDict, total=False):
    pre_processing_rules: list[_PreProcessingRule] | None
    segmentation: _StoredSegmentation | None
    parent_mode: ParentMode | None
    subchunk_segmentation: _StoredSegmentation | None


stored_rules = TypeAdapter(StoredRules | None)


class ProcessRuleResult(TypedDict):
    mode: str
    rules: StoredRules | None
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
