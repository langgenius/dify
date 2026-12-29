import copy
import threading
from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

import aerospike_sdk
import dify_vdb_aerospike.aerospike_vector as vector_module
import pytest
from aerospike_sdk import Key, RecordResult, ResultCode
from aerospike_sdk.exceptions import AerospikeError, ServerError
from dify_vdb_aerospike.aerospike_vector import (
    DIMENSION_BIN,
    FLOAT32_MAX,
    INDEX_FIELDS,
    PUSHDOWN_TOP_K_CAP,
    WRITE_CHUNK,
    AerospikeVector,
    _validate_threshold,
    _validate_top_k,
    _validate_vector,
)
from dify_vdb_aerospike.config import load_config

from core.rag.models.document import Document


@pytest.fixture
def adapter():
    return AerospikeVector("test-offline", dataset_id="dataset-offline", config=load_config({}))


def test_dataset_id_scopes_keys_and_bins(adapter):
    assert adapter.dataset_id == "dataset-offline"
    assert adapter._pk("x") == f"{adapter._scope}:x"
    shared = AerospikeVector("test-offline", dataset_id="other-dataset", config=load_config({}))
    assert shared.collection_name == adapter.collection_name
    assert shared._pk("x") != adapter._pk("x")


def test_only_dataset_id_secondary_index():
    assert INDEX_FIELDS == ("dataset_id",)


class _FakeIndexBuilder:
    def __init__(self, session, dataset):
        self._session = session
        self._dataset = dataset
        self._bin = None
        self._name = None

    def on_bin(self, bin_name):
        self._bin = bin_name
        return self

    def named(self, name):
        self._name = name
        return self

    def string(self):
        return self

    def create(self):
        return self

    def wait_till_complete_blocking(self):
        self._session.all_indexes.append(
            {
                "namespace": self._dataset.namespace,
                "set": self._dataset.set_name,
                "bin": self._bin,
                "name": self._name,
                "type": "string",
                "state": "RW",
            }
        )


class _FakeInfoCommands:
    def __init__(self, session):
        self._session = session

    def secondary_indexes(self, namespace):
        return [dict(idx) for idx in self._session.all_indexes if idx["namespace"] == namespace]


class _FakeIndexSession:
    """Session stand-in reproducing the SDK's lossy cluster-wide list_indexes.

    ``all_indexes`` is the server truth. ``list_indexes`` emulates the pinned
    SDK dropping every same-named index after the first, while the public
    namespace-filtered info API retains the caller's namespace.
    """

    def __init__(self, foreign_index):
        self.all_indexes = [dict(foreign_index)]
        self._foreign_index = dict(foreign_index)

    def list_indexes(self):
        return [dict(self._foreign_index)]

    def info(self):
        return _FakeInfoCommands(self)

    def index(self, dataset):
        return _FakeIndexBuilder(self, dataset)


def test_create_sees_same_named_index_in_own_namespace(monkeypatch):
    """The lossy cluster-wide list must not hide a same-named index in our namespace."""
    config = load_config({"AEROSPIKE_NAMESPACE": "main", "AEROSPIKE_SET": "vectors"})
    adapter = AerospikeVector("test-offline", dataset_id="dataset-offline", config=config)
    index_name = "vectors_dataset_id_idx"
    session = _FakeIndexSession(
        {
            "namespace": "other",
            "set": "vectors",
            "bin": "dataset_id",
            "name": index_name,
            "type": "string",
            "state": "RW",
        }
    )
    monkeypatch.setattr(vector_module, "get_session", lambda _config: session)
    monkeypatch.setattr(vector_module, "INDEX_READY_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(vector_module, "INDEX_READY_POLL_SECONDS", 0.001)

    adapter._ensure_indexes()
    assert any(idx["namespace"] == "main" and idx["name"] == index_name for idx in session.all_indexes)


@pytest.mark.parametrize(
    ("index_bin", "state", "message"),
    [
        ("document_id", "RW", "conflicting definition"),
        ("dataset_id", "WO", "did not become ready"),
    ],
)
def test_unusable_existing_index_does_not_get_cached(
    monkeypatch: pytest.MonkeyPatch, index_bin: str, state: str, message: str
) -> None:
    config = load_config({"AEROSPIKE_NAMESPACE": "main", "AEROSPIKE_SET": "vectors"})
    adapter = AerospikeVector("test-offline", dataset_id="dataset-offline", config=config)
    session = _FakeIndexSession(
        {
            "namespace": "main",
            "set": "vectors",
            "bin": index_bin,
            "name": "vectors_dataset_id_idx",
            "type": "string",
            "state": state,
        }
    )
    ready_sessions: list[object] = []
    monkeypatch.setattr(vector_module, "get_session", lambda _config: session)
    monkeypatch.setattr(vector_module, "indexes_ready", lambda _config: False)
    monkeypatch.setattr(vector_module, "mark_indexes_ready", lambda _config, session: ready_sessions.append(session))
    monkeypatch.setattr(vector_module, "INDEX_READY_TIMEOUT_SECONDS", 0)

    with pytest.raises(RuntimeError, match=message):
        adapter._ensure_indexes_once()

    assert not ready_sessions


def test_dimension_metadata_bin_fits_aerospike_limit():
    assert len(DIMENSION_BIN.encode()) <= 15


def test_type_and_unsupported_fulltext(adapter):
    assert adapter.get_type() == "aerospike"
    assert adapter.search_by_full_text("anything") == []


def test_prepare_preserves_pairing_and_inputs(adapter):
    docs = [
        Document(page_content="A", metadata={"doc_id": "a"}),
        Document(page_content="B", metadata={"doc_id": "b", "document_id": "parent"}),
    ]
    vectors = [[1.0, 0.0], [0.0, 1.0]]
    before = copy.deepcopy((docs, vectors))
    items = adapter._prepare(docs, vectors)
    assert [(key, bins["page_content"], bins["vector"]) for key, bins in items] == [
        ("a", "A", [1.0, 0.0]),
        ("b", "B", [0.0, 1.0]),
    ]
    assert all(bins["dataset_id"] == adapter._scope for _, bins in items)
    assert "document_id" not in items[0][1]
    assert items[1][1]["document_id"] == "parent"
    assert (docs, vectors) == before


def test_duplicate_ids_last_wins(adapter):
    docs = [Document(page_content=value, metadata={"doc_id": "dup"}) for value in ("first", "last")]
    assert [(key, bins["page_content"]) for key, bins in adapter._prepare(docs, [[1.0], [2.0]])] == [("dup", "last")]


@pytest.mark.parametrize("doc_id", [None, "", 123, ["x"]])
def test_invalid_doc_ids(adapter, doc_id):
    with pytest.raises(ValueError, match="embedding|doc_id|documents|top_k|score_threshold"):
        adapter.add_texts([Document(page_content="text", metadata={"doc_id": doc_id})], [[1.0]])


def test_count_and_dimension_mismatch(adapter):
    docs = [Document(page_content="text", metadata={"doc_id": str(i)}) for i in range(2)]
    with pytest.raises(ValueError, match="embedding|doc_id|documents|top_k|score_threshold"):
        adapter.add_texts(docs, [[1.0]])
    with pytest.raises(ValueError, match="embedding|doc_id|documents|top_k|score_threshold"):
        adapter.add_texts(docs, [[1.0], [1.0, 2.0]])


@pytest.mark.parametrize("vector", [[], [0.0, 0.0], [float("nan")], [float("inf")], [True], ["1"]])
def test_invalid_vectors(vector):
    with pytest.raises(ValueError, match="embedding|doc_id|documents|top_k|score_threshold"):
        _validate_vector(vector)


@pytest.mark.parametrize("vector", [[1e100], [3.5e38], [-3.5e38], [10**400]])
def test_out_of_float32_range_vectors(vector):
    with pytest.raises(ValueError, match="float32"):
        _validate_vector(vector)


def test_float32_max_boundary_accepted():
    assert _validate_vector([FLOAT32_MAX, 1.0]) == 2


@dataclass
class _FakeRecord:
    key: Key
    bins: dict[str, Any]


@dataclass
class _FakeQueryRow:
    record: _FakeRecord | None
    error: Exception | None = None

    @property
    def is_ok(self) -> bool:
        return self.error is None

    def or_raise(self) -> None:
        if self.error is not None:
            raise self.error


class _FakeInsertSegment:
    def __init__(self, session, key):
        self._session = session
        self._key = key
        self._bins = {}

    def put(self, bins):
        self._bins.update(bins)
        return self

    def execute(self):
        self._session.insert_record(self._key, self._bins)
        return _FakeStream([])


class _FakeDeleteSegment:
    def __init__(self, session, keys):
        self._session = session
        self._keys = keys

    def execute(self):
        rows = []
        for key in self._keys:
            existed = self._session.delete_record(key)
            rows.append(
                RecordResult(
                    key,
                    None,
                    result_code=ResultCode.OK if existed else ResultCode.KEY_NOT_FOUND_ERROR,
                )
            )
        return rows


class _FakePrimaryKeyQuery:
    """Primary-key-backed query stand-in used to prove writes never need it.

    With the ``dataset_filter`` patch in the ``primary_key_session`` fixture,
    the scope token arrives as a plain string and the scan honours it by key
    prefix — the same isolation the real secondary-index filter provides.
    """

    def __init__(self, session, dataset):
        self._session = session
        self._dataset = dataset
        self._scope_filter = None

    def filter(self, scope):
        self._scope_filter = scope
        return self

    def where(self, *_args):
        return self

    def bins(self, *_args):
        return self

    def limit(self, *_args):
        return self

    def records_per_second(self, *_args):
        return self

    def execute(self):
        rows = []
        for key, bins in self._session.records_snapshot():
            matches_dataset = key.namespace == self._dataset.namespace and key.set_name == self._dataset.set_name
            matches_scope = self._scope_filter is None or key.value.startswith(f"{self._scope_filter}:")
            if matches_dataset and matches_scope:
                rows.append(_FakeQueryRow(_FakeRecord(key, dict(bins))))
        return _FakeStream(rows)


class _FakeWriteChain:
    """Staged fluent write-chain fake storing replace segments in memory."""

    def __init__(self, session, key):
        self.session = session
        self.segments = []
        self.execute_count = 0
        self._start_segment("replace", key)

    def _start_segment(self, op, key):
        self.segments.append({"op": op, "key": key, "bins": {}})
        return self

    def replace(self, key, *more_keys):
        if more_keys:
            raise AssertionError("provider tests chain one key per segment")
        return self._start_segment("replace", key)

    def put(self, bins):
        self.segments[-1]["bins"].update(dict(bins))
        return self

    def execute(self):
        self.execute_count += 1
        inject_failure = self.session.failures_remaining > 0
        if inject_failure:
            self.session.failures_remaining -= 1
        rows = []
        for index, segment in enumerate(self.segments):
            key = segment["key"]
            fail = inject_failure and index == 0
            if fail:
                rows.append(RecordResult(key, None, ResultCode.KEY_BUSY, server_message="injected failure"))
            else:
                self.session.replace_record(key, segment["bins"])
                rows.append(RecordResult(key, None, ResultCode.OK))
        return rows


class _FakePrimaryKeySession:
    """In-memory primary-key store with create-only insert semantics.

    The query method is deliberately unnecessary for writes: tests count its
    use rather than letting write correctness depend on it.
    """

    def __init__(self):
        self.write_chains = []
        self.failures_remaining = 0
        self.query_calls = 0
        self._records = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key_id(key):
        return (key.namespace, key.set_name, key.value)

    def records_snapshot(self):
        with self._lock:
            return [(Key(*key), dict(bins)) for key, bins in self._records.items()]

    def replace_record(self, key, bins):
        with self._lock:
            self._records[self._key_id(key)] = dict(bins)

    def insert_record(self, key, bins):
        from aerospike_sdk.exceptions import RecordExistsError

        with self._lock:
            key_id = self._key_id(key)
            if key_id in self._records:
                raise RecordExistsError("record exists", result_code=ResultCode.KEY_EXISTS_ERROR)
            self._records[key_id] = dict(bins)

    def delete_record(self, key):
        with self._lock:
            return self._records.pop(self._key_id(key), None) is not None

    def get(self, key, bins=None):
        from aerospike_sdk.exceptions import RecordNotFoundError

        with self._lock:
            stored = self._records.get(self._key_id(key))
            if stored is None:
                raise RecordNotFoundError("not found", result_code=ResultCode.KEY_NOT_FOUND_ERROR)
            selected = {name: stored[name] for name in bins if name in stored} if bins is not None else dict(stored)
        return _FakeRecord(key, selected)

    def insert(self, key):
        return _FakeInsertSegment(self, key)

    def replace(self, key):
        chain = _FakeWriteChain(self, key)
        self.write_chains.append(chain)
        return chain

    def delete(self, *keys):
        return _FakeDeleteSegment(self, keys)

    def query(self, _dataset):
        self.query_calls += 1
        return _FakePrimaryKeyQuery(self, _dataset)


def _write_execute_count(session):
    return sum(chain.execute_count for chain in session.write_chains)


@pytest.fixture
def primary_key_session(monkeypatch):
    session = _FakePrimaryKeySession()
    monkeypatch.setattr(vector_module, "get_session", lambda _config: session)
    monkeypatch.setattr(vector_module, "indexes_ready", lambda _config: True)
    monkeypatch.setattr(vector_module.flt, "dataset_filter", lambda scope: scope)
    return session


def test_add_texts_declares_dimension_without_secondary_index_query(adapter, primary_key_session):
    assert adapter.add_texts([Document(page_content="text", metadata={"doc_id": "a"})], [[1.0, 0.0]]) == ["a"]
    assert primary_key_session.query_calls == 0
    assert _write_execute_count(primary_key_session) == 1


def test_write_uses_one_public_replace_chain_per_write_chunk(adapter, primary_key_session):
    from aerospike_sdk import Vector

    count = WRITE_CHUNK + 1
    docs = [_doc(f"doc-{i}") for i in range(count)]
    items = adapter._prepare(docs, [[1.0, 0.0]] * count)

    assert adapter._write(items) == [f"doc-{i}" for i in range(count)]
    assert [chain.execute_count for chain in primary_key_session.write_chains] == [1, 1]
    assert [len(chain.segments) for chain in primary_key_session.write_chains] == [WRITE_CHUNK, 1]
    for chain in primary_key_session.write_chains:
        for segment in chain.segments:
            assert segment["op"] == "replace"
            assert segment["key"].value.startswith(adapter._pk("doc-"))
            assert isinstance(segment["bins"]["vector"], Vector)


def test_row_level_write_failure_surfaces_partial_batch_result(adapter, primary_key_session):
    items = adapter._prepare([_doc("failed"), _doc("written")], [[1.0], [1.0]])
    primary_key_session.failures_remaining = 1

    with pytest.raises(Exception, match=r"batch write failed for 1/2 keys"):
        adapter._write(items)

    records = {key.value: bins for key, bins in primary_key_session.records_snapshot()}
    assert adapter._pk("failed") not in records
    assert adapter._pk("written") in records


def test_write_replace_semantics_remove_stale_bins_and_preserve_dataset_scope(adapter, primary_key_session):
    first = adapter._prepare(
        [Document(page_content="text", metadata={"doc_id": "same", "document_id": "old"})], [[1.0]]
    )[0]
    adapter._write([first])
    replacement = adapter._prepare([_doc("same")], [[1.0]])[0]
    adapter._write([replacement])

    other = AerospikeVector("test-offline", dataset_id="other-dataset", config=load_config({}))
    other_items = other._prepare(
        [Document(page_content="text", metadata={"doc_id": "same", "document_id": "other"})], [[1.0]]
    )
    other._write(other_items)

    records = {key.value: bins for key, bins in primary_key_session.records_snapshot()}
    assert "document_id" not in records[adapter._pk("same")]
    assert records[other._pk("same")]["document_id"] == "other"
    assert all(segment["op"] == "replace" for chain in primary_key_session.write_chains for segment in chain.segments)


def _doc(doc_id, content="text"):
    return Document(page_content=content, metadata={"doc_id": doc_id})


def test_vector_that_rounds_to_zero_is_rejected_before_database_io(adapter, primary_key_session):
    vector = [1e-100, -(2.0**-150)]

    with pytest.raises(ValueError, match="zero-magnitude in float32"):
        adapter.create([_doc("underflow")], [vector])
    with pytest.raises(ValueError, match="zero-magnitude in float32"):
        adapter.search_by_vector(vector)

    assert primary_key_session.records_snapshot() == []
    assert primary_key_session.query_calls == 0


def test_dimension_declaration_shared_across_adapter_instances(adapter, primary_key_session):
    assert adapter.add_texts([_doc("a")], [[1.0, 0.0]]) == ["a"]
    other = AerospikeVector("test-offline", dataset_id="dataset-offline", config=load_config({}))
    write_calls = _write_execute_count(primary_key_session)
    with pytest.raises(ValueError, match="embedding dimension 3 does not match the 2 declared"):
        other.add_texts([_doc("b")], [[1.0, 0.0, 0.0]])
    assert _write_execute_count(primary_key_session) == write_calls
    assert primary_key_session.query_calls == 0


def test_failed_first_vector_write_leaves_dimension_declared(adapter, primary_key_session):
    primary_key_session.failures_remaining = 1
    with pytest.raises(Exception, match="batch write failed"):
        adapter.add_texts([_doc("a")], [[1.0, 0.0]])
    write_calls = _write_execute_count(primary_key_session)
    with pytest.raises(ValueError, match="embedding dimension 3 does not match the 2 declared"):
        adapter.add_texts([_doc("b")], [[1.0, 0.0, 0.0]])
    assert _write_execute_count(primary_key_session) == write_calls


def test_concurrent_first_writes_claim_one_dimension(adapter, primary_key_session):
    from concurrent.futures import ThreadPoolExecutor

    other = AerospikeVector("test-offline", dataset_id="dataset-offline", config=load_config({}))

    def write(target, doc_id, dimension):
        try:
            return ("ok", target.add_texts([_doc(doc_id)], [[1.0] * dimension]))
        except ValueError as exc:
            return ("rejected", str(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda args: write(*args), [(adapter, "two", 2), (other, "three", 3)]))
    assert sorted(result[0] for result in results) == ["ok", "rejected"]
    assert _write_execute_count(primary_key_session) == 1


def test_dimension_declaration_scopes_to_vector_set(adapter, primary_key_session):
    assert adapter.add_texts([_doc("a")], [[1.0, 0.0]]) == ["a"]
    other_set = AerospikeVector(
        "test-offline",
        dataset_id="dataset-offline",
        config=load_config({"AEROSPIKE_SET": "other_vectors"}),
    )
    assert other_set.add_texts([_doc("b")], [[1.0, 0.0, 0.0]]) == ["b"]


def test_delete_resets_declared_dimension(adapter, primary_key_session):
    assert adapter.add_texts([_doc("a")], [[1.0, 0.0]]) == ["a"]
    adapter.delete()
    assert primary_key_session.records_snapshot() == []
    assert adapter.add_texts([_doc("b")], [[1.0, 0.0, 0.0]]) == ["b"]


@pytest.mark.parametrize("embedded_exception", [False, True])
def test_delete_by_ids_reports_partial_batch_failure(
    monkeypatch: pytest.MonkeyPatch, adapter: AerospikeVector, embedded_exception: bool
) -> None:
    failure = AerospikeError("delete timed out", result_code=ResultCode.TIMEOUT, in_doubt=True)

    def delete(missing_key: Key, failed_key: Key) -> SimpleNamespace:
        rows = [
            RecordResult(missing_key, None, ResultCode.KEY_NOT_FOUND_ERROR),
            RecordResult(
                failed_key,
                None,
                ResultCode.OK if embedded_exception else ResultCode.TIMEOUT,
                in_doubt=not embedded_exception,
                exception=failure if embedded_exception else None,
            ),
        ]
        return SimpleNamespace(execute=lambda: rows)

    monkeypatch.setattr(vector_module, "get_session", lambda _config: SimpleNamespace(delete=delete))

    with pytest.raises(AerospikeError, match=r"batch delete failed for 1/2 keys.*failed") as exc_info:
        adapter.delete_by_ids(["missing", "failed"])

    assert exc_info.value.result_code == ResultCode.TIMEOUT
    assert exc_info.value.in_doubt
    assert exc_info.value.__cause__ is (failure if embedded_exception else None)


@pytest.mark.parametrize("top_k", [0, -1, 2.5, "4", True])
def test_invalid_topk(top_k):
    with pytest.raises(ValueError, match="embedding|doc_id|documents|top_k|score_threshold"):
        _validate_top_k(top_k)


@pytest.mark.parametrize("threshold", [float("nan"), float("inf"), float("-inf")])
def test_invalid_threshold_nonfinite(threshold):
    with pytest.raises(ValueError, match="embedding|doc_id|documents|top_k|score_threshold"):
        _validate_threshold(threshold)


@pytest.mark.parametrize("threshold", [True, "high", object()])
def test_invalid_threshold_type(threshold):
    with pytest.raises(TypeError):
        _validate_threshold(threshold)


def test_score_conversion_does_not_mutate_metadata():
    bins = {"page_content": "content", "metadata": {"doc_id": "id", "score": "stored"}}
    hit = AerospikeVector._to_document(bins, -0.5)
    assert hit.page_content == "content"
    assert hit.metadata == {"doc_id": "id", "score": -0.5}
    assert bins["metadata"]["score"] == "stored"


class _FakeStream:
    """Stand-in for the SDK record stream: iterable once and records how many
    times ``close()`` ran."""

    def __init__(self, rows):
        self._rows = rows
        self.close_calls = 0
        self.query: Any = None

    def __iter__(self):
        return iter(self._rows)

    def close(self):
        self.close_calls += 1


UNSET = object()


class _FakeQueryBin:
    def __init__(self, query, bin_name):
        self.query = query
        self.bin_name = bin_name

    def get(self):
        self.query.projection_ops.append(("get", self.bin_name))
        return self.query

    def select_from(self, expression, *params, ignore_eval_failure=UNSET):
        self.query.projection_ops.append(("select_from", self.bin_name, expression, ignore_eval_failure))
        return self.query


class _FakeQuery:
    """Query stand-in recording the staged chained projection/ranking shape."""

    def __init__(self, stream):
        self._stream = stream
        self.projection_ops = []
        self.order_by_calls = []
        self.top_k_calls = []

    def execute(self):
        return self._stream

    def bins(self, *_args):
        return self

    def bin(self, bin_name):
        return _FakeQueryBin(self, bin_name)

    def limit(self, *_args):
        return self

    def order_by(self, *args):
        self.order_by_calls.append(args)
        return self

    def top_k(self, count):
        self.top_k_calls.append(count)
        return self


def _ok_row(bins=None, key="pk"):
    return _FakeQueryRow(_FakeRecord(Key("test", "vectors", key), bins or {}))


def _failed_row():
    return _FakeQueryRow(None, RuntimeError("row failed"))


def _stub_query(monkeypatch, adapter, rows):
    stream = _FakeStream(rows)
    query = _FakeQuery(stream)
    monkeypatch.setattr(adapter, "_scoped_query", lambda *_exprs: query)
    stream.query = query
    return stream


def test_pushdown_search_closes_stream(monkeypatch, adapter):
    rows = [_ok_row({"score": 0.9, "page_content": "a"}), _ok_row({"score": 0.1, "page_content": "b"})]
    stream = _stub_query(monkeypatch, adapter, rows)
    scored = adapter._scored_candidates([1.0], [], 2)
    assert [score for score, _ in scored] == [0.9, 0.1]
    assert stream.close_calls == 1


def test_search_projects_distance_with_chained_bin_reads(monkeypatch, adapter):
    def vector_distance(metric, query_vector, vector_bin):
        return ("vector_distance", metric, query_vector, vector_bin)

    monkeypatch.setattr(aerospike_sdk.Exp, "vector_distance", staticmethod(vector_distance))
    stream = _stub_query(monkeypatch, adapter, [_ok_row({"score": 0.9, "page_content": "a", "metadata": {}})])
    adapter._scored_candidates([1.0], [], 2)

    ops = stream.query.projection_ops
    assert ops[0][0:2] == ("select_from", "score")
    expression = ops[0][2]
    assert expression[0] == "vector_distance"
    assert expression[1] is aerospike_sdk.VectorDistanceMetric.COSINE_SIMILARITY
    assert ops[0][3] is UNSET
    assert ops[1:] == [("get", "page_content"), ("get", "metadata")]


def test_pushdown_order_uses_bin_data_type_and_descending_score(monkeypatch, adapter):
    stream = _stub_query(monkeypatch, adapter, [_ok_row({"score": 0.9})])
    adapter._scored_candidates([1.0], [], 2)
    assert stream.query.order_by_calls == [("score", aerospike_sdk.BinDataType.DOUBLE, aerospike_sdk.Order.DESC)]
    assert stream.query.top_k_calls == [2]


@pytest.mark.parametrize("top_k", [999, 1000])
def test_top_k_at_or_below_pushdown_cap_uses_server_ranking(monkeypatch, adapter, top_k):
    rows = [_ok_row({"score": 0.2, "page_content": "low"}), _ok_row({"score": 0.9, "page_content": "high"})]
    stream = _stub_query(monkeypatch, adapter, rows)
    scored = adapter._scored_candidates([1.0], [], top_k)
    assert stream.query.top_k_calls == [top_k]
    assert [score for score, _ in scored] == [0.2, 0.9]


def test_top_k_above_pushdown_cap_streams_bounded_heap(monkeypatch, adapter):
    top_k = PUSHDOWN_TOP_K_CAP + 1
    rows = [_ok_row({"score": 0.2}) for _ in range(top_k)]
    rows += [_ok_row({"score": 0.9}), _ok_row({"score": 0.1})]
    stream = _stub_query(monkeypatch, adapter, rows)
    scored = adapter._scored_candidates([1.0], [], top_k)
    assert stream.query.top_k_calls == []
    assert [score for score, _ in scored] == [0.9, *([0.2] * (top_k - 1))]
    assert stream.close_calls == 1


def test_stream_top_k_cap_failure_closes_stream(monkeypatch):
    config = load_config({"AEROSPIKE_MAX_CANDIDATES": "2"})
    adapter = AerospikeVector("test-offline", dataset_id="dataset-offline", config=config)
    stream = _stub_query(monkeypatch, adapter, [_ok_row({"score": 0.5}) for _ in range(4)])
    with pytest.raises(RuntimeError, match="AEROSPIKE_MAX_CANDIDATES"):
        adapter._scored_candidates([1.0], [], PUSHDOWN_TOP_K_CAP + 1)
    assert stream.close_calls == 1


def test_delete_closes_stream_when_delete_keys_fails(monkeypatch, adapter):
    stream = _stub_query(monkeypatch, adapter, [_ok_row(key=f"pk{i}") for i in range(501)])

    def _failing_delete(_pks):
        raise RuntimeError("delete chunk failed")

    monkeypatch.setattr(adapter, "_delete_keys", _failing_delete)
    with pytest.raises(RuntimeError, match="delete chunk failed"):
        adapter.delete()
    assert stream.close_calls == 1


def test_failed_row_raises_and_closes_stream(monkeypatch, adapter):
    stream = _stub_query(monkeypatch, adapter, [_ok_row(), _failed_row()])
    with pytest.raises(RuntimeError, match="row failed"):
        adapter._pks_where()
    assert stream.close_calls == 1


def _missing_index_error():
    from aerospike_sdk.exceptions import IndexNotFoundError

    return IndexNotFoundError("index not found", result_code=ResultCode.INDEX_NOT_FOUND)


def _missing_index_row():
    """A failed row the way an in-stream missing-index failure surfaces."""
    return _FakeQueryRow(None, _missing_index_error())


class _ScriptedQuery:
    """Query stand-in whose ``execute()`` pops scripted attempts in order:
    a list of rows yields a fresh ``_FakeStream``; an exception raises at
    execute time. Builder chaining returns self, mirroring ``_FakeQuery``."""

    def __init__(self, attempts):
        self._attempts = list(attempts)
        self.streams = []
        self.execute_calls = 0
        self.projection_ops = []
        self.order_by_calls = []
        self.top_k_calls = []

    def execute(self):
        self.execute_calls += 1
        attempt = self._attempts.pop(0)
        if isinstance(attempt, Exception):
            raise attempt
        stream = _FakeStream(attempt)
        self.streams.append(stream)
        return stream

    def bins(self, *_args):
        return self

    def limit(self, *_args):
        return self

    def bin(self, bin_name):
        return _FakeQueryBin(self, bin_name)

    def order_by(self, *args):
        self.order_by_calls.append(args)
        return self

    def top_k(self, count):
        self.top_k_calls.append(count)
        return self


def _stub_scripted_query(monkeypatch, adapter, attempts):
    query = _ScriptedQuery(attempts)
    monkeypatch.setattr(adapter, "_scoped_query", lambda *_exprs: query)
    return query


@pytest.fixture
def ensure_spy(monkeypatch, adapter):
    """Record index-bootstrap runs without touching a real server."""
    calls = []
    monkeypatch.setattr(adapter, "_ensure_indexes_once", lambda: calls.append(1))
    return calls


def test_missing_index_in_stream_recovers_and_retries(monkeypatch, adapter, ensure_spy):
    """A scoped query failing with IndexNotFound must rebuild the indexes and
    retry once, not surface the failure: the readiness cache can go stale when
    the server loses its indexes behind a live connection."""
    query = _stub_scripted_query(monkeypatch, adapter, [[_missing_index_row()], [_ok_row(key="pk1")]])
    assert adapter._pks_where() == ["pk1"]
    assert query.execute_calls == 2
    assert len(ensure_spy) == 1
    assert all(stream.close_calls == 1 for stream in query.streams)


def test_native_missing_index_at_execute_time_recovers(monkeypatch, adapter, ensure_spy):
    error = ServerError("index not found", ResultCode.INDEX_NOT_FOUND)
    query = _stub_scripted_query(monkeypatch, adapter, [error, [_ok_row(key="pk1")]])
    assert adapter._pks_where() == ["pk1"]
    assert query.execute_calls == 2
    assert len(ensure_spy) == 1


def test_missing_index_search_recovers(monkeypatch, adapter, ensure_spy):
    rows = [_ok_row({"score": 0.9, "page_content": "a"})]
    query = _stub_scripted_query(monkeypatch, adapter, [_missing_index_error(), rows])
    scored = adapter._scored_candidates([1.0], [], 2)
    assert [score for score, _ in scored] == [0.9]
    assert query.execute_calls == 2
    assert len(ensure_spy) == 1


def test_missing_index_delete_recovers(monkeypatch, adapter, ensure_spy):
    """delete() retries the whole scan after index recovery; retrying is safe
    because deletes are idempotent."""
    query = _stub_scripted_query(monkeypatch, adapter, [[_missing_index_row()], [_ok_row(key=adapter._pk("a"))]])
    deleted = []
    monkeypatch.setattr(adapter, "_delete_keys", lambda pks: deleted.extend(pks))
    monkeypatch.setattr(adapter, "_delete_dimension_marker", lambda: None)
    adapter.delete()
    assert deleted == [adapter._pk("a")]
    assert query.execute_calls == 2
    assert len(ensure_spy) == 1


def test_missing_index_retry_exhaustion_raises(monkeypatch, adapter, ensure_spy):
    """Recovery runs once: when the retry also fails, the error surfaces."""
    from aerospike_sdk.exceptions import IndexNotFoundError

    query = _stub_scripted_query(monkeypatch, adapter, [_missing_index_error(), _missing_index_error()])
    with pytest.raises(IndexNotFoundError):
        adapter._pks_where()
    assert query.execute_calls == 2
    assert len(ensure_spy) == 1


def test_non_index_error_is_not_retried(monkeypatch, adapter, ensure_spy):
    query = _stub_scripted_query(monkeypatch, adapter, [RuntimeError("boom")])
    with pytest.raises(RuntimeError, match="boom"):
        adapter._pks_where()
    assert query.execute_calls == 1
    assert ensure_spy == []


def test_collection_switch_with_same_dataset_id_redeclares_dimension(primary_key_session):
    """Concern 3 regression: an app deleting its last annotation and switching
    embedding models reuses the dataset id under a new collection name; the new
    collection must claim its own dimension instead of inheriting the old one."""
    config = load_config({})
    first = AerospikeVector("collection-a", dataset_id="shared-dataset", config=config)
    annotation = Document(page_content="ann", metadata={"doc_id": "ann1", "annotation_id": "ann1"})
    assert first.add_texts([annotation], [[1.0, 0.0, 0.0]]) == ["ann1"]
    first.delete_by_metadata_field("annotation_id", "ann1")
    assert not first.text_exists("ann1")

    second = AerospikeVector("collection-b", dataset_id="shared-dataset", config=config)
    assert second.add_texts([_doc("b")], [[1.0] * 5]) == ["b"]
    assert second.text_exists("b")

    # the first collection's own dimension declaration is untouched
    with pytest.raises(ValueError, match="embedding dimension 5 does not match the 3 declared"):
        first.add_texts([_doc("c")], [[1.0] * 5])


def test_scope_isolates_collections_sharing_dataset_id(primary_key_session):
    config = load_config({})
    one = AerospikeVector("collection-one", dataset_id="shared", config=config)
    two = AerospikeVector("collection-two", dataset_id="shared", config=config)

    assert one._scope != two._scope
    assert one._pk("x") != two._pk("x")
    assert one._dimension_key().value != two._dimension_key().value

    assert one.add_texts([_doc("a")], [[1.0]]) == ["a"]
    assert two.add_texts([_doc("a")], [[1.0]]) == ["a"]
    assert one.text_exists("a")
    assert two.text_exists("a")

    one.delete()
    assert not one.text_exists("a")
    assert two.text_exists("a")


def test_scope_length_prefixing_defeats_colon_injection():
    collided = AerospikeVector("a:b", dataset_id="c", config=load_config({}))
    other = AerospikeVector("a", dataset_id="b:c", config=load_config({}))
    assert collided._scope != other._scope
    assert collided._pk("x") != other._pk("x")
    assert collided._dimension_key().value != other._dimension_key().value


def test_strip_roundtrips_pk_with_colons_everywhere():
    adapter = AerospikeVector("col:with:colons", dataset_id="ds:also:colons", config=load_config({}))
    assert adapter._strip(adapter._pk("doc:id:too")) == "doc:id:too"


def test_validate_vector_accepts_maximum_dimension():
    assert _validate_vector([1.0] * 65_536) == 65_536


def test_validate_vector_rejects_oversized_dimension():
    with pytest.raises(ValueError, match="exceeds the maximum of 65536"):
        _validate_vector([1.0] * 65_537)


def test_oversized_vector_neither_claims_nor_writes(adapter, primary_key_session):
    """Concern 4 regression: an oversized embedding must fail in ``_prepare``
    before ``_check_dimension`` can persist the dataset's dimension marker,
    so the dataset is not poisoned for later valid writes."""
    with pytest.raises(ValueError, match="exceeds the maximum of 65536"):
        adapter.create([_doc("big")], [[1.0] * 65_537])
    assert primary_key_session.records_snapshot() == []
    assert adapter.create([_doc("small")], [[1.0, 2.0, 3.0]]) == ["small"]
