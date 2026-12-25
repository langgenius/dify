"""Shared helpers for resolving database container images and backend selection in tests."""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager
from uuid import uuid4

import psycopg2
import pymysql
import pytest
from psycopg2.errors import UniqueViolation
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session
from testcontainers.mysql import MySqlContainer
from testcontainers.postgres import PostgresContainer

DEFAULT_POSTGRES_TEST_IMAGE = "postgres:15-alpine"
DEFAULT_MYSQL_TEST_IMAGE = "mysql:8.0"
DEFAULT_PGDATA_PATH = "/var/lib/postgresql/data/pgdata"

TEST_DB_TYPE_ENV = "TEST_DB_TYPE"
TEST_POSTGRES_IMAGE_ENV = "TEST_POSTGRES_IMAGE"
TEST_MYSQL_IMAGE_ENV = "TEST_MYSQL_IMAGE"


def get_test_db_type() -> str:
    """Return the active test database backend ('postgresql' or 'mysql')."""
    return os.environ.get(TEST_DB_TYPE_ENV, "postgresql").strip().lower()


def is_mysql_test_backend() -> bool:
    """Return True when containerized integration tests target MySQL."""
    return get_test_db_type() == "mysql"


def get_test_postgres_image(default: str = DEFAULT_POSTGRES_TEST_IMAGE) -> str:
    """Return the PostgreSQL image for test containers, honoring TEST_POSTGRES_IMAGE."""
    return os.environ.get(TEST_POSTGRES_IMAGE_ENV) or default


def get_test_mysql_image(default: str = DEFAULT_MYSQL_TEST_IMAGE) -> str:
    """Return the MySQL image for test containers, honoring TEST_MYSQL_IMAGE."""
    return os.environ.get(TEST_MYSQL_IMAGE_ENV) or default


def skip_on_mysql(reason: str = "PostgreSQL-specific lock or error semantics") -> pytest.MarkDecorator:
    """Skip a test or module when containerized tests target MySQL."""
    return pytest.mark.skipif(is_mysql_test_backend(), reason=reason)


@contextmanager
def separate_database(request: pytest.FixtureRequest, backend: str) -> Generator[Engine]:
    """Yield an engine for an empty 'postgresql' or 'mysql' database that no other test uses."""
    if backend == "postgresql":
        with PostgresContainer(get_test_postgres_image()) as postgres:
            engine = create_engine(postgres.get_connection_url())
            try:
                yield engine
            finally:
                engine.dispose()
        return

    server = request.getfixturevalue("mysql_server")
    assert isinstance(server, MySqlContainer)
    url = make_url(server.get_connection_url())
    database = f"test_{uuid4().hex}"
    admin = create_engine(url.set(username="root", password=server.root_password))
    try:
        with admin.begin() as connection:
            connection.execute(text(f"CREATE DATABASE {database}"))
            connection.execute(text(f"GRANT ALL PRIVILEGES ON {database}.* TO '{server.username}'@'%'"))
    finally:
        admin.dispose()
    # The database goes away with the server.
    engine = create_engine(url.set(database=database))
    try:
        yield engine
    finally:
        engine.dispose()


def _dialect_name(target: Connection | Session) -> str:
    if isinstance(target, Connection):
        return target.dialect.name
    return target.get_bind().dialect.name


def set_lock_timeout(target: Connection | Session, *, seconds: int) -> None:
    """Set a lock wait timeout using the active database dialect."""
    if _dialect_name(target) == "postgresql":
        target.execute(text(f"SET LOCAL lock_timeout = '{seconds}s'"))
    else:
        target.execute(text(f"SET SESSION innodb_lock_wait_timeout = {seconds}"))


def set_statement_timeout(target: Connection | Session, *, seconds: int) -> None:
    """Set a statement execution timeout using the active database dialect."""
    if _dialect_name(target) == "postgresql":
        target.execute(text(f"SET LOCAL statement_timeout = '{seconds}s'"))
    else:
        target.execute(text(f"SET SESSION max_execution_time = {seconds * 1000}"))


def is_lock_timeout_error(error: DBAPIError) -> bool:
    """Return True if a SQLAlchemy DBAPIError represents a lock wait timeout."""
    orig = error.orig
    if isinstance(orig, psycopg2.Error):
        return orig.pgcode == "55P03"
    if isinstance(orig, pymysql.MySQLError):
        return bool(orig.args) and orig.args[0] == 1205
    return False


def assert_unique_violation(error: BaseException | None, *, constraint_name: str) -> None:
    """Assert that an IntegrityError came from the named unique constraint."""
    assert isinstance(error, IntegrityError)
    orig = error.orig
    if isinstance(orig, UniqueViolation):
        assert orig.diag.constraint_name == constraint_name
        return
    if isinstance(orig, pymysql.err.IntegrityError):
        assert orig.args
        assert orig.args[0] == 1062
        assert constraint_name in str(orig)
        return
    raise AssertionError(f"Expected unique violation for {constraint_name}, got {orig!r}")
