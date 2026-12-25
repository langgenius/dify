"""Immutable inputs and results shared with summary persistence and vector backends."""

from dataclasses import dataclass
from datetime import datetime

from pydantic import BaseModel, field_validator

from services.knowledge.embedding.contracts import VectorTarget
from services.knowledge.entities.index_settings import SummaryIndexSettingDict
from services.knowledge.entities.resource_scope import SegmentRef


class SummarySnapshot(BaseModel, frozen=True, from_attributes=True):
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


class SummaryDocument(BaseModel, frozen=True, from_attributes=True):
    id: str
    doc_form: str
