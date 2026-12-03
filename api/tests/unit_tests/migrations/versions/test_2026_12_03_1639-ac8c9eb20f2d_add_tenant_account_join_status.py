"""Memberships survive both directions of the seat-status migration."""

import importlib

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

migration = importlib.import_module("migrations.versions.2026_12_03_1639-ac8c9eb20f2d_add_tenant_account_join_status")


def test_existing_rows_and_old_writers_default_to_active() -> None:
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        connection.exec_driver_sql("CREATE TABLE tenant_account_joins (id INTEGER PRIMARY KEY, role VARCHAR(16))")
        insert = "INSERT INTO tenant_account_joins (id, role) VALUES (?, ?)"
        connection.exec_driver_sql(insert, (1, "owner"))

        migration.upgrade()
        connection.exec_driver_sql(insert, (2, "editor"))
        assert connection.exec_driver_sql("SELECT status FROM tenant_account_joins ORDER BY id").scalars().all() == [
            "active",
            "active",
        ]
        columns = {c["name"]: c for c in sa.inspect(connection).get_columns("tenant_account_joins")}
        assert not columns["status"]["nullable"]
        connection.exec_driver_sql("UPDATE tenant_account_joins SET status = 'disabled' WHERE id = 2")

        migration.downgrade()
        assert [c["name"] for c in sa.inspect(connection).get_columns("tenant_account_joins")] == ["id", "role"]
        assert connection.exec_driver_sql("SELECT id, role FROM tenant_account_joins ORDER BY id").all() == [
            (1, "owner"),
            (2, "editor"),
        ]
