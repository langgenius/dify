"""Check destination routing with SQLite and local Qdrant."""

import json
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from sqlalchemy import event
from sqlalchemy.orm import Session, UOWTransaction, sessionmaker

from core.rag.datasource.vdb.vector_factory import AbstractVectorFactory, Vector
from core.rag.datasource.vdb.vector_type import VectorType
from models.dataset import Dataset, DatasetCollectionBinding
from models.enums import CollectionBindingType
from services.knowledge.dataset_access import DatasetNotFoundError
from services.knowledge.entities.resource_scope import DatasetRef
from services.knowledge.indexing.adapters import vector_migration


@pytest.mark.parametrize("target", [VectorType.MILVUS, VectorType.CHROMA])
def test_collection_name_preserves_backend_casing(sqlite_session: Session, target: VectorType) -> None:
    """Check backend naming independently of optional provider installations."""
    dataset = Dataset(id="ABC-123", tenant_id="tenant", name="docs", provider="vendor", created_by="owner")
    generated = Dataset.gen_collection_name_by_id(dataset.id)
    expected = generated.lower() if target == VectorType.CHROMA else generated
    assert vector_migration._collection_name(dataset, target, sqlite_session) == expected


@pytest.mark.parametrize("bound", [False, True])
def test_prepare_uses_resolved_destination_without_a_session(
    sqlite_session_factory: sessionmaker[Session], config_overrides: Callable[..., None], tmp_path: Path, bound: bool
) -> None:
    """Initialize a real local Qdrant index without flushing or publishing its route."""
    pytest.importorskip("dify_vdb_qdrant.qdrant_vector")
    config_overrides(VECTOR_STORE=None, QDRANT_URL=f"path:{tmp_path / 'qdrant'}")
    with sqlite_session_factory.begin() as session:
        dataset = Dataset(id="ABC-123", tenant_id="tenant", name="docs", provider="vendor", created_by="owner")
        if bound:
            binding = DatasetCollectionBinding(
                provider_name="test", model_name="model", type=CollectionBindingType.DATASET, collection_name="Custom"
            )
            session.add(binding)
            dataset.collection_binding_id = binding.id
        session.add(dataset)

    @event.listens_for(sqlite_session_factory, "before_flush")
    def reject_flush(_session: Session, _context: UOWTransaction, _instances: Sequence[Dataset] | None) -> None:
        pytest.fail("Preparing an index must not flush the destination route")

    expected = "Custom" if bound else Dataset.gen_collection_name_by_id(dataset.id)
    route = AbstractVectorFactory.gen_index_struct_dict(VectorType.QDRANT, expected)
    index = vector_migration.prepare_index(
        DatasetRef("tenant", dataset.id), session_factory=sqlite_session_factory, target=VectorType.QDRANT
    )
    assert index.collection_name == expected
    assert json.loads(index.index_struct) == route
    assert isinstance(index.vector, Vector)
    assert index.vector._vector_processor.get_type() == VectorType.QDRANT
    assert index.vector._vector_processor.collection_name == expected
    assert index.vector._session is None
    with sqlite_session_factory() as session:
        stored = session.get_one(Dataset, dataset.id)
        assert stored.index_struct is None
        assert stored.collection_binding_id == dataset.collection_binding_id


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
