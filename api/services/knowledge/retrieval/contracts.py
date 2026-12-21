"""Retrieval ports and detached search results."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from graphon.model_runtime.entities.llm_entities import LLMUsage
from libs.datetime_utils import Timing
from services.knowledge.entities.document import Document
from services.knowledge.entities.metadata import MetadataFilteringCondition
from services.knowledge.entities.resource_scope import SegmentRef
from services.knowledge.entities.retrieval import (
    KnowledgeRetrievalRequest,
    RetrievedAttachment,
    RetrievedTraceDocument,
    Source,
)
from services.knowledge.retrieval.retrieval import RetrievalDatasetSnapshot


@dataclass(frozen=True, slots=True)
class FinalizedKnowledgeResponse:
    """Detached, publishable knowledge output materialized inside one short session."""

    sources: tuple[Source, ...]
    context: str
    attachments: tuple[RetrievedAttachment, ...]
    trace_documents: tuple[RetrievedTraceDocument, ...]
    selected_segments: tuple[SegmentRef, ...]


@runtime_checkable
class RetrievalFinalizer(Protocol):
    """Resolve raw retrieval candidates into the sole publishable result set."""

    def finalize_response(
        self,
        *,
        candidates: Sequence[Document],
        tenant_id: str,
        dataset_ids: Sequence[str],
        top_k: int,
        retriever_from: str,
    ) -> FinalizedKnowledgeResponse:
        """Authorize, select, sign, and fully detach the final response values."""
        ...


@dataclass(frozen=True, slots=True)
class DatasetDocumentFilter:
    """Logical authorization scope and provider-facing physical identities."""

    physical_document_ids: tuple[str, ...] | None
    allowed_document_ids: tuple[str, ...] | None


@dataclass(frozen=True, slots=True)
class RoutedDataset:
    dataset_id: str | None
    usage: LLMUsage


@dataclass(frozen=True, slots=True)
class CandidateSearchResult:
    candidates: tuple[Document, ...]
    top_k: int
    queried_dataset_ids: tuple[str, ...]
    timer: Timing | None
    usage: LLMUsage


class CandidateSearchPort(Protocol):
    """Route or search only the supplied, authorized datasets."""

    def route_dataset(
        self,
        *,
        request: KnowledgeRetrievalRequest,
        datasets: Sequence[RetrievalDatasetSnapshot],
    ) -> RoutedDataset: ...
    def search_direct(
        self,
        *,
        request: KnowledgeRetrievalRequest,
        dataset: RetrievalDatasetSnapshot,
        document_filter: DatasetDocumentFilter | None,
        metadata_condition: MetadataFilteringCondition | None,
    ) -> CandidateSearchResult: ...
    def search_selected(
        self,
        *,
        request: KnowledgeRetrievalRequest,
        dataset: RetrievalDatasetSnapshot,
        document_filter: DatasetDocumentFilter | None,
        metadata_condition: MetadataFilteringCondition | None,
        routing_usage: LLMUsage,
    ) -> CandidateSearchResult: ...
    def search_multiple(
        self,
        *,
        request: KnowledgeRetrievalRequest,
        datasets: Sequence[RetrievalDatasetSnapshot],
        document_filters: Mapping[str, DatasetDocumentFilter],
        metadata_condition: MetadataFilteringCondition | None,
    ) -> CandidateSearchResult: ...


@dataclass(frozen=True, slots=True)
class MetadataFilterPlan:
    document_ids: dict[str, list[str]] | None
    condition: MetadataFilteringCondition | None
    usage: LLMUsage


class MetadataPlanner(Protocol):
    """Resolve metadata constraints without exposing model or database infrastructure."""

    def plan(self, *, request: KnowledgeRetrievalRequest, dataset_ids: Sequence[str]) -> MetadataFilterPlan: ...
