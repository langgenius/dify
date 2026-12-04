"""Shared helpers for resolving database container images and backend selection in tests."""

from __future__ import annotations

import os

import pytest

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
