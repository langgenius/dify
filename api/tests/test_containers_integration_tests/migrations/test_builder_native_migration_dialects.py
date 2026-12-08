"""Check Builder migration round trips on each supported database."""

from collections.abc import Iterator

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.engine import Connection, make_url
from testcontainers.core.wait_strategies import ExecWaitStrategy
from testcontainers.mysql import MySqlContainer
from testcontainers.postgres import PostgresContainer

from models.base import TypeBase
from tests.helpers.builder_migration import load_builder_migration


@pytest.fixture(params=["postgresql", "mysql"])
def migrated_connection(request: pytest.FixtureRequest, free_tcp_port: int) -> Iterator[Connection]:
    container = (
        PostgresContainer("postgres:14-alpine")
        if request.param == "postgresql"
        else MySqlContainer("mysql:8.0", dialect="pymysql", username="root", password="test")
    )
    # Use an OS-assigned unused port: Docker's empty HostPort allocation collided
    # on the Linux CI daemon.
    container.with_bind_ports(container.port, free_tcp_port)
    probe = (
        'PGPASSWORD="$POSTGRES_PASSWORD" psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" '
        '--host 127.0.0.1 -tAc "SELECT 1"'
        if request.param == "postgresql"
        else 'mysql --protocol=TCP --host=127.0.0.1 --user=root --password="$MYSQL_ROOT_PASSWORD" '
        '--database="$MYSQL_DATABASE" -Nse "SELECT 1"'
    )
    container.waiting_for(ExecWaitStrategy(["sh", "-c", probe]).with_startup_timeout(30))
    with container:
        engine = sa.create_engine(make_url(container.get_connection_url()).set(host="127.0.0.1"))
        try:
            with engine.connect() as connection:
                with Operations.context(
                    MigrationContext.configure(connection, opts={"target_metadata": TypeBase.metadata})
                ):
                    load_builder_migration().upgrade()
                    yield connection
        finally:
            engine.dispose()


def test_builder_storage_round_trips_without_retired_tables(migrated_connection: Connection) -> None:
    connection = migrated_connection
    migration = load_builder_migration()
    expected = {
        "dify_builder_sessions",
        "dify_builder_session_commits",
        "dify_builder_runs",
        "dify_builder_test_inputs",
        "dify_builder_conversation_items",
        "dify_builder_snapshots",
        "dify_builder_checkpoints",
        "dify_builder_cognition_policies",
        "dify_builder_material",
        "dify_builder_workflow_writers",
        "dify_builder_fix_intents",
    }
    assert set(sa.inspect(connection).get_table_names()) == expected
    migration.downgrade()
    assert sa.inspect(connection).get_table_names() == []
    migration.upgrade()
    assert set(sa.inspect(connection).get_table_names()) == expected
