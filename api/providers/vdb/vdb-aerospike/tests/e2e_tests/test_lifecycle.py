"""Existence, metadata-field, and lifecycle tests (ported from the
standalone behavioral suite). Scenarios already covered by
test_aerospike_vector.py or the offline unit tests were deduped.
"""

import os
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from typing import override

import pytest
from dify_vdb_aerospike import aerospike_vector, load_config
from dify_vdb_aerospike.aerospike_vector import DELETE_CHUNK, AerospikeVector

CONCURRENCY_WORKERS = 8
CONCURRENCY_TIMEOUT_S = 60.0

EMB = [0.1, 0.2, 0.3, 0.4]
EMB2 = [0.1, 0.2]


def test_metadata_absent_field(adapter_factory, make_document):
    adapter = adapter_factory()
    adapter.create([make_document("n1")], [EMB])
    assert adapter.get_ids_by_metadata_field("no_such_key", "v") == []
    adapter.delete_by_metadata_field("no_such_key", "v")  # no-op, no error
    # doc_id is a real metadata-map key: typed lookup must resolve it
    assert adapter.get_ids_by_metadata_field("doc_id", "n1") == ["n1"]


def test_concurrent_setup(adapter_factory):
    """Concurrent first-time index setup across adapters must not error."""
    adapters = [adapter_factory() for _ in range(CONCURRENCY_WORKERS)]
    errors: list = []
    barrier = threading.Barrier(CONCURRENCY_WORKERS)

    def setup(a):
        barrier.wait(timeout=CONCURRENCY_TIMEOUT_S)
        try:
            a.create([], [])
        except Exception as exc:
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=CONCURRENCY_WORKERS) as pool:
        list(pool.map(setup, adapters))
    assert errors == []


def _drop_index(session, dataset, name):
    session.index(dataset).named(name).drop().wait_till_complete_blocking()


def test_index_conflict(adapter_factory, aerospike_config, make_document):
    """A same-name index of the wrong type must surface an explicit error,
    not be silently accepted."""
    from dify_vdb_aerospike import filters as flt
    from dify_vdb_aerospike.connection import close_all

    adapter = adapter_factory()
    adapter.create([make_document("seed")], [EMB])
    index_name = f"{aerospike_config.set_}_{flt.DATASET_BIN}_idx"
    session = adapter.session
    _drop_index(session, adapter._dataset, index_name)
    session.index(adapter._dataset).on_bin(flt.DATASET_BIN).named(
        index_name
    ).numeric().create().wait_till_complete_blocking()
    close_all()  # invalidate the once-guard so the next op re-verifies indexes
    try:
        with pytest.raises(RuntimeError, match="conflicting definition"):
            adapter.create([make_document("ic1")], [EMB])
    finally:
        # Restore the provider's index so later tests are unaffected; the
        # earlier close_all() disconnected the captured session, so fetch a
        # fresh one through the lazy reconnect.
        _drop_index(adapter.session, adapter._dataset, index_name)
        adapter._ensure_indexes()


def test_dropped_index_heals_without_restart(adapter_factory, aerospike_config, make_document):
    """Dropping the shared index behind a live, readiness-cached connection
    must self-heal: the failing scoped query re-creates the index and retries,
    instead of failing with IndexNotFound until api/worker restart. No
    close_all() here — the whole point is that the process never notices the
    drop except through the query failure itself."""
    from dify_vdb_aerospike import filters as flt

    adapter = adapter_factory()
    adapter.create([make_document("w1")], [EMB])
    index_name = f"{aerospike_config.set_}_{flt.DATASET_BIN}_idx"
    _drop_index(adapter.session, adapter._dataset, index_name)
    assert adapter.get_ids_by_metadata_field("doc_id", "w1") == ["w1"]
    assert adapter.search_by_vector(EMB, top_k=1)[0].metadata["doc_id"] == "w1"


def test_fixed_resource_budget(adapter_factory, make_document):
    """Index count on the shared set is fixed and independent of dataset
    count: creating more datasets must not add sindexes."""
    first = adapter_factory()
    first.create([make_document("x")], [EMB])
    cfg = first._config
    count = sum(
        1
        for idx in first.session.list_indexes()
        if idx.get("namespace") == cfg.namespace and idx.get("set") == cfg.set_
    )
    assert count == 1  # only the dataset_id secondary index
    for _ in range(3):
        adapter_factory().create([make_document("x")], [EMB])
    assert (
        sum(
            1
            for idx in first.session.list_indexes()
            if idx.get("namespace") == cfg.namespace and idx.get("set") == cfg.set_
        )
        == count
    )


class _ChunkSpy(AerospikeVector):
    """Real adapter that records each ``_delete_keys`` batch size."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.delete_chunk_sizes: list[int] = []

    @override
    def _delete_keys(self, pks):
        self.delete_chunk_sizes.append(len(pks))
        super()._delete_keys(pks)


def test_scoped_deletes_stream_in_bounded_chunks(adapter_factory, aerospike_config, make_document):
    """delete() and delete_by_metadata_field stream keys to _delete_keys in
    DELETE_CHUNK-bounded batches instead of materializing the whole set."""
    adapter_factory()  # gate: require the disposable endpoint
    spy = _ChunkSpy(f"spy_{uuid.uuid4().hex}", dataset_id=f"ds_{uuid.uuid4().hex}", config=aerospike_config)
    neighbor = adapter_factory(dataset_id=f"ds_{uuid.uuid4().hex}", collection_name=spy.collection_name)
    spy.create([make_document(f"c{i}", grp="all") for i in range(1200)], [EMB2] * 1200)
    neighbor.create([make_document(f"n{i}") for i in range(50)], [EMB2] * 50)
    try:
        spy.delete()
        assert len(spy.delete_chunk_sizes) > 1
        assert all(size <= DELETE_CHUNK for size in spy.delete_chunk_sizes)
        assert spy.get_ids_by_metadata_field("doc_id", "c0") == []
        assert len(neighbor.get_ids_by_metadata_field("doc_id", "n0")) == 1

        spy.delete_chunk_sizes.clear()
        spy.create([make_document(f"c{i}", grp="all") for i in range(1200)], [EMB2] * 1200)
        spy.delete_by_metadata_field("grp", "all")
        assert len(spy.delete_chunk_sizes) > 1
        assert all(size <= DELETE_CHUNK for size in spy.delete_chunk_sizes)
        assert spy.get_ids_by_metadata_field("doc_id", "c0") == []
        assert len(neighbor.get_ids_by_metadata_field("doc_id", "n0")) == 1
    finally:
        spy.delete()


def test_index_readiness_reports_rw_after_ensure(adapter_factory, aerospike_config):
    """After ``_ensure_indexes_once`` on a fresh set, the dataset_id index
    reports server state ``RW`` and ``_wait_index_ready`` returns immediately.
    The intermediate building state (``WO``, observed manually while an index
    populates) is not asserted here: the window is tens of milliseconds and
    cannot be caught deterministically against this server."""
    from dify_vdb_aerospike import filters as flt

    adapter = adapter_factory()
    adapter._ensure_indexes_once()
    name = f"{aerospike_config.set_}_{flt.DATASET_BIN}_idx"
    assert adapter._index_state(name, flt.DATASET_BIN) == "RW"
    adapter._wait_index_ready(name, flt.DATASET_BIN)


def test_wait_index_ready_timeout_names_missing_index(adapter_factory, monkeypatch):
    """A never-created index never reports ``RW``: the readiness wait polls
    until the timeout and raises naming the index and last state (``None``)."""
    adapter = adapter_factory()
    monkeypatch.setattr(aerospike_vector, "INDEX_READY_TIMEOUT_SECONDS", 0.2)
    monkeypatch.setattr(aerospike_vector, "INDEX_READY_POLL_SECONDS", 0.01)
    with pytest.raises(RuntimeError, match="did not become ready") as excinfo:
        adapter._wait_index_ready("no_such_idx", "dataset_id")
    assert "no_such_idx" in str(excinfo.value)
    assert "last state: None" in str(excinfo.value)


def test_other_namespace_index_ignored(adapter_factory, aerospike_config):
    """A same-named index in a different namespace is invisible to every
    index lookup: it does not satisfy _index_exists, feeds no state, and
    does not conflict in _check_index_type."""
    from dify_vdb_aerospike import filters as flt

    adapter_factory()  # gate: require the disposable endpoint
    alt_namespace = os.environ.get("AEROSPIKE_TEST_ALT_NAMESPACE")
    if alt_namespace is None:
        pytest.skip("Set AEROSPIKE_TEST_ALT_NAMESPACE to a second namespace configured on the disposable server")
    set_name = f"fx_{uuid.uuid4().hex[:10]}"
    name = f"{set_name}_{flt.DATASET_BIN}_idx"
    bar = AerospikeVector(
        f"fx_{uuid.uuid4().hex}",
        dataset_id="fx",
        config=load_config(
            {
                "AEROSPIKE_HOST": aerospike_config.host,
                "AEROSPIKE_PORT": str(aerospike_config.port),
                "AEROSPIKE_NAMESPACE": alt_namespace,
                "AEROSPIKE_SET": set_name,
            }
        ),
    )
    adapter = AerospikeVector(
        f"fx_{uuid.uuid4().hex}",
        dataset_id="fx",
        config=load_config(
            {
                "AEROSPIKE_HOST": aerospike_config.host,
                "AEROSPIKE_PORT": str(aerospike_config.port),
                "AEROSPIKE_NAMESPACE": aerospike_config.namespace,
                "AEROSPIKE_SET": set_name,
            }
        ),
    )
    bar.session.index(bar._dataset).on_bin(flt.DATASET_BIN).named(name).string().create().wait_till_complete_blocking()
    try:
        assert adapter._index_exists(name, flt.DATASET_BIN) is False
        assert adapter._index_state(name, flt.DATASET_BIN) is None
        adapter._check_index_type(name, flt.DATASET_BIN)  # no false conflict
        adapter._ensure_indexes_once()  # creates its own index in our namespace
        assert adapter._index_state(name, flt.DATASET_BIN) == "RW"
    finally:
        adapter.delete()
        _drop_index(bar.session, bar._dataset, name)
