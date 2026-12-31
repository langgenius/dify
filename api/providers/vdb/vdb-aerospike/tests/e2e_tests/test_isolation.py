"""Dataset isolation tests (ported from the standalone behavioral suite).

Both adapters share ONE collection_name with distinct dataset ids — the real
production collision. Scenarios already asserted by
test_aerospike_vector.py::test_colliding_datasets_remain_isolated were
deduped and are not repeated here.
"""

EMB = [0.1, 0.2, 0.3, 0.4]


def _populate(a, b, make_document):
    """Identical identities and payloads in both datasets."""
    for adapter in (a, b):
        adapter.create(
            [
                make_document("shared-id", "same-text", document_id="shared-parent"),
                make_document("only-here", "same-text", document_id="shared-parent", annotation_id="same-ann"),
            ],
            [EMB, EMB],
        )


def test_metadata_delete_scoped(colliding_adapters, make_document):
    """A promoted-field metadata delete removes all matching records in the
    bound dataset and nothing in the other."""
    a, b = colliding_adapters
    _populate(a, b, make_document)
    a.delete_by_metadata_field("document_id", "shared-parent")
    assert a.get_ids_by_metadata_field("document_id", "shared-parent") == []
    assert sorted(b.get_ids_by_metadata_field("document_id", "shared-parent")) == [
        "only-here",
        "shared-id",
    ]


def test_document_filter_scoped(colliding_adapters, make_document):
    """document_ids_filter must resolve within the bound dataset even when
    the other dataset shares the same parent document_id."""
    a, b = colliding_adapters
    _populate(a, b, make_document)
    hits = a.search_by_vector(EMB, top_k=10, document_ids_filter=["shared-parent"])
    assert hits
    assert all(h.metadata["document_id"] == "shared-parent" for h in hits)
    # filtering on a parent id only b has → empty within a's scope
    b.add_texts([make_document("bx", "b-text", document_id="b-only-parent")], [EMB])
    assert a.search_by_vector(EMB, top_k=10, document_ids_filter=["b-only-parent"]) == []
