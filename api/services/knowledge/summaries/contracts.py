"""Immutable inputs and results shared with summary persistence and vector backends."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, Self

from pydantic import field_validator

from services.knowledge.embedding.contracts import VectorTarget
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.entities.resource_scope import SegmentRef


class _SummaryRecord(Protocol):
    id: str
    dataset_id: str
    document_id: str
    chunk_id: str
    summary_content: str | None
    summary_index_node_id: str | None
    summary_index_node_hash: str | None
    enabled: bool
    disabled_at: datetime | None
    updated_at: datetime

    @property
    def status(self) -> str: ...


@dataclass(frozen=True, slots=True)
class SummarySnapshot:
    """Persisted state to recheck after asynchronous summary work."""

    id: str
    dataset_id: str
    document_id: str
    chunk_id: str
    summary_content: str | None
    summary_index_node_id: str | None
    summary_index_node_hash: str | None
    status: str
    enabled: bool
    disabled_at: datetime | None
    updated_at: datetime | None = None

    @classmethod
    def from_record(cls, row: _SummaryRecord | Self) -> Self:
        """Detach the fields used for optimistic comparison before leaving the session."""
        if isinstance(row, cls):
            return row
        return cls(
            id=row.id,
            dataset_id=row.dataset_id,
            document_id=row.document_id,
            chunk_id=row.chunk_id,
            summary_content=row.summary_content,
            summary_index_node_id=row.summary_index_node_id,
            summary_index_node_hash=row.summary_index_node_hash,
            status=row.status,
            enabled=row.enabled,
            disabled_at=row.disabled_at,
            updated_at=row.updated_at,
        )


@dataclass(frozen=True, slots=True)
class PublishedSummary:
    summary_id: str
    node_id: str
    content: str


@dataclass(frozen=True)
class SummaryVectorInput:
    ref: SegmentRef
    snapshot: SummarySnapshot
    segment_content: str
    enable_on_success: bool = False

    @property
    def content(self) -> str:
        return self.snapshot.summary_content or ""


@dataclass(frozen=True)
class SummaryVectorResult:
    node_id: str
    content_hash: str
    tokens: int


class SummaryTargetNotFoundError(LookupError):
    """The segment is no longer owned by the requested dataset and document."""


@dataclass(frozen=True)
class SummarySegment:
    id: str
    document_id: str
    dataset_id: str
    tenant_id: str
    content: str


class SummaryDataset(VectorTarget):
    """Summary generation settings and the corresponding vector target."""

    name: str
    created_by: str
    chunk_structure: str | None
    summary_index_setting: SummaryIndexSettingDict | None

    @field_validator("summary_index_setting", mode="before")
    @classmethod
    def _empty_settings(cls, value: object) -> object:
        """Classic datasets also store an empty JSON object when summaries are disabled."""
        return None if value == {} else value


@dataclass(frozen=True, slots=True)
class SummaryDocument:
    id: str
    doc_form: str
