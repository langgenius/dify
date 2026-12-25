"""Materialize dataset index updates in short transactions using existing document state."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import Dataset, Document, DocumentSegment
from models.enums import IndexingStatus
from repositories.knowledge.datasets.dataset_read_repository import get_dataset_doc_form
from repositories.knowledge.documents.document_repository import lock_index_target
from repositories.knowledge.segments.segment_query_repository import index_chunks
from services.knowledge.datasets.contracts import DatasetIndexAction
from services.knowledge.entities.document import Document as Chunk
from services.knowledge.entities.resource_scope import DatasetRef, DocumentRef
from services.knowledge.indexing.contracts import IndexDataset


class DatasetIndexRepository:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self._sessions = sessions

    def target(self, dataset_id: str) -> tuple[IndexDataset, str | None] | None:
        """Read the target for processor selection without changing any document status."""
        with self._sessions() as session:
            dataset = session.get(Dataset, dataset_id)
            if dataset is None:
                return None
            return IndexDataset.model_validate(dataset), get_dataset_doc_form(dataset, session=session)

    def start_documents(self, ref: DatasetRef, *, action: str) -> tuple[str, ...] | None:
        """Claim completed documents under row locks. Only ADD can coexist with other active documents.

        Every action that can delete a collection must wait for its writers before claiming any rows.
        """
        with self._sessions.begin() as session:
            scope = (Document.tenant_id == ref.tenant_id, Document.dataset_id == ref.dataset_id)
            rows = session.execute(
                select(Document.id, Document.indexing_status)
                .where(
                    *scope,
                    Document.indexing_status.in_((IndexingStatus.COMPLETED, IndexingStatus.INDEXING)),
                    Document.enabled.is_(True),
                    Document.archived.is_(False),
                )
                .with_for_update()
            ).all()
            ids = tuple(doc_id for doc_id, status in rows if status == IndexingStatus.COMPLETED)
            if action != DatasetIndexAction.ADD and len(ids) != len(rows):
                return None
            if action == DatasetIndexAction.REMOVE:
                return ()
            if ids:
                session.execute(
                    update(Document).where(*scope, Document.id.in_(ids)).values(indexing_status=IndexingStatus.INDEXING)
                )
            return ids

    def fail_batch(self, ref: DatasetRef, document_ids: tuple[str, ...], *, error: str) -> None:
        """Make this failed claim retryable without overwriting documents that have already changed state."""
        with self._sessions.begin() as session:
            session.execute(
                update(Document)
                .where(
                    Document.tenant_id == ref.tenant_id,
                    Document.dataset_id == ref.dataset_id,
                    Document.id.in_(document_ids),
                    Document.indexing_status == IndexingStatus.INDEXING,
                )
                .values(indexing_status=IndexingStatus.ERROR, error=error)
            )

    def chunks(
        self, ref: DocumentRef, *, include_children: bool, multimodal: bool
    ) -> tuple[list[Chunk], dict[str, str]]:
        """Read enabled segments in position order and materialize update-only children and attachments."""
        with self._sessions() as session:
            owner = session.get(Document, ref.document_id)
            if owner is None or owner.tenant_id != ref.dataset.tenant_id or owner.dataset_id != ref.dataset.dataset_id:
                return [], {}
            rows = session.scalars(
                select(DocumentSegment)
                .where(
                    DocumentSegment.tenant_id == ref.dataset.tenant_id,
                    DocumentSegment.dataset_id == ref.dataset.dataset_id,
                    DocumentSegment.document_id == ref.document_id,
                    DocumentSegment.enabled.is_(True),
                )
                .order_by(DocumentSegment.position)
            ).all()
            keys: dict[str, str] = {}
            chunks = index_chunks(
                session, ref, owner, rows, attachments=multimodal, upload_keys=keys, include_children=include_children
            )
            return chunks, keys

    def finish_document(self, ref: DocumentRef, *, error: str | None, initial_index_struct: str | None) -> None:
        """Record one outcome independently, keeping the existing error text on success."""
        with self._sessions.begin() as session:
            if initial_index_struct:
                lock_index_target(session, ref, initial_index_struct)
            statement = update(Document).where(
                Document.tenant_id == ref.dataset.tenant_id,
                Document.dataset_id == ref.dataset.dataset_id,
                Document.id == ref.document_id,
            )
            if error is None:
                session.execute(statement.values(indexing_status=IndexingStatus.COMPLETED))
            else:
                session.execute(statement.values(indexing_status=IndexingStatus.ERROR, error=error))
