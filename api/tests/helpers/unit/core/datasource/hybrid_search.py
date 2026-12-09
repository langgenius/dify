"""Shared provider stubs for saved Hybrid Search regression tests."""

from unittest.mock import Mock, PropertyMock, create_autospec

import pytest
from sqlalchemy.engine import Engine

from core.model_manager import ModelManager
from core.rag.datasource import retrieval_service
from core.rag.models.document import Document
from core.rag.rerank import weight_rerank

QUERY = "vacation policy"
DATASET_EMBEDDING_PROVIDER = "langgenius/openai/openai"
DATASET_EMBEDDING_MODEL = "text-embedding-3-large"
SEMANTIC_HIT = "semantic hit"
KEYWORD_HIT = "vacation policy keyword hit"


def ui_hybrid_model() -> dict[str, object]:
    return {
        "search_method": "hybrid_search",
        "top_k": 4,
        "score_threshold_enabled": False,
        "reranking_enable": False,
        "reranking_mode": "weighted_score",
        "weights": {
            "weight_type": "customized",
            "vector_setting": {"vector_weight": 0.3, "embedding_provider_name": "", "embedding_model_name": ""},
            "keyword_setting": {"keyword_weight": 0.7},
        },
    }


def stub_hybrid_providers(monkeypatch: pytest.MonkeyPatch, engine: Engine, document_id: str) -> Mock:
    """Wire retrieval to SQLite, with one scored semantic hit and one unscored full-text hit."""
    monkeypatch.setattr(type(retrieval_service.db), "engine", PropertyMock(return_value=engine))
    vector = create_autospec(retrieval_service.Vector, spec_set=True)
    vector.return_value.search_by_vector.return_value = [
        Document(
            page_content=SEMANTIC_HIT,
            vector=[1.0, 0.0, 0.0, 0.0],
            metadata={"doc_id": "semantic", "document_id": document_id, "score": 0.8},
        )
    ]
    vector.return_value.search_by_full_text.return_value = [
        Document(
            page_content=KEYWORD_HIT,
            vector=[0.0, 1.0, 0.0, 0.0],
            metadata={"doc_id": "keyword", "document_id": document_id},
        )
    ]
    monkeypatch.setattr(retrieval_service, "Vector", vector)

    model_manager = create_autospec(ModelManager, instance=True, spec_set=True)
    monkeypatch.setattr(ModelManager, "for_tenant", Mock(return_value=model_manager))
    cache = create_autospec(weight_rerank.CacheEmbedding, spec_set=True)
    cache.get_cached_query_embedding.return_value = None
    cache.return_value.embed_query.return_value = [0.0, 1.0, 0.0, 0.0]
    monkeypatch.setattr(weight_rerank, "CacheEmbedding", cache)
    return model_manager.get_model_instance
