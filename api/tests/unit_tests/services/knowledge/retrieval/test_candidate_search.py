from typing import Never

import pytest
from flask import Flask

from core.rag.models.document import Document
from services.errors.knowledge_retrieval import KnowledgeRetrievalError
from services.knowledge.entities.retrieval import KnowledgeRetrievalRequest, RetrievalMode
from services.knowledge.retrieval.candidate_search import CandidateSearch
from services.knowledge.retrieval.retrieval import RetrievalDatasetSnapshot


class _Datasets:
    def retrieve(
        self, *, dataset_id: str, attachment_ids: list[str] | None = None, **_kwargs: object
    ) -> list[Document]:
        if dataset_id.startswith("empty"):
            return []
        if dataset_id == "healthy" or (dataset_id == "images" and attachment_ids):
            return [Document(page_content="match", metadata={"doc_id": "doc", "score": 0.9})]
        raise RuntimeError("provider diagnostic")


class _OfflineExternal:
    def retrieve(self, **_kwargs: object) -> Never:
        raise RuntimeError("external provider diagnostic")


class _NoReranking:
    def rerank(self, **_kwargs: object) -> Never:
        raise AssertionError("reranking is disabled")


def _search(*ids: str, filtered: bool = False, with_image: bool = False, strict: bool = True) -> list[str]:
    """Run the real request and dataset workers with deterministic local retrievers."""
    request = KnowledgeRetrievalRequest(
        tenant_id="tenant",
        user_id="user",
        user_from="account",
        app_id="app",
        dataset_ids=list(ids),
        query="question",
        attachment_ids=["image"] if with_image else None,
        retrieval_mode=RetrievalMode.MULTIPLE,
        metadata_filtering_mode="manual" if filtered else "disabled",
        top_k=4,
        fail_on_all_dataset_errors=strict,
        reranking_enable=False,
    )
    datasets = [
        RetrievalDatasetSnapshot(
            id=name,
            tenant_id=request.tenant_id,
            name=name,
            description=None,
            provider="external" if name == "external" else "dify",
            indexing_technique="high_quality",
            retrieval_model=None,
            embedding_model_provider=None,
            embedding_model=None,
        )
        for name in ids
    ]
    search = CandidateSearch(
        internal_retrieval=_Datasets(), external_retrieval=_OfflineExternal(), reranker=_NoReranking()
    )
    with Flask(__name__).app_context():
        result = search.search_multiple(
            request=request, datasets=datasets, document_filters={}, metadata_condition=None
        )
    return [doc.page_content for doc in result.candidates]


def test_all_dataset_searches_failed() -> None:
    with pytest.raises(KnowledgeRetrievalError, match="^All dataset searches failed[.]$"):
        _search("offline", "also-offline")


def test_other_callers_keep_best_effort_retrieval() -> None:
    assert _search("offline", "also-offline", strict=False) == []


def test_no_matches_and_partial_failures_are_successful() -> None:
    assert _search("empty", "empty-2") == []
    assert _search("offline", "empty") == []
    assert _search("offline", "healthy") == ["match"]
    assert _search("offline", "also-offline", filtered=True) == []


def test_search_outcome_spans_text_and_attachments() -> None:
    assert _search("offline", "images", with_image=True) == ["match"]
    # External datasets cannot search an attachment. That no-op cannot mask a failed text lookup.
    with pytest.raises(KnowledgeRetrievalError, match="^All dataset searches failed[.]$"):
        _search("external", with_image=True)
