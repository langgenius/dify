import copy

import pytest

from domain.model_usage.dataset_model_reference import (
    DatasetModelReference,
    DatasetModelType,
    extract_dataset_model_references,
)


def _references(
    *,
    dataset_provider: str = "vendor",
    indexing_technique: str | None = "high_quality",
    embedding_model_provider: object = "langgenius/openai/openai",
    embedding_model: object = "text-embedding-3-small",
    retrieval_model: object = None,
    summary_index_setting: object = None,
) -> tuple[DatasetModelReference, ...]:
    return extract_dataset_model_references(
        dataset_provider=dataset_provider,
        indexing_technique=indexing_technique,
        embedding_model_provider=embedding_model_provider,  # pyrefly: ignore[bad-argument-type]
        embedding_model=embedding_model,  # pyrefly: ignore[bad-argument-type]
        retrieval_model=retrieval_model,  # pyrefly: ignore[bad-argument-type]
        summary_index_setting=summary_index_setting,  # pyrefly: ignore[bad-argument-type]
    )


def _reranking_retrieval(
    *,
    enabled: object = True,
    mode: object = "reranking_model",
    provider: object = "langgenius/cohere/cohere",
    model: object = "rerank-english-v3.0",
) -> dict[str, object]:
    return {
        "search_method": "semantic_search",
        "reranking_enable": enabled,
        "reranking_mode": mode,
        "reranking_model": {
            "reranking_provider_name": provider,
            "reranking_model_name": model,
        },
    }


def _summary_index_setting(
    *,
    enabled: object = True,
    provider: object = "langgenius/openai/openai",
    model: object = "gpt-4o-mini",
) -> dict[str, object]:
    return {
        "enable": enabled,
        "model_provider_name": provider,
        "model_name": model,
        "summary_prompt": "Summarise the segment.",
    }


def test_embedding_model_is_reported() -> None:
    assert _references() == (
        DatasetModelReference(
            provider="langgenius/openai/openai",
            model="text-embedding-3-small",
            model_type=DatasetModelType.TEXT_EMBEDDING,
        ),
    )


def test_legacy_bare_provider_is_canonicalized() -> None:
    assert _references(embedding_model_provider="openai") == (
        DatasetModelReference(
            provider="langgenius/openai/openai",
            model="text-embedding-3-small",
            model_type=DatasetModelType.TEXT_EMBEDDING,
        ),
    )


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        (None, "text-embedding-3-small"),
        ("langgenius/openai/openai", None),
        ("", "text-embedding-3-small"),
        ("langgenius/openai/openai", "   "),
        (123, "text-embedding-3-small"),
    ],
)
def test_blank_embedding_selection_contributes_nothing(provider: object, model: object) -> None:
    assert _references(embedding_model_provider=provider, embedding_model=model) == ()


def test_summary_index_model_is_reported_when_enabled() -> None:
    references = _references(
        embedding_model_provider=None,
        embedding_model=None,
        summary_index_setting=_summary_index_setting(),
    )

    assert references == (
        DatasetModelReference(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            model_type=DatasetModelType.LLM,
        ),
    )


@pytest.mark.parametrize(
    "summary_index_setting",
    [
        None,
        {},
        _summary_index_setting(enabled=False),
        _summary_index_setting(enabled=0),
        _summary_index_setting(provider=""),
        _summary_index_setting(model="   "),
        {"enable": True},
        [],
        "not-an-object",
    ],
)
def test_summary_index_model_is_not_reported_when_it_does_not_run(
    summary_index_setting: object,
) -> None:
    references = _references(
        embedding_model_provider=None,
        embedding_model=None,
        summary_index_setting=summary_index_setting,
    )

    assert references == ()


@pytest.mark.parametrize("indexing_technique", [None, "economy"])
def test_summary_index_model_is_not_reported_for_keyword_indexing(
    indexing_technique: str | None,
) -> None:
    references = _references(
        indexing_technique=indexing_technique,
        embedding_model_provider=None,
        embedding_model=None,
        summary_index_setting=_summary_index_setting(),
    )

    assert references == ()


def test_references_follow_the_knowledge_base_settings_order() -> None:
    assert _references(
        retrieval_model=_reranking_retrieval(),
        summary_index_setting=_summary_index_setting(),
    ) == (
        DatasetModelReference(
            provider="langgenius/openai/openai",
            model="text-embedding-3-small",
            model_type=DatasetModelType.TEXT_EMBEDDING,
        ),
        DatasetModelReference(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            model_type=DatasetModelType.LLM,
        ),
        DatasetModelReference(
            provider="langgenius/cohere/cohere",
            model="rerank-english-v3.0",
            model_type=DatasetModelType.RERANK,
        ),
    )


def test_reranking_model_is_reported_after_the_embedding_model() -> None:
    assert _references(retrieval_model=_reranking_retrieval()) == (
        DatasetModelReference(
            provider="langgenius/openai/openai",
            model="text-embedding-3-small",
            model_type=DatasetModelType.TEXT_EMBEDDING,
        ),
        DatasetModelReference(
            provider="langgenius/cohere/cohere",
            model="rerank-english-v3.0",
            model_type=DatasetModelType.RERANK,
        ),
    )


@pytest.mark.parametrize(
    "retrieval_model",
    [
        None,
        {},
        {"reranking_enable": False, "reranking_model": {"reranking_provider_name": "p", "reranking_model_name": "m"}},
        {"reranking_enable": "true", "reranking_model": {"reranking_provider_name": "p", "reranking_model_name": "m"}},
        _reranking_retrieval(mode="weighted_score"),
        _reranking_retrieval(provider=""),
        _reranking_retrieval(model="  "),
        {"reranking_enable": True, "reranking_model": "not-an-object"},
        {"reranking_enable": True, "reranking_model": []},
        [],
        "not-an-object",
    ],
)
def test_reranking_model_is_not_reported_when_it_does_not_run(retrieval_model: object) -> None:
    references = _references(
        embedding_model_provider=None,
        embedding_model=None,
        retrieval_model=retrieval_model,
    )

    assert references == ()


def test_reranking_model_is_reported_when_the_mode_is_absent() -> None:
    retrieval_model = _reranking_retrieval()
    retrieval_model.pop("reranking_mode")

    references = _references(
        embedding_model_provider=None,
        embedding_model=None,
        retrieval_model=retrieval_model,
    )

    assert references == (
        DatasetModelReference(
            provider="langgenius/cohere/cohere",
            model="rerank-english-v3.0",
            model_type=DatasetModelType.RERANK,
        ),
    )


def test_external_dataset_reports_nothing() -> None:
    assert (
        _references(
            dataset_provider="external",
            retrieval_model=_reranking_retrieval(),
        )
        == ()
    )


def test_extraction_does_not_mutate_its_inputs() -> None:
    retrieval_model = _reranking_retrieval()
    original = copy.deepcopy(retrieval_model)

    _references(retrieval_model=retrieval_model)

    assert retrieval_model == original
