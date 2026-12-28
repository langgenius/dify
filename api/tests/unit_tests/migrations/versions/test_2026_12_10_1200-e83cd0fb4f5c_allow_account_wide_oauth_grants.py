from __future__ import annotations

import importlib.util
from io import StringIO
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import IntegrityError

_PATH = (
    Path(__file__).resolve().parents[4]
    / "migrations/versions/2026_12_10_1200-e83cd0fb4f5c_allow_account_wide_oauth_grants.py"
)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("allow_account_wide_oauth_grants", _PATH)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _ids(connection: sa.Connection, table: str) -> list[str]:
    return list(connection.execute(sa.text(f"SELECT id FROM {table} ORDER BY id")).scalars())


def test_upgrade_admits_an_account_wide_grant_and_downgrade_revokes_it() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    migration = _migration()
    with engine.begin() as connection:
        connection.execute(sa.text("CREATE TABLE oauth_grants (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL)"))
        connection.execute(sa.text("CREATE TABLE oauth_access_tokens (id TEXT PRIMARY KEY, grant_id TEXT)"))
        connection.execute(sa.text("INSERT INTO oauth_grants VALUES ('one-workspace', 'tenant-1')"))
        with patch.object(migration, "op", Operations(MigrationContext.configure(connection))):
            migration.upgrade()
            connection.execute(sa.text("INSERT INTO oauth_grants VALUES ('every-workspace', NULL)"))
            connection.execute(
                sa.text(
                    "INSERT INTO oauth_access_tokens VALUES "
                    "('kept', 'one-workspace'), ('revoked', 'every-workspace'), ('personal', NULL)"
                )
            )

            migration.downgrade()

            assert _ids(connection, "oauth_grants") == ["one-workspace"]
            assert _ids(connection, "oauth_access_tokens") == ["kept", "personal"]
            with pytest.raises(IntegrityError):
                connection.execute(sa.text("INSERT INTO oauth_grants VALUES ('again', NULL)"))
    engine.dispose()


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_migration_renders_for_supported_databases(dialect: str) -> None:
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    migration = _migration()
    with patch.object(migration, "op", Operations(context)):
        migration.upgrade()
        migration.downgrade()
    sql = output.getvalue()
    assert "ALTER TABLE oauth_grants" in sql
    assert "DELETE FROM oauth_access_tokens" in sql
    assert "DELETE FROM oauth_grants WHERE tenant_id IS NULL" in sql
