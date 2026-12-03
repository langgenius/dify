"""Migration DDL tests for bd78540f31e2 (nullable apps.last_run_at and agents.last_run_at)."""

from __future__ import annotations

import importlib
from io import StringIO

from alembic.migration import MigrationContext
from alembic.operations import Operations

migration_module = importlib.import_module("migrations.versions.2026_12_02_1200-bd78540f31e2_add_app_run_recency")


def _render(dialect: str) -> tuple[str, str]:
    output = StringIO()
    context = MigrationContext.configure(
        dialect_name=dialect, opts={"as_sql": True, "output_buffer": output, "literal_binds": True}
    )
    with Operations.context(context), context.begin_transaction():
        migration_module.upgrade()
    up = output.getvalue()
    output.seek(0)
    output.truncate()
    with Operations.context(context), context.begin_transaction():
        migration_module.downgrade()
    return up, output.getvalue()


def test_postgresql_renders_isolated_autocommit_ddl_without_defaults_or_backfill() -> None:
    up, down = _render("postgresql")
    assert "ALTER TABLE apps ADD COLUMN last_run_at TIMESTAMP WITHOUT TIME ZONE" in up
    assert "ALTER TABLE agents ADD COLUMN last_run_at TIMESTAMP WITHOUT TIME ZONE" in up
    assert "ALTER TABLE agents DROP COLUMN last_run_at" in down
    assert "ALTER TABLE apps DROP COLUMN last_run_at" in down
    assert "DEFAULT" not in up
    assert "UPDATE " not in up

    # Each DDL runs in its own autocommit block so apps and agents locks are never held together.
    for sql, ddls in (
        (
            up,
            (
                "ALTER TABLE apps ADD COLUMN last_run_at TIMESTAMP WITHOUT TIME ZONE",
                "ALTER TABLE agents ADD COLUMN last_run_at TIMESTAMP WITHOUT TIME ZONE",
            ),
        ),
        (
            down,
            (
                "ALTER TABLE agents DROP COLUMN last_run_at",
                "ALTER TABLE apps DROP COLUMN last_run_at",
            ),
        ),
    ):
        statements = [stmt.strip() for stmt in sql.split(";") if stmt.strip()]
        for ddl in ddls:
            pos = statements.index(ddl)
            assert statements[pos - 1] == "COMMIT"
            assert statements[pos + 1] == "BEGIN"


def test_mysql_renders_nullable_datetime_without_defaults_or_backfill() -> None:
    up, down = _render("mysql")
    assert "ALTER TABLE apps ADD COLUMN last_run_at DATETIME" in up
    assert "ALTER TABLE agents ADD COLUMN last_run_at DATETIME" in up
    assert "DATETIME(6)" not in up
    assert "NOT NULL" not in up
    assert "ALTER TABLE agents DROP COLUMN last_run_at" in down
    assert "ALTER TABLE apps DROP COLUMN last_run_at" in down
    assert "DEFAULT" not in up
    assert "UPDATE " not in up
