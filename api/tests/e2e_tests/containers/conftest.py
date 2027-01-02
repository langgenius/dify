"""
TestContainers-based integration test configuration for Dify API.

This module provides containerized test infrastructure using TestContainers library
to spin up real database and service instances for integration testing. This approach
ensures tests run against actual service implementations rather than mocks, providing
more reliable and realistic test scenarios.
"""

import logging
import os
from collections.abc import Callable, Generator
from contextlib import ExitStack, closing
from dataclasses import dataclass
from pathlib import Path

import httpx
import psycopg2
import pymysql
import pytest
from alembic import command as alembic_command
from alembic.config import Config as AlembicConfig
from flask import Flask
from flask.testing import FlaskClient
from sqlalchemy import Connection, Engine, Table, text
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session
from testcontainers.core.container import DockerContainer
from testcontainers.core.network import Network
from testcontainers.core.wait_strategies import ExecWaitStrategy, HttpWaitStrategy, LogMessageWaitStrategy
from testcontainers.mysql import MySqlContainer
from testcontainers.postgres import PostgresContainer
from testcontainers.redis import RedisContainer

from app_factory import create_app
from extensions.ext_database import db
from extensions.ext_redis import RedisClientWrapper, redis_client
from tests.helpers.db_containers import (
    DEFAULT_PGDATA_PATH,
    get_test_mysql_image,
    get_test_postgres_image,
    is_mysql_test_backend,
)
from tests.helpers.unit.config_override import config_overrides_context

# Configure logging for test containers
logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)

DEFAULT_SANDBOX_TEST_IMAGE = "langgenius/dify-sandbox:0.2.14"
SANDBOX_TEST_IMAGE_ENV = "DIFY_SANDBOX_TEST_IMAGE"


def _wait_for_log_message(message: str, timeout: int) -> LogMessageWaitStrategy:
    return LogMessageWaitStrategy(message).with_startup_timeout(timeout)


@dataclass(frozen=True, slots=True)
class DifyTestContainerEnvironment:
    """Required database resources; sandbox and plugin daemon are opt-in fixtures."""

    postgres: PostgresContainer | MySqlContainer
    redis: RedisContainer


@pytest.fixture(scope="session")
def testcontainers_network() -> Generator[Network]:
    """Provide the shared network after all dependent containers have stopped."""
    logger.info("Creating Docker network for test container communication")
    with Network() as network:
        logger.info("Docker network created successfully with name: %s", network.name)
        yield network


@pytest.fixture(scope="session")
def postgres_container(testcontainers_network: Network) -> Generator[PostgresContainer | MySqlContainer]:
    """Provide the configured database container (PostgreSQL by default, or MySQL when TEST_DB_TYPE=mysql)."""
    if is_mysql_test_backend():
        mysql_image = get_test_mysql_image()
        mysql = MySqlContainer(image=mysql_image, dialect="pymysql").with_network(testcontainers_network)
        mysql.waiting_for(
            ExecWaitStrategy(
                [
                    "sh",
                    "-c",
                    'mysql -h 127.0.0.1 -uroot -p"$MYSQL_ROOT_PASSWORD" -e "SELECT 1"',
                ]
            ).with_startup_timeout(60)
        )

        with ExitStack() as stack:
            mysql = stack.enter_context(mysql)
            environment = stack.enter_context(pytest.MonkeyPatch.context())
            db_host = mysql.get_container_host_ip()
            db_port = mysql.get_exposed_port(3306)
            environment.setenv("DB_TYPE", "mysql")
            environment.setenv("DB_HOST", db_host)
            environment.setenv("DB_PORT", str(db_port))
            environment.setenv("DB_USERNAME", "root")
            environment.setenv("DB_PASSWORD", mysql.root_password)
            environment.setenv("DB_DATABASE", mysql.dbname)

            logger.info(
                "MySQL container started successfully - Image: %s, Host: %s, Port: %s, Database: %s",
                mysql_image,
                db_host,
                db_port,
                mysql.dbname,
            )

            connection = pymysql.connect(
                host=db_host,
                port=int(db_port),
                user="root",
                password=mysql.root_password,
                database=mysql.dbname,
                autocommit=True,
            )
            with closing(connection):
                with connection.cursor() as cursor:
                    cursor.execute("CREATE DATABASE IF NOT EXISTS dify_plugin;")

            yield mysql
        return

    # This per-worker database is discarded after the session. Keep its data
    # in bounded tmpfs to reduce I/O from full-schema TRUNCATE cleanup.
    postgres_image = get_test_postgres_image()
    postgres = (
        PostgresContainer(image=postgres_image)
        .with_env("PGDATA", DEFAULT_PGDATA_PATH)
        .with_tmpfs_mount("/var/lib/postgresql/data", size="rw,size=2g")
        .with_network(testcontainers_network)
    )
    postgres.waiting_for(
        ExecWaitStrategy(
            [
                "sh",
                "-c",
                'PGPASSWORD="$POSTGRES_PASSWORD" psql --username "$POSTGRES_USER" '
                '--dbname "$POSTGRES_DB" --host 127.0.0.1 -tAc "SELECT 1"',
            ]
        ).with_startup_timeout(30)
    )

    with ExitStack() as stack:
        postgres = stack.enter_context(postgres)
        environment = stack.enter_context(pytest.MonkeyPatch.context())
        db_host = postgres.get_container_host_ip()
        db_port = postgres.get_exposed_port(5432)
        environment.setenv("DB_TYPE", "postgresql")
        environment.setenv("DB_HOST", db_host)
        environment.setenv("DB_PORT", str(db_port))
        environment.setenv("DB_USERNAME", postgres.username)
        environment.setenv("DB_PASSWORD", postgres.password)
        environment.setenv("DB_DATABASE", postgres.dbname)

        logger.info(
            "PostgreSQL container started successfully - Host: %s, Port: %s User: %s, Database: %s",
            db_host,
            db_port,
            postgres.username,
            postgres.dbname,
        )

        connection = psycopg2.connect(
            host=db_host,
            port=db_port,
            user=postgres.username,
            password=postgres.password,
            database=postgres.dbname,
        )
        connection.autocommit = True
        with closing(connection):
            with connection.cursor() as cursor:
                cursor.execute('CREATE EXTENSION IF NOT EXISTS "uuid-ossp";')

            # CREATE DATABASE cannot run inside a transaction block.
            with closing(connection.cursor()) as cursor:
                cursor.execute("CREATE DATABASE dify_plugin;")

        yield postgres


@pytest.fixture(scope="session")
def mysql_server() -> Generator[MySqlContainer]:
    """Provide one MySQL server per worker for tests that compare database backends.

    Starting MySQL takes seconds, so these tests share the server and each use their own
    database through ``separate_database``. The data is discarded, so it stays in memory.
    """
    mysql = MySqlContainer(image=get_test_mysql_image(), dialect="pymysql").with_tmpfs_mount(
        "/var/lib/mysql", size="rw,size=1g"
    )
    with mysql:
        yield mysql


@pytest.fixture(scope="session")
def redis_container(testcontainers_network: Network) -> Generator[RedisContainer]:
    """Provide Redis with its process environment scoped to the fixture."""
    redis = RedisContainer(image="redis:6-alpine", port=6379).with_network(testcontainers_network)
    redis.waiting_for(_wait_for_log_message("Ready to accept connections", 30))

    with ExitStack() as stack:
        redis = stack.enter_context(redis)
        environment = stack.enter_context(pytest.MonkeyPatch.context())
        redis_host = redis.get_container_host_ip()
        redis_port = redis.get_exposed_port(6379)
        environment.setenv("REDIS_HOST", redis_host)
        environment.setenv("REDIS_PORT", str(redis_port))
        environment.setenv("REDIS_USERNAME", "")
        environment.setenv("REDIS_PASSWORD", "")
        environment.setenv("CELERY_BROKER_URL", f"redis://{redis_host}:{redis_port}/1")
        logger.info("Redis container started successfully - Host: %s, Port: %s", redis_host, redis_port)
        yield redis


@pytest.fixture
def application_redis(redis_container: RedisContainer) -> Generator[RedisClientWrapper]:
    """Bind real Redis without starting the Flask/database application.

    Flush this worker's test database after each consumer and restore the prior
    global client even when flushing fails. Consumer and cleanup errors propagate.
    """
    from redis import Redis

    with Redis(host=redis_container.get_container_host_ip(), port=redis_container.get_exposed_port(6379)) as client:
        previous_client = redis_client._client
        redis_client._client = client
        try:
            yield redis_client
        finally:
            try:
                client.flushdb()
            finally:
                redis_client._client = previous_client


@pytest.fixture(scope="session")
def dify_sandbox_container(testcontainers_network: Network) -> Generator[DockerContainer]:
    """Start Sandbox on the test network and yield it once its health check passes.

    Scope code execution settings to the container lifetime and restore them on teardown.
    """
    sandbox_image = os.getenv(SANDBOX_TEST_IMAGE_ENV, DEFAULT_SANDBOX_TEST_IMAGE)
    sandbox = DockerContainer(image=sandbox_image).with_network(testcontainers_network)
    sandbox.with_exposed_ports(8194)
    sandbox.waiting_for(HttpWaitStrategy(8194, "/health").with_startup_timeout(180))
    # Even a simple JavaScript worker hit 60s in CI. Leave room for the client
    # to receive the Sandbox error before the integration job's 180s pytest timeout.
    worker_timeout = 120
    sandbox.env = {
        "API_KEY": "test_api_key",
        "WORKER_TIMEOUT": str(worker_timeout),
    }

    with ExitStack() as stack:
        sandbox = stack.enter_context(sandbox)
        environment = stack.enter_context(pytest.MonkeyPatch.context())
        sandbox_host = sandbox.get_container_host_ip()
        sandbox_port = sandbox.get_exposed_port(8194)
        environment.setenv("CODE_EXECUTION_ENDPOINT", f"http://{sandbox_host}:{sandbox_port}")
        environment.setenv("CODE_EXECUTION_API_KEY", "test_api_key")
        logger.info(
            "Dify Sandbox container started successfully - Image: %s Host: %s, Port: %s",
            sandbox_image,
            sandbox_host,
            sandbox_port,
        )
        # Config may already have been read by a database-only Flask fixture.
        with config_overrides_context(
            CODE_EXECUTION_ENDPOINT=f"http://{sandbox_host}:{sandbox_port}",
            CODE_EXECUTION_API_KEY="test_api_key",
            # Give Sandbox time to report a worker timeout before the client stops waiting.
            CODE_EXECUTION_READ_TIMEOUT=worker_timeout + 15.0,
        ):
            yield sandbox


@pytest.fixture(scope="session")
def dify_plugin_daemon_container(
    testcontainers_network: Network,
    postgres_container: PostgresContainer | MySqlContainer,
    redis_container: RedisContainer,
) -> Generator[DockerContainer | None]:
    """Provide the optional plugin daemon without swallowing consumer failures."""
    postgres_container_name = postgres_container.get_wrapped_container().name
    redis_container_name = redis_container.get_wrapped_container().name
    assert postgres_container_name is not None
    assert redis_container_name is not None

    is_mysql = isinstance(postgres_container, MySqlContainer)
    db_type = "mysql" if is_mysql else "postgresql"
    db_port = "3306" if is_mysql else "5432"
    db_username = "root" if is_mysql else postgres_container.username
    db_password = postgres_container.root_password if is_mysql else postgres_container.password

    plugin_daemon = DockerContainer(image="langgenius/dify-plugin-daemon:0.6.17-local").with_network(
        testcontainers_network
    )
    plugin_daemon.with_exposed_ports(5002)
    plugin_daemon.waiting_for(_wait_for_log_message("start plugin manager daemon", 60))
    plugin_daemon.env = {
        "DB_TYPE": db_type,
        "DB_HOST": postgres_container_name,
        "DB_PORT": db_port,
        "DB_USERNAME": db_username,
        "DB_PASSWORD": db_password,
        "DB_DATABASE": "dify_plugin",
        "REDIS_HOST": redis_container_name,
        "REDIS_PORT": "6379",
        "REDIS_PASSWORD": "",
        "SERVER_PORT": "5002",
        "SERVER_KEY": "test_plugin_daemon_key",
        "MAX_PLUGIN_PACKAGE_SIZE": "52428800",
        "PPROF_ENABLED": "false",
        "DIFY_INNER_API_URL": f"http://{postgres_container_name}:5001",
        "DIFY_INNER_API_KEY": "test_inner_api_key",
        "PLUGIN_REMOTE_INSTALLING_HOST": "0.0.0.0",
        "PLUGIN_REMOTE_INSTALLING_PORT": "5003",
        "PLUGIN_WORKING_PATH": "/app/storage/cwd",
        "FORCE_VERIFYING_SIGNATURE": "false",
        "PYTHON_ENV_INIT_TIMEOUT": "120",
        "PLUGIN_MAX_EXECUTION_TIMEOUT": "600",
        "PLUGIN_STDIO_BUFFER_SIZE": "1024",
        "PLUGIN_STDIO_MAX_BUFFER_SIZE": "5242880",
        "PLUGIN_STORAGE_TYPE": "local",
        "PLUGIN_STORAGE_LOCAL_ROOT": "/app/storage",
        "PLUGIN_INSTALLED_PATH": "plugin",
        "PLUGIN_PACKAGE_CACHE_PATH": "plugin_packages",
        "PLUGIN_MEDIA_CACHE_PATH": "assets",
    }

    stack = ExitStack()
    try:
        plugin_daemon = stack.enter_context(plugin_daemon)
        plugin_daemon_host = plugin_daemon.get_container_host_ip()
        plugin_daemon_port = plugin_daemon.get_exposed_port(5002)
    except Exception:
        logger.exception("Failed to start Dify Plugin Daemon container")
        stack.close()
        logger.info("Continuing without plugin daemon - some tests may be limited")
        yield None
        return

    with stack:
        environment = stack.enter_context(pytest.MonkeyPatch.context())
        environment.setenv("PLUGIN_DAEMON_URL", f"http://{plugin_daemon_host}:{plugin_daemon_port}")
        environment.setenv("PLUGIN_DAEMON_KEY", "test_plugin_daemon_key")
        logger.info(
            "Dify Plugin Daemon container started successfully - Host: %s, Port: %s",
            plugin_daemon_host,
            plugin_daemon_port,
        )
        with config_overrides_context(
            PLUGIN_DAEMON_URL=f"http://{plugin_daemon_host}:{plugin_daemon_port}",
            PLUGIN_DAEMON_KEY="test_plugin_daemon_key",
        ):
            yield plugin_daemon


@pytest.fixture(scope="session")
def storage_environment() -> Generator[None]:
    """Provide default storage settings without overwriting caller overrides."""
    defaults = {
        "STORAGE_TYPE": "opendal",
        "OPENDAL_SCHEME": "fs",
        "OPENDAL_FS_ROOT": "/tmp/dify-storage",
    }
    with pytest.MonkeyPatch.context() as environment:
        for name, value in defaults.items():
            if name not in os.environ:
                environment.setenv(name, value)
        yield


def _get_migration_dir() -> Path:
    conftest_dir = Path(__file__).parent
    return conftest_dir.parent.parent.parent / "migrations"


def _get_engine_url(engine: Engine) -> str:
    try:
        return engine.url.render_as_string(hide_password=False).replace("%", "%%")
    except AttributeError:
        return str(engine.url).replace("%", "%%")


_UUIDv7SQL = r"""
DO $do$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_proc p
        JOIN pg_namespace n ON p.pronamespace = n.oid
        WHERE p.proname = 'uuidv7' AND n.nspname = 'pg_catalog'
    ) THEN
        /* Main function to generate a uuidv7 value with millisecond precision */
        CREATE OR REPLACE FUNCTION public.uuidv7() RETURNS uuid
        AS
        $func$
            -- Replace the first 48 bits of a uuidv4 with the current
            -- number of milliseconds since 1970-01-01 UTC
            -- and set the "ver" field to 7 by setting additional bits
        SELECT encode(
            set_bit(
                set_bit(
                    overlay(
                        uuid_send(gen_random_uuid())
                        placing substring(
                            int8send((extract(epoch from clock_timestamp()) * 1000)::bigint)
                            from 3
                        )
                        from 1 for 6
                    ),
                    52, 1
                ),
                53, 1
            ),
            'hex'
        )::uuid;
        $func$ LANGUAGE SQL VOLATILE PARALLEL SAFE;

        COMMENT ON FUNCTION public.uuidv7 IS
            'Generate a uuid-v7 value with a 48-bit timestamp (millisecond precision) and 74 bits of randomness';
    END IF;
END
$do$;

CREATE OR REPLACE FUNCTION public.uuidv7_boundary(timestamptz) RETURNS uuid
AS
$$
    /* uuid fields: version=0b0111, variant=0b10 */
SELECT encode(
               overlay('\x00000000000070008000000000000000'::bytea
                       placing substring(int8send(floor(extract(epoch from $1) * 1000)::bigint) from 3)
                       from 1 for 6),
               'hex')::uuid;
$$ LANGUAGE SQL STABLE STRICT PARALLEL SAFE;

COMMENT ON FUNCTION public.uuidv7_boundary(timestamptz) IS
    'Generate a non-random uuidv7 with the given timestamp (first 48 bits) and all random bits to 0.
    As the smallest possible uuidv7 for that timestamp, it may be used as a boundary for partitions.';
"""


def _create_app_with_containers() -> Flask:
    """
    Create Flask application configured to use test containers.

    This function creates a Flask application instance that is configured
    to connect to the test containers instead of the default development
    or production databases.

    Returns:
        Flask: Configured Flask application for containerized testing
    """
    logger.info("Creating Flask application with test container configuration...")

    # Ensure Redis client reconnects to the containerized Redis (no auth)
    from extensions import ext_redis

    ext_redis.redis_client._client = None
    # Re-create the config after environment variables have been set
    from configs import dify_config

    # Force re-creation of config with new environment variables
    dify_config.__dict__.clear()
    dify_config.__init__()

    # Create and configure the Flask application
    logger.info("Initializing Flask application...")
    sio_app, app = create_app()
    logger.info("Flask application created successfully")

    # Initialize database schema
    logger.info("Creating database schema...")

    with app.app_context():
        if db.engine.dialect.name == "postgresql":
            with db.engine.connect() as conn, conn.begin():
                conn.execute(text(_UUIDv7SQL))
            db.create_all()
        else:
            migration_dir = _get_migration_dir()
            alembic_config = AlembicConfig(str(migration_dir / "alembic.ini"))
            alembic_config.set_main_option("sqlalchemy.url", _get_engine_url(db.engine))
            alembic_config.set_main_option("script_location", str(migration_dir))
            alembic_command.upgrade(config=alembic_config, revision="head")
        # migration_dir = _get_migration_dir()
        # alembic_config = Config()
        # alembic_config.config_file_name = str(migration_dir / "alembic.ini")
        # alembic_config.set_main_option("sqlalchemy.url", _get_engine_url(db.engine))
        # alembic_config.set_main_option("script_location", str(migration_dir))
        # alembic_command.upgrade(revision="head", config=alembic_config)
    logger.info("Database schema created successfully")

    logger.info("Flask application configured and ready for testing")
    return app


@pytest.fixture(scope="session")
def set_up_containers_and_env(
    postgres_container: PostgresContainer,
    redis_container: RedisContainer,
    storage_environment: None,
) -> DifyTestContainerEnvironment:
    """
    Compose required PostgreSQL, Redis and storage settings without auxiliary services.

    Pytest owns the dependency graph and finalizes every resource fixture in
    reverse order, including when a later fixture fails during setup.

    Returns:
        DifyTestContainerEnvironment: Handles for the started containers
    """
    assert storage_environment is None
    logger.info("Test containers ready for session")
    return DifyTestContainerEnvironment(
        postgres=postgres_container,
        redis=redis_container,
    )


@pytest.fixture(scope="session")
def flask_app_with_containers(set_up_containers_and_env: DifyTestContainerEnvironment) -> Flask:
    """
    Session-scoped Flask application fixture using test containers.

    This fixture provides a Flask application instance that is configured
    to use the test containers for all database and service connections.

    Args:
        set_up_containers_and_env: Composed test container environment

    Returns:
        Flask: Configured Flask application
    """
    assert set_up_containers_and_env.postgres is not None
    logger.info("=== Creating session-scoped Flask application ===")
    app = _create_app_with_containers()
    logger.info("Session-scoped Flask application created successfully")
    return app


@pytest.fixture
def flask_req_ctx_with_containers(flask_app_with_containers: Flask) -> Generator[None]:
    """
    Request context fixture for containerized Flask application.

    This fixture provides a Flask request context for tests that need
    to interact with the Flask application within a request scope.

    Args:
        flask_app_with_containers: Flask application fixture

    Yields:
        None: Request context is active during yield
    """
    logger.debug("Creating Flask request context...")
    with flask_app_with_containers.test_request_context():
        logger.debug("Flask request context active")
        yield
    logger.debug("Flask request context closed")


@pytest.fixture
def test_client_with_containers(flask_app_with_containers: Flask) -> Generator[FlaskClient]:
    """
    Test client fixture for containerized Flask application.

    This fixture provides a Flask test client that can be used to make
    HTTP requests to the containerized application for integration testing.

    Args:
        flask_app_with_containers: Flask application fixture

    Yields:
        FlaskClient: Test client instance
    """
    logger.debug("Creating Flask test client...")
    with flask_app_with_containers.test_client() as client:
        logger.debug("Flask test client ready")
        yield client
    logger.debug("Flask test client closed")


@pytest.fixture
def db_session_with_containers(flask_app_with_containers: Flask) -> Generator[Session]:
    """
    Database session fixture for containerized testing.

    This fixture provides a SQLAlchemy database session that is connected
    to the test PostgreSQL container, allowing tests to interact with
    the database directly.

    Args:
        flask_app_with_containers: Flask application fixture

    Yields:
        Session: Database session instance
    """
    logger.debug("Creating database session...")
    with flask_app_with_containers.app_context():
        session = db.session()
        logger.debug("Database session created and ready")
        try:
            yield session
        finally:
            session.close()
            logger.debug("Database session closed")


def _tables_to_reset(conn: Connection, tables: list[Table]) -> list[Table]:
    """Return the tables that hold rows, plus those whose id counter outlives deleted rows."""
    preparer = conn.dialect.identifier_preparer
    query = " UNION ALL ".join(
        f"SELECT {index} WHERE EXISTS (SELECT 1 FROM {preparer.format_table(table)})"
        for index, table in enumerate(tables)
    )
    with_rows = set(conn.scalars(text(query)))
    return [table for index, table in enumerate(tables) if index in with_rows or table.autoincrement_column is not None]


def _truncate_container_database(app: Flask, *, lock_timeout_seconds: int = 5) -> None:
    """
    Reset application tables after a container integration test.

    Tests in this package share one PostgreSQL container for performance, while
    application code may commit through db.session, Session(db.engine), or
    session_factory-created sessions. Truncating after each test gives the suite
    a central DB isolation contract that does not depend on which session a test used.
    This only covers SQLAlchemy application tables in db.metadata for now;
    object storage and custom ad hoc metadata still need their own cleanup.

    TRUNCATE costs about the same for an empty table as for a used one, and most tests
    write to few tables or none, so only tables that hold rows are truncated. Every table is
    locked first, so a transaction that a test left open fails the cleanup instead of hiding
    its uncommitted rows from that check.
    """
    with app.app_context():
        db.session.remove()

        # Module fixtures legitimately drop and rebuild schema subsets through real
        # migrations, so db.metadata can describe tables that are absent right now.
        # TRUNCATE names every table in one statement and fails outright on a missing
        # relation, which would fail every remaining test in the module rather than
        # the one that dropped it. Reset what actually exists.
        present = set(sa_inspect(db.engine).get_table_names())
        tables = [table for table in db.metadata.sorted_tables if table.name in present]
        absent = [table.name for table in db.metadata.sorted_tables if table.name not in present]
        if absent:
            # Visible rather than silent: a fixture dropped these on purpose, but a
            # genuinely missing table should still be traceable from the test log.
            logger.debug("Skipping truncate for absent tables: %s", ", ".join(sorted(absent)))
        if not tables:
            return

        preparer = db.engine.dialect.identifier_preparer

        table_names = [preparer.format_table(table) for table in tables]

        if db.engine.dialect.name == "postgresql":
            with db.engine.begin() as conn:
                conn.execute(text(f"SET LOCAL lock_timeout = '{lock_timeout_seconds}s'"))
                conn.execute(text(f"LOCK TABLE {', '.join(table_names)} IN ACCESS EXCLUSIVE MODE"))
                used_names = ", ".join(preparer.format_table(table) for table in _tables_to_reset(conn, tables))
                if used_names:
                    conn.execute(text(f"TRUNCATE TABLE {used_names} RESTART IDENTITY CASCADE"))
        else:
            with db.engine.begin() as conn:
                conn.execute(text(f"SET lock_wait_timeout = {lock_timeout_seconds}, FOREIGN_KEY_CHECKS = 0"))
                try:
                    conn.execute(text(f"LOCK TABLES {', '.join(f'{name} WRITE' for name in table_names)}"))
                    for table in _tables_to_reset(conn, tables):
                        conn.execute(text(f"TRUNCATE TABLE {preparer.format_table(table)}"))
                finally:
                    # These outlive the transaction, and the connection returns to the pool.
                    conn.execute(text("UNLOCK TABLES"))
                    conn.execute(text("SET lock_wait_timeout = DEFAULT, FOREIGN_KEY_CHECKS = 1"))

        db.session.remove()


def _flush_container_redis(app: Flask) -> None:
    """
    Reset Redis after a container integration test.

    Tests in this package share one Redis container for performance. Application
    code stores temporary tokens, rate-limit counters, locks, and cache entries
    there, so flushing after each test gives Redis-backed state the same
    isolation contract as the PostgreSQL container.
    """
    with app.app_context():
        app.extensions["redis"].flushdb()


@pytest.fixture(autouse=True)
def isolate_container_database(request: pytest.FixtureRequest) -> Generator[None]:
    """
    Clean DB and Redis state after tests that use the containerized Flask app.

    This fixture intentionally does not depend on flask_app_with_containers so
    tests under this package do not start the full app/container stack just to
    run state cleanup.
    """
    yield

    if "flask_app_with_containers" not in request.fixturenames:
        return

    app = request.getfixturevalue("flask_app_with_containers")
    assert isinstance(app, Flask)
    try:
        _truncate_container_database(app)
    finally:
        _flush_container_redis(app)


@pytest.fixture(scope="package", autouse=True)
def mock_ssrf_proxy_requests() -> Generator[Callable[..., httpx.Response]]:
    """
    Avoid outbound network during containerized tests by stubbing SSRF proxy helpers.

    Yield the original facade so a witness that intercepts Client.send can
    restore it locally after installing its synthetic physical transport.
    """

    from unittest.mock import patch

    from core.helper import ssrf_proxy

    actual_make_request = ssrf_proxy.make_request

    def _fake_request(method: str, url: str, **_kwargs: object) -> httpx.Response:
        request = httpx.Request(method=method, url=url)
        return httpx.Response(200, request=request, content=b"")

    with (
        patch("core.helper.ssrf_proxy.make_request", side_effect=_fake_request),
        patch("core.helper.ssrf_proxy.get", side_effect=lambda url, **kw: _fake_request("GET", url, **kw)),
        patch("core.helper.ssrf_proxy.post", side_effect=lambda url, **kw: _fake_request("POST", url, **kw)),
        patch("core.helper.ssrf_proxy.put", side_effect=lambda url, **kw: _fake_request("PUT", url, **kw)),
        patch("core.helper.ssrf_proxy.patch", side_effect=lambda url, **kw: _fake_request("PATCH", url, **kw)),
        patch("core.helper.ssrf_proxy.delete", side_effect=lambda url, **kw: _fake_request("DELETE", url, **kw)),
        patch("core.helper.ssrf_proxy.head", side_effect=lambda url, **kw: _fake_request("HEAD", url, **kw)),
    ):
        yield actual_make_request
