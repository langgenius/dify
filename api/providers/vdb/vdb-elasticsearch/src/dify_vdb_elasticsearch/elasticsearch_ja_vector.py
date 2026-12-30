import json
from typing import override

from flask import current_app
from sqlalchemy.orm import Session

from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.embedding.embedding_base import Embeddings
from dify_vdb_elasticsearch.elasticsearch_vector import (
    ContentMapping,
    ElasticsearchClientFactory,
    ElasticSearchConfig,
    ElasticSearchVector,
    ElasticSearchVectorFactory,
    IndexSettings,
)
from models.dataset import Dataset


class ElasticSearchJaVector(ElasticSearchVector):
    @override
    def _content_mapping(self) -> ContentMapping:
        """Apply the Japanese analyzer to both indexed text and search queries."""
        return {"type": "text", "analyzer": "ja_analyzer", "search_analyzer": "ja_analyzer"}

    @override
    def _index_settings(self) -> IndexSettings:
        """Define the Kuromoji analysis chain used by the Japanese text field."""
        return {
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
