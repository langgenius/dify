import json
from collections.abc import Iterator
from importlib.metadata import entry_points
from pathlib import Path
from uuid import uuid4

import pytest
from dify_vdb_aerospike.factory import AerospikeVectorFactory
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from core.rag.datasource.vdb.vector_backend_registry import clear_vector_factory_cache, get_vector_factory_class
from core.rag.datasource.vdb.vector_type import VectorType
from models.base import TypeBase
from models.dataset import CollectionBindingType, Dataset, DatasetCollectionBinding


@pytest.fixture
def binding_engine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Engine]:
    engine = create_engine(f"sqlite:///{tmp_path / 'bindings.db'}", poolclass=QueuePool)
    try:
        TypeBase.metadata.tables[DatasetCollectionBinding.__tablename__].create(engine)
        monkeypatch.setattr("core.db.session_factory._session_maker", sessionmaker(bind=engine))
        yield engine
    finally:
        engine.dispose()


def test_installed_entry_point():
    (entry,) = entry_points(group="dify.vector_backends", name="aerospike")
    assert entry.load() is AerospikeVectorFactory
    clear_vector_factory_cache()
    assert get_vector_factory_class(VectorType.AEROSPIKE) is AerospikeVectorFactory


def test_factory_binds_existing_collection_without_sql_or_network():
    dataset = Dataset(
        id="dataset-id", index_struct=json.dumps({"type": "aerospike", "vector_store": {"class_prefix": "existing"}})
    )
    with Session() as session:
        adapter = AerospikeVectorFactory().init_vector(dataset, [], None, session=session)
        assert adapter.collection_name == "existing"
        assert adapter.dataset_id == "dataset-id"
        assert not session.in_transaction()
        assert session.is_active


def test_factory_creates_index_struct_and_independent_scopes():
    factory = AerospikeVectorFactory()
    datasets = [Dataset(id=value) for value in ("dataset-a", "dataset-b")]
    adapters = [factory.init_vector(dataset, [], None) for dataset in datasets]
    assert adapters[0].collection_name != adapters[1].collection_name
    for dataset, adapter in zip(datasets, adapters, strict=True):
        assert json.loads(dataset.index_struct) == {
            "type": "aerospike",
            "vector_store": {"class_prefix": adapter.collection_name},
        }


def test_factory_shared_collection_keeps_dataset_isolation():
    factory = AerospikeVectorFactory()
    struct = json.dumps({"type": "aerospike", "vector_store": {"class_prefix": "shared"}})
    datasets = [Dataset(id=value, index_struct=struct) for value in ("dataset-a", "dataset-b")]
    adapters = [factory.init_vector(dataset, [], None) for dataset in datasets]
    assert adapters[0].collection_name == adapters[1].collection_name == "shared"
    assert [adapter.dataset_id for adapter in adapters] == ["dataset-a", "dataset-b"]


@pytest.mark.parametrize("use_caller_session", [True, False])
def test_factory_resolves_annotation_binding(binding_engine: Engine, use_caller_session: bool) -> None:
    factory = AerospikeVectorFactory()
    with Session(binding_engine, expire_on_commit=False) as caller_session:
        binding = DatasetCollectionBinding(
            provider_name="provider",
            model_name="model",
            type=CollectionBindingType.ANNOTATION,
            collection_name="annotation-collection",
        )
        caller_session.add(binding)
        caller_session.flush()
        dataset = Dataset(id="app-id", collection_binding_id=binding.id)
        if use_caller_session:
            adapter = factory.init_vector(dataset, [], None, session=caller_session)
            assert caller_session.in_transaction()
            with Session(binding_engine) as observer:
                assert observer.get(DatasetCollectionBinding, binding.id) is None
        else:
            caller_session.commit()
            adapter = factory.init_vector(dataset, [], None)

        assert adapter.collection_name == binding.collection_name
        assert dataset.index_struct_dict == {
            "type": "aerospike",
            "vector_store": {"class_prefix": binding.collection_name},
        }
        assert isinstance(binding_engine.pool, QueuePool)
        assert binding_engine.pool.checkedout() == int(use_caller_session)


def test_factory_releases_lookup_connection_when_binding_is_missing(binding_engine: Engine) -> None:
    dataset = Dataset(id="app-id", collection_binding_id=str(uuid4()))
    with pytest.raises(ValueError, match="Dataset Collection Bindings does not exist"):
        AerospikeVectorFactory().init_vector(dataset, [], None)

    assert dataset.index_struct is None
    assert isinstance(binding_engine.pool, QueuePool)
    assert binding_engine.pool.checkedout() == 0
