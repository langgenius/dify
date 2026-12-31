import json
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from types import SimpleNamespace
from typing import Any, cast, override
from unittest.mock import MagicMock, patch

import dify_vdb_pgvector.pgvector as pgvector_module
import pytest
from dify_vdb_pgvector.pgvector import PGVector, PGVectorConfig

from core.rag.embedding.embedding_base import Embeddings
from core.rag.models.document import Document
from models.dataset import Dataset


class _UnusedEmbeddings(Embeddings):
    @override
    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        del texts
        raise AssertionError("factory must not use embeddings")

    @override
    def embed_multimodal_documents(self, multimodel_documents: list[dict[str, Any]]) -> list[list[float]]:
        del multimodel_documents
        raise AssertionError("factory must not use embeddings")

    @override
    def embed_query(self, text: str) -> list[float]:
        del text
        raise AssertionError("factory must not use embeddings")

    @override
    def embed_multimodal_query(self, multimodel_document: dict[str, Any]) -> list[float]:
        del multimodel_document
        raise AssertionError("factory must not use embeddings")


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
        self.connection: _RecordingConnection | None = None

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
        cursor.connection = self
        self.commits = 0
        self.rollbacks = 0

    def cursor(self) -> _RecordingCursor:
        return self._cursor

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1


class _RecordingPool:
    """Stands in for ``SimpleConnectionPool`` and records every connection handed back."""

    def __init__(self, connection: _RecordingConnection) -> None:
        self._connection = connection
        self.returned: list[_RecordingConnection] = []

    def getconn(self) -> _RecordingConnection:
        return self._connection

    def putconn(self, connection: _RecordingConnection) -> None:
        self.returned.append(connection)


class _CollectionCache:
    """Serves the ``lock``/``get``/``set`` calls ``_create_collection`` makes on the Redis client."""

    def __init__(self) -> None:
        self.values: dict[str, tuple[object, int | None]] = {}
        self.locks: list[tuple[str, int]] = []

    def lock(self, name: str, timeout: int) -> AbstractContextManager[None]:
        self.locks.append((name, timeout))
        return nullcontext()

    def get(self, key: str) -> object:
        cached = self.values.get(key)
        return cached[0] if cached else None

    def set(self, key: str, value: object, ex: int | None = None) -> None:
        self.values[key] = (value, ex)


def _build_vector(
    monkeypatch: pytest.MonkeyPatch, cursor: _RecordingCursor, *, pg_bigm: bool = False
) -> tuple[PGVector, _RecordingPool]:
    """Construct ``PGVector`` normally, with its connection pool served from memory."""
    pool = _RecordingPool(_RecordingConnection(cursor))
    monkeypatch.setattr(pgvector_module.psycopg2.pool, "SimpleConnectionPool", lambda *args, **kwargs: pool)
    vector = PGVector(
        collection_name="collection_1",
        config=PGVectorConfig(
            host="localhost",
            port=5432,
            user="test_user",
            password="test_password",
            database="test_db",
            min_connection=1,
            max_connection=5,
            pg_bigm=pg_bigm,
        ),
    )
    return vector, pool


class TestPGVector:
    def setup_method(self, method):
        self.config = PGVectorConfig(
            host="localhost",
            port=5432,
            user="test_user",
            password="test_password",
            database="test_db",
            min_connection=1,
            max_connection=5,
            pg_bigm=False,
        )
        self.collection_name = "test_collection"

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    def test_init(self, mock_pool_class):
        """Test PGVector initialization."""
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        pgvector = PGVector(self.collection_name, self.config)

        assert pgvector._collection_name == self.collection_name
        assert pgvector.table_name == f"embedding_{self.collection_name}"
        assert pgvector.get_type() == "pgvector"
        assert pgvector.pool is not None
        assert pgvector.pg_bigm is False
        assert pgvector.index_type == "hnsw"
        assert pgvector.index_hash is not None

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    def test_init_with_pg_bigm(self, mock_pool_class):
        """Test PGVector initialization with pg_bigm enabled."""
        config = PGVectorConfig(
            host="localhost",
            port=5432,
            user="test_user",
            password="test_password",
            database="test_db",
            min_connection=1,
            max_connection=5,
            pg_bigm=True,
        )
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        pgvector = PGVector(self.collection_name, config)

        assert pgvector.pg_bigm is True

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    @patch("dify_vdb_pgvector.pgvector.redis_client")
    def test_create_collection_basic(self, mock_redis, mock_pool_class):
        """Test basic collection creation."""
        # Mock Redis operations
        mock_lock = MagicMock()
        mock_lock.__enter__ = MagicMock()
        mock_lock.__exit__ = MagicMock()
        mock_redis.lock.return_value = mock_lock
        mock_redis.get.return_value = None
        mock_redis.set.return_value = None

        # Mock the connection pool
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        # Mock connection and cursor
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.fetchone.return_value = [1]  # vector extension exists

        pgvector = PGVector(self.collection_name, self.config)
        pgvector._create_collection(1536)

        # Verify SQL execution calls
        assert mock_cursor.execute.called

        # Check that CREATE TABLE was called with correct dimension
        create_table_calls = [call for call in mock_cursor.execute.call_args_list if "CREATE TABLE" in str(call)]
        assert len(create_table_calls) == 1
        assert "vector(1536)" in create_table_calls[0][0][0]

        # Check that CREATE INDEX was called (dimension <= 2000)
        create_index_calls = [
            call for call in mock_cursor.execute.call_args_list if "CREATE INDEX" in str(call) and "hnsw" in str(call)
        ]
        assert len(create_index_calls) == 1

        # Verify Redis cache was set
        mock_redis.set.assert_called_once()

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    @patch("dify_vdb_pgvector.pgvector.redis_client")
    def test_create_collection_with_large_dimension(self, mock_redis, mock_pool_class):
        """Test collection creation with dimension > 2000 (no HNSW index)."""
        # Mock Redis operations
        mock_lock = MagicMock()
        mock_lock.__enter__ = MagicMock()
        mock_lock.__exit__ = MagicMock()
        mock_redis.lock.return_value = mock_lock
        mock_redis.get.return_value = None
        mock_redis.set.return_value = None

        # Mock the connection pool
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        # Mock connection and cursor
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.fetchone.return_value = [1]  # vector extension exists

        pgvector = PGVector(self.collection_name, self.config)
        pgvector._create_collection(3072)  # Dimension > 2000

        # Check that CREATE TABLE was called
        create_table_calls = [call for call in mock_cursor.execute.call_args_list if "CREATE TABLE" in str(call)]
        assert len(create_table_calls) == 1
        assert "vector(3072)" in create_table_calls[0][0][0]

        # Check that HNSW index was NOT created (dimension > 2000)
        hnsw_index_calls = [call for call in mock_cursor.execute.call_args_list if "hnsw" in str(call)]
        assert len(hnsw_index_calls) == 0

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    @patch("dify_vdb_pgvector.pgvector.redis_client")
    def test_create_collection_with_pg_bigm(self, mock_redis, mock_pool_class):
        """Test collection creation with pg_bigm enabled."""
        config = PGVectorConfig(
            host="localhost",
            port=5432,
            user="test_user",
            password="test_password",
            database="test_db",
            min_connection=1,
            max_connection=5,
            pg_bigm=True,
        )

        # Mock Redis operations
        mock_lock = MagicMock()
        mock_lock.__enter__ = MagicMock()
        mock_lock.__exit__ = MagicMock()
        mock_redis.lock.return_value = mock_lock
        mock_redis.get.return_value = None
        mock_redis.set.return_value = None

        # Mock the connection pool
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        # Mock connection and cursor
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.fetchone.return_value = [1]  # vector extension exists

        pgvector = PGVector(self.collection_name, config)
        pgvector._create_collection(1536)

        # Check that pg_bigm index was created
        bigm_index_calls = [call for call in mock_cursor.execute.call_args_list if "gin_bigm_ops" in str(call)]
        assert len(bigm_index_calls) == 1

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    @patch("dify_vdb_pgvector.pgvector.redis_client")
    def test_create_collection_creates_vector_extension(self, mock_redis, mock_pool_class):
        """Test that vector extension is created if it doesn't exist."""
        # Mock Redis operations
        mock_lock = MagicMock()
        mock_lock.__enter__ = MagicMock()
        mock_lock.__exit__ = MagicMock()
        mock_redis.lock.return_value = mock_lock
        mock_redis.get.return_value = None
        mock_redis.set.return_value = None

        # Mock the connection pool
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        # Mock connection and cursor
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor
        # First call: vector extension doesn't exist
        mock_cursor.fetchone.return_value = None

        pgvector = PGVector(self.collection_name, self.config)
        pgvector._create_collection(1536)

        # Check that CREATE EXTENSION was called
        create_extension_calls = [
            call for call in mock_cursor.execute.call_args_list if "CREATE EXTENSION vector" in str(call)
        ]
        assert len(create_extension_calls) == 1

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    @patch("dify_vdb_pgvector.pgvector.redis_client")
    def test_create_collection_with_cache_hit(self, mock_redis, mock_pool_class):
        """Test that collection creation is skipped when cache exists."""
        # Mock Redis operations - cache exists
        mock_lock = MagicMock()
        mock_lock.__enter__ = MagicMock()
        mock_lock.__exit__ = MagicMock()
        mock_redis.lock.return_value = mock_lock
        mock_redis.get.return_value = 1  # Cache exists

        # Mock the connection pool
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        # Mock connection and cursor
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor

        pgvector = PGVector(self.collection_name, self.config)
        pgvector._create_collection(1536)

        # Check that no SQL was executed (early return due to cache)
        assert mock_cursor.execute.call_count == 0

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    @patch("dify_vdb_pgvector.pgvector.redis_client")
    def test_create_collection_with_redis_lock(self, mock_redis, mock_pool_class):
        """Test that Redis lock is used during collection creation."""
        # Mock Redis operations
        mock_lock = MagicMock()
        mock_lock.__enter__ = MagicMock()
        mock_lock.__exit__ = MagicMock()
        mock_redis.lock.return_value = mock_lock
        mock_redis.get.return_value = None
        mock_redis.set.return_value = None

        # Mock the connection pool
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        # Mock connection and cursor
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.fetchone.return_value = [1]  # vector extension exists

        pgvector = PGVector(self.collection_name, self.config)
        pgvector._create_collection(1536)

        # Verify Redis lock was acquired with correct lock name
        mock_redis.lock.assert_called_once_with("vector_collection_test_collection_hnsw_lock", timeout=20)

        # Verify lock context manager was entered and exited
        mock_lock.__enter__.assert_called_once()
        mock_lock.__exit__.assert_called_once()

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    @patch("dify_vdb_pgvector.pgvector.redis_client")
    def test_create_collection_with_diskann(self, mock_redis, mock_pool_class):
        """Test collection creation with DiskANN index enabled."""
        config = PGVectorConfig(
            host="localhost",
            port=5432,
            user="test_user",
            password="test_password",
            database="test_db",
            min_connection=1,
            max_connection=5,
            pg_bigm=False,
            index_type="diskann",
            diskann_extension="pg_diskann",
        )
        mock_lock = MagicMock()
        mock_lock.__enter__ = MagicMock()
        mock_lock.__exit__ = MagicMock()
        mock_redis.lock.return_value = mock_lock
        mock_redis.get.return_value = None
        mock_redis.set.return_value = None

        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.fetchone.side_effect = [[1], None]

        pgvector = PGVector(self.collection_name, config)
        pgvector._create_collection(3072)

        executed_sql = [call.args[0] for call in mock_cursor.execute.call_args_list]
        assert any(sql == "SELECT 1 FROM pg_extension WHERE extname = %s" for sql in executed_sql)
        assert any("CREATE EXTENSION IF NOT EXISTS pg_diskann CASCADE" in sql for sql in executed_sql)
        assert any("USING diskann (embedding vector_cosine_ops)" in sql for sql in executed_sql)
        assert any("product_quantized = true" in sql for sql in executed_sql)
        assert any("pq_param_num_chunks = 0" in sql for sql in executed_sql)
        assert not any("USING hnsw" in sql for sql in executed_sql)
        mock_redis.lock.assert_called_once_with("vector_collection_test_collection_diskann_lock", timeout=20)

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    @patch("dify_vdb_pgvector.pgvector.redis_client")
    def test_create_collection_with_vectorscale_diskann_extension(self, mock_redis, mock_pool_class):
        """Test DiskANN can be provided by pgvectorscale."""
        config = PGVectorConfig(
            host="localhost",
            port=5432,
            user="test_user",
            password="test_password",
            database="test_db",
            min_connection=1,
            max_connection=5,
            pg_bigm=False,
            index_type="diskann",
            diskann_extension="vectorscale",
        )
        mock_lock = MagicMock()
        mock_lock.__enter__ = MagicMock()
        mock_lock.__exit__ = MagicMock()
        mock_redis.lock.return_value = mock_lock
        mock_redis.get.return_value = None
        mock_redis.set.return_value = None

        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool
        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor
        mock_cursor.fetchone.side_effect = [[1], None]

        pgvector = PGVector(self.collection_name, config)
        pgvector._create_collection(1536)

        executed_sql = [call.args[0] for call in mock_cursor.execute.call_args_list]
        assert any("CREATE EXTENSION IF NOT EXISTS vectorscale CASCADE" in sql for sql in executed_sql)
        assert any("USING diskann (embedding vector_cosine_ops)" in sql for sql in executed_sql)
        assert not any("product_quantized = true" in sql for sql in executed_sql)

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    def test_get_cursor_context_manager(self, mock_pool_class):
        """Test that _get_cursor properly manages connection lifecycle."""
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor

        pgvector = PGVector(self.collection_name, self.config)

        with pgvector._get_cursor() as cur:
            assert cur == mock_cursor

        # Verify connection lifecycle methods were called
        mock_pool.getconn.assert_called_once()
        mock_cursor.close.assert_called_once()
        mock_conn.commit.assert_called_once()
        mock_conn.rollback.assert_not_called()
        mock_pool.putconn.assert_called_once_with(mock_conn)

    @patch("dify_vdb_pgvector.pgvector.psycopg2.pool.SimpleConnectionPool")
    def test_get_cursor_rolls_back_on_error(self, mock_pool_class):
        """Test that _get_cursor rolls back failed transactions."""
        mock_pool = MagicMock()
        mock_pool_class.return_value = mock_pool

        mock_conn = MagicMock()
        mock_cursor = MagicMock()
        mock_pool.getconn.return_value = mock_conn
        mock_conn.cursor.return_value = mock_cursor

        pgvector = PGVector(self.collection_name, self.config)

        with pytest.raises(RuntimeError, match="boom"):
            with pgvector._get_cursor():
                raise RuntimeError("boom")

        mock_conn.rollback.assert_called_once()
        mock_conn.commit.assert_not_called()
        mock_pool.putconn.assert_called_once_with(mock_conn)


@pytest.mark.parametrize(
    "invalid_config_override",
    [
        {"host": ""},  # Test empty host
        {"port": 0},  # Test invalid port
        {"user": ""},  # Test empty user
        {"password": ""},  # Test empty password
        {"database": ""},  # Test empty database
        {"min_connection": 0},  # Test invalid min_connection
        {"max_connection": 0},  # Test invalid max_connection
        {"min_connection": 10, "max_connection": 5},  # Test min > max
        {"index_type": "ivfflat"},  # Test invalid index type
        {"diskann_extension": "unsafe_extension"},  # Test invalid DiskANN extension
    ],
)
def test_config_validation_parametrized(invalid_config_override):
    """Test configuration validation for various invalid inputs using parametrize."""
    config = {
        "host": "localhost",
        "port": 5432,
        "user": "test_user",
        "password": "test_password",
        "database": "test_db",
        "min_connection": 1,
        "max_connection": 5,
    }
    config.update(invalid_config_override)

    with pytest.raises(
        ValueError,
        match=(
            "(?:1 validation error for PGVectorConfig\\\n  Value error, config "
            "PGVECTOR_DATABASE is required \\[type=value_error, "
            "input_value=\\{'host': 'localhost', 'po\\.\\.\\. 1, 'max_connection': "
            "5\\}, input_type=dict\\]|1 validation error for PGVectorConfig\\\n  "
            "Value error, config PGVECTOR_HOST is required \\[type=value_error, "
            "input_value=\\{'host': '', 'port': 5432\\.\\.\\. 1, 'max_connection': "
            "5\\}, input_type=dict\\]|1 validation error for PGVectorConfig\\\n  "
            "Value error, config PGVECTOR_MAX_CONNECTION is required "
            "\\[type=value_error, input_value=\\{'host': 'localhost', 'po\\.\\.\\. "
            "1, 'max_connection': 0\\}, input_type=dict\\]|1 validation error for "
            "PGVectorConfig\\\n  Value error, config PGVECTOR_MIN_CONNECTION is "
            "required \\[type=value_error, input_value=\\{'host': 'localhost', "
            "'po\\.\\.\\. 0, 'max_connection': 5\\}, input_type=dict\\]|1 "
            "validation error for PGVectorConfig\\\n  Value error, config "
            "PGVECTOR_MIN_CONNECTION should less than PGVECTOR_MAX_CONNECTION "
            "\\[type=value_error, input_value=\\{'host': 'localhost', "
            "'po\\.\\.\\.10, 'max_connection': 5\\}, input_type=dict\\]|1 "
            "validation error for PGVectorConfig\\\n  Value error, config "
            "PGVECTOR_PASSWORD is required \\[type=value_error, "
            "input_value=\\{'host': 'localhost', 'po\\.\\.\\. 1, 'max_connection': "
            "5\\}, input_type=dict\\]|1 validation error for PGVectorConfig\\\n  "
            "Value error, config PGVECTOR_PORT is required \\[type=value_error, "
            "input_value=\\{'host': 'localhost', 'po\\.\\.\\. 1, 'max_connection': "
            "5\\}, input_type=dict\\]|1 validation error for PGVectorConfig\\\n  "
            "Value error, config PGVECTOR_USER is required \\[type=value_error, "
            "input_value=\\{'host': 'localhost', 'po\\.\\.\\. 1, 'max_connection': "
            "5\\}, input_type=dict\\])"
        ),
    ):
        PGVectorConfig(**config)


def test_create_builds_collection_then_inserts(monkeypatch: pytest.MonkeyPatch) -> None:
    """``create`` sizes the table from the embedding length, caches the collection and inserts the rows."""
    cursor = _RecordingCursor(fetchone_result=(1,))
    vector, _ = _build_vector(monkeypatch, cursor)
    cache = _CollectionCache()
    monkeypatch.setattr(pgvector_module, "redis_client", cache)
    inserted: list[tuple[str, list[tuple[object, ...]]]] = []
    monkeypatch.setattr(
        pgvector_module.psycopg2.extras,
        "execute_values",
        lambda cur, sql, values: inserted.append((sql, values)),
    )
    docs = [Document(page_content="hello", metadata={"doc_id": "doc-a"})]

    result = vector.create(docs, [[0.1, 0.2]])

    assert result == ["doc-a"]
    assert cache.locks == [("vector_collection_collection_1_hnsw_lock", 20)]
    assert any("vector(2)" in sql for sql in cursor.executed_sql), "table dimension follows the embedding length"
    assert cache.values == {"vector_collection_collection_1_hnsw": (1, 3600)}
    [(insert_sql, values)] = inserted
    assert "INSERT INTO embedding_collection_1" in insert_sql
    assert values == [("doc-a", "hello", json.dumps({"doc_id": "doc-a"}), [0.1, 0.2])]


def test_create_builds_diskann_index_after_insert():
    vector = PGVector.__new__(PGVector)
    vector.index_type = pgvector_module.PGVectorIndexType.DISKANN
    call_order = []
    vector._create_collection = MagicMock(side_effect=lambda *_args, **_kwargs: call_order.append("collection"))
    vector.add_texts = MagicMock(side_effect=lambda *_args, **_kwargs: call_order.append("insert") or ["doc-a"])
    vector._create_vector_index = MagicMock(side_effect=lambda *_args, **_kwargs: call_order.append("index"))
    docs = [Document(page_content="hello", metadata={"doc_id": "doc-a"})]

    result = vector.create(docs, [[0.1, 0.2]])

    assert result == ["doc-a"]
    vector._create_collection.assert_called_once_with(2, create_vector_index=False)
    vector.add_texts.assert_called_once_with(docs, [[0.1, 0.2]])
    vector._create_vector_index.assert_called_once_with(2)
    assert call_order == ["collection", "insert", "index"]


def test_create_vector_index_skips_retryable_pg_diskann_pq_error(monkeypatch: pytest.MonkeyPatch):
    vector = PGVector.__new__(PGVector)
    vector._collection_name = "test_collection"
    vector.table_name = "embedding_test_collection"
    vector.index_type = pgvector_module.PGVectorIndexType.DISKANN
    vector.diskann_extension = pgvector_module.PGVectorDiskannExtension.PG_DISKANN
    vector._execute_vector_index_sql = MagicMock()

    class _InternalError(Exception):
        pass

    cursor = MagicMock()

    @contextmanager
    def _cursor_ctx():
        yield cursor

    vector._get_cursor = _cursor_ctx
    vector._execute_vector_index_sql.side_effect = _InternalError(
        "called `Result::unwrap()` on an `Err` value: PQError"
    )
    monkeypatch.setattr(pgvector_module.psycopg2.errors, "InternalError", _InternalError)

    mock_lock = MagicMock()
    mock_lock.__enter__ = MagicMock()
    mock_lock.__exit__ = MagicMock()
    mock_redis = MagicMock()
    mock_redis.lock.return_value = mock_lock
    mock_redis.get.return_value = None
    monkeypatch.setattr(pgvector_module, "redis_client", mock_redis)

    vector._create_vector_index(3072)

    vector._execute_vector_index_sql.assert_called_once_with(cursor, 3072)
    mock_redis.set.assert_not_called()


def test_add_texts_uses_execute_values_and_returns_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _RecordingCursor()
    vector, pool = _build_vector(monkeypatch, cursor)
    monkeypatch.setattr(pgvector_module.uuid, "uuid4", lambda: "generated-uuid")
    inserted: list[tuple[object, str, list[tuple[object, ...]]]] = []
    monkeypatch.setattr(
        pgvector_module.psycopg2.extras,
        "execute_values",
        lambda cur, sql, values: inserted.append((cur, sql, values)),
    )

    docs: list[Document] = [
        Document(page_content="a", metadata={"doc_id": "doc-a"}),
        Document(page_content="b", metadata={"document_id": "doc-b"}),
        cast(Document, SimpleNamespace(page_content="c", metadata=None)),
    ]
    ids = vector.add_texts(docs, [[0.1], [0.2], [0.3]])

    assert ids == ["doc-a", "generated-uuid"]
    [(used_cursor, insert_sql, values)] = inserted
    assert used_cursor is cursor
    assert insert_sql == "INSERT INTO embedding_collection_1 (id, text, meta, embedding) VALUES %s"
    assert [row[0] for row in values] == ["doc-a", "generated-uuid"], "documents without metadata are skipped"
    assert cursor.closed
    assert pool.returned == [cursor.connection]


def test_text_get_and_delete_methods(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _RecordingCursor(
        [({"doc_id": "1"}, "text-1"), ({"doc_id": "2"}, "text-2")],
        fetchone_result=("id-1",),
    )
    vector, _ = _build_vector(monkeypatch, cursor)

    assert vector.text_exists("id-1") is True
    docs = vector.get_by_ids(["id-1", "id-2"])
    assert len(docs) == 2
    assert docs[0].page_content == "text-1"

    vector.delete_by_metadata_field("document_id", "doc-1")
    vector.delete()
    assert ("id-1",) in cursor.executed_params
    assert (("id-1", "id-2"),) in cursor.executed_params
    assert ("document_id", "doc-1") in cursor.executed_params
    assert any("meta->>%s = %s" in sql for sql in cursor.executed_sql)
    assert any("DROP TABLE IF EXISTS embedding_collection_1" in sql for sql in cursor.executed_sql)


def test_text_exists_treats_missing_collection_as_empty_and_recovers_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _UndefinedTableError(Exception):
        pass

    monkeypatch.setattr(pgvector_module.psycopg2.errors, "UndefinedTable", _UndefinedTableError)
    cursor = _RecordingCursor()
    cursor.execute_error = _UndefinedTableError("missing collection")
    vector, pool = _build_vector(monkeypatch, cursor)
    connection = cursor.connection

    assert vector.text_exists("first-image") is False
    assert connection is not None
    assert connection.rollbacks == 1, "the aborted transaction is rolled back before the connection is reused"
    assert connection.commits == 1
    assert cursor.closed
    assert pool.returned == [connection]


def test_delete_by_ids_handles_empty_undefined_table_and_generic_exception(monkeypatch: pytest.MonkeyPatch) -> None:
    class _UndefinedTableError(Exception):
        pass

    monkeypatch.setattr(pgvector_module.psycopg2.errors, "UndefinedTable", _UndefinedTableError)
    cursor = _RecordingCursor()
    vector, pool = _build_vector(monkeypatch, cursor)

    vector.delete_by_ids([])
    assert cursor.executed_sql == []
    assert pool.returned == [], "an empty id list must not borrow a connection"

    cursor.execute_error = _UndefinedTableError("missing")
    vector.delete_by_ids(["doc-1"])
    assert cursor.executed_params == [(("doc-1",),)]

    cursor.execute_error = RuntimeError("boom")
    with pytest.raises(RuntimeError, match="boom"):
        vector.delete_by_ids(["doc-1"])
    assert len(pool.returned) == 2, "the connection goes back to the pool even when the delete fails"


def test_search_by_vector_supports_filter_and_threshold(monkeypatch: pytest.MonkeyPatch) -> None:
    cursor = _RecordingCursor([({"doc_id": "1"}, "text-1", 0.1), ({"doc_id": "2"}, "text-2", 0.8)])
    vector, _ = _build_vector(monkeypatch, cursor)

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        vector.search_by_vector([0.1], top_k=0)

    docs = vector.search_by_vector([0.1, 0.2], top_k=2, score_threshold=0.5, document_ids_filter=["d-1"])
    assert len(docs) == 1
    assert docs[0].metadata["score"] == pytest.approx(0.9)
    [sql] = cursor.executed_sql
    assert "meta->>'document_id' in ('d-1')" in sql
    assert cursor.executed_params == [(json.dumps([0.1, 0.2]),)]


def test_search_by_full_text_branches_for_bigm_and_standard(monkeypatch: pytest.MonkeyPatch) -> None:
    """Both SQL modes must preserve document filtering."""
    cursor = _RecordingCursor([({"doc_id": "1"}, "text-1", 0.7)])
    vector, _ = _build_vector(monkeypatch, cursor)

    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        vector.search_by_full_text("hello", top_k=0)

    vector.pg_bigm = False
    docs = vector.search_by_full_text("hello world", top_k=2, document_ids_filter=["d-1"])
    assert len(docs) == 1
    assert docs[0].metadata["score"] == pytest.approx(0.7)
    [standard_sql] = cursor.executed_sql
    assert "to_tsvector(text) @@ plainto_tsquery(%s)" in standard_sql

    cursor.replace_rows([({"doc_id": "2"}, "text-2", 0.6)])
    vector.pg_bigm = True
    vector.search_by_full_text("hello world", top_k=2, document_ids_filter=["d-2"])
    assert "SET pg_bigm.similarity_limit TO 0.000001" in cursor.executed_sql[0]
    assert "bigm_similarity" in cursor.executed_sql[1]


def test_pgvector_factory_initializes_expected_collection_name(monkeypatch: pytest.MonkeyPatch):
    factory = pgvector_module.PGVectorFactory()
    dataset_with_index = Dataset(
        id="dataset-1", index_struct=json.dumps({"vector_store": {"class_prefix": "EXISTING_COLLECTION"}})
    )
    dataset_without_index = Dataset(id="dataset-2")

    monkeypatch.setattr(pgvector_module.Dataset, "gen_collection_name_by_id", lambda _id: "AUTO_COLLECTION")
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_HOST", "localhost")
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_PORT", 5432)
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_USER", "postgres")
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_PASSWORD", "secret")
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_DATABASE", "postgres")
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_MIN_CONNECTION", 1)
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_MAX_CONNECTION", 5)
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_PG_BIGM", False)
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_INDEX_TYPE", "diskann")
    monkeypatch.setattr(pgvector_module.dify_config, "PGVECTOR_DISKANN_EXTENSION", "vectorscale")

    embeddings = _UnusedEmbeddings()
    with patch.object(pgvector_module, "PGVector", return_value="vector") as vector_cls:
        result_1 = factory.init_vector(dataset_with_index, attributes=[], embeddings=embeddings, session=None)
        result_2 = factory.init_vector(dataset_without_index, attributes=[], embeddings=embeddings, session=None)

    assert result_1 == "vector"
    assert result_2 == "vector"
    assert vector_cls.call_args_list[0].kwargs["collection_name"] == "EXISTING_COLLECTION"
    assert vector_cls.call_args_list[1].kwargs["collection_name"] == "AUTO_COLLECTION"
    assert vector_cls.call_args_list[0].kwargs["config"].index_type == "diskann"
    assert vector_cls.call_args_list[0].kwargs["config"].diskann_extension == "vectorscale"
    assert dataset_without_index.index_struct is not None
