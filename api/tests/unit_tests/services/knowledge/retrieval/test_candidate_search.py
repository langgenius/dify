import threading
from collections.abc import Callable, Mapping, Sequence

import pytest
from flask import Flask

from core.rag.index_processor.constant.query_type import QueryType
from core.rag.models.document import Document
from core.rag.retrieval.retrieval_methods import RetrievalMethod
from services.knowledge.entities.external import ExternalRetrievalCandidate, ExternalRetrievalConfig
from services.knowledge.entities.metadata import MetadataFilteringCondition
from services.knowledge.entities.retrieval import KnowledgeRetrievalRequest, RetrievalMode
from services.knowledge.entities.retrieval_settings import RerankingModelDict, WeightsDict
from services.knowledge.retrieval.candidate_search import (
    CandidateReranker,
    CandidateSearch,
    DatasetDocumentFilter,
    InternalDatasetCandidateRetriever,
)
from services.knowledge.retrieval.retrieval import ExternalDatasetRetriever, RetrievalDatasetSnapshot

_TENANT_ID = "tenant-1"
_RERANKING_MODEL: RerankingModelDict = {
    "reranking_provider_name": "cohere",
    "reranking_model_name": "rerank-v3",
}


def _dataset(dataset_id: str) -> RetrievalDatasetSnapshot:
    return RetrievalDatasetSnapshot(
        id=dataset_id,
        tenant_id=_TENANT_ID,
        name=f"Dataset {dataset_id}",
        description=None,
        provider="dify",
        retrieval_model=None,
        indexing_technique="high_quality",
        embedding_model_provider="openai",
        embedding_model="text-embedding-3-small",
    )


def _candidate(
    content: str,
    *,
    doc_id: str | None = None,
    source_dataset_id: str | None = None,
    score: object = ...,
    provider: str = "dify",
) -> Document:
    metadata: dict[str, object] = {}
    if doc_id is not None:
        metadata["doc_id"] = doc_id
    if source_dataset_id is not None:
        metadata["_retrieval_source_dataset_id"] = source_dataset_id
    if score is not ...:
        metadata["score"] = score
    return Document(page_content=content, metadata=metadata, provider=provider)


class _StubInternalRetriever(InternalDatasetCandidateRetriever):
    def __init__(
        self,
        handler: Callable[[str, str, list[str] | None], list[Document]],
    ) -> None:
        self._handler = handler

    def retrieve(
        self,
        *,
        retrieval_method: RetrievalMethod,
        dataset_id: str,
        query: str,
        top_k: int,
        score_threshold: float = 0.0,
        reranking_model: RerankingModelDict | None = None,
        reranking_mode: str = "reranking_model",
        weights: WeightsDict | None = None,
        document_ids_filter: list[str] | None = None,
        allowed_document_ids_filter: Sequence[str] | None = None,
        attachment_ids: list[str] | None = None,
    ) -> list[Document]:
        del (
            retrieval_method,
            top_k,
            score_threshold,
            reranking_model,
            reranking_mode,
            weights,
            document_ids_filter,
            allowed_document_ids_filter,
        )
        return self._handler(dataset_id, query, attachment_ids)


class _UnusedExternalRetriever(ExternalDatasetRetriever):
    def retrieve(
        self,
        *,
        tenant_id: str,
        dataset_id: str,
        query: str,
        retrieval_model: ExternalRetrievalConfig | None,
        metadata_filters: MetadataFilteringCondition | None,
    ) -> list[ExternalRetrievalCandidate]:
        del tenant_id, dataset_id, query, retrieval_model, metadata_filters
        raise AssertionError("external retrieval must not run for internal datasets")


class _OrderedQueryReranker(CandidateReranker):
    """Run the image query outer thread to completion before releasing the text query thread."""

    def __init__(
        self,
        *,
        text_result: Callable[[list[Document]], tuple[list[Document], bool]],
        image_result: Callable[[list[Document]], tuple[list[Document], bool]],
    ) -> None:
        self._text_result = text_result
        self._image_result = image_result
        self._image_started = threading.Event()
        self._image_thread: threading.Thread | None = None

    def rerank(
        self,
        *,
        tenant_id: str,
        reranking_mode: str,
        reranking_model: RerankingModelDict | None,
        weights: WeightsDict | None,
        dataset_document_filters: Mapping[str, tuple[str, ...] | None],
        documents: list[Document],
        query: str,
        query_type: QueryType,
        score_threshold: float,
    ) -> tuple[list[Document], bool]:
        del tenant_id, reranking_mode, reranking_model, weights, dataset_document_filters, query, score_threshold
        if query_type == QueryType.IMAGE_QUERY:
            self._image_thread = threading.current_thread()
            self._image_started.set()
            return self._image_result(documents)
        assert self._image_started.wait(timeout=5.0)
        assert self._image_thread is not None
        self._image_thread.join(timeout=5.0)
        assert not self._image_thread.is_alive()
        return self._text_result(documents)


def _multiple_request(
    *,
    dataset_ids: list[str],
    query: str | None,
    attachment_ids: list[str] | None,
    score_threshold: float,
    top_k: int = 2,
) -> KnowledgeRetrievalRequest:
    return KnowledgeRetrievalRequest(
        tenant_id=_TENANT_ID,
        user_id="user-1",
        app_id="app-1",
        user_from="account",
        dataset_ids=dataset_ids,
        retrieval_mode=RetrievalMode.MULTIPLE,
        query=query,
        attachment_ids=attachment_ids,
        top_k=top_k,
        score_threshold=score_threshold,
        reranking_enable=True,
        reranking_mode="reranking_model",
        reranking_model=_RERANKING_MODEL,
    )


def test_search_multiple_keeps_higher_scoring_duplicate_above_threshold(app: Flask) -> None:
    """A faster below-threshold image hit must not discard a slower high-scoring text hit."""
    datasets = [_dataset("dataset-a"), _dataset("dataset-b")]

    def retrieve(dataset_id: str, query: str, attachment_ids: list[str] | None) -> list[Document]:
        if dataset_id != "dataset-a":
            return []
        if attachment_ids:
            return [_candidate("from image", doc_id="seg-1", source_dataset_id="dataset-a", score=0.35)]
        if query:
            return [
                _candidate("from text", doc_id="seg-1", source_dataset_id="dataset-a", score=0.60),
                _candidate("rival", doc_id="seg-2", source_dataset_id="dataset-a", score=0.70),
            ]
        return []

    reranker = _OrderedQueryReranker(
        # Matches non-vision RerankModelRunner returning raw vector hits immediately for IMAGE_QUERY.
        image_result=lambda docs: (docs, True),
        text_result=lambda _docs: (
            [
                _candidate("reranked text", doc_id="seg-1", source_dataset_id="dataset-a", score=0.95),
                _candidate("rival", doc_id="seg-2", source_dataset_id="dataset-a", score=0.70),
            ],
            True,
        ),
    )
    search = CandidateSearch(
        internal_retrieval=_StubInternalRetriever(retrieve),
        external_retrieval=_UnusedExternalRetriever(),
        reranker=reranker,
    )

    with app.app_context():
        result = search.search_multiple(
            request=_multiple_request(
                dataset_ids=[dataset.id for dataset in datasets],
                query="quarterly revenue",
                attachment_ids=["att-1"],
                score_threshold=0.5,
                top_k=1,
            ),
            datasets=datasets,
            document_filters={dataset.id: DatasetDocumentFilter(None, None) for dataset in datasets},
            metadata_condition=None,
        )

    assert [(doc.metadata["doc_id"], doc.metadata["score"], doc.page_content) for doc in result.candidates] == [
        ("seg-1", 0.95, "reranked text"),
        ("seg-2", 0.70, "rival"),
    ]


def test_search_multiple_keeps_higher_scoring_duplicate_without_rerank_output(app: Flask) -> None:
    """When both queries pass the score threshold, the higher-scoring duplicate still wins rank order."""
    datasets = [_dataset("dataset-a"), _dataset("dataset-b")]

    def retrieve(dataset_id: str, query: str, attachment_ids: list[str] | None) -> list[Document]:
        if dataset_id != "dataset-a":
            return []
        if attachment_ids:
            return [_candidate("from image", doc_id="seg-1", source_dataset_id="dataset-a", score=0.45)]
        if query:
            return [
                _candidate("from text", doc_id="seg-1", source_dataset_id="dataset-a", score=0.91),
                _candidate("rival", doc_id="seg-2", source_dataset_id="dataset-a", score=0.75),
            ]
        return []

    reranker = _OrderedQueryReranker(
        image_result=lambda docs: (docs, False),
        text_result=lambda docs: (docs, False),
    )
    search = CandidateSearch(
        internal_retrieval=_StubInternalRetriever(retrieve),
        external_retrieval=_UnusedExternalRetriever(),
        reranker=reranker,
    )

    with app.app_context():
        result = search.search_multiple(
            request=_multiple_request(
                dataset_ids=[dataset.id for dataset in datasets],
                query="quarterly revenue",
                attachment_ids=["att-1"],
                score_threshold=0.3,
                top_k=1,
            ),
            datasets=datasets,
            document_filters={dataset.id: DatasetDocumentFilter(None, None) for dataset in datasets},
            metadata_condition=None,
        )

    assert [(doc.metadata["doc_id"], doc.metadata["score"]) for doc in result.candidates] == [
        ("seg-1", 0.91),
        ("seg-2", 0.75),
    ]


def test_search_multiple_preserves_same_doc_id_per_source_dataset(app: Flask) -> None:
    """A shared doc_id across two datasets keeps the best score independently for each dataset."""
    datasets = [_dataset("dataset-a"), _dataset("dataset-b")]

    def retrieve(dataset_id: str, query: str, attachment_ids: list[str] | None) -> list[Document]:
        if attachment_ids:
            score = 0.40 if dataset_id == "dataset-a" else 0.62
            return [_candidate(f"img-{dataset_id}", doc_id="shared-doc", source_dataset_id=dataset_id, score=score)]
        if query:
            score = 0.85 if dataset_id == "dataset-a" else 0.55
            return [_candidate(f"txt-{dataset_id}", doc_id="shared-doc", source_dataset_id=dataset_id, score=score)]
        return []

    reranker = _OrderedQueryReranker(
        image_result=lambda docs: (docs, False),
        text_result=lambda docs: (docs, False),
    )
    search = CandidateSearch(
        internal_retrieval=_StubInternalRetriever(retrieve),
        external_retrieval=_UnusedExternalRetriever(),
        reranker=reranker,
    )

    with app.app_context():
        result = search.search_multiple(
            request=_multiple_request(
                dataset_ids=[dataset.id for dataset in datasets],
                query="shared diagram",
                attachment_ids=["att-1"],
                score_threshold=0.0,
                top_k=4,
            ),
            datasets=datasets,
            document_filters={dataset.id: DatasetDocumentFilter(None, None) for dataset in datasets},
            metadata_condition=None,
        )

    assert [
        (doc.metadata["_retrieval_source_dataset_id"], doc.metadata["doc_id"], doc.metadata["score"])
        for doc in result.candidates
    ] == [
        ("dataset-a", "shared-doc", 0.85),
        ("dataset-b", "shared-doc", 0.62),
    ]


@pytest.mark.parametrize(
    ("first_score", "second_score", "expected_content"),
    [
        pytest.param(0.35, 0.95, "second", id="higher-positive-replaces-lower"),
        pytest.param(0.95, 0.35, "first", id="lower-positive-does-not-replace-higher"),
        pytest.param(-0.5, -0.1, "second", id="higher-negative-replaces-lower-negative"),
        pytest.param(-0.1, -0.5, "first", id="lower-negative-does-not-replace-higher-negative"),
        pytest.param(..., 0.0, "second", id="zero-score-replaces-missing-score"),
        pytest.param(..., -0.2, "second", id="negative-score-replaces-missing-score"),
        pytest.param(None, 0.4, "second", id="finite-score-replaces-none"),
        pytest.param(float("nan"), 0.4, "second", id="finite-score-replaces-nan"),
        pytest.param(float("inf"), 0.4, "second", id="finite-score-replaces-inf"),
        pytest.param(True, 0.4, "second", id="finite-score-replaces-bool"),
        pytest.param("0.9", 0.4, "second", id="finite-score-replaces-string"),
        pytest.param(0.4, ..., "first", id="missing-score-does-not-replace-scored"),
        pytest.param(0.4, None, "first", id="none-does-not-replace-scored"),
        pytest.param(0.4, float("nan"), "first", id="nan-does-not-replace-scored"),
        pytest.param(0.4, float("inf"), "first", id="inf-does-not-replace-scored"),
        pytest.param(0.4, True, "first", id="bool-does-not-replace-scored"),
        pytest.param(0.4, "0.9", "first", id="string-does-not-replace-scored"),
        pytest.param(0.8, 0.8, "first", id="tie-keeps-first-candidate"),
        pytest.param(..., ..., "first", id="both-unscored-keeps-first-candidate"),
    ],
)
def test_deduplicate_candidates_selects_highest_finite_score(
    first_score: object,
    second_score: object,
    expected_content: str,
) -> None:
    first = _candidate("first", doc_id="seg-1", source_dataset_id="dataset-a", score=first_score)
    second = _candidate("second", doc_id="seg-1", source_dataset_id="dataset-a", score=second_score)

    deduplicated = CandidateSearch._deduplicate_candidates([first, second])

    assert [doc.page_content for doc in deduplicated] == [expected_content]


def test_deduplicate_candidates_keeps_external_and_omits_internal_without_doc_id() -> None:
    external_a = _candidate("external-a", score=0.4, provider="external")
    external_b = _candidate("external-b", score=0.9, provider="external")
    missing_id = _candidate("no-id", doc_id=None, source_dataset_id="dataset-a", score=0.99)
    internal_low = _candidate("internal-low", doc_id="seg-1", source_dataset_id="dataset-a", score=0.2)
    internal_high = _candidate("internal-high", doc_id="seg-1", source_dataset_id="dataset-a", score=0.8)
    other_dataset = _candidate("other-dataset", doc_id="seg-1", source_dataset_id="dataset-b", score=0.3)

    deduplicated = CandidateSearch._deduplicate_candidates(
        [external_a, missing_id, internal_low, external_b, other_dataset, internal_high]
    )

    assert [doc.page_content for doc in deduplicated] == [
        "external-a",
        "internal-high",
        "external-b",
        "other-dataset",
    ]
