"""Migration tests for bd78540f31e2 (nullable apps.last_run_at and agents.last_run_at)."""

from __future__ import annotations

import importlib
from datetime import datetime
from io import StringIO
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection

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


def _create_parent_tables(bind: Connection) -> sa.MetaData:
    metadata = sa.MetaData()
    sa.Table(
        "apps",
        metadata,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    sa.Table(
        "agents",
        metadata,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    metadata.create_all(bind)
    return metadata


def test_migration_is_single_head_revising_external_agent_backend() -> None:
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[4] / "migrations"))
    assert scripts.get_heads() == ["bd78540f31e2"]
    assert migration_module.revision == "bd78540f31e2"
    assert migration_module.down_revision == "c3025byoa1124"


def test_sqlite_upgrade_and_downgrade_keep_existing_rows_null_and_preserve_updated_at() -> None:
    engine = sa.create_engine("sqlite://")
    existing_updated_at = datetime(2025, 6, 15, 12, 30, 0)
    app_id = str(uuid4())
    agent_id = str(uuid4())
    try:
        with engine.connect() as bind:
            metadata = _create_parent_tables(bind)
            bind.execute(metadata.tables["apps"].insert().values(id=app_id, updated_at=existing_updated_at))
            bind.execute(metadata.tables["agents"].insert().values(id=agent_id, updated_at=existing_updated_at))
            bind.commit()

            with Operations.context(MigrationContext.configure(bind)):
                migration_module.upgrade()
            bind.commit()

            inspector = sa.inspect(bind)
            for table_name in ("apps", "agents"):
                columns = {col["name"]: col for col in inspector.get_columns(table_name)}
                assert "last_run_at" in columns
                assert columns["last_run_at"]["nullable"] is True
                assert columns["last_run_at"]["default"] is None

            app_row = bind.execute(
                sa.text("SELECT last_run_at, updated_at FROM apps WHERE id = :id"), {"id": app_id}
            ).one()
            agent_row = bind.execute(
                sa.text("SELECT last_run_at, updated_at FROM agents WHERE id = :id"), {"id": agent_id}
            ).one()
            assert app_row[0] is None
            assert agent_row[0] is None
            assert str(app_row[1]).startswith("2025-06-15 12:30:00")
            assert str(agent_row[1]).startswith("2025-06-15 12:30:00")

            with Operations.context(MigrationContext.configure(bind)):
                migration_module.downgrade()
            bind.commit()

            inspector = sa.inspect(bind)
            for table_name in ("apps", "agents"):
                assert "last_run_at" not in {col["name"] for col in inspector.get_columns(table_name)}
    finally:
        engine.dispose()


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


@pytest.mark.parametrize("dialect", ["mysql"])
def test_mysql_renders_nullable_datetime_without_defaults_or_backfill(dialect: str) -> None:
    up, down = _render(dialect)
    assert "ALTER TABLE apps ADD COLUMN last_run_at DATETIME" in up
    assert "ALTER TABLE agents ADD COLUMN last_run_at DATETIME" in up
    assert "DATETIME(6)" not in up
    assert "NOT NULL" not in up
    assert "ALTER TABLE agents DROP COLUMN last_run_at" in down
    assert "ALTER TABLE apps DROP COLUMN last_run_at" in down
    assert "DEFAULT" not in up
    assert "UPDATE " not in up
