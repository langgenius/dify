"""Receipts are additive, tenant-scoped and removable without changing any resource."""

import importlib
from io import StringIO

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations

migration = importlib.import_module("migrations.versions.2026_12_09_1800-92ea17b8c104_add_app_quota_transitions")


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_create_and_drop_only_the_receipt_table(dialect: str) -> None:
    output = StringIO()
    ctx = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    with Operations.context(ctx):
        migration.upgrade()
        migration.downgrade()
    ddl = output.getvalue()
    assert "PRIMARY KEY (tenant_id, transition_id)" in ddl
    assert "UNIQUE (tenant_id, revision)" in ddl
    assert "DROP TABLE app_quota_transitions" in ddl
    assert "UPDATE " not in ddl
    assert "ALTER TABLE" not in ddl
