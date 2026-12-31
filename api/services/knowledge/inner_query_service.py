"""Generic inner API read service and contracts for the knowledge domain (datasets, pipelines, documents)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from services.inner_query_types import dedupe_ids


@dataclass(frozen=True, slots=True)
class InnerDatasetRecord:
    """Read projection of a knowledge dataset."""

    id: str
    tenant_id: str
    name: str
    description: str | None
    provider: str
    permission: str
    data_source_type: str | None
    indexing_technique: str | None
    runtime_mode: str | None
    pipeline_id: str | None
    enable_api: bool
    created_by: str
    updated_by: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerPipelineRecord:
    """Read projection of a RAG pipeline."""

    id: str
    tenant_id: str
    name: str
    description: str
    workflow_id: str | None
    is_public: bool
    is_published: bool
    created_by: str | None
    updated_by: str | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class InnerDocumentRecord:
    """Read projection of a dataset document."""

    id: str
    tenant_id: str
    dataset_id: str
    position: int
    data_source_type: str
    batch: str
    name: str
    created_from: str
    created_by: str
    indexing_status: str
    enabled: bool
    archived: bool
    is_paused: bool | None
    word_count: int | None
    tokens: int | None
    created_at: datetime
    updated_at: datetime


class InnerKnowledgeQueryRepository(Protocol):
    """Read-only persistence port for inner dataset, pipeline, and document queries."""

    def batch_get_datasets(
        self,
        *,
        ids: Sequence[str] = (),
        pipeline_ids: Sequence[str] = (),
    ) -> tuple[InnerDatasetRecord, ...]: ...

    def get_dataset(self, dataset_id: str) -> InnerDatasetRecord | None: ...

    def batch_get_pipelines(self, ids: Sequence[str]) -> tuple[InnerPipelineRecord, ...]: ...

    def get_document(self, document_id: str) -> InnerDocumentRecord | None: ...


class InnerKnowledgeQueryService:
    """Thin read-only application service for inner dataset, pipeline, and document queries."""

    def __init__(self, *, repository: InnerKnowledgeQueryRepository) -> None:
        self._repository = repository

    def batch_get_datasets(
        self,
        *,
        ids: Sequence[str] = (),
        pipeline_ids: Sequence[str] = (),
    ) -> tuple[InnerDatasetRecord, ...]:
        """Fetch datasets matching deduplicated dataset IDs and/or pipeline IDs.

        Preconditions:
            ``ids`` and ``pipeline_ids`` contain canonical UUID strings.
        Postconditions:
            Returns matching ``InnerDatasetRecord`` items; when both inputs are empty,
            returns an empty tuple without querying persistence.
        """
        unique_ids = dedupe_ids(ids)
        unique_pipeline_ids = dedupe_ids(pipeline_ids)
        if not unique_ids and not unique_pipeline_ids:
            return ()
        return self._repository.batch_get_datasets(ids=unique_ids, pipeline_ids=unique_pipeline_ids)

    def get_dataset(self, dataset_id: str) -> InnerDatasetRecord | None:
        """Fetch a single dataset by ID."""
        return self._repository.get_dataset(dataset_id)

    def batch_get_pipelines(self, ids: Sequence[str]) -> tuple[InnerPipelineRecord, ...]:
        """Fetch pipelines matching the deduplicated ``ids`` sequence."""
        unique_ids = dedupe_ids(ids)
        if not unique_ids:
            return ()
        return self._repository.batch_get_pipelines(unique_ids)

    def get_document(self, document_id: str) -> InnerDocumentRecord | None:
        """Fetch a single document by ID."""
        return self._repository.get_document(document_id)
