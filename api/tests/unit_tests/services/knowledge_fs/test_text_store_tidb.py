import re
import ssl
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from unittest.mock import patch

import pymysql
import pytest

from models.dataset import TidbAuthBinding
from models.enums import TidbAuthBindingStatus
from services.knowledge_fs.text_store import TextIndexPendingError, configured_text_client, execute_text_request
from services.knowledge_fs.text_store_tidb import TidbTextStore, _sql_endpoint
from services.knowledge_fs.vector_store import VectorStoreUnavailableError
from tests.unit_tests.services.knowledge_fs.test_text_store import GENERATION, A, point, request


@dataclass
class _FakeCursor:
    """pymysql cursor double: queued fetchone rows win over the steady fetchone value."""

    fetchone_queue: list[object] = field(default_factory=list)
    fetchone_value: object = (1,)
    fetchall_value: list[tuple[object, ...]] = field(default_factory=list)
    execute_error: BaseException | Callable[..., None] | None = None
    executed: list[tuple[str, *tuple[object, ...]]] = field(default_factory=list)
    executemany_calls: list[tuple[str, Sequence[object]]] = field(default_factory=list)

    def __enter__(self) -> "_FakeCursor":
        return self

    def __exit__(self, *_exc_info: object) -> None:
        return None

    def execute(self, sql: str, *args: object) -> None:
        self.executed.append((sql, *args))
        if isinstance(self.execute_error, BaseException):
            raise self.execute_error
        if self.execute_error is not None:
            self.execute_error(sql, *args)

    def executemany(self, sql: str, rows: Sequence[object]) -> None:
        self.executemany_calls.append((sql, rows))

    def fetchone(self) -> object:
        if self.fetchone_queue:
            return self.fetchone_queue.pop(0)
        return self.fetchone_value

    def fetchall(self) -> list[tuple[object, ...]]:
        return self.fetchall_value


@dataclass
class _FakeConnection:
    cursor_double: _FakeCursor = field(default_factory=_FakeCursor)
    close_count: int = 0
    selected_databases: list[str] = field(default_factory=list)

    def cursor(self) -> _FakeCursor:
        return self.cursor_double

    def close(self) -> None:
        self.close_count += 1

    def select_db(self, name: str) -> None:
        self.selected_databases.append(name)


@pytest.fixture
def connection() -> _FakeConnection:
    return _FakeConnection()


@pytest.fixture
def cursor(connection: _FakeConnection) -> _FakeCursor:
    return connection.cursor_double


@pytest.fixture
def store(connection: _FakeConnection) -> TidbTextStore:
    return TidbTextStore(connection)  # type: ignore[arg-type]


def test_native_tidb_ddl_write_readback_query_and_delete(
    store: TidbTextStore, connection: _FakeConnection, cursor: _FakeCursor
) -> None:
    cursor.fetchone_queue = [None, None, (1,)]
    execute_text_request(store, request("upsert", points=[point()]))
    sqls = [call[0] for call in cursor.executed]
    assert any("FULLTEXT INDEX" in sql and "MULTILINGUAL" in sql for sql in sqls)
    assert "ON DUPLICATE KEY UPDATE id=id" in cursor.executemany_calls[-1][0]
    cursor.fetchone_queue.clear()
    cursor.fetchone_value = (1,)
    cursor.fetchall_value = [(A, GENERATION, point()["content_hash"], point()["text"])]
    assert execute_text_request(store, request("get", ids=[A]))["points"] == [point()]
    cursor.fetchall_value = [(A, 1.25)]
    assert execute_text_request(store, request("search", ids=[A], query="退 款"))["matches"] == [
        {"id": A, "score": 1.25}
    ]
    sql, params = cursor.executed[-1]
    assert "IGNORE INDEX (PRIMARY)" in sql
    assert "READ_FROM_STORAGE(TIFLASH[" in sql
    assert "CONCAT(' ',text,' ') LIKE %s ESCAPE '!'" in sql
    assert "id IN (%s)" in sql
    assert params == ("退 款", "退 款", A, "% 款 %", "% 退 %", 10)
    cursor.fetchall_value = list[tuple[object, ...]]()
    execute_text_request(store, request("delete", ids=[A]))
    cursor.fetchall_value = [(A, GENERATION, point()["content_hash"], point()["text"])]
    with pytest.raises(VectorStoreUnavailableError, match="not visible"):
        execute_text_request(store, request("delete", ids=[A]))
    store.close()
    assert connection.close_count == 1


@pytest.mark.parametrize("operation", ["get", "delete", "search"])
def test_missing_index_distinct_from_provider_failure(
    store: TidbTextStore, cursor: _FakeCursor, operation: str
) -> None:
    cursor.fetchone_value = None
    payload = request(operation, ids=[A], **({"query": "refund"} if operation == "search" else {}))
    if operation == "search":
        with pytest.raises(VectorStoreUnavailableError, match="missing"):
            execute_text_request(store, payload)
    else:
        assert execute_text_request(store, payload) == {"points": [], "matches": []}
    cursor.execute_error = OSError("unavailable")
    with pytest.raises(OSError, match="unavailable"):
        execute_text_request(store, payload)


@pytest.mark.parametrize("replica", [None, (0,)])
def test_unready_columnar_index_requires_retry(
    store: TidbTextStore, cursor: _FakeCursor, replica: tuple[int, ...] | None
) -> None:
    cursor.fetchone_queue = [(1,), replica]
    with pytest.raises(TextIndexPendingError):
        execute_text_request(store, request("search", ids=[A], query="refund"))


@pytest.mark.parametrize("code", [1061, 8200])
def test_concurrent_ddl_only_accepts_duplicate_index(store: TidbTextStore, cursor: _FakeCursor, code: int) -> None:
    cursor.fetchone_queue = [(1,), None, (1,)]

    def execute(sql: str, *_args: object) -> None:
        if "ALTER TABLE" in sql:
            raise pymysql.err.OperationalError(code, "duplicate or unsupported")

    cursor.execute_error = execute
    if code == 1061:
        execute_text_request(store, request("upsert", points=[point()]))
    else:
        with pytest.raises(pymysql.err.OperationalError):
            execute_text_request(store, request("upsert", points=[point()]))


def test_uses_existing_dify_tenant_binding_and_tls_metadata_endpoint(config_overrides: Callable[..., None]) -> None:
    config_overrides(VECTOR_STORE="tidb_on_qdrant")
    config_overrides(TIDB_API_URL="https://cloud.example.test")
    config_overrides(TIDB_PUBLIC_KEY="test-public")
    config_overrides(TIDB_PRIVATE_KEY="test-private")
    binding = TidbAuthBinding(
        tenant_id=A,
        cluster_id="cluster-test",
        cluster_name="cluster",
        active=True,
        status=TidbAuthBindingStatus.ACTIVE,
        account="test-account",
        password="test-password",
    )
    _sql_endpoint.cache_clear()
    with (
        patch("services.knowledge.embedding.vector.resolve_tidb_auth_binding", return_value=binding) as resolver,
        patch(
            "dify_vdb_tidb_on_qdrant.tidb_service.TidbService.get_tidb_serverless_cluster",
            return_value={"endpoints": {"public": {"host": "tenant.example.test", "port": 4000}}},
        ) as metadata,
        patch("pymysql.connect") as connect,
    ):
        with configured_text_client(A, allow_create=False) as native:
            assert isinstance(native, TidbTextStore)
        resolver.assert_called_once_with(A, allow_create=False)
        kwargs = connect.call_args.kwargs
        assert kwargs["host"] == "tenant.example.test"
        assert kwargs["user"] == binding.account
        assert kwargs["database"] is None
        assert kwargs["autocommit"] is True
        assert kwargs["ssl"].check_hostname
        assert kwargs["ssl"].verify_mode == ssl.CERT_REQUIRED
        connect.return_value.cursor.assert_not_called()
        assert _sql_endpoint("cluster-test") == ("tenant.example.test", 4000)
        metadata.assert_called_once()
        connect.return_value.close.assert_called_once()
    _sql_endpoint.cache_clear()


@pytest.fixture
def tenant_binding() -> TidbAuthBinding:
    return TidbAuthBinding(
        tenant_id=A,
        cluster_id="cluster-test",
        cluster_name="cluster",
        active=True,
        status=TidbAuthBindingStatus.ACTIVE,
        account="test-account",
        password="test-password",
    )


@pytest.mark.parametrize("database_exists", [False, True])
def test_first_text_write_initializes_database_without_a_vector_write(
    tenant_binding: TidbAuthBinding, database_exists: bool
) -> None:
    with (
        patch("services.knowledge.embedding.vector.resolve_tidb_auth_binding", return_value=tenant_binding) as resolver,
        patch("services.knowledge_fs.text_store_tidb._sql_endpoint", return_value=("tenant.example.test", 4000)),
        patch("pymysql.connect") as connect,
    ):
        connection = connect.return_value

        def open_connection(**kwargs: object) -> object:
            if kwargs.get("database") == "ai" and not database_exists:
                raise pymysql.err.OperationalError(1049, "Unknown database 'ai'")
            return connection

        def execute(sql: str) -> None:
            nonlocal database_exists
            assert sql == "CREATE DATABASE IF NOT EXISTS `ai`"
            database_exists = True

        def select_database(name: str) -> None:
            if name != "ai" or not database_exists:
                raise pymysql.err.OperationalError(1049, "Unknown database")

        connect.side_effect = open_connection
        connection.cursor.return_value.__enter__.return_value.execute.side_effect = execute
        connection.select_db.side_effect = select_database
        store = TidbTextStore.from_tenant(A, allow_create=True)

        assert database_exists
        assert store.connection is connection
        resolver.assert_called_once_with(A, allow_create=True)
        connection.select_db.assert_called_once_with("ai")
        kwargs = connect.call_args.kwargs
        assert kwargs["host"] == "tenant.example.test"
        assert kwargs["user"] == tenant_binding.account
        assert kwargs["password"] == tenant_binding.password
        assert kwargs["ssl"].check_hostname
        assert kwargs["ssl"].verify_mode == ssl.CERT_REQUIRED
        connection.close.assert_not_called()


@pytest.mark.parametrize("stage", ["create", "select"])
@pytest.mark.parametrize("close_fails", [False, True])
def test_database_initialization_failure_closes_connection_and_preserves_error(
    tenant_binding: TidbAuthBinding, stage: str, close_fails: bool
) -> None:
    error = pymysql.err.OperationalError(1142, "database permission denied")
    with (
        patch("services.knowledge.embedding.vector.resolve_tidb_auth_binding", return_value=tenant_binding),
        patch("services.knowledge_fs.text_store_tidb._sql_endpoint", return_value=("tenant.example.test", 4000)),
        patch("pymysql.connect") as connect,
    ):
        connection = connect.return_value
        if close_fails:
            connection.close.side_effect = OSError("connection already lost")
        if stage == "create":
            connection.cursor.return_value.__enter__.return_value.execute.side_effect = error
        else:
            connection.select_db.side_effect = error

        with pytest.raises(pymysql.err.OperationalError) as raised:
            TidbTextStore.from_tenant(A, allow_create=True)

        assert raised.value is error
        connection.close.assert_called_once()


@pytest.mark.parametrize("allow_create", [False, True])
def test_database_connection_errors_are_not_retried_or_hidden(
    tenant_binding: TidbAuthBinding, allow_create: bool
) -> None:
    error = pymysql.err.OperationalError(1045, "access denied")
    with (
        patch("services.knowledge.embedding.vector.resolve_tidb_auth_binding", return_value=tenant_binding),
        patch("services.knowledge_fs.text_store_tidb._sql_endpoint", return_value=("tenant.example.test", 4000)),
        patch("pymysql.connect", side_effect=error) as connect,
    ):
        with pytest.raises(pymysql.err.OperationalError) as raised:
            TidbTextStore.from_tenant(A, allow_create=allow_create)

        assert raised.value is error
        connect.assert_called_once()


@pytest.mark.parametrize("operation", ["get", "delete", "search"])
@pytest.mark.parametrize("database_exists", [False, True])
def test_non_creating_operations_check_index_before_selecting_database(
    config_overrides: Callable[..., None], connection: _FakeConnection, operation: str, database_exists: bool
) -> None:
    config_overrides(VECTOR_STORE="tidb_on_qdrant")
    connection.cursor_double.fetchone_value = (1,) if database_exists else None
    payload = request(operation, ids=[A], **({"query": "refund"} if operation == "search" else {}))

    def connect(**kwargs: object) -> _FakeConnection:
        if kwargs.get("database") == "ai" and not database_exists:
            raise pymysql.err.OperationalError(1049, "Unknown database 'ai'")
        return connection

    with (
        patch("services.knowledge.embedding.vector.resolve_tidb_auth_binding") as resolver,
        patch("services.knowledge_fs.text_store_tidb._sql_endpoint", return_value=("tenant.example.test", 4000)),
        patch("pymysql.connect", side_effect=connect) as open_connection,
    ):
        if operation == "search" and not database_exists:
            with pytest.raises(VectorStoreUnavailableError, match="index is missing"):
                with configured_text_client(A) as client:
                    execute_text_request(client, payload)
        else:
            with configured_text_client(A) as client:
                assert execute_text_request(client, payload) == {"points": [], "matches": []}

        resolver.assert_called_once_with(A, allow_create=False)
        assert open_connection.call_args.kwargs["database"] is None
    assert connection.selected_databases == (["ai"] if database_exists else [])
    assert connection.close_count == 1
    assert not any(sql.startswith(("CREATE", "ALTER")) for sql, *_ in connection.cursor_double.executed)


@pytest.mark.parametrize(
    ("stage", "code"), [("connect", 1045), ("connect", 2003), ("lookup", 1044), ("lookup", 2013), ("select", 1049)]
)
def test_non_creating_operations_preserve_database_errors(
    config_overrides: Callable[..., None], connection: _FakeConnection, stage: str, code: int
) -> None:
    config_overrides(VECTOR_STORE="tidb_on_qdrant")
    error = pymysql.err.OperationalError(code, "provider failure")
    if stage == "lookup":
        connection.cursor_double.execute_error = error
    with (
        patch("services.knowledge.embedding.vector.resolve_tidb_auth_binding"),
        patch("services.knowledge_fs.text_store_tidb._sql_endpoint", return_value=("tenant.example.test", 4000)),
        patch("pymysql.connect", side_effect=error if stage == "connect" else None, return_value=connection),
        patch.object(connection, "select_db", side_effect=error if stage == "select" else None),
    ):
        with pytest.raises(pymysql.err.OperationalError) as raised:
            with configured_text_client(A) as client:
                execute_text_request(client, request("delete", ids=[A]))

    assert raised.value is error
    assert connection.close_count == (0 if stage == "connect" else 1)


def test_missing_cloud_endpoint_config_and_missing_cluster_fail_closed(config_overrides: Callable[..., None]) -> None:
    _sql_endpoint.cache_clear()
    config_overrides(TIDB_API_URL=None)
    with pytest.raises(VectorStoreUnavailableError, match="not configured"):
        _sql_endpoint("missing")
    config_overrides(TIDB_API_URL="https://cloud.example.test")
    config_overrides(TIDB_PUBLIC_KEY="test-public")
    config_overrides(TIDB_PRIVATE_KEY="test-private")
    with patch("dify_vdb_tidb_on_qdrant.tidb_service.TidbService.get_tidb_serverless_cluster", return_value=None):
        with pytest.raises(VectorStoreUnavailableError, match="unavailable"):
            _sql_endpoint("missing")
    _sql_endpoint.cache_clear()


def test_search_connection_and_each_sql_share_the_remaining_deadline(tenant_binding: TidbAuthBinding) -> None:
    from services.knowledge_fs.text_search_deadline import TextSearchDeadline

    with (
        patch("services.knowledge_fs.search_deadline.time.monotonic", return_value=100) as clock,
        patch("services.knowledge.embedding.vector.resolve_tidb_auth_binding", return_value=tenant_binding),
        patch("services.knowledge_fs.text_store_tidb._sql_endpoint", return_value=("tenant.test", 4000)),
        patch("pymysql.connect") as connect,
    ):
        deadline = TextSearchDeadline.from_epoch_ms(None)
        clock.return_value = 147
        store = TidbTextStore.from_tenant(A, allow_create=False, deadline=deadline)
        assert connect.call_args.kwargs["connect_timeout"] <= 3
        assert connect.call_args.kwargs["read_timeout"] <= 3
        assert connect.call_args.kwargs["write_timeout"] <= 3
        connection = connect.return_value
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (1,)
        cursor.fetchall.return_value = list[tuple[object, ...]]()
        budgets: list[int] = []

        def query(sql: str, *_args: object) -> None:
            match = re.search(r"MAX_EXECUTION_TIME\((\d+)\)", sql)
            assert match is not None, sql
            budgets.append(int(match.group(1)))
            assert connection._read_timeout <= 150 - clock.return_value
            clock.return_value += 0.5

        cursor.execute.side_effect = query
        assert store.execute(request("search", ids=[A], query="refund")) == {"points": [], "matches": []}
        assert len(budgets) == 3
        assert 0 < budgets[2] < budgets[1] < budgets[0] < 3_000
        store.close()
        connection.close.assert_called_once()
        assert connection._write_timeout <= 0.1


def test_search_deadline_closes_real_pymysql_socket_when_server_never_replies(
    tenant_binding: TidbAuthBinding, config_overrides: Callable[..., None]
) -> None:
    from gevent.socket import socketpair

    from services.knowledge_fs.text_search_deadline import TextSearchDeadline, TextSearchTimeoutError

    config_overrides(VECTOR_STORE="tidb_on_qdrant")
    client_socket, server_socket = socketpair()
    connection = pymysql.Connection(defer_connect=True)
    # Use the real driver packet reader with an already connected cooperative socket;
    # the peer deliberately never sends a SQL response.
    connection._sock = client_socket  # type: ignore[attr-defined]
    connection._rfile = client_socket.makefile("rb")  # type: ignore[attr-defined]
    connection._next_seq_id = 0  # type: ignore[attr-defined]
    connection.server_status = 0  # type: ignore[attr-defined]
    started = time.monotonic()
    try:
        with (
            patch("services.knowledge.embedding.vector.resolve_tidb_auth_binding", return_value=tenant_binding),
            patch("services.knowledge_fs.text_store_tidb._sql_endpoint", return_value=("tenant.test", 4000)),
            patch("pymysql.connect", return_value=connection),
        ):
            deadline = TextSearchDeadline.from_epoch_ms(int(time.time() * 1000) + 50)
            with pytest.raises((TextSearchTimeoutError, pymysql.err.OperationalError)):
                with deadline.enforce(), configured_text_client(A, deadline=deadline) as client:
                    execute_text_request(client, request("search", ids=[A], query="refund"))
        assert time.monotonic() - started < 0.5
        assert not connection.open
        server_socket.settimeout(0.5)
        packets = bytearray()
        while chunk := server_socket.recv(65536):
            packets.extend(chunk)
        assert b"MAX_EXECUTION_TIME" in packets
    finally:
        server_socket.close()
        client_socket.close()


def test_raw_tidb_native_query_binds_original_text_and_ids_without_like(
    store: TidbTextStore, cursor: _FakeCursor
) -> None:
    from tests.unit_tests.services.knowledge_fs.test_text_store import B, raw_request

    cursor.fetchall_value = [(A, 1.25)]
    query = "如何申请退款？ Refund_100%"
    assert execute_text_request(store, raw_request("search", ids=[A, B], query=query, limit=64))["matches"] == [
        {"id": A, "score": 1.25}
    ]
    sql, params = cursor.executed[-1]
    assert "id IN (%s,%s)" in sql
    assert "LIKE" not in sql
    assert "fts_match_word(%s,text)" in sql
    assert "READ_FROM_STORAGE(TIFLASH[" in sql
    assert params == (query, query, A, B, 64)


def test_legacy_tidb_repeated_long_query_binds_each_distinct_like_once(
    store: TidbTextStore, cursor: _FakeCursor
) -> None:
    query = " ".join("退款" * 8000)
    execute_text_request(store, request("search", ids=[A], query=query))
    sql, params = cursor.executed[-1]
    assert sql.count("LIKE %s") == 2
    assert params == (query, query, A, "% 款 %", "% 退 %", 10)
