import importlib
import json
import sys
from collections.abc import Iterator
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, NamedTuple
from unittest.mock import MagicMock, patch

import pytest
from elasticsearch import NotFoundError

from core.rag.datasource.vdb.vector_integration_test_support import FakeModule
from models.dataset import Dataset

if TYPE_CHECKING:
    from dify_vdb_elasticsearch.elasticsearch_ja_vector import ElasticSearchJaVector


class JaCollection(NamedTuple):
    """Pair the real vector with the index calls recorded by the fake client."""

    vector: "ElasticSearchJaVector"
    exists: MagicMock
    create: MagicMock


def _build_fake_elasticsearch_modules() -> dict[str, FakeModule]:
    elasticsearch = FakeModule("elasticsearch")

    class ConnectionError(Exception):
        pass

    class Elasticsearch:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs
            self.ping = MagicMock(return_value=True)
            self.info = MagicMock(return_value={"version": {"number": "8.12.0"}})
            self.indices = SimpleNamespace(
                refresh=MagicMock(), delete=MagicMock(), exists=MagicMock(return_value=False), create=MagicMock()
            )

    elasticsearch.Elasticsearch = Elasticsearch
    elasticsearch.ConnectionError = ConnectionError
    elasticsearch.__dict__["NotFoundError"] = NotFoundError
    return {"elasticsearch": elasticsearch}


@pytest.fixture
def elasticsearch_ja_module(monkeypatch: pytest.MonkeyPatch) -> Iterator[ModuleType]:
    import dify_vdb_elasticsearch.elasticsearch_ja_vector as ja_module
    import dify_vdb_elasticsearch.elasticsearch_vector as base_module

    try:
        with monkeypatch.context() as module_patch:
            for name, fake_module in _build_fake_elasticsearch_modules().items():
                module_patch.setitem(sys.modules, name, fake_module)
            importlib.reload(base_module)
            yield importlib.reload(ja_module)
    finally:
        importlib.reload(base_module)
        importlib.reload(ja_module)


@pytest.fixture
def ja_collection(elasticsearch_ja_module: ModuleType) -> JaCollection:
    """Build a Japanese vector with the fixture client and a mixed-case index name."""
    config = elasticsearch_ja_module.ElasticSearchConfig(
        host="localhost", port=9200, username="elastic", password="secret"
    )
    vector = elasticsearch_ja_module.ElasticSearchJaVector(index_name="Test", config=config, attributes=[])
    indices = vector._client.indices
    return JaCollection(vector, indices.exists, indices.create)


@pytest.mark.usefixtures("setup_mock_redis")
def test_create_collection_cache_hit(elasticsearch_ja_module: ModuleType, ja_collection: JaCollection) -> None:
    elasticsearch_ja_module.redis_client.get.return_value = 1

    ja_collection.vector.create_collection([[0.1, 0.2]], [{}])

    ja_collection.exists.assert_not_called()
    ja_collection.create.assert_not_called()
    elasticsearch_ja_module.redis_client.set.assert_not_called()


@pytest.mark.usefixtures("setup_mock_redis")
def test_create_collection_creates_missing_index(
    elasticsearch_ja_module: ModuleType, ja_collection: JaCollection
) -> None:
    ja_collection.vector.create_collection([[0.1, 0.2, 0.3]], [{}])

    ja_collection.create.assert_called_once()
    kwargs = ja_collection.create.call_args.kwargs
    assert kwargs["index"] == "test"
    assert kwargs["mappings"]["properties"][elasticsearch_ja_module.Field.VECTOR]["dims"] == 3
    elasticsearch_ja_module.redis_client.set.assert_called_once_with("vector_indexing_test", 1, ex=3600)


@pytest.mark.usefixtures("setup_mock_redis")
def test_create_collection_caches_existing_index(
    elasticsearch_ja_module: ModuleType, ja_collection: JaCollection
) -> None:
    ja_collection.exists.return_value = True

    ja_collection.vector.create_collection([[0.1, 0.2]], [{}])

    ja_collection.exists.assert_called_once_with(index="test")
    ja_collection.create.assert_not_called()
    elasticsearch_ja_module.redis_client.set.assert_called_once_with("vector_indexing_test", 1, ex=3600)


def test_ja_factory_uses_existing_or_generated_collection(
    elasticsearch_ja_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = elasticsearch_ja_module.ElasticSearchJaVectorFactory()
    dataset_with_index = Dataset(
        id="dataset-1", index_struct=json.dumps({"vector_store": {"class_prefix": "EXISTING_COLLECTION"}})
    )
    dataset_without_index = Dataset(id="dataset-2")

    monkeypatch.setattr(elasticsearch_ja_module.Dataset, "gen_collection_name_by_id", lambda _id: "AUTO_COLLECTION")
    monkeypatch.setattr(
        elasticsearch_ja_module,
        "current_app",
        SimpleNamespace(
            config={
                "ELASTICSEARCH_HOST": "localhost",
                "ELASTICSEARCH_PORT": 9200,
                "ELASTICSEARCH_USERNAME": "elastic",
                "ELASTICSEARCH_PASSWORD": "secret",
            }
        ),
    )

    with patch.object(elasticsearch_ja_module, "ElasticSearchJaVector", return_value="vector") as vector_cls:
        result_1 = factory.init_vector(dataset_with_index, attributes=[], embeddings=MagicMock(), session=None)
        result_2 = factory.init_vector(dataset_without_index, attributes=[], embeddings=MagicMock(), session=None)

    assert result_1 == "vector"
    assert result_2 == "vector"
    assert vector_cls.call_args_list[0].kwargs["index_name"] == "EXISTING_COLLECTION"
    assert vector_cls.call_args_list[1].kwargs["index_name"] == "AUTO_COLLECTION"
    assert dataset_without_index.index_struct is not None
