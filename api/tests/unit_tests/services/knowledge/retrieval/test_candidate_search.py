import math

import pytest

from core.rag.models.document import Document
from services.knowledge.retrieval.candidate_search import CandidateSearch


def test_keyword_search_scores_all_candidates_before_limiting_tied_matches() -> None:
    """The first exact match wins a tie and truncated candidates keep their keyword scores."""
    documents = [
        Document(page_content=text, metadata={"doc_id": index})
        for index, text in enumerate(["planet", "orange cloud", "orange", "orange", ""])
    ]

    matches = CandidateSearch.calculate_keyword_score("orange", documents, top_k=1)

    assert len(matches) == 1
    assert matches[0] is documents[2]
    assert [doc.metadata["doc_id"] for doc in documents] == list(range(5))
    assert [doc.metadata["keywords"] for doc in documents] == [
        {"planet"},
        {"orange", "cloud"},
        {"orange"},
        {"orange"},
        set(),
    ]
    orange_idf = 1 + math.log(6 / 4)
    cloud_idf = 1 + math.log(6 / 2)
    partial_score = orange_idf / math.hypot(orange_idf, cloud_idf)
    assert [doc.metadata["score"] for doc in documents] == pytest.approx([0.0, partial_score, 1.0, 1.0, 0.0])
