from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, Field, JsonValue

from services.knowledge.entities.document import Document
from services.knowledge.entities.retrieval import AttachmentInfoDict
from services.knowledge.entities.segments import SegmentFileAccess


class RetrievalChildChunk(BaseModel):
    """Retrieval segments."""

    id: str
    content: str
    score: float
    position: int
    index_node_id: str | None = Field(default=None, exclude=True)


def segment_score(
    *,
    summary: float | None,
    direct: float | None,
    attachment: float | None,
    children: Sequence[RetrievalChildChunk],
) -> float | None:
    """Prefer a current summary over its direct hit. Children and files compete independently."""
    scores = [child.score for child in children]
    if attachment is not None:
        scores.append(attachment)
    if summary is not None:
        scores.append(summary)
    elif direct is not None:
        scores.append(direct)
    if not scores:
        return None
    # Preserve the zero baseline for ordinary and parent-child hits.
    return max(scores) if summary is not None else max(0.0, max(scores))


class AuthorizedAttachment(BaseModel, frozen=True, from_attributes=True):
    id: str
    name: str
    extension: str
    mime_type: str | None
    source_url: str | None
    size: int
    key: str


class AuthorizedSegment(BaseModel, frozen=True, from_attributes=True):
    id: str
    dataset_id: str
    document_id: str
    content: str
    answer: str | None
    hit_count: int
    word_count: int
    position: int
    index_node_id: str | None
    index_node_hash: str | None


@dataclass(frozen=True, slots=True)
class AuthorizedRetrieval:
    segment: AuthorizedSegment
    attachments: tuple[AuthorizedAttachment, ...]
    file_access: SegmentFileAccess
    score: float | None
    child_chunks: tuple[RetrievalChildChunk, ...]
    summary: str | None
    dataset_name: str
    document_name: str
    data_source_type: str
    doc_metadata: dict[str, JsonValue] | None


@dataclass(frozen=True, slots=True)
class FinalizedInternalRetrieval:
    """A persisted retrieval record whose access and presentation are published."""

    record: AuthorizedRetrieval
    content: str
    files: tuple[AttachmentInfoDict, ...]

    @property
    def score(self) -> float:
        return float(self.record.score or 0.0)

    def trace_document(self) -> Document:
        segment = self.record.segment
        return Document(
            page_content=segment.content,
            provider="dify",
            metadata={
                "dataset_id": segment.dataset_id,
                "document_id": segment.document_id,
                "doc_id": segment.index_node_id or segment.id,
                "segment_id": segment.id,
                "score": self.record.score,
            },
        )


type FinalizedRetrievalItem = Document | FinalizedInternalRetrieval


@dataclass(frozen=True, slots=True)
class FinalizedRetrievalResult:
    """The only records allowed to affect output, access scope, or statistics."""

    items: tuple[FinalizedRetrievalItem, ...]
