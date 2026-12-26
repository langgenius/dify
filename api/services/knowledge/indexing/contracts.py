"""Document indexing values shared independently of application services."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import NamedTuple, Protocol

from services.knowledge.embedding.contracts import VectorTarget, read_vector_index
from services.knowledge.entities.document import Document
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef

PENDING_UPLOAD_CLEANUP_IDS_KEY = "_pending_upload_cleanup_ids"


def pending_upload_cleanup_ids(source_info: Mapping[str, object] | None) -> tuple[str, ...]:
    """Return durable file-cleanup evidence stored with an indexing source."""

    if source_info is None:
        return ()
    value = source_info.get(PENDING_UPLOAD_CLEANUP_IDS_KEY)
    if not isinstance(value, list):
        return ()
    return tuple(dict.fromkeys(file_id for file_id in value if isinstance(file_id, str) and file_id))


class DatasetEstimateRecord(NamedTuple):
    """Dataset state required to estimate stored documents."""

    id: str
    workspace_id: str
    indexing_technique: str | None
    embedding_model_provider: str | None = None
    embedding_model: str | None = None


class EstimateDocumentRecord(NamedTuple):
    """Document state required by the stored-document estimate use case."""

    id: str
    workspace_id: str
    dataset_id: str
    data_source_type: str
    data_source_info: Mapping[str, object] | None
    indexing_status: str
    doc_form: str
    doc_language: str | None
    dataset_process_rule_id: str | None

    @property
    def ref(self) -> DocumentRef:
        return DatasetRef(self.workspace_id, self.dataset_id).document(self.id)


class StoredSource(NamedTuple):
    """A persisted extraction source bound to its owning document."""

    document_ref: DocumentRef
    source_type: str
    source_info: Mapping[str, object] | None
    document_model: str

    @classmethod
    def from_document(cls, document: EstimateDocumentRecord) -> "StoredSource":
        return cls(
            document_ref=document.ref,
            source_type=document.data_source_type,
            source_info=document.data_source_info,
            document_model=document.doc_form,
        )


@dataclass(frozen=True)
class IndexingDocument:
    source: StoredSource
    processing_rule: Mapping[str, object]
    doc_language: str
    need_summary: bool

    @property
    def ref(self) -> DocumentRef:
        return self.source.document_ref

    @property
    def doc_form(self) -> str:
        return self.source.document_model


class IndexDataset(VectorTarget):
    """Detached dataset values for keyword and vector operations."""

    keyword_number: int | None

    @classmethod
    def for_cleanup(
        cls,
        tenant_id: str,
        dataset_id: str,
        *,
        indexing_technique: str | None,
        index_struct: str | None,
        collection_binding_id: str | None,
    ) -> "IndexDataset":
        """Build an immutable removal target when only the deleted dataset's routing fields remain."""
        return cls(
            id=dataset_id,
            tenant_id=tenant_id,
            indexing_technique=indexing_technique,
            index_struct=read_vector_index(index_struct),
            collection_binding_id=collection_binding_id,
            keyword_number=None,
            embedding_model=None,
            embedding_model_provider=None,
            is_multimodal=False,
        )


class DatasetIndex(Protocol):
    """Maintain one document form using committed dataset snapshots, without a borrowed SQL session."""

    def clean(self, dataset: IndexDataset, *, with_keywords: bool) -> None:
        """Clear the collection, preserving child chunks. Propagate provider failures."""
        ...

    def load(
        self, dataset: IndexDataset, chunks: list[Document], *, upload_keys: dict[str, str], include_attachments: bool
    ) -> str | None:
        """Publish nonempty chunks and return the initial index structure if newly allocated."""
        ...


@dataclass(frozen=True, slots=True)
class UnusedDatasetCandidate:
    """Detached scheduled cleanup input for one dataset."""

    dataset: IndexDataset
    doc_form: str | None


@dataclass(frozen=True, slots=True)
class IndexCleanup:
    dataset: IndexDataset
    vector_type: str | None
    node_ids: tuple[str, ...]
    body_node_ids: tuple[str, ...]
    summary_ids: tuple[str, ...]
