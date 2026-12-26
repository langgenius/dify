"""Ingestion contract tests (ported from the standalone behavioral suite).

Scenarios already asserted by test_aerospike_vector.py or the offline unit
tests were deduped and are not repeated here.
"""

import datetime

import pytest

EMB = [0.1, 0.2, 0.3, 0.4]


def test_create_returns_ids(adapter_factory, make_document):
    adapter = adapter_factory()
    docs = [make_document(f"c{i}") for i in range(3)]
    assert sorted(adapter.create(docs, [EMB] * 3)) == [f"c{i}" for i in range(3)]


def test_add_texts_returns_ids(adapter_factory, make_document):
    adapter = adapter_factory()
    docs = [make_document(f"a{i}") for i in range(5)]
    assert sorted(adapter.add_texts(docs, [EMB] * 5)) == [f"a{i}" for i in range(5)]


def test_identical_replay(adapter_factory, make_document):
    adapter = adapter_factory()
    adapter.create([make_document("r1", document_id="p1")], [EMB])
    ids = adapter.add_texts([make_document("r1", document_id="p1")], [EMB])
    assert ids == ["r1"]
    # replayed id still resolves to exactly one record
    assert adapter.text_exists("r1")


def test_pairing_fixture(adapter_factory, make_document):
    """Decisive A/vA B/vB C/vC pairing: B already present, a single call
    upserts all three; ranking must still identify each content↔vector pair."""
    adapter = adapter_factory()
    va, vb, vc = [1.0, 0.0], [0.0, 1.0], [-1.0, 0.0]
    adapter.create([make_document("B", "content-B")], [vb])
    ids = adapter.add_texts(
        [
            make_document("A", "content-A"),
            make_document("B", "content-B2"),
            make_document("C", "content-C"),
        ],
        [va, vb, vc],
    )
    assert sorted(ids) == ["A", "B", "C"]
    hits = adapter.search_by_vector(vb, top_k=1)
    assert hits[0].metadata["doc_id"] == "B"
    assert hits[0].page_content == "content-B2"  # replaced, not skipped


def test_returned_ids_semantics(adapter_factory, make_document):
    """Returned ids cover replays and replacements, not only new inserts."""
    adapter = adapter_factory()
    adapter.create([make_document("k1")], [EMB])
    assert adapter.add_texts([make_document("k1")], [EMB]) == ["k1"]
    assert adapter.add_texts([make_document("k1", "changed")], [EMB]) == ["k1"]


def test_no_input_mutation(adapter_factory, make_document):
    adapter = adapter_factory()
    docs = [make_document("m1", keep="v")]
    embs = [list(EMB)]
    doc_snapshot = docs[0].model_dump()
    emb_snapshot = list(embs[0])
    adapter.add_texts(docs, embs)
    assert docs[0].model_dump() == doc_snapshot
    assert embs[0] == emb_snapshot
    assert "score" not in docs[0].metadata


def test_duplicate_ids_last_wins(adapter_factory, make_document):
    """Resolved contract: conflicting repeated doc_ids in one call —
    last-one-wins."""
    adapter = adapter_factory()
    ids = adapter.add_texts(
        [make_document("dup", "first"), make_document("dup", "second")],
        [EMB, EMB],
    )
    assert ids == ["dup"]  # returned ids are the records actually written
    hits = adapter.search_by_vector(EMB, top_k=1)
    assert hits[0].page_content == "second"


def test_missing_document_id(adapter_factory, make_document):
    """Resolved contract: absent document_id is allowed; the record simply
    never matches document filters."""
    adapter = adapter_factory()
    adapter.add_texts([make_document("nop")], [EMB])
    assert adapter.text_exists("nop")
    assert adapter.get_ids_by_metadata_field("document_id", "anything") == []


def test_metadata_type_rejection(adapter_factory, make_document):
    adapter = adapter_factory()
    doc = make_document("mt1", when=datetime.datetime.now())
    with pytest.raises(TypeError):
        adapter.add_texts([doc], [EMB])
    assert not adapter.text_exists("mt1")
