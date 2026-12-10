"""Persistence model and Alembic migration checks for app log deletion."""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.operations import Operations
from alembic.runtime.environment import EnvironmentContext
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from flask import Flask
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from models import App, AppLogDeletionTask, AppMode

_TENANT_ID = "11111111-1111-1111-1111-111111111111"
_APP_ID = "22222222-2222-2222-2222-222222222222"
_OTHER_APP_ID = "33333333-3333-3333-3333-333333333333"
_ACCOUNT_ID = "44444444-4444-4444-4444-444444444444"


def _make_task(*, app_id: str = _APP_ID, status: str = "pending") -> AppLogDeletionTask:
    return AppLogDeletionTask(
        id=str(uuid4()),
        tenant_id=_TENANT_ID,
        app_id=app_id,
        log_kind="workflow",
        actor_type="service_api_token",
        requested_by=_ACCOUNT_ID,
        status=status,
        filters_snapshot={
            "created_at__after": "2026-01-01T00:00:00Z",
            "created_at__before": "2026-06-01T00:00:00Z",
        },
        cutoff_at=datetime(2026, 6, 1, 0, 0, 0),
    )


def _dump_create_ddl(url: str) -> list[str]:
    statements: list[str] = []

    def _capture(sql: sa.ClauseElement, *_args: object, **_kwargs: object) -> None:
        statements.append(str(sql.compile(dialect=mock_engine.dialect)))

    mock_engine = sa.create_mock_engine(url, _capture)
    table = AppLogDeletionTask.__table__
    assert isinstance(table, sa.Table)
    table.create(mock_engine, checkfirst=False)
    return statements


def test_app_enable_api_log_deletion_defaults_to_false(sqlite_session_factory: sessionmaker[Session]) -> None:
    app = App(
        tenant_id=_TENANT_ID,
        name="Test App",
        mode=AppMode.WORKFLOW,
        enable_site=False,
        enable_api=True,
    )
    app.id = _APP_ID
    with sqlite_session_factory.begin() as session:
        session.add(app)

    with sqlite_session_factory() as session:
        loaded = session.get(App, _APP_ID)
        assert loaded is not None
        assert loaded.enable_api_log_deletion is False


def test_active_app_partial_unique_index_enforces_single_active_task(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(_make_task(app_id=_APP_ID, status="pending"))

    # A second active task for the same app is blocked by the partial unique index.
    with pytest.raises(IntegrityError):
        with sqlite_session_factory.begin() as session:
            session.add(_make_task(app_id=_APP_ID, status="processing"))

    # A concurrent active task for a different app in the same workspace is allowed.
    with sqlite_session_factory.begin() as session:
        session.add(_make_task(app_id=_OTHER_APP_ID, status="pending"))

    # Terminal tasks do not block creating a new active task for the same app.
    with sqlite_session_factory.begin() as session:
        session.execute(
            sa.update(AppLogDeletionTask).where(AppLogDeletionTask.app_id == _APP_ID).values(status="completed")
        )
    with sqlite_session_factory.begin() as session:
        session.add(_make_task(app_id=_APP_ID, status="pending"))


def test_dialect_ddl_emits_partial_unique_index_only_on_postgresql_and_sqlite() -> None:
    pg_ddl = _dump_create_ddl("postgresql://")
    sqlite_ddl = _dump_create_ddl("sqlite://")
    mysql_ddl = _dump_create_ddl("mysql+pymysql://")

    assert any("CREATE UNIQUE INDEX" in stmt and "WHERE status IN ('pending', 'processing')" in stmt for stmt in pg_ddl)
    assert any(
        "CREATE UNIQUE INDEX" in stmt and "WHERE status IN ('pending', 'processing')" in stmt for stmt in sqlite_ddl
    )
    assert not any("UNIQUE" in stmt.upper() for stmt in mysql_ddl)
    mysql_table_ddl = next(stmt for stmt in mysql_ddl if "CREATE TABLE" in stmt.upper())
    assert "cutoff_at DATETIME(6) NOT NULL" in mysql_table_ddl
    assert "lease_expires_at DATETIME(6)" in mysql_table_ddl
    assert "created_at DATETIME(6) NOT NULL" in mysql_table_ddl
    # MySQL rejects DATETIME(6) paired with fsp=0 CURRENT_TIMESTAMP defaults.
    assert "created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP," not in mysql_table_ddl
    assert "last_cursor VARCHAR(255)" in mysql_table_ddl


def test_alembic_include_object_ignores_reflected_partial_unique_index() -> None:
    api_dir = Path(__file__).resolve().parents[3]
    migrations_dir = api_dir / "migrations"
    alembic_cfg = Config(str(migrations_dir / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(migrations_dir))
    script = ScriptDirectory.from_config(alembic_cfg)

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db = SQLAlchemy(app)
    Migrate(app, db)

    captured_filters: list[Callable[..., bool]] = []

    def _capture_env_opts(_rev: object, migration_context: MigrationContext) -> list[object]:
        fn = migration_context.opts.get("include_object")
        assert callable(fn)
        captured_filters.append(fn)
        return []

    with app.app_context():
        with EnvironmentContext(alembic_cfg, script, fn=_capture_env_opts):
            script.run_env()
        db.engine.dispose()

    assert len(captured_filters) == 1
    include_object = captured_filters[0]
    assert include_object(object(), "uq_app_log_deletion_active_app", "index", True, None) is False
    assert include_object(object(), "app_log_deletion_task_tenant_app_created_idx", "index", True, None) is True

    # End-to-end Alembic autogenerate check on a real DB containing the partial unique index.
    target_metadata = sa.MetaData()
    table = AppLogDeletionTask.__table__
    assert isinstance(table, sa.Table)
    table.to_metadata(target_metadata)

    engine = sa.create_engine("sqlite:///:memory:")
    table.create(engine)
    try:
        with engine.connect() as conn:
            raw_ctx = MigrationContext.configure(conn)
            raw_diffs = compare_metadata(raw_ctx, target_metadata)
            assert any(
                diff[0] == "remove_index" and diff[1].name == "uq_app_log_deletion_active_app" for diff in raw_diffs
            )

            filtered_ctx = MigrationContext.configure(conn, opts={"include_object": include_object})
            assert compare_metadata(filtered_ctx, target_metadata) == []
    finally:
        engine.dispose()


def test_migration_upgrade_is_idempotent_when_table_exists_without_indexes() -> None:
    api_dir = Path(__file__).resolve().parents[3]
    migration_path = api_dir / "migrations" / "versions" / "2026_12_09_1600-9f4e2c1a7b38_add_app_log_deletion_schema.py"
    spec = importlib.util.spec_from_file_location("log_deletion_migration_test", migration_path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE apps (id VARCHAR(36) PRIMARY KEY)"))
        # Simulate an interrupted non-transactional DDL run where table exists but indexes were not created yet.
        conn.execute(
            sa.text(
                "CREATE TABLE app_log_deletion_tasks ("
                "id VARCHAR(36) PRIMARY KEY, "
                "tenant_id VARCHAR(36) NOT NULL, "
                "app_id VARCHAR(36) NOT NULL, "
                "status VARCHAR(32) NOT NULL, "
                "lease_expires_at DATETIME, "
                "created_at DATETIME NOT NULL)"
            )
        )

    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            module.upgrade()

    inspector = sa.inspect(engine)
    app_columns = {col["name"] for col in inspector.get_columns("apps")}
    assert "enable_api_log_deletion" in app_columns
    indexes = {idx["name"] for idx in inspector.get_indexes("app_log_deletion_tasks")}
    assert "app_log_deletion_task_tenant_app_created_idx" in indexes
    assert "app_log_deletion_task_status_lease_idx" in indexes

    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            module.downgrade()

    inspector = sa.inspect(engine)
    assert "app_log_deletion_tasks" not in inspector.get_table_names()
    assert "enable_api_log_deletion" not in {col["name"] for col in inspector.get_columns("apps")}
    engine.dispose()


def test_alembic_has_single_head_pointing_to_log_deletion_migration() -> None:
    api_dir = Path(__file__).resolve().parents[3]
    alembic_cfg = Config()
    alembic_cfg.set_main_option("script_location", str(api_dir / "migrations"))
    script = ScriptDirectory.from_config(alembic_cfg)

    heads = script.get_heads()
    assert heads == ["9f4e2c1a7b38"]
