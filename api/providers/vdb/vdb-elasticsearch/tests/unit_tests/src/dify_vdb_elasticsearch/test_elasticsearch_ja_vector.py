import json

import pytest
from dify_vdb_elasticsearch.elasticsearch_ja_vector import ElasticSearchJaVector, ElasticSearchJaVectorFactory
from dify_vdb_elasticsearch.elasticsearch_vector import ElasticSearchConfig
from flask import Flask

from core.rag.datasource.vdb.vector_factory import _LazyEmbeddings
from core.rag.datasource.vdb.vector_type import VectorType
from models.dataset import Dataset
from tests.helpers.unit.elasticsearch_vector import CollectionCacheFake, InMemoryElasticsearch


@pytest.fixture
def search() -> InMemoryElasticsearch:
    """Isolate each test's Elasticsearch indices."""
    return InMemoryElasticsearch()


@pytest.fixture
def cache() -> CollectionCacheFake:
    """Start with an empty cache and a deterministic clock."""
    return CollectionCacheFake()


@pytest.fixture
def ja_vector(search: InMemoryElasticsearch, cache: CollectionCacheFake) -> ElasticSearchJaVector:
    """Build a real vector with a mixed-case name and offline dependencies."""
    config = ElasticSearchConfig(host="localhost", port=9200, username="elastic", password="secret")
    return ElasticSearchJaVector(index_name="Test", config=config, attributes=[], client_factory=search, cache=cache)


def test_create_collection_cache_hit_works_offline(
    ja_vector: ElasticSearchJaVector, search: InMemoryElasticsearch, cache: CollectionCacheFake
) -> None:
    cache.set("vector_indexing_test", 1, ex=30)
    search.available = False

    ja_vector.create_collection([[0.1, 0.2]], [{}])

    assert not search.indices
    assert cache.get("vector_indexing_test") == 1
    cache.now += 30
    assert cache.get("vector_indexing_test") is None


@pytest.mark.parametrize("existing_dimension", [None, 8], ids=["create-missing", "preserve-existing"])
def test_create_collection_caches_index_for_one_hour(
    ja_vector: ElasticSearchJaVector,
    search: InMemoryElasticsearch,
    cache: CollectionCacheFake,
    existing_dimension: int | None,
) -> None:
    if existing_dimension is not None:
        ja_vector.create_collection([[0.0] * existing_dimension])
        cache.now += 3600

    ja_vector.create_collection([[0.1, 0.2, 0.3]], [{}])

    assert search.indices["test"].dimensions == (3 if existing_dimension is None else existing_dimension)
    assert cache.get("vector_indexing_test") == 1
    cache.now += 3599
    assert cache.get("vector_indexing_test") == 1
    cache.now += 1
    assert cache.get("vector_indexing_test") is None


def test_japanese_collection_uses_kuromoji_for_indexing_and_search(
    ja_vector: ElasticSearchJaVector, search: InMemoryElasticsearch
) -> None:
    ja_vector.create_collection([[0.1, 0.2]])

    index = search.indices["test"]
    assert index.content.type == "text"
    assert index.content.analyzer == index.content.search_analyzer == "ja_analyzer"
    analyzer = index.analyzers["ja_analyzer"]
    assert analyzer.type == "custom"
    assert analyzer.char_filter == ["icu_normalizer", "kuromoji_iteration_mark"]
    assert analyzer.tokenizer == "kuromoji_tokenizer"
    assert analyzer.filter == [
        "kuromoji_baseform",
        "kuromoji_part_of_speech",
        "ja_stop",
        "kuromoji_number",
        "kuromoji_stemmer",
    ]


def test_failed_lookup_leaves_collection_uncached(
    ja_vector: ElasticSearchJaVector, search: InMemoryElasticsearch, cache: CollectionCacheFake
) -> None:
    search.available = False
    with pytest.raises(ConnectionError):
        ja_vector.create_collection([[0.1, 0.2]], [{}])

    assert cache.get("vector_indexing_test") is None
    assert not search.indices


def test_cache_expiry_is_relative_to_the_last_write(cache: CollectionCacheFake) -> None:
    cache.set("index", 1, ex=10)
    cache.now += 5
    cache.set("index", 2, ex=10)
    cache.now += 5
    assert cache.get("index") == 2
    cache.now += 5
    assert cache.get("index") is None


@pytest.mark.parametrize("existing", [True, False], ids=["existing", "generated"])
def test_ja_factory_uses_existing_or_generated_collection(search: InMemoryElasticsearch, existing: bool) -> None:
    app = Flask(__name__)
    app.config.update(ELASTICSEARCH_USERNAME="elastic", ELASTICSEARCH_PASSWORD="secret")
    factory = ElasticSearchJaVectorFactory(client_factory=search)
    dataset = Dataset(id="dataset-1")
    name = "EXISTING_COLLECTION" if existing else Dataset.gen_collection_name_by_id(dataset.id)
    expected = factory.gen_index_struct_dict(VectorType.ELASTICSEARCH_JA, name)
    if existing:
        dataset.index_struct = json.dumps(expected)

    with app.app_context():
        vector = factory.init_vector(dataset, attributes=[], embeddings=_LazyEmbeddings(dataset), session=None)

    assert vector.collection_name == name.lower()
    assert dataset.index_struct_dict == expected
