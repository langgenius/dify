import importlib
import json
import sys
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, nullcontext
from types import ModuleType, SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from core.rag.datasource.vdb.vector_integration_test_support import FakeModule
from core.rag.models.document import Document
from models.dataset import Dataset

if TYPE_CHECKING:
    from dify_vdb_opengauss.opengauss import OpenGauss, OpenGaussConfig


def _unpatched_execute_values(*args: object, **kwargs: object) -> None:
    del args, kwargs
    raise AssertionError("tests that insert rows must patch psycopg2.extras.execute_values")


def _build_fake_psycopg2_modules() -> dict[str, FakeModule]:
    psycopg2 = FakeModule("psycopg2")
    psycopg2.__path__ = []
    psycopg2_extras = FakeModule("psycopg2.extras")
    psycopg2_pool = FakeModule("psycopg2.pool")

    class SimpleConnectionPool:
        def __init__[**P](self, *args: P.args, **kwargs: P.kwargs) -> None:
            self.args = args
            self.kwargs = kwargs

    psycopg2_pool.SimpleConnectionPool = SimpleConnectionPool
    psycopg2_extras.execute_values = _unpatched_execute_values

    psycopg2.pool = psycopg2_pool
    psycopg2.extras = psycopg2_extras
    return {
        "psycopg2": psycopg2,
        "psycopg2.pool": psycopg2_pool,
        "psycopg2.extras": psycopg2_extras,
    }


class _RecordingCursor:
    """In-memory DB-API cursor that records SQL, replays rows and can fail on ``execute``."""

    def __init__(
        self,
        rows: Sequence[tuple[object, ...]] = (),
        *,
        fetchone_result: tuple[object, ...] | None = None,
    ) -> None:
        self._rows = list(rows)
        self.fetchone_result = fetchone_result
        self.execute_error: Exception | None = None
        self.executed_sql: list[str] = []
        self.executed_params: list[object] = []
        self.closed = False

    def __iter__(self) -> Iterator[tuple[object, ...]]:
        return iter(self._rows)

    def execute(self, query: str, parameters: object = None) -> None:
        self.executed_sql.append(query)
        self.executed_params.append(parameters)
        if self.execute_error is not None:
            raise self.execute_error

    def fetchone(self) -> tuple[object, ...] | None:
        return self.fetchone_result

    def close(self) -> None:
        self.closed = True

    def replace_rows(self, rows: Sequence[tuple[object, ...]]) -> None:
        self._rows = list(rows)
        self.executed_sql.clear()
        self.executed_params.clear()


class _RecordingConnection:
    def __init__(self, cursor: _RecordingCursor) -> None:
        self._cursor = cursor
        self.commits = 0

    def cursor(self) -> _RecordingCursor:
        return self._cursor

    def commit(self) -> None:
        self.commits += 1


class _RecordingPool:
    """Stands in for ``SimpleConnectionPool``: records its arguments and every connection handed back."""

    def __init__(self, connection: _RecordingConnection) -> None:
        self.connection = connection
        self.args: tuple[object, ...] = ()
        self.kwargs: dict[str, object] = {}
        self.checkouts = 0
        self.returned: list[_RecordingConnection] = []

    def getconn(self) -> _RecordingConnection:
        self.checkouts += 1
        return self.connection

    def putconn(self, connection: _RecordingConnection) -> None:
        self.returned.append(connection)


class _RedisCache:
    """Serves the ``lock``/``get``/``set`` calls the collection and index setup make on the Redis client."""

    def __init__(self, preset: Sequence[str] = ()) -> None:
        self.values: dict[str, tuple[object, int | None]] = dict.fromkeys(preset, (1, None))
        self.locks: list[tuple[str, int]] = []

    def lock(self, name: str, timeout: int) -> AbstractContextManager[None]:
        self.locks.append((name, timeout))
        return nullcontext()

    def get(self, key: str) -> object:
        cached = self.values.get(key)
        return cached[0] if cached else None

    def set(self, key: str, value: object, ex: int | None = None) -> None:
        self.values[key] = (value, ex)


@pytest.fixture
def opengauss_module(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    for name, module in _build_fake_psycopg2_modules().items():
        monkeypatch.setitem(sys.modules, name, module)

    import dify_vdb_opengauss.opengauss as module

    return importlib.reload(module)


def _config(module: ModuleType, *, enable_pq: bool = False) -> "OpenGaussConfig":
    return module.OpenGaussConfig(
        host="localhost",
        port=6600,
        user="postgres",
        password="password",
        database="dify",
        min_connection=1,
        max_connection=5,
        enable_pq=enable_pq,
    )


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("host", "", "config OPENGAUSS_HOST is required"),
        ("port", 0, "config OPENGAUSS_PORT is required"),
        ("user", "", "config OPENGAUSS_USER is required"),
        ("password", "", "config OPENGAUSS_PASSWORD is required"),
        ("database", "", "config OPENGAUSS_DATABASE is required"),
        ("min_connection", 0, "config OPENGAUSS_MIN_CONNECTION is required"),
        ("max_connection", 0, "config OPENGAUSS_MAX_CONNECTION is required"),
    ],
)
def test_opengauss_config_validation(opengauss_module: ModuleType, field: str, value: str | int, message: str) -> None:
    values = _config(opengauss_module).model_dump()
    values[field] = value

    with pytest.raises(ValidationError, match=message):
        opengauss_module.OpenGaussConfig.model_validate(values)


def test_opengauss_config_validation_rejects_min_greater_than_max(opengauss_module: ModuleType) -> None:
    values = _config(opengauss_module).model_dump()
    values["min_connection"] = 6
    values["max_connection"] = 5

    with pytest.raises(ValidationError, match="OPENGAUSS_MIN_CONNECTION should less than OPENGAUSS_MAX_CONNECTION"):
        opengauss_module.OpenGaussConfig.model_validate(values)


def _build_vector(
    module: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    cursor: _RecordingCursor,
    *,
    enable_pq: bool = False,
    cache: _RedisCache | None = None,
) -> tuple["OpenGauss", _RecordingPool]:
    """Construct ``OpenGauss`` normally, with its connection pool and Redis cache served from memory."""
    pool = _RecordingPool(_RecordingConnection(cursor))

    def _create_pool(*args: object, **kwargs: object) -> _RecordingPool:
        pool.args = args
        pool.kwargs = kwargs
        return pool

    monkeypatch.setattr(module.psycopg2.pool, "SimpleConnectionPool", _create_pool)
    if cache is not None:
        monkeypatch.setattr(module, "redis_client", cache)
    return module.OpenGauss("collection_1", _config(module, enable_pq=enable_pq)), pool


def test_init_builds_pool_from_config_and_sets_table_name(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    vector, pool = _build_vector(opengauss_module, monkeypatch, _RecordingCursor())

    assert vector.table_name == "embedding_collection_1"
    assert vector.get_type() == "opengauss"
    assert vector.pool is pool
    assert pool.args == (1, 5)
    assert pool.kwargs == {
        "host": "localhost",
        "port": 6600,
        "user": "postgres",
        "password": "password",
        "database": "dify",
    }


def test_create_index_with_pq_executes_pq_sql(opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _RecordingCursor()
    cache = _RedisCache()
    vector, pool = _build_vector(opengauss_module, monkeypatch, cursor, enable_pq=True, cache=cache)

    vector._create_index(1536)

    assert len(cursor.executed_sql) == 2
    assert "enable_pq=on, pq_m=384" in cursor.executed_sql[0]
    assert cursor.executed_sql[1] == "SET hnsw_earlystop_threshold = 320"
    assert cache.locks == [("vector_index_collection_1_lock", 60)]
    assert cache.values == {"vector_index_collection_1": (1, 3600)}
    assert pool.returned == [pool.connection]


def test_create_index_without_pq_executes_standard_index_sql(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    cursor = _RecordingCursor()
    vector, _ = _build_vector(opengauss_module, monkeypatch, cursor, cache=_RedisCache())

    vector._create_index(1536)

    assert len(cursor.executed_sql) == 1
    assert "embedding_cosine_embedding_collection_1_idx" in cursor.executed_sql[0]
    assert "enable_pq" not in cursor.executed_sql[0]


def test_create_index_skips_index_sql_for_large_dimension(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    cursor = _RecordingCursor()
    cache = _RedisCache()
    vector, _ = _build_vector(opengauss_module, monkeypatch, cursor, cache=cache)

    vector._create_index(3072)

    assert cursor.executed_sql == []
    assert cache.values == {"vector_index_collection_1": (1, 3600)}


def test_create_index_returns_early_on_cache_hit(opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _RecordingCursor()
    cache = _RedisCache(preset=["vector_index_collection_1"])
    vector, pool = _build_vector(opengauss_module, monkeypatch, cursor, cache=cache)

    vector._create_index(1536)

    assert pool.checkouts == 0
    assert cache.values == {"vector_index_collection_1": (1, None)}


def test_create_collection_cache_and_create_path(opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _RecordingCursor()
    cache = _RedisCache(preset=["vector_indexing_collection_1"])
    vector, _ = _build_vector(opengauss_module, monkeypatch, cursor, cache=cache)

    vector._create_collection(1536)
    assert cursor.executed_sql == []

    cache.values.clear()
    vector._create_collection(1536)

    assert len(cursor.executed_sql) == 1
    assert "CREATE TABLE IF NOT EXISTS embedding_collection_1" in cursor.executed_sql[0]
    assert "vector(1536)" in cursor.executed_sql[0]
    assert cache.values == {"vector_indexing_collection_1": (1, 3600)}
    assert cache.locks == [("vector_indexing_collection_1_lock", 20)] * 2


def test_create_builds_collection_inserts_then_indexes(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    cursor = _RecordingCursor()
    cache = _RedisCache()
    vector, pool = _build_vector(opengauss_module, monkeypatch, cursor, cache=cache)
    inserted: list[tuple[str, list[tuple[object, ...]]]] = []

    def _record_values(cur: _RecordingCursor, sql: str, values: list[tuple[object, ...]]) -> None:
        cur.executed_sql.append(sql)
        inserted.append((sql, values))

    monkeypatch.setattr(opengauss_module.psycopg2.extras, "execute_values", _record_values)

    vector.create([Document(page_content="text", metadata={"doc_id": "seg-1"})], [[0.1, 0.2]])

    assert len(cursor.executed_sql) == 3
    assert "vector(2)" in cursor.executed_sql[0]
    assert cursor.executed_sql[1].startswith("INSERT INTO embedding_collection_1")
    assert "embedding_cosine_embedding_collection_1_idx" in cursor.executed_sql[2]
    assert inserted[0][1] == [("seg-1", "text", json.dumps({"doc_id": "seg-1"}), [0.1, 0.2])]
    assert cache.values == {
        "vector_indexing_collection_1": (1, 3600),
        "vector_index_collection_1": (1, 3600),
    }
    assert len(pool.returned) == 3


def test_add_texts_skips_documents_without_metadata(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    vector, _ = _build_vector(opengauss_module, monkeypatch, _RecordingCursor())
    inserted: list[tuple[str, list[tuple[object, ...]]]] = []
    monkeypatch.setattr(
        opengauss_module.psycopg2.extras,
        "execute_values",
        lambda cur, sql, values: inserted.append((sql, values)),
    )
    # Document.metadata cannot be None, so a plain record stands in for the metadata-less input add_texts skips.
    docs: list[Any] = [
        Document(page_content="text-1", metadata={"doc_id": "seg-1", "document_id": "d-1"}),
        SimpleNamespace(page_content="text-2", metadata=None),
    ]

    ids = vector.add_texts(docs, [[0.1], [0.2]])

    assert ids == ["seg-1"]
    assert inserted == [
        (
            "INSERT INTO embedding_collection_1 (id, text, meta, embedding) VALUES %s",
            [("seg-1", "text-1", json.dumps({"doc_id": "seg-1", "document_id": "d-1"}), [0.1])],
        )
    ]


def test_get_cursor_closes_commits_and_returns_connection(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    cursor = _RecordingCursor(fetchone_result=("seg-1",))
    vector, pool = _build_vector(opengauss_module, monkeypatch, cursor)

    assert vector.text_exists("seg-1") is True

    assert cursor.closed is True
    assert pool.connection.commits == 1
    assert pool.returned == [pool.connection]


def test_get_cursor_returns_connection_when_query_fails(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    cursor = _RecordingCursor()
    cursor.execute_error = RuntimeError("connection lost")
    vector, pool = _build_vector(opengauss_module, monkeypatch, cursor)

    with pytest.raises(RuntimeError, match="connection lost"):
        vector.text_exists("seg-1")

    assert cursor.closed is True
    assert pool.returned == [pool.connection]


def test_text_exists_and_get_by_ids(opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _RecordingCursor(fetchone_result=None)
    vector, _ = _build_vector(opengauss_module, monkeypatch, cursor)

    assert vector.text_exists("seg-1") is False
    assert cursor.executed_params == [("seg-1",)]

    cursor.replace_rows([({"doc_id": "1"}, "text-1"), ({"doc_id": "2"}, "text-2")])
    docs = vector.get_by_ids(["seg-1", "seg-2"])

    assert [doc.page_content for doc in docs] == ["text-1", "text-2"]
    assert [doc.metadata for doc in docs] == [{"doc_id": "1"}, {"doc_id": "2"}]
    assert cursor.executed_params == [(("seg-1", "seg-2"),)]


def test_delete_by_ids_short_circuits_with_empty_input(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    vector, pool = _build_vector(opengauss_module, monkeypatch, _RecordingCursor())

    vector.delete_by_ids([])

    assert pool.checkouts == 0


def test_delete_and_metadata_field_queries(opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _RecordingCursor()
    vector, _ = _build_vector(opengauss_module, monkeypatch, cursor)

    vector.delete_by_ids(["seg-1", "seg-2"])
    vector.delete_by_metadata_field("document_id", "doc-1")
    vector.delete()

    assert cursor.executed_sql == [
        "DELETE FROM embedding_collection_1 WHERE id IN %s",
        "DELETE FROM embedding_collection_1 WHERE meta->>%s = %s",
        "DROP TABLE IF EXISTS embedding_collection_1",
    ]
    assert cursor.executed_params == [(("seg-1", "seg-2"),), ("document_id", "doc-1"), None]


def test_search_by_vector_and_full_text(opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _RecordingCursor(
        [
            ({"doc_id": "1"}, "text-1", 0.1),
            ({"doc_id": "2"}, "text-2", 0.6),
        ]
    )
    vector, _ = _build_vector(opengauss_module, monkeypatch, cursor)

    docs = vector.search_by_vector([0.1, 0.2], top_k=2, score_threshold=0.5)

    assert len(docs) == 1
    assert docs[0].page_content == "text-1"
    assert docs[0].metadata["score"] == pytest.approx(0.9)
    assert "LIMIT 2" in cursor.executed_sql[0]
    assert cursor.executed_params == [(json.dumps([0.1, 0.2]),)]

    cursor.replace_rows([({"doc_id": "3"}, "full-text", 0.8)])
    full_docs = vector.search_by_full_text("hello world", top_k=2)

    assert [doc.page_content for doc in full_docs] == ["full-text"]
    assert full_docs[0].metadata["score"] == 0.8
    assert cursor.executed_params == [("'hello world'", "'hello world'")]


@pytest.mark.parametrize("method", ["search_by_vector", "search_by_full_text"])
def test_search_validates_top_k_before_querying(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch, method: str
) -> None:
    vector, pool = _build_vector(opengauss_module, monkeypatch, _RecordingCursor())
    query: object = [0.1, 0.2] if method == "search_by_vector" else "query"

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        getattr(vector, method)(query, top_k=0)

    assert pool.checkouts == 0


def test_opengauss_factory_uses_existing_or_generated_collection(
    opengauss_module: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    factory = opengauss_module.OpenGaussFactory()
    dataset_with_index = Dataset(
        id="dataset-1", index_struct=json.dumps({"vector_store": {"class_prefix": "EXISTING_COLLECTION"}})
    )
    dataset_without_index = Dataset(id="dataset-2")

    monkeypatch.setattr(opengauss_module.Dataset, "gen_collection_name_by_id", lambda _id: "AUTO_COLLECTION")
    monkeypatch.setattr(opengauss_module.dify_config, "OPENGAUSS_HOST", "localhost")
    monkeypatch.setattr(opengauss_module.dify_config, "OPENGAUSS_PORT", 6600)
    monkeypatch.setattr(opengauss_module.dify_config, "OPENGAUSS_USER", "postgres")
    monkeypatch.setattr(opengauss_module.dify_config, "OPENGAUSS_PASSWORD", "password")
    monkeypatch.setattr(opengauss_module.dify_config, "OPENGAUSS_DATABASE", "dify")
    monkeypatch.setattr(opengauss_module.dify_config, "OPENGAUSS_MIN_CONNECTION", 1)
    monkeypatch.setattr(opengauss_module.dify_config, "OPENGAUSS_MAX_CONNECTION", 5)
    monkeypatch.setattr(opengauss_module.dify_config, "OPENGAUSS_ENABLE_PQ", False)

    with patch.object(opengauss_module, "OpenGauss", return_value="vector") as vector_cls:
        result_1 = factory.init_vector(dataset_with_index, attributes=[], embeddings=MagicMock(), session=None)
        result_2 = factory.init_vector(dataset_without_index, attributes=[], embeddings=MagicMock(), session=None)

    assert result_1 == "vector"
    assert result_2 == "vector"
    assert vector_cls.call_args_list[0].kwargs["collection_name"] == "EXISTING_COLLECTION"
    assert vector_cls.call_args_list[1].kwargs["collection_name"] == "AUTO_COLLECTION"
    assert dataset_without_index.index_struct is not None
