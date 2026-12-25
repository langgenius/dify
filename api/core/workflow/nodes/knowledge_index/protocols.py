from collections.abc import Mapping
from typing import Any, NotRequired, Protocol, TypedDict, runtime_checkable

from pydantic import BaseModel, Field, TypeAdapter

from services.knowledge.entities.index_settings import SummaryIndexSettingDict

SUMMARY_INDEX_SERVICE_CONTEXT_KEY = "_dify_summary_index_service"


class _ChunkContent(TypedDict):
    content: str
    files: NotRequired[list[Mapping[str, object]] | None]


class _GeneralChunks(TypedDict):
    general_chunks: list[_ChunkContent] | list[str]


class _ParentChunk(TypedDict):
    parent_content: str
    child_contents: list[str]
    files: NotRequired[list[Mapping[str, object]] | None]


class _ParentChunks(TypedDict):
    parent_child_chunks: list[_ParentChunk]
    parent_mode: NotRequired[str]


class _QuestionAnswer(TypedDict):
    question: str
    answer: str


class _QAChunks(TypedDict):
    qa_chunks: list[_QuestionAnswer]


# The selected processor validates its own variant, including serialized file values.
type IndexChunks = list[str] | _GeneralChunks | _ParentChunks | _QAChunks
index_chunks_adapter = TypeAdapter(IndexChunks)


class IndexingResultDict(TypedDict):
    dataset_id: str
    dataset_name: str
    batch: str
    document_id: str
    document_name: str
    created_at: float
    display_status: str


class PreviewItem(BaseModel):
    content: str | None = Field(default=None)
    child_chunks: list[str] | None = Field(default=None)
    summary: str | None = Field(default=None)


class QaPreview(BaseModel):
    answer: str | None = Field(default=None)
    question: str | None = Field(default=None)


class Preview(BaseModel):
    chunk_structure: str
    parent_mode: str | None = Field(default=None)
    preview: list[PreviewItem] = Field(default_factory=list)
    qa_preview: list[QaPreview] = Field(default_factory=list)
    total_segments: int


class IndexProcessorProtocol(Protocol):
    def format_preview(self, chunk_structure: str, chunks: Any) -> Preview: ...

    def index_and_clean(
        self,
        dataset_id: str,
        document_id: str,
        original_document_id: str,
        chunks: IndexChunks,
        batch: str,
        summary_index_setting: SummaryIndexSettingDict | None = None,
    ) -> IndexingResultDict: ...

    def get_preview_output(
        self,
        chunks: Any,
        dataset_id: str,
        document_id: str,
        chunk_structure: str,
        summary_index_setting: SummaryIndexSettingDict | None,
    ) -> Preview: ...


@runtime_checkable
class SummaryIndexServiceProtocol(Protocol):
    def generate_and_vectorize_summary(
        self,
        dataset_id: str,
        document_id: str,
        is_preview: bool,
        summary_index_setting: SummaryIndexSettingDict | None = None,
    ) -> None: ...
