"""Knowledge queries and the external candidate source used internally."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from services.entities.file_access import FileAccessScopeView
from services.knowledge.entities.document import Document
from services.knowledge.entities.external import (
    ExternalRetrievalCandidate,
    ExternalRetrievalConfig,
)
from services.knowledge.entities.metadata import Condition, MetadataFilteringCondition
from services.knowledge.entities.retrieval import (
    KnowledgeRetrievalRequest,
    KnowledgeRetrievalResult,
    RetrievableDataset,
)
from services.knowledge.indexing.contracts import IndexDataset


class KnowledgeRetriever(Protocol):
    """Retrieve final sources for an admitted caller, with privately owned sessions."""

    def list_datasets(self, *, tenant_id: str, dataset_ids: Sequence[str]) -> list[RetrievableDataset]:
        """Describe available datasets in the caller's requested order."""
        ...

    def retrieve(
        self,
        request: KnowledgeRetrievalRequest,
        *,
        request_metadata: Mapping[str, object] | None,
    ) -> KnowledgeRetrievalResult:
        """Run one query; None omits optional trace metadata for this invocation."""
        ...


@dataclass(frozen=True, slots=True)
class RetrievalDatasetSnapshot:
    """Detached dataset state required to plan one retrieval execution."""

    id: str
    tenant_id: str
    name: str
    description: str | None
    provider: str
    retrieval_model: dict[str, object] | None
    indexing_technique: str | None
    embedding_model_provider: str | None
    embedding_model: str | None


class RetrievalRepository(Protocol):
    """Persisted retrieval state and side effects, each in its own short session."""

    def list_available_datasets(
        self, *, tenant_id: str, dataset_ids: Sequence[str]
    ) -> list[RetrievalDatasetSnapshot]: ...

    def get_available_dataset(self, *, tenant_id: str, dataset_id: str) -> RetrievalDatasetSnapshot | None: ...

    def list_metadata_field_names(self, *, tenant_id: str, dataset_ids: Sequence[str]) -> list[str]: ...

    def filter_document_ids(
        self,
        *,
        tenant_id: str,
        dataset_ids: Sequence[str],
        logical_operator: str,
        conditions: Sequence[Condition] | None,
    ) -> dict[str, list[str]]: ...

    def expand_document_ids_filter(
        self, *, tenant_id: str, dataset_id: str, document_ids: Sequence[str]
    ) -> tuple[str, ...]: ...

    def record_app_query(
        self,
        *,
        tenant_id: str,
        dataset_ids: Sequence[str],
        query: str | None,
        attachment_ids: Sequence[str] | None,
        app_id: str,
        user_from: str,
        user_id: str,
    ) -> None: ...


class ExternalDatasetRetriever(Protocol):
    """Retrieve normalized candidates from a tenant-owned external dataset."""

    def retrieve(
        self,
        *,
        tenant_id: str,
        dataset_id: str,
        query: str,
        retrieval_model: ExternalRetrievalConfig | None,
        metadata_filters: MetadataFilteringCondition | None,
    ) -> list[ExternalRetrievalCandidate]:
        """Use the dataset's effective settings when retrieval_model is None."""
        ...


class SearchDataset(IndexDataset):
    """Detached search input for one authorized dataset."""

    provider: str


class RerankFiles(Protocol):
    def rerank_file_keys(
        self,
        *,
        tenant_id: str,
        query_file_id: str | None,
        scope: FileAccessScopeView | None,
        attachment_ids: Sequence[str],
        dataset_document_filters: Mapping[str, Sequence[str] | None],
    ) -> tuple[str | None, dict[str, str]]: ...


class KeywordReader(Protocol):
    def keyword_inputs(
        self, dataset: IndexDataset, document_ids: Sequence[str] | None
    ) -> tuple[str, str | None, set[str] | None] | None: ...
    def keyword_documents(
        self, dataset: IndexDataset, node_ids: Sequence[str], document_ids: Sequence[str] | None
    ) -> list[Document]: ...


class SearchRepository(RerankFiles, KeywordReader, Protocol):
    """Search reads release their connections before any model or storage request."""

    def search_dataset(self, dataset_id: str) -> SearchDataset | None: ...
    def verify_target(self, dataset: SearchDataset) -> None: ...
    def search_route(
        self,
        dataset: SearchDataset,
        *,
        vector_store: str | None,
        whitelist_enabled: bool,
        query_file_id: str | None,
        scope: FileAccessScopeView | None,
    ) -> tuple[str, str | None]: ...
