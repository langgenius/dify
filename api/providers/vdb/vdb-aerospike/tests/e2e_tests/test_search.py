"""Vector search contract tests (ported from the standalone behavioral
suite). Scenarios covered by test_aerospike_vector.py (score oracle,
ordering, thresholds, filters, metadata preservation, pushdown boundary)
were deduped and are not repeated here.
"""

import pytest

Q = [1.0, 0.0]
APPROX = {"rel": 1e-6, "abs": 1e-9}


@pytest.fixture
def scored_dataset(adapter_factory, make_document):
    """Candidates with known cosine scores against Q=[1,0]."""
    adapter = adapter_factory()
    adapter.create(
        [
            make_document("s_pos", "p"),
            make_document("s_06", "p"),
            make_document("s_zero", "p"),
            make_document("s_neg", "p"),
        ],
        [[1.0, 0.0], [3.0, 4.0], [0.0, 1.0], [-1.0, 0.0]],
    )
    return adapter


def test_negative_threshold(scored_dataset):
    hits = scored_dataset.search_by_vector(Q, top_k=4, score_threshold=-0.5)
    assert "s_neg" not in {h.metadata["doc_id"] for h in hits}
    hits = scored_dataset.search_by_vector(Q, top_k=4, score_threshold=-1.0)
    by_id = {h.metadata["doc_id"]: h for h in hits}
    assert by_id["s_neg"].metadata["score"] == pytest.approx(-1.0, **APPROX)


def test_default_topk(adapter_factory, make_document):
    adapter = adapter_factory()
    adapter.create([make_document(f"k{i}") for i in range(6)], [[1.0, 0.0]] * 6)
    assert len(adapter.search_by_vector(Q)) == 4


def test_ties(adapter_factory, make_document):
    """Equal scores: set membership and score order hold; no prescribed
    ordering among tied elements."""
    adapter = adapter_factory()
    adapter.create([make_document(f"tie{i}") for i in range(4)], [[1.0, 0.0]] * 4)
    hits = adapter.search_by_vector([1.0, 0.0], top_k=2)
    assert len(hits) == 2
    assert {h.metadata["doc_id"] for h in hits} <= {f"tie{i}" for i in range(4)}
    assert all(h.metadata["score"] == pytest.approx(1.0, **APPROX) for h in hits)


def test_empty_dataset(adapter_factory):
    assert adapter_factory().search_by_vector(Q, top_k=4) == []
