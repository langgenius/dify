"""Short SQL phases for unused dataset discovery and document disablement."""

import datetime
from collections.abc import Iterator

from sqlalchemy import Select, and_, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import (
    Dataset,
    DatasetAutoDisableLog,
    DatasetQuery,
    Document,
)
from models.enums import IndexingStatus
from repositories.knowledge.datasets.dataset_read_repository import get_dataset_doc_form
from repositories.knowledge.keyword_table_repository import KeywordTableWriter
from services.knowledge.indexing.contracts import IndexDataset, UnusedDatasetCandidate

_PAGE_SIZE = 50


def _candidates(clean_day: datetime.datetime) -> Select[tuple[Dataset]]:
    """Select datasets with old completed documents and no recently updated completed document."""
    scope = (
        Document.dataset_id == Dataset.id,
        Document.tenant_id == Dataset.tenant_id,
        Document.enabled.is_(True),
        Document.archived.is_(False),
    )
    completed = select(Document.id).where(*scope, Document.indexing_status == IndexingStatus.COMPLETED)
    return select(Dataset).where(
        Dataset.created_at < clean_day,
        completed.where(Document.updated_at < clean_day).exists(),
        ~completed.where(Document.updated_at > clean_day).exists(),
    )


class UnusedDatasetCleanupRepository:
    """Keep discovery and disabling in separate transactions around provider I/O."""

    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def candidates(self, cutoff: datetime.datetime) -> Iterator[UnusedDatasetCandidate]:
        """Seek past the last row read, even if disabling documents removes the entire page from the query."""
        query = _candidates(cutoff).order_by(Dataset.created_at.desc(), Dataset.id.desc()).limit(_PAGE_SIZE)
        page = query
        more = True
        while more:
            with self._sessions() as session:
                rows = session.scalars(page).all()
                more = len(rows) == _PAGE_SIZE
                if more:
                    last = rows[-1]
                    page = query.where(
                        or_(
                            Dataset.created_at < last.created_at,
                            and_(Dataset.created_at == last.created_at, Dataset.id < last.id),
                        )
                    )
                batch = [
                    UnusedDatasetCandidate(IndexDataset.model_validate(row), get_dataset_doc_form(row, session=session))
                    for row in rows
                ]
            for candidate in batch:
                with self._sessions() as session:
                    recent = session.scalar(
                        select(DatasetQuery.id)
                        .where(DatasetQuery.dataset_id == candidate.dataset.id, DatasetQuery.created_at > cutoff)
                        .limit(1)
                    )
                if recent is None:
                    yield candidate

    def disable(self, dataset: IndexDataset, *, add_logs: bool, delete_keywords: bool) -> bool:
        """Log active documents and disable the whole dataset. Return whether to delete a keyword file."""
        with self._sessions.begin() as session:
            scope = (Document.tenant_id == dataset.tenant_id, Document.dataset_id == dataset.id)
            if add_logs:
                ids = session.scalars(
                    select(Document.id).where(*scope, Document.enabled.is_(True), Document.archived.is_(False))
                )
                session.add_all(
                    DatasetAutoDisableLog(tenant_id=dataset.tenant_id, dataset_id=dataset.id, document_id=doc_id)
                    for doc_id in ids
                )
            remove_file = delete_keywords and KeywordTableWriter(session).delete_keyword_table(dataset)
            session.execute(update(Document).where(*scope).values(enabled=False))
            return remove_file
