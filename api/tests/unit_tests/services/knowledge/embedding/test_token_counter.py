from functools import partial
from unittest.mock import patch

import pytest

from enums.knowledge import IndexTechniqueType
from graphon.model_runtime.entities.model_entities import ModelType
from models.dataset import Dataset
from services.knowledge.embedding.token_counter import calculate_segment_token_counts
from services.knowledge.entities.document import Document

TOKENS_PER_CHARACTER = {
    ("tenant-1", "provider", "model"): 1,
    ("other-tenant", "provider", "model"): 10,
    ("tenant-1", "other-provider", "model"): 100,
    ("tenant-1", "provider", "other-model"): 1000,
}


class _OfflineEmbeddingModel:
    """Count the tokens of one request. A second request fails."""

    def __init__(self, tokens_per_character: int) -> None:
        self._tokens_per_character = tokens_per_character
        self._counted = False

    def get_text_embedding_num_tokens(self, texts: list[str]) -> list[int]:
        assert texts == ["bb", "a", "ccc"], "all documents must be counted in one request, in their order"
        assert not self._counted, "the documents must be counted only once"
        self._counted = True
        return [len(text) * self._tokens_per_character for text in texts]


class _OfflineModelManager:
    """Select the one model of the requested tenant, provider and model."""

    def __init__(self, models: dict[tuple[str, str, str], _OfflineEmbeddingModel], *, tenant_id: str) -> None:
        self._models = models
        self._tenant_id = tenant_id

    def get_model_instance(
        self, *, tenant_id: str, provider: str, model_type: ModelType, model: str
    ) -> _OfflineEmbeddingModel:
        assert tenant_id == self._tenant_id
        assert model_type == ModelType.TEXT_EMBEDDING
        return self._models[tenant_id, provider, model]


@pytest.mark.parametrize(
    ("tenant_id", "provider", "model", "expected"),
    [
        ("tenant-1", "provider", "model", [2, 1, 3]),
        ("other-tenant", "provider", "model", [20, 10, 30]),
        ("tenant-1", "other-provider", "model", [200, 100, 300]),
        ("tenant-1", "provider", "other-model", [2000, 1000, 3000]),
    ],
)
def test_high_quality_counts_each_document_once(tenant_id: str, provider: str, model: str, expected: list[int]) -> None:
    dataset = Dataset(
        tenant_id=tenant_id,
        indexing_technique=IndexTechniqueType.HIGH_QUALITY,
        embedding_model_provider=provider,
        embedding_model=model,
    )
    documents = [
        Document(page_content="bb", metadata={}),
        Document(page_content="a", metadata={}),
        Document(page_content="ccc", metadata={}),
    ]

    # Every selection returns the same model, so counting again after a second selection fails too.
    models = {selection: _OfflineEmbeddingModel(tokens) for selection, tokens in TOKENS_PER_CHARACTER.items()}

    with patch(
        "services.knowledge.embedding.token_counter.ModelManager.for_tenant", partial(_OfflineModelManager, models)
    ):
        result = calculate_segment_token_counts(dataset=dataset, documents=documents)

    assert result == expected


def test_economy_returns_zero_without_loading_model() -> None:
    dataset = Dataset(
        indexing_technique=IndexTechniqueType.ECONOMY,
    )
    documents = [
        Document(page_content="first", metadata={}),
        Document(page_content="second", metadata={}),
    ]

    with patch("services.knowledge.embedding.token_counter.ModelManager.for_tenant") as model_manager_factory:
        result = calculate_segment_token_counts(dataset=dataset, documents=documents)

    assert result == [0, 0]
    model_manager_factory.assert_not_called()


def test_empty_documents_return_without_loading_model() -> None:
    dataset = Dataset(
        indexing_technique=IndexTechniqueType.HIGH_QUALITY,
    )

    with patch("services.knowledge.embedding.token_counter.ModelManager.for_tenant") as model_manager_factory:
        result = calculate_segment_token_counts(dataset=dataset, documents=[])

    assert result == []
    model_manager_factory.assert_not_called()
