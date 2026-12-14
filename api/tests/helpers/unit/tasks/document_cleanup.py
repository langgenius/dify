"""Observe vector cleanup at the boundary between database and index operations."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from models.dataset import Dataset, Document, DocumentSegment
from services.knowledge.indexing.adapters import cleanup

type VectorDeletions = list[tuple[str, list[str]]]


def record_vector_deletions(monkeypatch: pytest.MonkeyPatch, session: Session) -> VectorDeletions:
    """Record the vector node IDs for each dataset while the caller's patch is active."""
    bind = session.get_bind()
    deletions: VectorDeletions = []

    class RecordingVector:
        resolve_vector_type = staticmethod(cleanup.Vector.resolve_vector_type)

        def __init__(self, dataset: Dataset, *, session: Session | None, vector_type: str) -> None:
            """Accept a dataset with a pre-resolved route and no open session."""
            assert session is None
            assert vector_type == "pgvector"
            self.dataset_id = dataset.id
            self.tenant_id = dataset.tenant_id

        def delete_by_ids(self, ids: list[str]) -> None:
            """Check both rows still exist for every selected node before recording the batch."""
            stmt = (
                select(func.count())
                .select_from(DocumentSegment)
                .join(Document, Document.id == DocumentSegment.document_id)
                .where(
                    Document.tenant_id == self.tenant_id,
                    Document.dataset_id == self.dataset_id,
                    DocumentSegment.tenant_id == self.tenant_id,
                    DocumentSegment.dataset_id == self.dataset_id,
                    DocumentSegment.index_node_id.in_(ids),
                )
            )
            with Session(bind) as reader:
                assert reader.scalar(stmt) == len(ids)
            deletions.append((self.dataset_id, sorted(ids)))

    monkeypatch.setattr(cleanup, "Vector", RecordingVector)
    return deletions
