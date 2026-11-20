import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import override

import pytest
from dify_vdb_aerospike.aerospike_vector import AerospikeVector

from core.rag.models.document import Document


def document(doc_id, content="text", **metadata):
    return Document(page_content=content, metadata={"doc_id": doc_id, **metadata})


def test_ingestion_replacement_and_lifecycle(adapter_factory):
    adapter = adapter_factory()
    assert not adapter.text_exists("a")
    assert adapter.create([document("a", document_id="old", annotation_id="obsolete")], [[1.0, 0.0]]) == ["a"]
    assert adapter.text_exists("a")
    assert adapter.add_texts([document("a", "replacement", document_id="new")], [[0.0, 1.0]]) == ["a"]
    assert adapter.get_ids_by_metadata_field("document_id", "old") == []
    assert adapter.get_ids_by_metadata_field("annotation_id", "obsolete") == []
    assert adapter.get_ids_by_metadata_field("document_id", "new") == ["a"]
    assert adapter.search_by_vector([0.0, 1.0])[0].page_content == "replacement"
    adapter.delete_by_ids(["a", "missing"])
    adapter.delete_by_ids(["a"])
    adapter.delete_by_ids([])
    assert not adapter.text_exists("a")
    adapter.create([document("b", document_id="parent")], [[1.0, 0.0]])
    adapter.delete_by_metadata_field("document_id", "parent")
    assert not adapter.text_exists("b")
    adapter.delete()
    adapter.delete()


def test_replacement_removes_omitted_promoted_bin(adapter_factory):
    adapter = adapter_factory()
    adapter.create([document("id", document_id="parent")], [[1.0]])
    adapter.add_texts([document("id")], [[1.0]])
    assert adapter.get_ids_by_metadata_field("document_id", "parent") == []


def test_typed_metadata(adapter_factory):
    adapter = adapter_factory()
    adapter.create([document("a", num=1), document("b", flag=True)], [[1.0], [1.0]])
    assert adapter.get_ids_by_metadata_field("num", "1") == []
    assert adapter.get_ids_by_metadata_field("num", 1) == ["a"]
    assert adapter.get_ids_by_metadata_field("flag", 1) == []
    assert adapter.get_ids_by_metadata_field("missing", "value") == []


def test_colliding_datasets_remain_isolated(adapter_factory):
    shared_collection = f"test_{uuid.uuid4().hex}"
    a = adapter_factory(collection_name=shared_collection)
    b = adapter_factory(collection_name=shared_collection)
    for adapter in (a, b):
        adapter.create([document("same", "original", document_id="parent", annotation_id="shared")], [[1.0, 0.0]])
    a.add_texts([document("same", "changed", document_id="changed")], [[0.0, 1.0]])
    assert b.search_by_vector([1.0, 0.0])[0].page_content == "original"
    assert a.search_by_vector([1.0, 0.0], document_ids_filter=["parent"]) == []
    a.delete_by_metadata_field("document_id", "changed")
    assert not a.text_exists("same")
    assert b.get_ids_by_metadata_field("annotation_id", "shared") == ["same"]
    a.add_texts([document("same")], [[1.0, 0.0]])
    a.delete_by_ids(["same"])
    assert b.text_exists("same")
    a.delete()
    assert b.text_exists("same")


def test_dimension_mismatch_rejected_and_resets_after_delete(adapter_factory):
    adapter = adapter_factory()
    adapter.create([document("a")], [[1.0, 0.0]])
    with pytest.raises(ValueError, match="embedding dimension"):
        adapter.add_texts([document("b")], [[1.0, 0.0, 0.0]])
    assert not adapter.text_exists("b")
    with pytest.raises(ValueError, match="embedding dimension"):
        adapter.add_texts([document("a")], [[1.0, 0.0, 0.0]])
    adapter.delete()
    adapter.create([document("c")], [[1.0, 0.0, 0.0]])
    assert adapter.search_by_vector([1.0, 0.0, 0.0])[0].metadata["doc_id"] == "c"


def test_concurrent_first_writes_claim_one_dimension(adapter_factory):
    shared_collection = f"test_{uuid.uuid4().hex}"
    first = adapter_factory(collection_name=shared_collection)
    second = adapter_factory(dataset_id=first.dataset_id, collection_name=shared_collection)

    def write(target, doc_id, vector):
        try:
            return "ok", target.add_texts([document(doc_id)], [vector])
        except ValueError as exc:
            return "rejected", str(exc)

    with ThreadPoolExecutor(max_workers=2) as pool:
        two, three = list(
            pool.map(
                lambda args: write(*args),
                [(first, "two", [1.0, 0.0]), (second, "three", [1.0, 0.0, 0.0])],
            )
        )
    assert sorted((two[0], three[0])) == ["ok", "rejected"]
    assert first.text_exists("two") == (two[0] == "ok")
    assert first.text_exists("three") == (three[0] == "ok")


def test_out_of_float32_range_embedding_rejected_before_write(adapter_factory):
    adapter = adapter_factory()
    with pytest.raises(ValueError, match="float32"):
        adapter.create([document("a")], [[3.5e38]])
    assert not adapter.text_exists("a")


def test_exact_score_oracle_thresholds_and_ordering(adapter_factory):
    adapter = adapter_factory()
    ids = ["positive", "fraction", "zero", "negative"]
    adapter.create([document(value) for value in ids], [[1.0, 0.0], [3.0, 4.0], [0.0, 1.0], [-1.0, 0.0]])
    hits = adapter.search_by_vector([1.0, 0.0], top_k=50, score_threshold=-1.0)
    assert [hit.metadata["doc_id"] for hit in hits] == ids
    assert [hit.metadata["score"] for hit in hits] == pytest.approx([1.0, 0.6, 0.0, -1.0], rel=1e-6, abs=1e-9)
    assert len(adapter.search_by_vector([1.0, 0.0], score_threshold=1.0)) == 1
    assert len(adapter.search_by_vector([1.0, 0.0])) == 3
    assert len(adapter.search_by_vector([1.0, 0.0], score_threshold=None)) == 3
    for restriction in (None, []):
        assert len(adapter.search_by_vector([1.0, 0.0], document_ids_filter=restriction)) == 3


def test_filter_before_topk_and_metadata_preservation(adapter_factory):
    adapter = adapter_factory()
    adapter.create(
        [document(str(i), document_id="wrong") for i in range(5)]
        + [document("eligible", document_id="right", score="stored")],
        [[1.0, 0.0]] * 5 + [[0.6, 0.8]],
    )
    hits = adapter.search_by_vector([1.0, 0.0], top_k=1, document_ids_filter=["right", "right", "unknown"])
    assert [hit.metadata["doc_id"] for hit in hits] == ["eligible"]
    assert hits[0].metadata["score"] == pytest.approx(0.6)
    assert adapter.get_ids_by_metadata_field("score", "stored") == ["eligible"]
    assert len(adapter.search_by_vector([1.0, 0.0])) == 4


def test_multibatch_delete_and_recreate(adapter_factory):
    adapter = adapter_factory()
    docs = [document(str(i)) for i in range(501)]
    adapter.create(docs, [[1.0]] * len(docs))
    adapter.delete()
    assert all(not adapter.text_exists(str(i)) for i in range(501))
    adapter.create([document("new")], [[1.0]])
    assert adapter.text_exists("new")


def test_streamed_scoped_deletes_leave_neighbors_untouched(adapter_factory):
    a, b = adapter_factory(), adapter_factory()
    for start in range(0, 5000, 500):
        a.create(
            [document(f"doc-{i}", grp="even" if i % 2 == 0 else "odd") for i in range(start, start + 500)],
            [[1.0, 0.0]] * 500,
        )
    b.create([document(f"other-{i}") for i in range(50)], [[1.0, 0.0]] * 50)
    a.delete_by_metadata_field("grp", "even")
    assert len(a.get_ids_by_metadata_field("grp", "odd")) == 2500
    assert a.get_ids_by_metadata_field("grp", "even") == []
    a.delete()
    assert a.get_ids_by_metadata_field("grp", "odd") == []
    assert not a.text_exists("doc-1")
    assert len(b.get_ids_by_metadata_field("doc_id", "other-0")) == 1
    assert b.text_exists("other-49")


def test_unevaluable_vector_rows_are_omitted(adapter_factory):
    """Externally corrupted rows do not poison vector search.

    Provider writes always validate vector shape, so this uses the public
    write API directly to model an out-of-band malformed record. Staged
    projection omits rows whose distance expression cannot be evaluated.
    """
    adapter = adapter_factory()
    adapter.create([document("valid")], [[1.0, 0.0]])
    malformed_key = adapter._dataset.id(adapter._pk("malformed"))
    malformed_bins = {
        "page_content": "corrupt",
        "metadata": {"doc_id": "malformed"},
        "vector": "not-a-vector",
        "dataset_id": adapter._scope,
    }
    rows = list(adapter.session.replace(malformed_key).put(malformed_bins).execute())
    assert all(row.is_ok for row in rows)

    hits = adapter.search_by_vector([1.0, 0.0], top_k=10)
    assert [hit.metadata["doc_id"] for hit in hits] == ["valid"]


def test_pushdown_boundary(adapter_factory):
    adapter = adapter_factory()
    groups = [("hi", 400, [1.0, 0.0]), ("mid", 600, [0.9, 0.43588989435406733]), ("lo", 200, [0.8, 0.6])]
    docs = [document(f"{prefix}{i}", document_id="band") for prefix, count, _ in groups for i in range(count)]
    vectors = [vector for _, count, vector in groups for _ in range(count)]
    adapter.create(docs, vectors)
    for k in (999, 1000, 1001):
        hits = adapter.search_by_vector([1.0, 0.0], top_k=k)
        assert len(hits) == k
        assert sum(hit.metadata["doc_id"].startswith("hi") for hit in hits) == 400
        assert sum(hit.metadata["doc_id"].startswith("lo") for hit in hits) == max(0, k - 1000)
        scores = [hit.metadata["score"] for hit in hits]
        assert scores == sorted(scores, reverse=True)
    assert (
        len(adapter.search_by_vector([1.0, 0.0], top_k=1001, score_threshold=0.85, document_ids_filter=["band"]))
        == 1000
    )
    hits = adapter.search_by_vector([1.0, 0.0], top_k=999, score_threshold=0.85, document_ids_filter=["band"])
    assert len(hits) == 999
    assert all(hit.metadata["score"] >= 0.85 for hit in hits)


def test_streaming_top_k_above_pushdown_cap_matches_pushdown(adapter_factory):
    adapter = adapter_factory()
    vectors = [[1.0, 0.0], [0.9, 0.43588989435406733], [0.8, 0.6], [0.0, 1.0], [-1.0, 0.0]]
    adapter.create([document(f"doc-{i}") for i in range(5)], vectors)
    streamed = adapter.search_by_vector([1.0, 0.0], top_k=1001)
    pushed = adapter.search_by_vector([1.0, 0.0], top_k=5)
    assert [hit.metadata["doc_id"] for hit in streamed] == [hit.metadata["doc_id"] for hit in pushed]
    scores = [hit.metadata["score"] for hit in streamed]
    assert scores == sorted(scores, reverse=True)


def test_shared_connection_and_validation_before_writes(adapter_factory):
    a, b = adapter_factory(), adapter_factory()
    assert a.session is b.session
    docs = [document("first"), document("second")]
    with pytest.raises(ValueError, match="zero-magnitude"):
        a.add_texts(docs, [[1.0], [0.0]])
    assert not a.text_exists("first")
    assert not a.text_exists("second")
    assert a.add_texts(docs, [[1.0], [2.0]]) == ["first", "second"]


def test_concurrent_upserts_are_coherent(adapter_factory):
    adapter = adapter_factory()
    adapter.create([], [])
    payloads = [f"payload-{i}" for i in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(
            pool.map(lambda value: adapter.add_texts([document("same", value, submitted=value)], [[1.0]]), payloads)
        )
    assert results == [["same"]] * 8
    (hit,) = adapter.search_by_vector([1.0])
    assert hit.page_content in payloads
    assert hit.metadata["submitted"] == hit.page_content


def test_row_score_on_real_query_row(adapter_factory):
    """_row_score extracts the float score and returns the remaining bins
    without mutating the real record's bins."""
    import copy as _copy

    adapter = adapter_factory()
    adapter.create([document("rs1")], [[1.0, 0.0]])
    query = adapter._project_search(adapter._scoped_query(), [1.0, 0.0])
    with adapter._scoped_rows(query) as rows:
        row = next(iter(rows))
    before = _copy.deepcopy(dict(row.record.bins))
    score, bins = adapter._row_score(row)
    assert isinstance(score, float)
    assert score == pytest.approx(1.0, rel=1e-6, abs=1e-9)
    assert "score" not in bins
    assert bins["page_content"] == "text"
    assert dict(row.record.bins) == before


def test_row_score_missing_score_bin_on_real_row(adapter_factory):
    """A real row fetched without the score projection makes _row_score
    raise a RuntimeError naming the record key and the missing bin."""
    adapter = adapter_factory()
    adapter.create([document("rs2")], [[1.0, 0.0]])
    query = adapter._scoped_query()
    with adapter._scoped_rows(query) as rows:
        row = next(iter(rows))
    with pytest.raises(RuntimeError, match="score") as excinfo:
        adapter._row_score(row)
    assert str(row.record.key.value) in str(excinfo.value)


class _NoScoreProjection(AerospikeVector):
    """Real adapter whose projection omits the score bin."""

    @override
    def _project_search(self, query, query_vector):
        from dify_vdb_aerospike import filters as flt

        return query.bin(flt.CONTENT_BIN).get().bin(flt.METADATA_BIN).get()


def test_search_surfaces_missing_score_end_to_end(adapter_factory, aerospike_config):
    """Through the streaming fallback (top_k > pushdown cap), a row lacking
    the score bin surfaces as RuntimeError rather than a silent result."""
    adapter_factory()  # gate: require the disposable endpoint
    adapter = _NoScoreProjection(f"ns_{uuid.uuid4().hex}", dataset_id=f"ds_{uuid.uuid4().hex}", config=aerospike_config)
    try:
        adapter.create([document("ns1")], [[1.0, 0.0]])
        with pytest.raises(RuntimeError, match="score"):
            adapter.search_by_vector([1.0, 0.0], top_k=1001)
    finally:
        adapter.delete()


class _EnsureCounting(AerospikeVector):
    """Real adapter that counts actual _ensure_indexes runs."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.ensure_calls = 0

    @override
    def _ensure_indexes(self):
        self.ensure_calls += 1
        super()._ensure_indexes()


def test_ensure_indexes_reruns_after_close_all(adapter_factory, aerospike_config):
    """_ensure_indexes_once guards per live connection: it runs once, is a
    no-op on the second call, and re-runs after close_all discards the entry."""
    from dify_vdb_aerospike import connection

    adapter_factory()  # gate: require the disposable endpoint
    adapter = _EnsureCounting(f"ens_{uuid.uuid4().hex}", dataset_id=f"ds_{uuid.uuid4().hex}", config=aerospike_config)
    try:
        adapter._ensure_indexes_once()
        adapter._ensure_indexes_once()
        assert adapter.ensure_calls == 1
        connection.close_all()
        adapter._ensure_indexes_once()
        assert adapter.ensure_calls == 2
    finally:
        adapter.delete()
