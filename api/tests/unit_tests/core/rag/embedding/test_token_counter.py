import json
from functools import partial
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from core.rag.embedding.token_counter import calculate_segment_token_counts
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.rag.models.document import Document
from graphon.model_runtime.entities.model_entities import ModelPropertyKey, ModelType
from models.dataset import Dataset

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

    def get_model_schema(self) -> SimpleNamespace:
        return SimpleNamespace(model_properties={ModelPropertyKey.MAX_CHUNKS: 10})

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

    with patch("core.rag.embedding.token_counter.ModelManager.for_tenant", partial(_OfflineModelManager, models)):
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

    with patch("core.rag.embedding.token_counter.ModelManager.for_tenant") as model_manager_factory:
        result = calculate_segment_token_counts(dataset=dataset, documents=documents)

    assert result == [0, 0]
    model_manager_factory.assert_not_called()


def test_empty_documents_return_without_loading_model() -> None:
    dataset = Dataset(
        indexing_technique=IndexTechniqueType.HIGH_QUALITY,
    )

    with patch("core.rag.embedding.token_counter.ModelManager.for_tenant") as model_manager_factory:
        result = calculate_segment_token_counts(dataset=dataset, documents=[])

    assert result == []
    model_manager_factory.assert_not_called()


@pytest.mark.parametrize("max_chunks", [2, 1, 0, -1, None])
def test_high_quality_respects_model_batch_limit(max_chunks: int | None) -> None:
    dataset = Dataset(tenant_id="tenant-1", indexing_technique=IndexTechniqueType.HIGH_QUALITY)
    documents = [Document(page_content=str(i), metadata={}) for i in range(5)]
    limit = max_chunks if max_chunks and max_chunks > 0 else 1

    with patch("core.rag.embedding.token_counter.ModelManager.for_tenant") as factory:
        model = factory.return_value.get_model_instance.return_value
        properties: dict[ModelPropertyKey, int] = {}
        if max_chunks is not None:
            properties[ModelPropertyKey.MAX_CHUNKS] = max_chunks
        model.get_model_schema.return_value.model_properties = properties
        model.get_text_embedding_num_tokens.side_effect = lambda texts: [int(text) + 10 for text in texts]

        assert calculate_segment_token_counts(dataset, documents) == [10, 11, 12, 13, 14]

    batches = [call.args[0] for call in model.get_text_embedding_num_tokens.call_args_list]
    assert all(len(batch) <= limit for batch in batches)
    assert [text for batch in batches for text in batch] == [str(i) for i in range(5)]


def test_high_quality_bounds_encoded_payload_without_changing_text() -> None:
    dataset = Dataset(tenant_id="tenant-1", indexing_technique=IndexTechniqueType.HIGH_QUALITY)
    texts = ['漢\\"\n' * 60000, "another" * 60000, "last"]
    documents = [Document(page_content=text, metadata={}) for text in texts]

    with patch("core.rag.embedding.token_counter.ModelManager.for_tenant") as factory:
        model = factory.return_value.get_model_instance.return_value
        model.get_model_schema.return_value.model_properties = {ModelPropertyKey.MAX_CHUNKS: 100}
        model.get_text_embedding_num_tokens.side_effect = lambda batch: [len(text) for text in batch]

        assert calculate_segment_token_counts(dataset, documents) == [len(text) for text in texts]

    batches = [call.args[0] for call in model.get_text_embedding_num_tokens.call_args_list]
    assert len(batches) > 1
    assert all(len(json.dumps(batch, ensure_ascii=True).encode("utf-8")) <= 1024 * 1024 for batch in batches)
    assert [text for batch in batches for text in batch] == texts


def test_high_quality_rejects_oversized_segment_before_calling_tokenizer() -> None:
    dataset = Dataset(tenant_id="tenant-1", indexing_technique=IndexTechniqueType.HIGH_QUALITY)
    documents = [Document(page_content="first", metadata={}), Document(page_content="x" * (1024 * 1024), metadata={})]

    with patch("core.rag.embedding.token_counter.ModelManager.for_tenant") as factory:
        model = factory.return_value.get_model_instance.return_value
        model.get_model_schema.return_value.model_properties = {ModelPropertyKey.MAX_CHUNKS: 100}
        with pytest.raises(ValueError, match="Text.*reduce.*chunk size"):
            calculate_segment_token_counts(dataset, documents)

    model.get_text_embedding_num_tokens.assert_not_called()
