"""SQLAlchemy inner query repository for the knowledge domain (parallel to dataset_read_repository)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import Dataset, Document, Pipeline
from repositories.inner_query_helpers import chunked_in
from services.knowledge.inner_query_service import (
    InnerDatasetRecord,
    InnerDocumentRecord,
    InnerPipelineRecord,
)


def _opt_str(value: Any) -> str | None:
    return None if value is None else str(value)


def _to_dataset_record(row: Dataset) -> InnerDatasetRecord:
    return InnerDatasetRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        name=row.name,
        description=row.description,
        provider=row.provider,
        permission=str(row.permission),
        data_source_type=_opt_str(row.data_source_type),
        indexing_technique=_opt_str(row.indexing_technique),
        runtime_mode=_opt_str(row.runtime_mode),
        pipeline_id=row.pipeline_id,
        enable_api=row.enable_api,
        created_by=row.created_by,
        updated_by=row.updated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_pipeline_record(row: Pipeline) -> InnerPipelineRecord:
    return InnerPipelineRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        name=row.name,
        description=row.description,
        workflow_id=row.workflow_id,
        is_public=row.is_public,
        is_published=row.is_published,
        created_by=row.created_by,
        updated_by=row.updated_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_document_record(row: Document) -> InnerDocumentRecord:
    return InnerDocumentRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        dataset_id=row.dataset_id,
        position=row.position,
        data_source_type=str(row.data_source_type),
        batch=row.batch,
        name=row.name,
        created_from=str(row.created_from),
        created_by=row.created_by,
        indexing_status=str(row.indexing_status),
        enabled=row.enabled,
        archived=row.archived,
        is_paused=row.is_paused,
        word_count=row.word_count,
        tokens=row.tokens,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class SQLAlchemyInnerKnowledgeQueryRepository:
    """SQLAlchemy implementation of ``InnerKnowledgeQueryRepository``."""

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def batch_get_datasets(
        self,
        *,
        ids: Sequence[str] = (),
        pipeline_ids: Sequence[str] = (),
    ) -> tuple[InnerDatasetRecord, ...]:
        """Fetch datasets matching ``ids`` and/or ``pipeline_ids``."""
        conditions: list[ColumnElement[bool]] = []
        if ids:
            conditions.append(chunked_in(Dataset.id, ids))
        if pipeline_ids:
            conditions.append(chunked_in(Dataset.pipeline_id, pipeline_ids))
        if not conditions:
            return ()

        with self._session_factory() as session:
            rows = session.scalars(select(Dataset).where(or_(*conditions))).all()
            return tuple(_to_dataset_record(row) for row in rows)

    def get_dataset(self, dataset_id: str) -> InnerDatasetRecord | None:
        """Fetch one dataset by primary key."""
        with self._session_factory() as session:
            row = session.get(Dataset, dataset_id)
            return None if row is None else _to_dataset_record(row)

    def batch_get_pipelines(self, ids: Sequence[str]) -> tuple[InnerPipelineRecord, ...]:
        """Fetch pipelines matching ``ids``."""
        with self._session_factory() as session:
            rows = session.scalars(select(Pipeline).where(chunked_in(Pipeline.id, ids))).all()
            return tuple(_to_pipeline_record(row) for row in rows)

    def get_document(self, document_id: str) -> InnerDocumentRecord | None:
        """Fetch one document by primary key."""
        with self._session_factory() as session:
            row = session.get(Document, document_id)
            return None if row is None else _to_document_record(row)
