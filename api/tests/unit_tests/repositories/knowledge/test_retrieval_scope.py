import pytest
from sqlalchemy.orm import Session, sessionmaker

from repositories.knowledge.retrieval_repository import KnowledgeRetrievalRepository
from services.errors.knowledge_retrieval import (
    InnerKnowledgeRetrieveAppNotFoundError,
    InnerKnowledgeRetrieveAppTenantMismatchError,
    InnerKnowledgeRetrieveDatasetNotFoundError,
    InnerKnowledgeRetrieveDatasetTenantMismatchError,
)
from tests.helpers.unit.model_factories import make_app, make_dataset


@pytest.fixture
def records(sqlite_session_factory: sessionmaker[Session]) -> KnowledgeRetrievalRepository:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_app(app_id="app", tenant_id="workspace"),
                make_app(app_id="another-app", tenant_id="another-workspace"),
                make_dataset(dataset_id="knowledge", tenant_id="workspace"),
                make_dataset(dataset_id="another-knowledge", tenant_id="another-workspace"),
            ]
        )
    return KnowledgeRetrievalRepository(sqlite_session_factory)


def test_retrieval_scope_accepts_selected_datasets_in_the_app_workspace(records: KnowledgeRetrievalRepository) -> None:
    records.validate_scope(tenant_id="workspace", app_id="app", dataset_ids=["knowledge", "knowledge"])
    records.validate_scope(tenant_id="workspace", app_id="app", dataset_ids=[])


@pytest.mark.parametrize(
    ("app_id", "datasets", "expected"),
    [
        ("missing-app", ["knowledge"], InnerKnowledgeRetrieveAppNotFoundError),
        ("another-app", ["knowledge"], InnerKnowledgeRetrieveAppTenantMismatchError),
        ("app", ["knowledge", "missing-dataset"], InnerKnowledgeRetrieveDatasetNotFoundError),
        ("app", ["knowledge", "another-knowledge"], InnerKnowledgeRetrieveDatasetTenantMismatchError),
    ],
)
def test_retrieval_scope_rejects_unknown_or_foreign_owners(
    records: KnowledgeRetrievalRepository, app_id: str, datasets: list[str], expected: type[Exception]
) -> None:
    with pytest.raises(expected):
        records.validate_scope(tenant_id="workspace", app_id=app_id, dataset_ids=datasets)
