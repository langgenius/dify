"""Tenant, dataset and document scope must survive asynchronous hit recording."""

import pytest
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import Dataset, DocumentSegment
from repositories.knowledge.retrieval.retrieval_source_repository import SQLAlchemyRetrievalRepository
from services.errors.knowledge_retrieval import KnowledgeRetrievalUnavailableError
from services.knowledge.entities.resource_scope import DatasetRef


def test_hit_count_requires_the_whole_owner_chain(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        segment = DocumentSegment(
            tenant_id="ws",
            dataset_id="ds",
            document_id="doc",
            position=1,
            content="abc",
            word_count=1,
            tokens=1,
            created_by="user",
        )
        session.add(segment)
        session.flush()
        segment_id = segment.id
    repo = SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
    scope = DatasetRef("ws", "ds")
    repo.increment_segment_hit_counts(
        [
            DatasetRef("other", "ds").document("doc").segment(segment_id),
            DatasetRef("ws", "other").document("doc").segment(segment_id),
            scope.document("other").segment(segment_id),
        ]
    )
    with sqlite_session_factory() as session:
        assert session.get_one(DocumentSegment, segment_id).hit_count == 0
    ref = scope.document("doc").segment(segment_id)
    repo.increment_segment_hit_counts([ref, ref])
    with sqlite_session_factory() as session:
        assert session.get_one(DocumentSegment, segment_id).hit_count == 1


def test_search_rechecks_the_original_embedding_target(sqlite_session_factory: sessionmaker[Session]) -> None:
    """Allow unrelated changes but discard provider results from a replaced embedding model."""
    store = SQLAlchemyRetrievalRepository(session_factory=sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        session.add(
            Dataset(
                id="ds",
                tenant_id="ws",
                name="Search",
                created_by="owner",
                indexing_technique="high_quality",
                embedding_model_provider="provider",
                embedding_model="first",
            )
        )
    target = store.search_dataset("ds")
    assert target is not None
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, "ds").name = "Renamed"
    store.verify_target(target)
    with sqlite_session_factory.begin() as session:
        session.get_one(Dataset, "ds").embedding_model = "second"
    with pytest.raises(KnowledgeRetrievalUnavailableError):
        store.verify_target(target)
