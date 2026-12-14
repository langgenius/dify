"""Check destination routing without contacting a provider."""

import json

import pytest
from sqlalchemy.orm import Session, sessionmaker

from models.dataset import Dataset, DatasetCollectionBinding
from models.enums import CollectionBindingType
from services.knowledge.dataset_access import DatasetNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.adapters import vector_migration


@pytest.mark.parametrize(
    ("target", "bound"),
    [("milvus", False), ("chroma", False), ("qdrant", False), ("qdrant", True)],
)
def test_prepare_uses_detached_destination_and_explicit_session(
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    target: str,
    bound: bool,
) -> None:
    with sqlite_session_factory.begin() as session:
        dataset = Dataset(id="ABC-123", tenant_id="tenant", name="docs", provider="vendor", created_by="owner")
        if bound:
            binding = DatasetCollectionBinding(
                provider_name="test", model_name="model", type=CollectionBindingType.DATASET, collection_name="Custom"
            )
            session.add(binding)
            dataset.collection_binding_id = binding.id
        session.add(dataset)

    generated = Dataset.gen_collection_name_by_id(dataset.id)
    expected = "Custom" if bound else generated.lower() if target == "chroma" else generated
    route = {"type": target, "vector_store": {"class_prefix": expected}}

    def check_destination(dataset: Dataset, *, session: Session) -> None:
        assert dataset not in session
        assert dataset.index_struct_dict == route
        original = session.get(Dataset, dataset.id)
        assert original is not None
        assert original.index_struct is None

    monkeypatch.setattr(vector_migration, "Vector", check_destination)
    index = vector_migration.prepare_index(
        DatasetRef("tenant", dataset.id), session_factory=sqlite_session_factory, target=target
    )
    assert index.collection_name == expected
    assert json.loads(index.index_struct) == route
    with sqlite_session_factory() as session:
        original = session.get(Dataset, dataset.id)
        assert original is not None
        assert original.index_struct is None


def test_unsupported_destination_is_rejected(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(Dataset(id="d", tenant_id="t", name="docs", provider="vendor", created_by="owner"))
    with pytest.raises(ValueError, match="Vector store unknown is not supported"):
        vector_migration.prepare_index(DatasetRef("t", "d"), session_factory=sqlite_session_factory, target="unknown")


def test_foreign_dataset_cannot_prepare_a_destination(sqlite_session_factory: sessionmaker[Session]) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(Dataset(id="d", tenant_id="owner", name="docs", provider="vendor", created_by="owner"))
    with pytest.raises(DatasetNotFoundError):
        vector_migration.prepare_index(
            DatasetRef("other", "d"), session_factory=sqlite_session_factory, target="qdrant"
        )
