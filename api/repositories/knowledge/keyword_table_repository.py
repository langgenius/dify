"""Keyword table tenant-scoped SQL persistence."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from models.dataset import Dataset, DatasetKeywordTable, DocumentSegment
from repositories.knowledge.datasets.dataset_read_repository import (
    get_dataset_keyword_table,
    lock_dataset_row_for_child_write,
)
from services.knowledge.embedding.contracts import VectorTarget
from services.knowledge.entities.resource_scope import DatasetRef


@dataclass(frozen=True, slots=True)
class KeywordTableWriter:
    """Use the caller's transaction when an indexing task has uncommitted changes."""

    session: Session

    def get_keyword_table(self, dataset_ref: DatasetRef) -> tuple[str, str | None]:
        session = self.session
        tenant_id, dataset_id = dataset_ref
        if lock_dataset_row_for_child_write(session, tenant_id=tenant_id, dataset_id=dataset_id) is None:
            raise LookupError("Dataset no longer exists")
        row = session.execute(
            select(DatasetKeywordTable.data_source_type, DatasetKeywordTable.keyword_table)
            .where(DatasetKeywordTable.dataset_id == dataset_id)
            .with_for_update()
        ).one_or_none()
        return (
            (row.data_source_type, row.keyword_table)
            if row is not None
            else (dify_config.KEYWORD_DATA_SOURCE_TYPE, None)
        )

    def save_keyword_table(
        self,
        dataset_ref: DatasetRef,
        *,
        storage_type: str,
        data: str,
        keywords: Mapping[str, Sequence[str]],
        verify_lease: Callable[[], None] | None = None,
    ) -> None:
        persist_keyword_table(
            self.session,
            tenant_id=dataset_ref.tenant_id,
            dataset_id=dataset_ref.dataset_id,
            storage_type=storage_type,
            data=data,
            keywords=keywords,
        )
        if verify_lease is not None:
            verify_lease()

    def delete_keyword_table(self, dataset: Dataset | VectorTarget) -> bool:
        """Stage a current row deletion and return whether its file needs cleanup after caller commit.

        A missing row may be a retry after SQL committed but file deletion failed.
        The caller holds the dataset lock and can idempotently reclaim the fixed key.
        """
        row = get_dataset_keyword_table(dataset, session=self.session, current=True)
        if row is None:
            return True
        stored_externally = row.data_source_type != "database"
        self.session.delete(row)
        self.session.flush()
        return stored_externally


@dataclass(frozen=True, slots=True)
class KeywordTableRepository:
    """Own short SQL phases inside the dataset Redis lock shared by all index workers.

    A current read waits for outstanding transaction-bound writers, including on first creation.
    No connection spans extraction or file access. Writes commit before the lock is released.
    """

    sessions: sessionmaker[Session]

    def get_keyword_table(self, dataset_ref: DatasetRef) -> tuple[str, str | None]:
        """Read the locked dataset's latest postings, or fail if its owner disappeared."""
        with self.sessions() as session:
            return KeywordTableWriter(session).get_keyword_table(dataset_ref)

    def save_keyword_table(
        self,
        dataset_ref: DatasetRef,
        *,
        storage_type: str,
        data: str,
        keywords: Mapping[str, Sequence[str]],
        verify_lease: Callable[[], None] | None = None,
    ) -> None:
        """Commit postings and segment keywords together while the worker still owns the lock."""
        with self.sessions.begin() as session:
            KeywordTableWriter(session).save_keyword_table(
                dataset_ref, storage_type=storage_type, data=data, keywords=keywords, verify_lease=verify_lease
            )

    def delete_keyword_table(self, dataset: Dataset | VectorTarget) -> bool:
        """Commit the row removal in isolation before reclaiming its external payload."""
        with self.sessions.begin() as session:
            return KeywordTableWriter(session).delete_keyword_table(dataset)


def persist_keyword_table(
    session: Session,
    *,
    tenant_id: str,
    dataset_id: str,
    storage_type: str,
    data: str,
    keywords: Mapping[str, Sequence[str]],
) -> None:
    """Write a tenant-owned table and segment keywords in the caller's transaction."""
    if lock_dataset_row_for_child_write(session, tenant_id=tenant_id, dataset_id=dataset_id) is None:
        raise LookupError("Dataset no longer exists")
    row_id = session.scalar(
        select(DatasetKeywordTable.id).where(DatasetKeywordTable.dataset_id == dataset_id).with_for_update()
    )
    if row_id is None:
        session.add(
            DatasetKeywordTable(
                dataset_id=dataset_id,
                data_source_type=storage_type,
                keyword_table=data if storage_type == "database" else "",
            )
        )
    elif storage_type == "database":
        session.execute(
            update(DatasetKeywordTable)
            .where(DatasetKeywordTable.id == row_id)
            .values(keyword_table=data)
            .execution_options(synchronize_session=False)
        )
    if keywords:
        segments = session.scalars(
            select(DocumentSegment).where(
                DocumentSegment.tenant_id == tenant_id,
                DocumentSegment.dataset_id == dataset_id,
                DocumentSegment.index_node_id.in_(keywords),
            )
        )
        for segment in segments:
            assert segment.index_node_id is not None
            segment.keywords = list(keywords[segment.index_node_id])
    session.flush()


def keyword_candidate_ids(session: Session, dataset: Dataset | VectorTarget, document_ids: Sequence[str]) -> set[str]:
    node_ids = session.scalars(
        select(DocumentSegment.index_node_id).where(
            DocumentSegment.tenant_id == dataset.tenant_id,
            DocumentSegment.dataset_id == dataset.id,
            DocumentSegment.document_id.in_(document_ids),
        )
    )
    return {node_id for node_id in node_ids if node_id is not None}


def keyword_segments(
    session: Session, dataset: Dataset | VectorTarget, node_ids: Sequence[str], document_ids: Sequence[str] | None
) -> dict[str, DocumentSegment]:
    statement = select(DocumentSegment).where(
        DocumentSegment.tenant_id == dataset.tenant_id,
        DocumentSegment.dataset_id == dataset.id,
        DocumentSegment.index_node_id.in_(node_ids),
    )
    if document_ids is not None:
        statement = statement.where(DocumentSegment.document_id.in_(document_ids))
    return {row.index_node_id: row for row in session.scalars(statement) if row.index_node_id is not None}
