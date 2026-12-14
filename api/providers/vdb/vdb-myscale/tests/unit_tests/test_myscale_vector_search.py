from unittest.mock import MagicMock

from dify_vdb_myscale.myscale_vector import MyScaleConfig, MyScaleVector, SortOrder


def _make_vector(metric: str) -> tuple[MyScaleVector, MagicMock]:
    vec = MyScaleVector.__new__(MyScaleVector)
    vec._config = MyScaleConfig(host="localhost", port=8123, user="default", password="", database="default")
    vec._collection_name = "test_col"
    vec._metric = metric
    mock_client = MagicMock()
    vec._client = mock_client
    return vec, mock_client


def test_search_handles_missing_metadata_and_dist() -> None:
    vec, client = _make_vector("COSINE")
    client.query.return_value.named_results.return_value = [
        {"text": "doc1", "vector": [0.1, 0.2], "metadata": None, "dist": None},
    ]

    docs = vec._search("distance(vector, [0.1, 0.2])", SortOrder.ASC)
    assert len(docs) == 1
    assert docs[0].metadata == {}


def test_search_l2_distance_uses_inverse_score() -> None:
    vec, client = _make_vector("L2")
    client.query.return_value.named_results.return_value = [
        {"text": "doc1", "vector": [0.1, 0.2], "metadata": {"k": "v"}, "dist": 3.0},
    ]

    docs = vec._search("distance(vector, [0.1, 0.2])", SortOrder.ASC)
    assert len(docs) == 1
    assert docs[0].metadata["score"] == 0.25


def test_search_cosine_distance_uses_one_minus_dist() -> None:
    vec, client = _make_vector("COSINE")
    client.query.return_value.named_results.return_value = [
        {"text": "doc1", "vector": [0.1, 0.2], "metadata": {}, "dist": 0.2},
    ]

    docs = vec._search("distance(vector, [0.1, 0.2])", SortOrder.ASC)
    assert len(docs) == 1
    assert docs[0].metadata["score"] == 0.8
