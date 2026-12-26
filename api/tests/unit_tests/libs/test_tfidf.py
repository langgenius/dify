import math

import pytest

from libs.tfidf import tfidf_cosine_scores


def test_idf_counts_each_document_once_and_uses_the_full_corpus_size() -> None:
    """A document without extracted terms still contributes to the corpus size."""
    documents = [["common", "common", "rare"], ["common"]]
    scores = tfidf_cosine_scores(["common"], documents, corpus_size=3)

    common = 1 + math.log(4 / 3)
    rare = 1 + math.log(4 / 2)
    assert scores == pytest.approx([2 * common / math.hypot(2 * common, rare), 1.0])


def test_query_term_frequency_and_document_order_are_preserved() -> None:
    """Query-only terms carry zero weight and do not lengthen the query vector."""
    scores = tfidf_cosine_scores(["alpha", "alpha", "beta", "missing"], [{"beta"}, {"alpha"}], corpus_size=2)

    assert scores == pytest.approx([1 / math.sqrt(5), 2 / math.sqrt(5)])


def test_empty_and_disjoint_vectors_score_zero() -> None:
    """Empty vectors and nonoverlapping terms keep one score per supplied document."""
    assert tfidf_cosine_scores([], [{"alpha"}], corpus_size=1) == [0.0]
    assert tfidf_cosine_scores(["missing"], [{"beta"}], corpus_size=1) == [0.0]
    assert tfidf_cosine_scores(["alpha"], [set(), {"beta"}, {"alpha"}], corpus_size=3) == [0.0, 0.0, 1.0]
    assert tfidf_cosine_scores(["alpha"], [], corpus_size=0) == []
