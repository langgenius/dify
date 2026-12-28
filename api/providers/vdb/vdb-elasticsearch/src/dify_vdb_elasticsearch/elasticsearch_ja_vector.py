import json
import logging
from contextlib import AbstractContextManager
from typing import Any, Protocol, override

from flask import current_app
from redis.lock import Lock
from sqlalchemy.orm import Session

from core.rag.datasource.vdb.field import Field
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.embedding.embedding_base import Embeddings
from dify_vdb_elasticsearch.elasticsearch_vector import (
    ElasticsearchClientFactory,
    ElasticSearchConfig,
    ElasticSearchVector,
    ElasticSearchVectorFactory,
)
from extensions.ext_redis import redis_client
from models.dataset import Dataset

logger = logging.getLogger(__name__)


class CollectionCache(Protocol):
    """The lock and expiring marker used while creating a Japanese index."""

    def lock(self, name: str, *, timeout: int) -> AbstractContextManager[Lock | None]: ...

    def get(self, name: str) -> bytes | str | int | None: ...

    def set(self, name: str, value: int, *, ex: int) -> bool | None: ...


class ElasticSearchJaVector(ElasticSearchVector):
    def __init__(
        self,
        index_name: str,
        config: ElasticSearchConfig,
        attributes: list,
        *,
        client_factory: ElasticsearchClientFactory | None = None,
        cache: CollectionCache = redis_client,
    ) -> None:
        """Initialize the vector and use the supplied cache for collection creation."""
        super().__init__(index_name, config, attributes, client_factory=client_factory)
        self._cache: CollectionCache = cache

    @override
    def create_collection(
        self,
        embeddings: list[list[float]],
        metadatas: list[dict[Any, Any]] | None = None,
        index_params: dict[str, Any] | None = None,
    ) -> None:
        """On a cache miss, ensure the index exists before caching its name for one hour."""
        lock_name = f"vector_indexing_lock_{self._collection_name}"
        with self._cache.lock(lock_name, timeout=20):
            collection_exist_cache_key = f"vector_indexing_{self._collection_name}"
            if self._cache.get(collection_exist_cache_key):
                logger.info("Collection %s already exists.", self._collection_name)
                return

            if not self._client.indices.exists(index=self._collection_name):
                dim = len(embeddings[0])
                settings = {
                    "analysis": {
                        "analyzer": {
                            "ja_analyzer": {
                                "type": "custom",
                                "char_filter": [
                                    "icu_normalizer",
                                    "kuromoji_iteration_mark",
                                ],
                                "tokenizer": "kuromoji_tokenizer",
                                "filter": [
                                    "kuromoji_baseform",
                                    "kuromoji_part_of_speech",
                                    "ja_stop",
                                    "kuromoji_number",
                                    "kuromoji_stemmer",
                                ],
                            }
                        }
                    }
                }
                mappings = {
                    "properties": {
                        Field.CONTENT_KEY: {
                            "type": "text",
                            "analyzer": "ja_analyzer",
                            "search_analyzer": "ja_analyzer",
                        },
                        Field.VECTOR: {  # Make sure the dimension is correct here
                            "type": "dense_vector",
                            "dims": dim,
                            "index": True,
                            "similarity": "cosine",
                        },
                        Field.METADATA_KEY: {
                            "type": "object",
                            "properties": {
                                "doc_id": {"type": "keyword"},  # Map doc_id to keyword type
                                "document_id": {
                                    "type": "keyword"
                                },  # Map document_id to keyword type; required for document-scoped retrieval
                            },
                        },
                    }
                }
                self._client.indices.create(index=self._collection_name, settings=settings, mappings=mappings)

            self._cache.set(collection_exist_cache_key, 1, ex=3600)


class ElasticSearchJaVectorFactory(ElasticSearchVectorFactory):
    def __init__(self, *, client_factory: ElasticsearchClientFactory | None = None) -> None:
        """Use the configured Elasticsearch connection unless a client factory is supplied."""
        self._client_factory: ElasticsearchClientFactory | None = client_factory

    @override
    def init_vector(
        self, dataset: Dataset, attributes: list, embeddings: Embeddings, *, session: Session | None
    ) -> ElasticSearchJaVector:
        if dataset.index_struct_dict:
            class_prefix: str = dataset.index_struct_dict["vector_store"]["class_prefix"]
            collection_name = class_prefix
        else:
            dataset_id = dataset.id
            collection_name = Dataset.gen_collection_name_by_id(dataset_id)
            dataset.index_struct = json.dumps(self.gen_index_struct_dict(VectorType.ELASTICSEARCH_JA, collection_name))

        config = current_app.config
        return ElasticSearchJaVector(
            index_name=collection_name,
            config=ElasticSearchConfig(
                host=config.get("ELASTICSEARCH_HOST", "localhost"),
                port=config.get("ELASTICSEARCH_PORT", 9200),
                username=config.get("ELASTICSEARCH_USERNAME", ""),
                password=config.get("ELASTICSEARCH_PASSWORD", ""),
            ),
            attributes=[],
            client_factory=self._client_factory,
        )
