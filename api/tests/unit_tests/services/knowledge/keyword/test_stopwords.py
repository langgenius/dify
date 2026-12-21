from services.knowledge.keyword.stopwords import STOPWORDS


def test_stopwords_loaded() -> None:
    assert isinstance(STOPWORDS, frozenset)
    assert "during" in STOPWORDS
    assert "the" in STOPWORDS
