"""Exercise revision a4c8e2f6b915 against the PostgreSQL catalog and transaction manager."""

from collections.abc import Callable, Iterator
from importlib import import_module
from types import ModuleType
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from testcontainers.community.postgres import PostgresContainer

from tests.helpers.db_containers import is_lock_timeout_error, skip_on_mysql

pytestmark: pytest.MarkDecorator = skip_on_mysql("PostgreSQL concurrent index builds and schema resolution")
revision: ModuleType = import_module(
    "migrations.versions.2026_12_21_1735-a4c8e2f6b915_add_workflow_app_log_created_at_index"
)


@pytest.fixture
def log_database(postgres_container: PostgresContainer) -> Iterator[Connection]:
    """Put the table behind another schema on search_path and remove all test objects on exit."""
    engine = sa.create_engine(postgres_container.get_connection_url())
    schema = f"logs_{uuid4().hex}"
    try:
        with engine.connect() as bind:
            bind.execute(sa.schema.CreateSchema(schema))
            bind.exec_driver_sql(
                f"CREATE TABLE {schema}.workflow_app_logs "
                "(tenant_id uuid NOT NULL, app_id uuid NOT NULL, created_at timestamp NOT NULL)"
            )
            bind.exec_driver_sql(f"SET search_path TO pg_catalog, {schema}")
            bind.commit()
            try:
                yield bind
            finally:
                bind.rollback()
                bind.execute(sa.schema.DropSchema(schema, cascade=True))
                bind.commit()
    finally:
        engine.dispose()


def _apply(bind: Connection, action: Callable[[], None]) -> None:
    """Run a revision in a fresh Alembic transaction so concurrent DDL can commit independently."""
    assert not bind.in_transaction()
    context = MigrationContext.configure(bind)
    with Operations.context(context), context.begin_transaction():
        action()


def _index_id(bind: Connection) -> int | None:
    """Return the visible index OID, or None if the name is absent."""
    return bind.scalar(sa.text("SELECT to_regclass('workflow_app_log_app_created_at_idx')::oid"))


@pytest.mark.parametrize("order", ["DESC", "DESC NULLS LAST"])
def test_reuses_and_preserves_descending_index(log_database: Connection, order: str) -> None:
    """A hand-built descending index keeps its identity across upgrade and downgrade."""
    bind = log_database
    bind.exec_driver_sql(
        f"CREATE INDEX workflow_app_log_app_created_at_idx ON workflow_app_logs (tenant_id, app_id, created_at {order})"
    )
    original = _index_id(bind)
    assert original is not None
    bind.commit()
    _apply(bind, revision.upgrade)
    _apply(bind, revision.downgrade)
    assert _index_id(bind) == original


def test_retry_after_interrupted_concurrent_build(log_database: Connection) -> None:
    """A blocked build leaves an invalid index. Reject it until cleanup, then allow a round trip."""
    bind = log_database
    # An existing writer blocks the first scan after PostgreSQL commits the catalog entry.
    with bind.engine.connect() as writer:
        writer.execute(
            sa.text("SELECT set_config('search_path', :path, true)"),
            {"path": bind.exec_driver_sql("SHOW search_path").scalar_one()},
        )
        writer.exec_driver_sql("LOCK TABLE workflow_app_logs IN ROW EXCLUSIVE MODE")
        bind.exec_driver_sql("SET lock_timeout = '500ms'")
        bind.commit()
        with pytest.raises(DBAPIError) as error:
            _apply(bind, revision.upgrade)
        assert is_lock_timeout_error(error.value)

    bind.rollback()
    bind.exec_driver_sql("RESET lock_timeout")
    assert (
        bind.scalar(
            sa.text(
                "SELECT indisvalid FROM pg_index WHERE indexrelid = 'workflow_app_log_app_created_at_idx'::regclass"
            )
        )
        is False
    )
    bind.commit()
    for action in (revision.upgrade, revision.downgrade):
        with pytest.raises(RuntimeError, match="invalid or still building"):
            _apply(bind, action)

    bind.exec_driver_sql("DROP INDEX workflow_app_log_app_created_at_idx")
    bind.commit()
    _apply(bind, revision.upgrade)
    original = _index_id(bind)
    assert original is not None
    bind.commit()
    _apply(bind, revision.upgrade)
    assert _index_id(bind) == original
    bind.commit()
    _apply(bind, revision.downgrade)
    assert _index_id(bind) is None
