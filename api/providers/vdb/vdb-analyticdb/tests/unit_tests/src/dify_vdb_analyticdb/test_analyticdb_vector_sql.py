import json
import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import MagicMock

import dify_vdb_analyticdb.analyticdb_vector_sql as sql_module
import psycopg2.errors
import pytest
from dify_vdb_analyticdb.analyticdb_vector_sql import (
    AnalyticdbVectorBySql,
    AnalyticdbVectorBySqlConfig,
)
from psycopg2.extensions import TRANSACTION_STATUS_IDLE, make_dsn, parse_dsn
from psycopg2.pool import PoolError, SimpleConnectionPool

from core.rag.models.document import Document

type _SqlVectorAndCursor = tuple[AnalyticdbVectorBySql, MagicMock]

type _VectorResultRow = tuple[str, list[float], float, str, dict[str, str | float]]
type _FullTextResultRow = tuple[str, list[float], str, dict[str, str | float], float]


def _config_values() -> dict[str, str | int]:
    """Return valid config input that individual validation tests may change."""
    return {
        "host": "localhost",
        "port": 5432,
        "account": "account",
        "account_password": "password",
        "min_connection": 1,
        "max_connection": 2,
        "namespace": "dify",
    }


@pytest.fixture
def sql_vector_and_cursor() -> Iterator[_SqlVectorAndCursor]:
    """Lend an idle connection from a real pool; individual query tests control its cursor."""
    connection = MagicMock()
    connection.closed = False
    connection.info.transaction_status = TRANSACTION_STATUS_IDLE
    pool = SimpleConnectionPool(1, 1, connection_factory=lambda _dsn: connection)
    try:
        config = AnalyticdbVectorBySqlConfig.model_validate(_config_values())
        yield AnalyticdbVectorBySql("collection", config, initialized_pool=pool), connection.cursor.return_value
    finally:
        pool.closeall()


@pytest.mark.parametrize(
    ("field", "value", "error_message"),
    [
        ("host", "", "ANALYTICDB_HOST"),
        ("port", 0, "ANALYTICDB_PORT"),
        ("account", "", "ANALYTICDB_ACCOUNT"),
        ("account_password", "", "ANALYTICDB_PASSWORD"),
        ("min_connection", 0, "ANALYTICDB_MIN_CONNECTION"),
        ("max_connection", 0, "ANALYTICDB_MAX_CONNECTION"),
    ],
)
def test_sql_config_required_fields(field: str, value: str | int, error_message: str) -> None:
    values = _config_values()
    values[field] = value

    with pytest.raises(ValueError, match=error_message):
        AnalyticdbVectorBySqlConfig.model_validate(values)


def test_sql_config_rejects_min_connection_greater_than_max_connection() -> None:
    values = _config_values()
    values["min_connection"] = 10
    values["max_connection"] = 2

    with pytest.raises(ValueError, match="ANALYTICDB_MIN_CONNECTION should less than ANALYTICDB_MAX_CONNECTION"):
        AnalyticdbVectorBySqlConfig.model_validate(values)


def test_initialize_skips_when_cache_exists(
    monkeypatch: pytest.MonkeyPatch, sql_vector_and_cursor: _SqlVectorAndCursor
) -> None:
    lock = MagicMock()
    lock.__enter__.return_value = None
    lock.__exit__.return_value = None
    monkeypatch.setattr(sql_module.redis_client, "lock", MagicMock(return_value=lock))
    monkeypatch.setattr(sql_module.redis_client, "get", MagicMock(return_value=1))
    monkeypatch.setattr(sql_module.redis_client, "set", MagicMock())

    vector, _ = sql_vector_and_cursor
    vector._initialize_vector_database = MagicMock()

    vector._initialize()

    vector._initialize_vector_database.assert_not_called()


@pytest.mark.usefixtures("setup_mock_redis")
def test_initialize_runs_when_cache_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """A failed cold start stays uncached; a retry makes the collection usable.

    SQLite supplies the bootstrap boundary; collection deletion runs the production SQL.
    """
    cache: dict[str, int] = {}

    def set_cached(key: str, value: int, *, ex: int) -> None:
        """Store the host marker when given a positive expiry."""
        assert ex > 0
        cache[key] = value

    monkeypatch.setattr(sql_module.redis_client, "get", cache.get)
    monkeypatch.setattr(sql_module.redis_client, "set", set_cached)
    with closing(sqlite3.connect(":memory:")) as connection:
        pool = MagicMock()
        pool.getconn.return_value = connection

        def initialize_database(vector: AnalyticdbVectorBySql) -> None:
            """Create the collection and publish its pool after commit, propagating database failures."""
            with connection:
                connection.execute(f"CREATE TABLE {vector.table_name} (id TEXT PRIMARY KEY)")
                connection.execute(f"INSERT INTO {vector.table_name} VALUES ('initial-record')")
            vector.pool = pool

        monkeypatch.setattr(AnalyticdbVectorBySql, "_initialize_vector_database", initialize_database)
        monkeypatch.setattr(AnalyticdbVectorBySql, "_create_connection_pool", lambda self: pool)
        values = _config_values()
        values["namespace"] = "main"
        config = AnalyticdbVectorBySqlConfig.model_validate(values)

        connection.execute("PRAGMA query_only = ON")
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            AnalyticdbVectorBySql("collection", config)
        assert cache == {}

        connection.execute("PRAGMA query_only = OFF")
        vector = AnalyticdbVectorBySql("collection", config)
        assert connection.execute(f"SELECT id FROM {vector.table_name}").fetchall() == [("initial-record",)]
        assert cache["vector_initialize_localhost"] == 1

        vector.delete()

        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            connection.execute(f"SELECT id FROM {vector.table_name}")


@pytest.mark.usefixtures("setup_mock_redis")
def test_create_connection_pool_uses_psycopg2_pool(monkeypatch: pytest.MonkeyPatch) -> None:
    """Given an initialized database, configured credentials and limits govern usable pool checkouts."""
    config = AnalyticdbVectorBySqlConfig(
        host="analyticdb.internal",
        port=6432,
        account="pool-user",
        account_password="pool-secret",
        min_connection=2,
        max_connection=3,
    )
    connections: list[sqlite3.Connection] = []
    monkeypatch.setattr(sql_module.redis_client, "get", lambda key: b"1")

    with ExitStack() as cleanup:

        def connect(dsn: str | None = None, **kwargs: str | int) -> sqlite3.Connection:
            """Open a local endpoint for valid routing and credentials; reject other requests without network I/O."""
            options = parse_dsn(make_dsn(dsn, **kwargs))
            if tuple(options.get(key) for key in ("host", "port", "user", "password", "dbname")) != (
                config.host,
                str(config.port),
                config.account,
                config.account_password,
                "knowledgebase",
            ):
                raise psycopg2.OperationalError("unknown database endpoint or credentials")
            connection = cleanup.enter_context(closing(sqlite3.connect(":memory:")))
            connections.append(connection)
            return connection

        monkeypatch.setattr(sql_module.psycopg2, "connect", connect)
        vector = AnalyticdbVectorBySql("collection", config)
        pool = vector.pool
        assert pool is not None
        cleanup.callback(pool.closeall)
        assert len(connections) == config.min_connection
        borrowed = [pool.getconn() for _ in range(config.max_connection)]
        assert len({id(connection) for connection in borrowed}) == config.max_connection
        with closing(borrowed[0].cursor()) as cursor:
            cursor.execute("SELECT 1")
            assert cursor.fetchone() == (1,)
        with pytest.raises(PoolError):
            pool.getconn()

        pool.putconn(borrowed[0], close=True)
        pool.getconn()


def test_get_cursor_context_manager_handles_connection_lifecycle() -> None:
    cursor = MagicMock()
    connection = MagicMock()
    connection.cursor.return_value = cursor
    pool = MagicMock()
    pool.getconn.return_value = connection
    config = AnalyticdbVectorBySqlConfig.model_validate(_config_values())
    vector = AnalyticdbVectorBySql("collection", config, initialized_pool=pool)

    with vector._get_cursor() as cur:
        assert cur is cursor

    cursor.close.assert_called_once()
    connection.commit.assert_called_once()
    pool.putconn.assert_called_once_with(connection)


def test_add_texts_inserts_only_documents_with_metadata(
    monkeypatch: pytest.MonkeyPatch, sql_vector_and_cursor: _SqlVectorAndCursor
) -> None:
    vector, cursor = sql_vector_and_cursor

    monkeypatch.setattr(sql_module.uuid, "uuid4", lambda: "prefix-id")
    execute_batch = MagicMock()
    monkeypatch.setattr(sql_module.psycopg2.extras, "execute_batch", execute_batch)

    docs = [
        Document(page_content="doc 1", metadata={"doc_id": "d1", "document_id": "doc-1"}),
        # Preserve the defensive branch for a document whose metadata was cleared after validation.
        Document(page_content="doc 2").model_copy(update={"metadata": None}),
    ]
    vector.add_texts(docs, [[0.1, 0.2], [0.2, 0.3]])

    execute_batch.assert_called_once()
    execute_args = execute_batch.call_args.args
    assert execute_args[0] is cursor
    (inserted_row,) = execute_args[2]
    row_id, doc_id, embedding, content, metadata, indexed_content = inserted_row
    assert (row_id, doc_id, embedding) == ("prefix-id_0", "d1", [0.1, 0.2])
    assert content == indexed_content == "doc 1"
    assert json.loads(metadata) == {"doc_id": "d1", "document_id": "doc-1"}


def test_text_exists_returns_true_and_false_based_on_query_result(sql_vector_and_cursor: _SqlVectorAndCursor) -> None:
    vector, cursor = sql_vector_and_cursor

    cursor.fetchone.return_value = ("row",)
    assert vector.text_exists("d1") is True

    cursor.fetchone.return_value = None
    assert vector.text_exists("d1") is False


def test_delete_by_ids_handles_empty_input_and_missing_table_error(sql_vector_and_cursor: _SqlVectorAndCursor) -> None:
    vector, cursor = sql_vector_and_cursor
    vector.delete_by_ids([])
    cursor.execute.assert_not_called()

    cursor.execute.side_effect = psycopg2.errors.UndefinedTable("relation does not exist")
    vector.delete_by_ids(["d1"])


def test_delete_by_metadata_field_handles_missing_table_error(sql_vector_and_cursor: _SqlVectorAndCursor) -> None:
    vector, cursor = sql_vector_and_cursor
    cursor.execute.side_effect = psycopg2.errors.UndefinedTable("relation does not exist")
    vector.delete_by_metadata_field("document_id", "doc-1")


@pytest.mark.parametrize("invalid_top_k", [0, "x", -1])
def test_search_by_vector_validates_top_k(sql_vector_and_cursor: _SqlVectorAndCursor, invalid_top_k: str | int) -> None:
    vector, _ = sql_vector_and_cursor
    assert vector.pool is not None
    borrowed = vector.pool.getconn()
    try:
        with pytest.raises(ValueError, match="top_k must be a positive integer"):
            vector.search_by_vector([0.1, 0.2], top_k=invalid_top_k)
    finally:
        vector.pool.putconn(borrowed)


@pytest.mark.parametrize(
    ("document_ids_filter", "expected_where_clause"),
    [
        pytest.param(None, "WHERE 1=1", id="no-filter"),
        pytest.param([], "WHERE 1=1", id="empty-filter"),
        pytest.param(
            ["doc-1"],
            "WHERE 1=1 AND metadata_->>'document_id' IN ('doc-1')",
            id="single-document-id",
        ),
        pytest.param(
            ["doc-1", "doc-2"],
            "WHERE 1=1 AND metadata_->>'document_id' IN ('doc-1', 'doc-2')",
            id="multiple-document-ids",
        ),
    ],
)
def test_search_by_vector_returns_documents_above_threshold(
    sql_vector_and_cursor: _SqlVectorAndCursor,
    document_ids_filter: list[str] | None,
    expected_where_clause: str,
) -> None:
    """Given an optional ID filter, emit valid SQL and return only documents above the score threshold."""
    vector, cursor = sql_vector_and_cursor
    records: list[_VectorResultRow] = [
        ("id1", [1.0], 0.8, "content 1", {"doc_id": "id1", "document_id": "doc-1"}),
        ("id2", [2.0], 0.3, "content 2", {"doc_id": "id2", "document_id": "doc-2"}),
    ]
    cursor.__iter__.return_value = iter(records)

    docs = vector.search_by_vector([0.1, 0.2], top_k=2, score_threshold=0.5, document_ids_filter=document_ids_filter)

    assert len(docs) == 1
    assert docs[0] == Document(
        page_content="content 1", vector=[1.0], metadata={"doc_id": "id1", "document_id": "doc-1", "score": 0.8}
    )

    executed_sql = cursor.execute.call_args.args[0]
    normalized_sql = " ".join(executed_sql.split())
    assert f"FROM dify.collection {expected_where_clause} ORDER BY score" in normalized_sql
    assert "LIMIT 2" in normalized_sql
    assert "1=1AND" not in executed_sql
    assert ")ORDER BY" not in executed_sql


@pytest.mark.parametrize("invalid_top_k", [0, "x", -1])
def test_search_by_full_text_validates_top_k(
    sql_vector_and_cursor: _SqlVectorAndCursor, invalid_top_k: str | int
) -> None:
    vector, _ = sql_vector_and_cursor
    assert vector.pool is not None
    borrowed = vector.pool.getconn()
    try:
        with pytest.raises(ValueError, match="top_k must be a positive integer"):
            vector.search_by_full_text("query", top_k=invalid_top_k)
    finally:
        vector.pool.putconn(borrowed)


def test_search_by_full_text_returns_documents(sql_vector_and_cursor: _SqlVectorAndCursor) -> None:
    vector, cursor = sql_vector_and_cursor
    records: list[_FullTextResultRow] = [
        ("id1", [1.0], "content 1", {"doc_id": "id1", "document_id": "doc-1"}, 0.9),
    ]
    cursor.__iter__.return_value = iter(records)
    docs = vector.search_by_full_text("query", top_k=1, document_ids_filter=["doc-1"])

    assert len(docs) == 1
    assert docs[0] == Document(
        page_content="content 1", vector=[1.0], metadata={"doc_id": "id1", "document_id": "doc-1", "score": 0.9}
    )
    executed_sql, query_parameters = cursor.execute.call_args.args
    assert query_parameters == ("'query'", "'query'")
    normalized_sql = " ".join(executed_sql.split())
    assert "FROM dify.collection WHERE to_tsvector@@to_tsquery_from_text(%s, 'zh_cn')" in normalized_sql
    assert "AND metadata_->>'document_id' IN ('doc-1') ORDER BY score DESC, id DESC LIMIT 1" in normalized_sql


def test_delete_drops_table(tmp_path: Path) -> None:
    """A provider borrowing a prepared pool drops the collection in that pool's database."""
    database = tmp_path / "vectors.db"
    values = _config_values()
    values["namespace"] = "main"
    config = AnalyticdbVectorBySqlConfig.model_validate(values)
    with closing(sqlite3.connect(database)) as observer:
        observer.execute("CREATE TABLE collection (id TEXT PRIMARY KEY)")
        pool = SimpleConnectionPool(0, 1, connection_factory=lambda _dsn: sqlite3.connect(database))
        try:
            vector = AnalyticdbVectorBySql("collection", config, initialized_pool=pool)
            vector.delete()
            with pytest.raises(sqlite3.OperationalError, match="no such table"):
                observer.execute("SELECT id FROM collection")
        finally:
            pool.closeall()


def test_init_normalizes_collection_name_and_creates_pool_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    config = AnalyticdbVectorBySqlConfig.model_validate(_config_values())
    created_pool = MagicMock()

    monkeypatch.setattr(AnalyticdbVectorBySql, "_initialize", MagicMock())
    monkeypatch.setattr(AnalyticdbVectorBySql, "_create_connection_pool", MagicMock(return_value=created_pool))

    vector = AnalyticdbVectorBySql("My_Collection", config)

    assert vector._collection_name == "my_collection"
    assert vector.table_name == "dify.my_collection"
    assert vector.databaseName == "knowledgebase"
    assert vector.pool is created_pool


def test_initialize_vector_database_handles_existing_database_and_search_config(
    monkeypatch: pytest.MonkeyPatch,
    sql_vector_and_cursor: _SqlVectorAndCursor,
) -> None:
    vector, _ = sql_vector_and_cursor
    vector.pool = None

    bootstrap_cursor = MagicMock()
    bootstrap_connection = MagicMock()
    bootstrap_connection.cursor.return_value = bootstrap_cursor
    bootstrap_cursor.execute.side_effect = RuntimeError("database already exists")
    monkeypatch.setattr(sql_module.psycopg2, "connect", MagicMock(return_value=bootstrap_connection))

    worker_cursor = MagicMock()
    worker_connection = MagicMock()
    worker_cursor.connection = worker_connection

    def _execute(sql: str) -> None:
        """Simulate an existing text search configuration and allow other DDL statements."""
        if "CREATE TEXT SEARCH CONFIGURATION zh_cn" in sql:
            raise RuntimeError("already exists")

    worker_cursor.execute.side_effect = _execute
    pooled_connection = MagicMock()
    pooled_connection.cursor.return_value = worker_cursor
    pool = MagicMock()
    pool.getconn.return_value = pooled_connection
    vector._create_connection_pool = MagicMock(return_value=pool)

    vector._initialize_vector_database()

    bootstrap_cursor.close.assert_called_once()
    bootstrap_connection.close.assert_called_once()
    vector._create_connection_pool.assert_called_once()
    assert any(
        "CREATE OR REPLACE FUNCTION public.to_tsquery_from_text" in call.args[0]
        for call in worker_cursor.execute.call_args_list
    )
    assert any("CREATE SCHEMA IF NOT EXISTS dify" in call.args[0] for call in worker_cursor.execute.call_args_list)


def test_initialize_vector_database_raises_runtime_error_when_zhparser_fails(
    monkeypatch: pytest.MonkeyPatch,
    sql_vector_and_cursor: _SqlVectorAndCursor,
) -> None:
    vector, _ = sql_vector_and_cursor
    vector.pool = None

    bootstrap_cursor = MagicMock()
    bootstrap_connection = MagicMock()
    bootstrap_connection.cursor.return_value = bootstrap_cursor
    monkeypatch.setattr(sql_module.psycopg2, "connect", MagicMock(return_value=bootstrap_connection))

    worker_cursor = MagicMock()
    worker_connection = MagicMock()
    worker_cursor.connection = worker_connection
    worker_cursor.execute.side_effect = RuntimeError("zhparser unavailable")

    pooled_connection = MagicMock()
    pooled_connection.cursor.return_value = worker_cursor
    pool = MagicMock()
    pool.getconn.return_value = pooled_connection
    vector._create_connection_pool = MagicMock(return_value=pool)

    with pytest.raises(RuntimeError, match="Failed to create zhparser extension"):
        vector._initialize_vector_database()

    worker_connection.rollback.assert_called_once()


def test_create_collection_if_not_exists_creates_table_indexes_and_cache(
    monkeypatch: pytest.MonkeyPatch, sql_vector_and_cursor: _SqlVectorAndCursor
) -> None:
    vector, cursor = sql_vector_and_cursor

    lock = MagicMock()
    lock.__enter__.return_value = None
    lock.__exit__.return_value = None
    monkeypatch.setattr(sql_module.redis_client, "lock", MagicMock(return_value=lock))
    monkeypatch.setattr(sql_module.redis_client, "get", MagicMock(return_value=None))
    cache_set = MagicMock()
    monkeypatch.setattr(sql_module.redis_client, "set", cache_set)

    vector.create_collection_if_not_exists(embedding_dimension=3)

    assert any("CREATE TABLE IF NOT EXISTS dify.collection" in call.args[0] for call in cursor.execute.call_args_list)
    assert any("CREATE INDEX collection_embedding_idx" in call.args[0] for call in cursor.execute.call_args_list)
    cache_set.assert_called_once()


def test_create_collection_if_not_exists_raises_for_non_existing_error(
    monkeypatch: pytest.MonkeyPatch, sql_vector_and_cursor: _SqlVectorAndCursor
) -> None:
    vector, cursor = sql_vector_and_cursor

    lock = MagicMock()
    lock.__enter__.return_value = None
    lock.__exit__.return_value = None
    monkeypatch.setattr(sql_module.redis_client, "lock", MagicMock(return_value=lock))
    monkeypatch.setattr(sql_module.redis_client, "get", MagicMock(return_value=None))
    monkeypatch.setattr(sql_module.redis_client, "set", MagicMock())

    cursor.execute.side_effect = RuntimeError("permission denied")

    with pytest.raises(RuntimeError, match="permission denied"):
        vector.create_collection_if_not_exists(embedding_dimension=3)


def test_delete_methods_raise_when_error_is_not_missing_table(sql_vector_and_cursor: _SqlVectorAndCursor) -> None:
    vector, cursor = sql_vector_and_cursor

    cursor.execute.side_effect = RuntimeError("unexpected delete failure")
    with pytest.raises(RuntimeError, match="unexpected delete failure"):
        vector.delete_by_ids(["doc-1"])

    cursor.execute.side_effect = RuntimeError("unexpected metadata failure")
    with pytest.raises(RuntimeError, match="unexpected metadata failure"):
        vector.delete_by_metadata_field("document_id", "doc-1")
