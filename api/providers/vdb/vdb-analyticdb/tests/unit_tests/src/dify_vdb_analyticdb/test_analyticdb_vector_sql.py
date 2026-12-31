import json
import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, closing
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
type _SQLiteCollection = tuple[AnalyticdbVectorBySql, sqlite3.Connection]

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


@pytest.fixture
def initialization_cache(monkeypatch: pytest.MonkeyPatch, setup_mock_redis: None) -> dict[str, int]:
    """Start with no host markers and expose the ones published by successful initialization."""
    cache: dict[str, int] = {}

    def set_cached(key: str, value: int, *, ex: int) -> None:
        """Store the host marker when given a positive expiry."""
        assert ex > 0
        cache[key] = value

    monkeypatch.setattr(sql_module.redis_client, "get", cache.get)
    monkeypatch.setattr(sql_module.redis_client, "set", set_cached)
    return cache


def test_initialize_runs_when_cache_is_missing(
    monkeypatch: pytest.MonkeyPatch, initialization_cache: dict[str, int]
) -> None:
    """A failed cold start stays uncached. A retry creates the collection and marks the host ready."""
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
        assert initialization_cache == {}

        connection.execute("PRAGMA query_only = OFF")
        vector = AnalyticdbVectorBySql("collection", config)
        assert connection.execute(f"SELECT id FROM {vector.table_name}").fetchall() == [("initial-record",)]
        assert initialization_cache["vector_initialize_localhost"] == 1

        vector.delete()

        with pytest.raises(sqlite3.OperationalError, match="no such table"):
            connection.execute(f"SELECT id FROM {vector.table_name}")


def test_cached_host_skips_bootstrap_and_opens_a_usable_pool(
    monkeypatch: pytest.MonkeyPatch, initialization_cache: dict[str, int]
) -> None:
    """A warm start connects only to the prepared database and honors the configured pool limits."""
    config = AnalyticdbVectorBySqlConfig(
        host="analyticdb.internal",
        port=6432,
        account="pool-user",
        account_password="pool-secret",
        min_connection=2,
        max_connection=3,
    )
    connections: list[sqlite3.Connection] = []
    initialization_cache["vector_initialize_analyticdb.internal"] = 1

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


@pytest.fixture
def sqlite_collection(request: pytest.FixtureRequest) -> Iterator[_SQLiteCollection]:
    """Keep one in-memory database alive per test so a separate reader can observe committed writes."""
    database = f"file:{request.node.name}?mode=memory&cache=shared"
    values = _config_values()
    values["namespace"] = "main"
    config = AnalyticdbVectorBySqlConfig.model_validate(values)
    with closing(sqlite3.connect(database, uri=True)) as observer:
        observer.execute("CREATE TABLE collection (id TEXT PRIMARY KEY)")
        pool = SimpleConnectionPool(0, 1, connection_factory=lambda _dsn: sqlite3.connect(database, uri=True))
        try:
            yield AnalyticdbVectorBySql("collection", config, initialized_pool=pool), observer
        finally:
            pool.closeall()


def test_cursor_commits_writes_and_releases_pool_slot(sqlite_collection: _SQLiteCollection) -> None:
    """After a successful write the cursor closes, the row is visible and another checkout succeeds."""
    vector, observer = sqlite_collection
    with vector._get_cursor() as cursor:
        cursor.execute("INSERT INTO collection VALUES ('doc-1')")

    with pytest.raises(sqlite3.ProgrammingError, match="closed cursor"):
        cursor.execute("SELECT 1")
    assert observer.execute("SELECT id FROM collection").fetchall() == [("doc-1",)]
    with vector._get_cursor() as reader:
        reader.execute("SELECT id FROM collection")
        assert reader.fetchall() == [("doc-1",)]


def test_cursor_releases_pool_slot_after_statement_error(sqlite_collection: _SQLiteCollection) -> None:
    """A failed statement propagates its error and leaves the only slot available for the next query."""
    vector, _ = sqlite_collection
    with pytest.raises(sqlite3.OperationalError, match="no such table"), vector._get_cursor() as cursor:
        cursor.execute("SELECT id FROM missing_collection")

    with pytest.raises(sqlite3.ProgrammingError, match="closed cursor"):
        cursor.execute("SELECT 1")
    with vector._get_cursor() as reader:
        reader.execute("SELECT id FROM collection")
        assert reader.fetchall() == []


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


@pytest.fixture
def busy_sql_vector() -> Iterator[AnalyticdbVectorBySql]:
    """Hold the sole connection until teardown so a premature checkout raises PoolError."""
    config = AnalyticdbVectorBySqlConfig.model_validate(_config_values())
    pool = SimpleConnectionPool(0, 1, connection_factory=lambda _dsn: sqlite3.connect(":memory:"))
    try:
        pool.getconn()
        yield AnalyticdbVectorBySql("collection", config, initialized_pool=pool)
    finally:
        pool.closeall()


@pytest.mark.parametrize("invalid_top_k", [0, "x", -1, "2"])
def test_search_by_vector_validates_top_k(busy_sql_vector: AnalyticdbVectorBySql, invalid_top_k: str | int) -> None:
    """Invalid vector search limits raise ValueError even when the pool is exhausted."""
    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        busy_sql_vector.search_by_vector([0.1, 0.2], top_k=invalid_top_k)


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


@pytest.mark.parametrize("invalid_top_k", [0, "x", -1, "2"])
def test_search_by_full_text_validates_top_k(busy_sql_vector: AnalyticdbVectorBySql, invalid_top_k: str | int) -> None:
    """Invalid full-text search limits raise ValueError even when the pool is exhausted."""
    with pytest.raises(ValueError, match="top_k must be a positive integer"):
        busy_sql_vector.search_by_full_text("query", top_k=invalid_top_k)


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


def test_delete_drops_table(sqlite_collection: _SQLiteCollection) -> None:
    """A provider borrowing a prepared pool drops the collection in that pool's database."""
    vector, observer = sqlite_collection
    vector.delete()
    with pytest.raises(sqlite3.OperationalError, match="no such table"):
        observer.execute("SELECT id FROM collection")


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


def _route_bootstrap_connections(
    monkeypatch: pytest.MonkeyPatch, bootstrap_connection: MagicMock, worker_connection: MagicMock
) -> None:
    """Keep PostgreSQL-specific DDL at the driver boundary while the provider builds its own pool."""
    worker_connection.closed = False
    worker_connection.info.transaction_status = TRANSACTION_STATUS_IDLE
    worker_connection.cursor.return_value.connection = worker_connection

    def connect(*, database: str, **_options: str | int) -> MagicMock:
        """Resolve only the two configured databases, rejecting unexpected connection targets."""
        return {"postgres": bootstrap_connection, "knowledgebase": worker_connection}[database]

    monkeypatch.setattr(sql_module.psycopg2, "connect", connect)


def test_initialize_vector_database_handles_existing_database_and_search_config(
    monkeypatch: pytest.MonkeyPatch, initialization_cache: dict[str, int]
) -> None:
    """Existing database and search objects still allow schema creation and publishing the host marker."""
    bootstrap_cursor = MagicMock()
    bootstrap_connection = MagicMock()
    bootstrap_connection.cursor.return_value = bootstrap_cursor
    bootstrap_cursor.execute.side_effect = RuntimeError("database already exists")

    worker_cursor = MagicMock()
    worker_connection = MagicMock()
    worker_connection.cursor.return_value = worker_cursor

    def _execute(sql: str) -> None:
        """Simulate an existing text search configuration and allow other DDL statements."""
        if "CREATE TEXT SEARCH CONFIGURATION zh_cn" in sql:
            raise RuntimeError("already exists")

    worker_cursor.execute.side_effect = _execute
    _route_bootstrap_connections(monkeypatch, bootstrap_connection, worker_connection)
    config = AnalyticdbVectorBySqlConfig.model_validate(_config_values())
    vector = AnalyticdbVectorBySql("collection", config)

    assert vector.pool is not None
    vector.pool.closeall()
    assert initialization_cache == {"vector_initialize_localhost": 1}
    bootstrap_cursor.close.assert_called_once()
    bootstrap_connection.close.assert_called_once()
    assert any(
        "CREATE OR REPLACE FUNCTION public.to_tsquery_from_text" in call.args[0]
        for call in worker_cursor.execute.call_args_list
    )
    assert any("CREATE SCHEMA IF NOT EXISTS dify" in call.args[0] for call in worker_cursor.execute.call_args_list)


def test_initialize_vector_database_raises_runtime_error_when_zhparser_fails(
    monkeypatch: pytest.MonkeyPatch, initialization_cache: dict[str, int]
) -> None:
    """A missing extension rolls back initialization, surfaces the error and leaves the host uncached."""
    bootstrap_connection = MagicMock()
    worker_cursor = MagicMock()
    worker_connection = MagicMock()
    worker_connection.cursor.return_value = worker_cursor
    worker_cursor.execute.side_effect = RuntimeError("zhparser unavailable")
    _route_bootstrap_connections(monkeypatch, bootstrap_connection, worker_connection)
    config = AnalyticdbVectorBySqlConfig.model_validate(_config_values())

    with pytest.raises(RuntimeError, match="Failed to create zhparser extension"):
        AnalyticdbVectorBySql("collection", config)

    assert initialization_cache == {}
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
