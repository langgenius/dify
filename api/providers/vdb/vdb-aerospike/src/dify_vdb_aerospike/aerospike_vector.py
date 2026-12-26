"""``BaseVector`` implementation over a shared Aerospike set.

Data model: every dataset's chunks live in one configured set. The primary key
is ``<scope>:<doc_id>``; each record carries ``page_content``,
``metadata`` (map), ``vector``, and the promoted ``dataset_id`` /
``document_id`` bins. Every operation is scoped to the adapter's ``_scope``
token, a length-prefixed encoding of the ``(collection_name, dataset_id)``
pair: Dify shares one collection name across datasets (via
``DatasetCollectionBinding``), and one dataset id can reappear under a
different collection name — for example when an app deletes its last
annotation and switches embedding models — so only the pair isolates one
binding's records from another's.

Invariants: a write replaces the whole record (no stale bins); all validation
happens before any write; caller documents and embeddings are never mutated.
A scope's embedding dimension is declared once by its first non-empty write
and remains fixed until ``delete()`` explicitly resets it. Declarations live in
the shared ``dify_vector_metadata`` set, are keyed by configured vector set and
scope, and are read or claimed only through primary-key operations.
"""

from __future__ import annotations

import contextlib
import heapq
import math
import threading
import time
from collections.abc import Generator, Iterator
from typing import TYPE_CHECKING, Any, override

from core.rag.datasource.vdb.vector_base import BaseVector
from core.rag.datasource.vdb.vector_type import VectorType
from core.rag.models.document import Document
from dify_vdb_aerospike import filters as flt
from dify_vdb_aerospike.config import AerospikeConfig, load_dify_config
from dify_vdb_aerospike.connection import get_session, indexes_ready, mark_indexes_ready, reset_indexes_ready

if TYPE_CHECKING:
    from aerospike_sdk import Key

VECTOR_TYPE = VectorType.AEROSPIKE
DEFAULT_TOP_K = 4
PUSHDOWN_TOP_K_CAP = 1000
WRITE_CHUNK = 200
DELETE_CHUNK = 500
INDEX_FIELDS = (flt.DATASET_BIN,)
SCORE_BIN = "score"
FLOAT32_MAX = 3.4028234663852886e38
FLOAT32_HALF_MIN_SUBNORMAL = 2.0**-150
MAX_VECTOR_DIMENSIONS = 65_536
INDEX_READY_STATE = "RW"
INDEX_READY_TIMEOUT_SECONDS = 30.0
INDEX_READY_POLL_SECONDS = 0.2
DIMENSION_METADATA_SET = "dify_vector_metadata"
DIMENSION_BIN = "dimension"


def _is_json(value: Any) -> bool:
    if value is None or isinstance(value, (str, bool, int, float)):
        return True
    if isinstance(value, (list, tuple)):
        return all(_is_json(v) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _is_json(v) for k, v in value.items())
    return False


def _validate_vector(vector: Any) -> int:
    """Return the dimension of a vector that remains nonzero in the SDK's float32 format."""
    if not isinstance(vector, (list, tuple)) or not vector:
        raise ValueError("embedding must be a non-empty list of numbers")
    if len(vector) > MAX_VECTOR_DIMENSIONS:
        raise ValueError(f"embedding dimension {len(vector)} exceeds the maximum of {MAX_VECTOR_DIMENSIONS}")
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in vector):
        raise ValueError("embedding must contain only numbers")
    if not all(abs(x) <= FLOAT32_MAX for x in vector):
        raise ValueError("embedding values must be finite and within float32 range")
    if not any(abs(x) > FLOAT32_HALF_MIN_SUBNORMAL for x in vector):
        raise ValueError("embedding must not be zero-magnitude in float32")
    return len(vector)


def _validate_top_k(top_k: Any) -> int:
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k <= 0:
        raise ValueError("top_k must be a positive integer")
    return top_k


def _validate_threshold(threshold: Any) -> float:
    if threshold is None:
        return 0.0
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        raise TypeError("score_threshold must be a number")
    if not math.isfinite(threshold):
        raise ValueError("score_threshold must be finite")
    return float(threshold)


class AerospikeVector(BaseVector):
    def __init__(self, collection_name: str, dataset_id: str, config: AerospikeConfig | None = None):
        """Bind a collection, a dataset identity, and validated settings without
        connecting to the server.

        Preconditions: ``dataset_id`` is the owning dataset's unique id and
        ``collection_name`` the bound collection; the pair — encoded by
        ``_scope`` — scopes every key, bin, and query, since collections can
        be shared across datasets and dataset ids can be reused across
        collections.
        """
        super().__init__(collection_name)
        self._dataset_id = dataset_id
        self._config = config or load_dify_config()

    @property
    def dataset_id(self) -> str:
        return self._dataset_id

    # -- connection (lazy: constructing an adapter never touches the server) --

    @property
    def session(self):
        return get_session(self._config)

    @property
    def _dataset(self):
        from aerospike_sdk import DataSet

        return DataSet.of(self._config.namespace, self._config.set_)

    @property
    def _scope(self) -> str:
        """Collision-free scope token binding ``collection_name`` and ``dataset_id``.

        Length-prefixing both identifiers prevents ambiguity even when either
        value contains colons.
        """
        return f"{len(self.collection_name)}:{self.collection_name}:{len(self._dataset_id)}:{self._dataset_id}"

    def _pk(self, doc_id: str) -> str:
        return f"{self._scope}:{doc_id}"

    def _strip(self, pk: str) -> str:
        return pk[len(self._scope) + 1 :]

    def _scoped_query(self, *exprs):
        self._ensure_indexes_once()
        query = self.session.query(self._dataset).filter(flt.dataset_filter(self._scope))
        for expr in exprs:
            query = query.where(expr)
        if self._config.rps:
            query = query.records_per_second(self._config.rps)
        return query

    @contextlib.contextmanager
    def _scoped_rows(self, query) -> Generator[Iterator]:
        """Yield the query's OK rows and always close its record stream.

        Failed rows must surface as errors — silently dropping them would
        make delete/lookup report success over a partial result set.

        Preconditions: ``query`` is a scoped query whose ``execute()`` returns
        a closable record stream.
        Postcondition: ``stream.close()`` runs exactly once when the ``with``
        block exits — on full consumption, early abandonment, or failure. The
        close lives in this context manager rather than a ``finally`` inside
        the row generator, because a suspended generator's ``finally`` would
        only run at GC.
        """
        stream = query.execute()
        try:
            yield self._ok_rows(stream)
        finally:
            stream.close()

    @staticmethod
    def _ok_rows(stream) -> Iterator:
        for row in stream:
            if not row.is_ok:
                row.or_raise()
            if row.record is not None:
                yield row

    def get_type(self) -> str:
        return VECTOR_TYPE

    # -- index setup --------------------------------------------------------

    _index_lock = threading.Lock()

    def _ensure_indexes_once(self) -> None:
        """Create the shared indexes at most once per live connection;
        every scoped query path goes through here so reads before the first
        create still see the index. Readiness lives on the (config, pid)
        connection entry, so a reconnect after ``close_all`` re-runs the
        bootstrap. Readiness is verified against server-side index state, so
        it is safe across processes: ``mark_indexes_ready`` runs only after
        ``_ensure_indexes`` observes every index in a ready state."""
        if not indexes_ready(self._config):
            with AerospikeVector._index_lock:
                if not indexes_ready(self._config):
                    session = self.session
                    self._ensure_indexes()
                    mark_indexes_ready(self._config, session)

    def _ensure_indexes(self) -> None:
        """Create any missing shared indexes, then verify every one — whether
        created by us, created concurrently by another process, or
        pre-existing — matches the expected definition and has reached the
        ready state before returning.

        Postcondition: on return, each ``INDEX_FIELDS`` index exists with the
        expected set/bin/type and reports ``INDEX_READY_STATE``; a still
        building index is never treated as ready (``wait_till_complete_blocking``
        only blocks the creating process), so callers in other processes wait
        on the server-reported state via ``_wait_index_ready``.
        """
        cfg = self._config
        existing = {idx.get("name") for idx in self._namespace_index_entries() if idx.get("set") == cfg.set_}
        for field in (field for field in INDEX_FIELDS if f"{cfg.set_}_{field}_idx" not in existing):
            name = f"{cfg.set_}_{field}_idx"
            try:
                self.session.index(self._dataset).on_bin(field).named(
                    name
                ).string().create().wait_till_complete_blocking()
            except Exception as exc:
                if "already" not in str(exc).lower() and "exists" not in str(exc).lower():
                    raise
                if not self._index_exists(name, field):
                    raise
                # concurrent setup or same-name index: the existing one must be ours
        for field in INDEX_FIELDS:
            name = f"{cfg.set_}_{field}_idx"
            self._check_index_type(name, field)
            self._wait_index_ready(name, field)

    def _namespace_index_entries(self) -> list[dict]:
        """Return server-reported secondary indexes for this adapter's namespace.

        Preconditions: the session exposes the SDK's info API and the server
        accepts the ``sindex-list`` command. Postcondition: every returned entry
        is scoped to ``self._config.namespace``; entries in other namespaces are
        excluded before name-based deduplication can discard a same-named local
        index. Failure behavior: SDK/server info errors propagate unchanged.
        """
        cfg = self._config
        return [
            idx for idx in self.session.info().secondary_indexes(cfg.namespace) if idx.get("namespace") == cfg.namespace
        ]

    def _index_entries(self, name: str) -> list[dict]:
        """All namespace-scoped index entries named ``name``.

        Preconditions: ``name`` is an Aerospike index name. Postcondition: the
        result contains only entries in this adapter's namespace; index names in
        other namespaces are unrelated and cannot shadow or conflict with these
        entries.
        """
        return [idx for idx in self._namespace_index_entries() if idx.get("name") == name]

    def _index_exists(self, name: str, bin_name: str) -> bool:
        cfg = self._config
        return any(idx.get("set") == cfg.set_ and idx.get("bin") == bin_name for idx in self._index_entries(name))

    def _check_index_type(self, name: str, bin_name: str) -> None:
        cfg = self._config
        for idx in self._index_entries(name):
            bad_set = idx.get("set") not in (None, cfg.set_)
            bad_bin = idx.get("bin") not in (None, bin_name)
            bad_type = str(idx.get("type", "string")).lower() not in ("string", "text")
            if bad_set or bad_bin or bad_type:
                raise RuntimeError(f"secondary index {name!r} exists with a conflicting definition")

    def _index_state(self, name: str, bin_name: str) -> str | None:
        """Server-reported state of our index entry, or ``None`` when no entry
        matches our namespace/set/bin. An entry without a ``state`` key, or with
        an empty ``state`` value, is treated as ready: older servers/SDKs do not
        report one, and their indexes are usable once listed."""
        cfg = self._config
        for idx in self._index_entries(name):
            if idx.get("set") == cfg.set_ and idx.get("bin") == bin_name:
                return idx.get("state") or INDEX_READY_STATE
        return None

    def _wait_index_ready(self, name: str, bin_name: str) -> None:
        """Poll ``_index_state`` until the index reports ``INDEX_READY_STATE``.

        Postcondition: returns only when the state is ready; a missing entry
        keeps polling. Failure behaviour: raises ``RuntimeError`` after
        ``INDEX_READY_TIMEOUT_SECONDS`` naming the index and last state.
        """
        deadline = time.monotonic() + INDEX_READY_TIMEOUT_SECONDS
        state = self._index_state(name, bin_name)
        while state != INDEX_READY_STATE and time.monotonic() < deadline:
            time.sleep(INDEX_READY_POLL_SECONDS)
            state = self._index_state(name, bin_name)
        if state != INDEX_READY_STATE:
            raise RuntimeError(
                f"secondary index {name!r} did not become ready within "
                f"{INDEX_READY_TIMEOUT_SECONDS:g}s (last state: {state})"
            )

    def _with_index_recovery(self, operation):
        """Run ``operation`` (a self-contained scoped-query pipeline), rebuilding
        the shared indexes and retrying once when it fails because an index is
        missing.

        Why: index readiness is cached per live connection, so a server wipe,
        drop, or recreation behind running processes leaves the cache stale and
        every scoped query fails with ``INDEX_NOT_FOUND`` until restart. The
        failure itself is the stale-cache signal: resetting readiness forces
        the bootstrap to re-verify server state and recreate what is missing,
        after which the retry succeeds — no process restart needed.

        Precondition: ``operation`` is idempotent under retry — true of every
        scoped-query pipeline here: reads and probes are pure, deletes treat
        an absent key as success, and a first attempt that fails never
        completed its query.
        Postcondition: returns ``operation``'s result. Failure behaviour: a
        non-index error, or an index error on the retry, propagates unchanged;
        recovery runs at most once per call.
        """
        from aerospike_sdk import ResultCode
        from aerospike_sdk.exceptions import AerospikeError, ServerError

        # Row failures are SDK exceptions; stream iteration can raise native server errors.
        try:
            return operation()
        except (AerospikeError, ServerError) as exc:
            if exc.result_code != ResultCode.INDEX_NOT_FOUND:
                raise
        reset_indexes_ready(self._config)
        self._ensure_indexes_once()
        return operation()

    # -- writes ---------------------------------------------------------------

    def _prepare(self, documents: list[Document], embeddings: list[list[float]]) -> list[tuple[str, dict]]:
        if len(documents) != len(embeddings):
            raise ValueError(f"documents ({len(documents)}) and embeddings ({len(embeddings)}) length mismatch")
        dims = {_validate_vector(e) for e in embeddings}
        if len(dims) > 1:
            raise ValueError("embeddings in one call must share one dimension")
        prepared: dict[str, dict] = {}
        for doc, embedding in zip(documents, embeddings, strict=True):
            metadata = dict(doc.metadata or {})
            doc_id = metadata.get("doc_id")
            if not isinstance(doc_id, str) or not doc_id:
                raise ValueError("every document needs a non-empty string metadata['doc_id']")
            if not _is_json(metadata):
                raise TypeError("metadata values must be JSON-compatible")
            parent = metadata.get(flt.DOCUMENT_BIN)
            if parent is not None and not isinstance(parent, str):
                raise TypeError("metadata['document_id'] must be a string")
            bins: dict[str, Any] = {
                flt.CONTENT_BIN: doc.page_content,
                flt.METADATA_BIN: metadata,
                flt.VECTOR_BIN: list(embedding),
                flt.DATASET_BIN: self._scope,
            }
            if parent is not None:
                bins[flt.DOCUMENT_BIN] = parent
            prepared.pop(doc_id, None)  # repeated doc_id in one call: last one wins
            prepared[doc_id] = bins
        return list(prepared.items())

    def _write(self, items: list[tuple[str, dict]]) -> list[str]:
        """Replace whole records in chunks of ``WRITE_CHUNK`` and return the written ids.

        Precondition: ``items`` was produced by ``_prepare`` (validated, unique ids).
        Postcondition: every id is returned only after its chunk's chained batch write
        fully succeeded; a failed chunk raises ``AerospikeError`` and earlier chunks
        stay written. Each record uses the public ``replace`` verb, so omitted bins
        from a prior version do not survive replacement.
        """
        from aerospike_sdk import Vector
        from aerospike_sdk.exceptions import AerospikeError

        session = self.session
        dataset = self._dataset
        written: list[str] = []
        for start in range(0, len(items), WRITE_CHUNK):
            chunk = items[start : start + WRITE_CHUNK]
            chain = None
            for doc_id, bins in chunk:
                key = dataset.id(self._pk(doc_id))
                payload = {**bins, flt.VECTOR_BIN: Vector(bins[flt.VECTOR_BIN])}
                chain = session.replace(key) if chain is None else chain.replace(key)
                chain.put(payload)
            assert chain is not None
            results = list(chain.execute())
            failures = [row for row in results if not row.is_ok]
            if failures:
                first = failures[0]
                first_key = first.key.value
                if first.exception is not None:
                    raise AerospikeError(
                        f"batch write failed for {len(failures)}/{len(results)} keys "
                        f"(first: {first_key} {first.exception})",
                        result_code=first.exception.result_code,
                        in_doubt=first.exception.in_doubt,
                    ) from first.exception
                raise AerospikeError(
                    f"batch write failed for {len(failures)}/{len(results)} keys "
                    f"(first: {first_key} {first.server_message or first.result_code})",
                    result_code=first.result_code,
                    in_doubt=first.in_doubt,
                )
            written.extend(doc_id for doc_id, _ in chunk)
        return written

    def _dimension_key(self) -> Key:
        """Primary key for this dataset's dimension declaration.

        The declaration lives outside the vector set so scope-filtered vector
        queries never return it. The user key embeds the configured vector set
        length and name before the scope token, keeping the key unambiguous even
        when any of the values contains a colon.
        """
        from aerospike_sdk import DataSet

        vector_set = self._config.set_
        return DataSet.of(self._config.namespace, DIMENSION_METADATA_SET).id(
            f"dimension:{len(vector_set)}:{vector_set}:{self._scope}"
        )

    def _read_declared_dimension(self) -> int | None:
        """Return this dataset's declared dimension, or ``None`` when undeclared.

        Uses only a primary-key read. Postcondition: a malformed declaration —
        a missing bin, non-integer value, or non-positive dimension — raises
        ``RuntimeError`` rather than being interpreted as absence or consent.
        """
        from aerospike_sdk import ResultCode
        from aerospike_sdk.exceptions import AerospikeError

        try:
            record = self.session.get(self._dimension_key(), bins=[DIMENSION_BIN])
        except AerospikeError as exc:
            if exc.result_code == ResultCode.KEY_NOT_FOUND_ERROR:
                return None
            raise
        dimension = record.bins.get(DIMENSION_BIN)
        if isinstance(dimension, bool) or not isinstance(dimension, int) or dimension <= 0:
            raise RuntimeError(f"dimension metadata for dataset {self._dataset_id!r} is malformed")
        return dimension

    @staticmethod
    def _require_dimension(declared: int, new: int) -> None:
        if declared != new:
            raise ValueError(f"embedding dimension {new} does not match the {declared} declared for this dataset")

    def _claim_dimension(self, dimension: int) -> None:
        """Declare ``dimension`` once for this dataset, or verify the declaration.

        The first writer uses a create-only primary-key write. That write is the
        atomic concurrency mechanism: simultaneous first writers cannot overwrite
        one another, and losers read the winner's declaration. Steady-state
        writes use one primary-key read and no secondary index or query path.

        Postcondition: returns only when the declared dimension equals
        ``dimension``. Failure behaviour: raises ``ValueError`` for a mismatch;
        a vector-write failure after a successful first declaration leaves the
        declaration intact because dimensions are fixed until ``delete()``.
        """
        from aerospike_sdk import ResultCode
        from aerospike_sdk.exceptions import AerospikeError

        declared = self._read_declared_dimension()
        if declared is not None:
            self._require_dimension(declared, dimension)
            return
        try:
            stream = self.session.insert(self._dimension_key()).put({DIMENSION_BIN: dimension}).execute()
            try:
                for row in stream:
                    if not row.is_ok:
                        row.or_raise()
            finally:
                stream.close()
        except AerospikeError as exc:
            if exc.result_code != ResultCode.KEY_EXISTS_ERROR:
                raise
            declared = self._read_declared_dimension()
            if declared is None:
                raise RuntimeError(
                    f"dimension metadata for dataset {self._dataset_id!r} disappeared while claiming it"
                ) from exc
            self._require_dimension(declared, dimension)

    def _check_dimension(self, items: list[tuple[str, dict]]) -> None:
        """Claim the batch's embedding dimension before any vector write.

        Preconditions: ``items`` was produced by ``_prepare``, so every vector
        in a non-empty batch has one validated shared dimension. Empty batches
        declare nothing. Postcondition: on return the dataset's declared
        dimension equals the batch dimension; failure leaves no vector records
        from this call written, though a first-time declaration may remain.
        """
        if not items:
            return
        self._claim_dimension(len(items[0][1][flt.VECTOR_BIN]))

    def create(self, texts: list[Document], embeddings: list[list[float]], **kwargs) -> list[str]:
        """Create records after index bootstrap, validation, and dimension claiming.

        Preconditions: ``texts`` and ``embeddings`` satisfy ``_prepare``; a
        non-empty batch shares one dimension. Postcondition: returns the ids
        whose chunks fully wrote. Failure behaviour: validation and dimension
        mismatches prevent this call's vector writes; an index or batch-write
        failure propagates, earlier chunks may remain written, and a successful
        first dimension declaration may remain even if no vector write completes.
        """
        items = self._prepare(texts, embeddings)
        self._ensure_indexes_once()
        self._check_dimension(items)
        return self._write(items)

    def add_texts(self, documents: list[Document], embeddings: list[list[float]], **kwargs) -> list[str]:
        """Write documents and return the ids actually written.

        Repeated ids in one call collapse to one record (last wins), so they
        appear once. Dimension validation uses the dataset's primary-key
        metadata record; it does not use the secondary-index query path.
        Preconditions and failure behaviour match ``create``: mismatches occur
        before vector writes, while a batch-write failure can leave earlier
        chunks written and a first-time dimension declaration intact.
        """
        items = self._prepare(documents, embeddings)
        self._check_dimension(items)
        return self._write(items)

    # -- key operations --------------------------------------------------------

    def text_exists(self, id: str) -> bool:
        from aerospike_sdk import ResultCode
        from aerospike_sdk.exceptions import AerospikeError

        try:
            self.session.get(self._dataset.id(self._pk(id)), bins=[flt.DATASET_BIN])
            return True
        except AerospikeError as exc:
            if exc.result_code == ResultCode.KEY_NOT_FOUND_ERROR:
                return False
            raise

    def _delete_key_objects(self, keys_to_delete: list[Key]) -> None:
        """Delete whole records in chunks of ``DELETE_CHUNK``, surfacing
        per-key failures the result stream carries instead of raising.

        Precondition: every item is a fully qualified SDK key in its target set.
        Postcondition: returns only when every key was deleted or absent — a
        ``KEY_NOT_FOUND_ERROR`` row counts as success (deletes are idempotent).
        A real failure row (``is_ok`` false with any other result code, or an
        embedded exception — ``result_code`` alone is misleading on exception
        rows) raises ``AerospikeError`` naming the first failed key; earlier
        chunks stay deleted, later chunks are not attempted, and retry is
        idempotent-safe.
        """
        from aerospike_sdk import ResultCode
        from aerospike_sdk.exceptions import AerospikeError

        for start in range(0, len(keys_to_delete), DELETE_CHUNK):
            keys = keys_to_delete[start : start + DELETE_CHUNK]
            rows = list(self.session.delete(*keys).execute())
            failures = [row for row in rows if not row.is_ok and row.result_code != ResultCode.KEY_NOT_FOUND_ERROR]
            if failures:
                first = failures[0]
                first_key = first.key.value
                if first.exception is not None:
                    raise AerospikeError(
                        f"batch delete failed for {len(failures)}/{len(rows)} keys "
                        f"(first: {first_key} {first.exception})",
                        result_code=first.exception.result_code,
                        in_doubt=first.exception.in_doubt,
                    ) from first.exception
                raise AerospikeError(
                    f"batch delete failed for {len(failures)}/{len(rows)} keys "
                    f"(first: {first_key} {first.server_message or first.result_code})",
                    result_code=first.result_code,
                    in_doubt=first.in_doubt,
                )

    def _delete_keys(self, pks: list[str]) -> None:
        """Delete vector-set records by their primary-key strings."""
        dataset = self._dataset
        for start in range(0, len(pks), DELETE_CHUNK):
            self._delete_key_objects([dataset.id(pk) for pk in pks[start : start + DELETE_CHUNK]])

    def delete_by_ids(self, ids: list[str]) -> None:
        self._delete_keys([self._pk(i) for i in ids])

    def _pks_where(self, *exprs) -> list[str]:
        def scan() -> list[str]:
            query = self._scoped_query(*exprs).bins([flt.DATASET_BIN])
            with self._scoped_rows(query) as rows:
                return [str(row.record.key.value) for row in rows]

        return self._with_index_recovery(scan)

    def _delete_where(self, *exprs) -> None:
        """Delete every record in this dataset's scope matching ``exprs``
        without materializing the scope's key list.

        Streams a key-only scoped query and flushes buffers of
        ``DELETE_CHUNK`` primary keys through ``_delete_keys`` while the query
        is still open (deleting mid-stream does not disturb the scan). Memory
        stays O(``DELETE_CHUNK``) plus the client's bounded recordset queue.
        Postcondition: on return, every matched record is deleted and the
        query stream is closed. Failure behaviour: a failing chunk raises via
        ``_delete_keys``, closes the stream, and stops the scan; earlier
        chunks stay deleted and retry is idempotent-safe.
        """

        def scan_delete() -> None:
            query = self._scoped_query(*exprs).bins([flt.DATASET_BIN])
            buffer: list[str] = []
            with self._scoped_rows(query) as rows:
                for row in rows:
                    buffer.append(str(row.record.key.value))
                    if len(buffer) >= DELETE_CHUNK:
                        self._delete_keys(buffer)
                        buffer = []
                if buffer:
                    self._delete_keys(buffer)

        self._with_index_recovery(scan_delete)

    @override
    def get_ids_by_metadata_field(self, key: str, value: Any) -> list[str]:
        return [self._strip(pk) for pk in self._pks_where(flt.metadata_field_expr(key, value))]

    def delete_by_metadata_field(self, key: str, value: Any) -> None:
        self._delete_where(flt.metadata_field_expr(key, value))

    def _delete_dimension_marker(self) -> None:
        """Delete this dataset's dimension declaration by primary key."""
        self._delete_key_objects([self._dimension_key()])

    def delete(self) -> None:
        """Delete this dataset's vectors and explicitly reset its dimension declaration.

        Precondition: callers using ``delete`` as a dimension reset must quiesce
        concurrent writes for the dataset; Aerospike cannot make the multi-key
        vector scan/delete and metadata delete one cross-record transaction.
        Postcondition: on success, matched vector records and the dimension
        declaration are absent. Failure behaviour: vector-delete failure leaves
        the declaration intact; metadata-delete failure leaves it declared, and
        retrying ``delete`` is idempotent-safe.
        """
        self._delete_where()
        self._delete_dimension_marker()

    # -- search ------------------------------------------------------------------

    def search_by_full_text(self, query: str, **kwargs: Any) -> list[Document]:
        return []

    def search_by_vector(self, query_vector: list[float], **kwargs: Any) -> list[Document]:
        top_k = _validate_top_k(kwargs.get("top_k", DEFAULT_TOP_K))
        threshold = _validate_threshold(kwargs.get("score_threshold"))
        _validate_vector(query_vector)
        doc_ids = list(kwargs.get("document_ids_filter") or [])
        exprs = [flt.document_ids_expr(list(dict.fromkeys(doc_ids)))] if doc_ids else []
        scored = self._scored_candidates(query_vector, exprs, top_k)
        return [self._to_document(bins, score) for score, bins in scored if score >= threshold]

    def _project_search(self, query, query_vector: list[float]):
        """Apply the score projection and content/metadata reads to ``query``.

        Preconditions: ``query_vector`` is validated and ``query`` is the scoped
        candidate query. Postcondition: returned rows include ``score`` only when
        the server can evaluate vector distance; unevaluable rows are omitted by
        the SDK default because ``ignore_eval_failure`` is not enabled.
        """
        from aerospike_sdk import Exp, Vector, VectorDistanceMetric

        score = Exp.vector_distance(
            VectorDistanceMetric.COSINE_SIMILARITY,
            Vector(list(query_vector)),
            Exp.vector_bin(flt.VECTOR_BIN),
        )
        return query.bin(SCORE_BIN).select_from(score).bin(flt.CONTENT_BIN).get().bin(flt.METADATA_BIN).get()

    def _scored_candidates(self, query_vector: list[float], exprs: list, top_k: int) -> list[tuple[float, dict]]:
        """Scored ``(score, bins)`` pairs via server-side pushdown or the
        streaming top-N path.

        Postcondition: the underlying record stream is closed before return,
        including when ranking raises.
        """
        from aerospike_sdk import BinDataType, Order

        def scan() -> list[tuple[float, dict]]:
            query = self._project_search(self._scoped_query(*exprs), query_vector)
            if top_k <= PUSHDOWN_TOP_K_CAP:
                ranked = query.order_by(SCORE_BIN, BinDataType.DOUBLE, Order.DESC).top_k(top_k)
                with self._scoped_rows(ranked) as rows:
                    return [(s, b) for s, b in map(self._row_score, rows)]
            with self._scoped_rows(query) as rows:
                return self._stream_top_k(rows, top_k)

        return self._with_index_recovery(scan)

    def _stream_top_k(self, rows: Iterator, top_k: int) -> list[tuple[float, dict]]:
        """Streaming bounded top-N selection used when ``top_k`` exceeds the
        SDK's server-side pushdown cap.

        Preconditions: ``rows`` yields OK query rows whose bins contain a
        ``SCORE_BIN`` value; ``top_k`` is positive.
        Postcondition: returns at most ``top_k`` ``(score, bins)`` pairs
        sorted by score descending; memory stays O(``top_k``) — a size-``
        top_k`` min-heap is the only retained structure. Equal-score ordering
        and boundary membership are unspecified. ``AEROSPIKE_MAX_CANDIDATES``
        bounds the scan cost: more scanned rows than the cap raises
        ``RuntimeError``.
        """
        cap = self._config.max_candidates
        heap: list[tuple[float, int, dict]] = []
        for scanned, row in enumerate(rows, start=1):
            if cap is not None and scanned > cap:
                raise RuntimeError(f"search exceeded AEROSPIKE_MAX_CANDIDATES ({cap})")
            score, bins = self._row_score(row)
            if len(heap) < top_k:
                heapq.heappush(heap, (score, scanned, bins))
            else:
                heapq.heappushpop(heap, (score, scanned, bins))
        return [(score, bins) for score, _, bins in sorted(heap, reverse=True)]

    @staticmethod
    def _row_score(row) -> tuple[float, dict]:
        """Extract the computed score from an OK row's bins.

        Precondition: ``row`` is an OK row with a record.
        Postcondition: returns (score, remaining bins) without mutating
        ``row.record.bins``. Failure behaviour: raises ``RuntimeError``
        naming the record key when the score bin is absent.
        """
        bins = dict(row.record.bins)
        if SCORE_BIN not in bins:
            raise RuntimeError(f"search result for record {row.record.key.value!r} has no {SCORE_BIN!r} bin")
        return float(bins.pop(SCORE_BIN)), bins

    @staticmethod
    def _to_document(bins: dict, score: float) -> Document:
        metadata = dict(bins.get(flt.METADATA_BIN) or {})
        metadata["score"] = score
        return Document(page_content=bins.get(flt.CONTENT_BIN) or "", metadata=metadata)
