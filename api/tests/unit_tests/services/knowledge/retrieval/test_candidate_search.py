"""Regression tests for the all-datasets-failed retrieval case (dify #47115).

When every dataset a retrieval fans out to fails, the caller must see the
failure instead of an empty result reported as success. Partial failures
keep the successful documents.
"""

import threading
from unittest.mock import MagicMock, patch

import pytest
from flask import Flask

from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.rag.models.document import Document
from services.knowledge.entities.retrieval import (
    KnowledgeRetrievalRequest,
    RetrievalMode,
)
from services.knowledge.retrieval.candidate_search import CandidateSearch
from services.knowledge.retrieval.retrieval import RetrievalDatasetSnapshot


def _snapshot(dataset_id: str) -> RetrievalDatasetSnapshot:
    return RetrievalDatasetSnapshot(
        id=dataset_id,
        tenant_id="tenant-1",
        name=dataset_id,
        description=None,
        provider="dify",
        retrieval_model=None,
        indexing_technique=IndexTechniqueType.HIGH_QUALITY,
        embedding_model_provider=None,
        embedding_model=None,
    )


def _request() -> KnowledgeRetrievalRequest:
    return KnowledgeRetrievalRequest(
        tenant_id="tenant-1",
        user_id="user-1",
        app_id="app-1",
        user_from="account",
        dataset_ids=["dataset-1", "dataset-2"],
        query="test query",
        retrieval_mode=RetrievalMode.MULTIPLE,
        top_k=4,
        score_threshold=0.0,
        reranking_enable=False,
    )


def _search() -> CandidateSearch:
    return CandidateSearch(
        internal_retrieval=MagicMock(),
        external_retrieval=MagicMock(),
        reranker=MagicMock(),
    )


def _run(search: CandidateSearch, datasets) -> list[Document]:
    flask_app = Flask(__name__)
    all_documents: list[Document] = []
    search._search_across_datasets(
        flask_app=flask_app,
        datasets=datasets,
        document_filters={},
        metadata_condition=None,
        all_documents=all_documents,
        request=_request(),
        weights=None,
        query="test query",
        attachment_id=None,
        cancel_event=threading.Event(),
    )
    return all_documents


def test_all_datasets_failing_raises_first_error() -> None:
    search = _search()
    datasets = [_snapshot("dataset-1"), _snapshot("dataset-2")]

    with patch.object(
        CandidateSearch, "_retrieve_dataset", side_effect=RuntimeError("retriever boom")
    ):
        with pytest.raises(RuntimeError, match="retriever boom"):
            _run(search, datasets)


def test_partial_failure_keeps_successful_documents() -> None:
    search = _search()
    datasets = [_snapshot("dataset-1"), _snapshot("dataset-2")]
    kept = Document(page_content="kept", metadata={"doc_id": "doc-1", "score": 0.9})

    def _one_fails_one_succeeds(*, dataset, **_kwargs):
        if dataset.id == "dataset-1":
            raise RuntimeError("retriever boom")
        return [kept]

    with patch.object(CandidateSearch, "_retrieve_dataset", side_effect=_one_fails_one_succeeds):
        assert _run(search, datasets) == [kept]


def test_all_datasets_succeeding_but_empty_returns_empty() -> None:
    search = _search()
    datasets = [_snapshot("dataset-1"), _snapshot("dataset-2")]

    with patch.object(CandidateSearch, "_retrieve_dataset", return_value=[]):
        assert _run(search, datasets) == []


def test_one_failure_plus_empty_success_returns_empty() -> None:
    search = _search()
    datasets = [_snapshot("dataset-1"), _snapshot("dataset-2")]

    def _one_fails_one_empty(*, dataset, **_kwargs):
        if dataset.id == "dataset-1":
            raise RuntimeError("retriever boom")
        return []

    with patch.object(CandidateSearch, "_retrieve_dataset", side_effect=_one_fails_one_empty):
        assert _run(search, datasets) == []
