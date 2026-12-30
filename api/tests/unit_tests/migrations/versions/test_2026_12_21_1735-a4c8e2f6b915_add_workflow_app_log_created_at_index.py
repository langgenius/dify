import importlib.util
import shutil
from io import StringIO
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from flask import Flask
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

from models.workflow import WorkflowAppLog

FILENAME = "2026_12_21_1735-a4c8e2f6b915_add_workflow_app_log_created_at_index.py"
EXPECTED_DOWN_REVISION = "0e655babba65"


def load_migration() -> ModuleType:
    """Load the target migration module directly from disk without touching a database."""
    path = Path(__file__).resolve().parents[4] / "migrations/versions" / FILENAME
    spec = importlib.util.spec_from_file_location("workflow_app_log_created_at_index", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_revision_chain_has_single_head_and_expected_parent() -> None:
    """Require a single Alembic head descending cleanly from this revision and its declared parent."""
    migration = load_migration()
    migrations_dir = Path(__file__).resolve().parents[4] / "migrations"
    scripts = ScriptDirectory(str(migrations_dir))
    heads = scripts.get_heads()
    assert len(heads) == 1
    assert migration.down_revision == EXPECTED_DOWN_REVISION
    revisions_after_parent = scripts.iterate_revisions(migration.revision, EXPECTED_DOWN_REVISION)
    assert [script.revision for script in revisions_after_parent] == [migration.revision]
    ancestors_of_head = {script.revision for script in scripts.iterate_revisions(heads[0], "base")}
    assert migration.revision in ancestors_of_head


def test_model_index_matches_migration() -> None:
    migration = load_migration()
    assert WorkflowAppLog.__tablename__ == migration.TABLE
    model_table = WorkflowAppLog.__table__
    assert isinstance(model_table, sa.Table)
    index = next(index for index in model_table.indexes if index.name == migration.INDEX)
    assert [column.name for column in index.columns] == list(migration.COLUMNS)
    assert not index.unique
    assert model_table.c["created_at"].nullable is False


def test_upgrade_and_downgrade_preserve_rows_on_sqlite() -> None:
    migration = load_migration()
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    table = sa.Table(
        migration.TABLE,
        metadata,
        *(sa.Column(column, sa.String, nullable=False) for column in migration.COLUMNS),
    )
    metadata.create_all(engine)

    with engine.begin() as connection:
        connection.execute(table.insert().values(tenant_id="tenant", app_id="app", created_at="2026-12-16"))
        migration.__dict__["op"] = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        indexes = sa.inspect(connection).get_indexes(migration.TABLE)
        assert [(index["name"], index["column_names"]) for index in indexes] == [
            (migration.INDEX, list(migration.COLUMNS))
        ]
        assert connection.scalar(sa.select(sa.func.count()).select_from(table)) == 1
        migration.downgrade()
        assert sa.inspect(connection).get_indexes(migration.TABLE) == []
    engine.dispose()


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_offline_migration_emits_index_notice_and_ddl(dialect: str) -> None:
    migration = load_migration()
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    migration.__dict__["op"] = Operations(context)
    with context.begin_transaction():
        migration.upgrade()
        migration.downgrade()
    sql = output.getvalue()
    statements = [statement.strip() for statement in sql.split(";") if statement.strip()]
    columns = ", ".join(migration.COLUMNS)
    assert "-- Executing in offline mode: cannot inspect existing indexes" in sql
    assert f"Please check whether {migration.INDEX} already exists" in sql
    assert "IF NOT EXISTS" not in sql
    assert sql.count("CREATE INDEX") == 1
    assert sql.count("DROP INDEX") == 1
    if dialect == "postgresql":
        create = f"CREATE INDEX CONCURRENTLY {migration.INDEX} ON {migration.TABLE} ({columns})"
        drop = f"DROP INDEX CONCURRENTLY {migration.INDEX}"
        for ddl in (create, drop):
            position = statements.index(ddl)
            assert statements[position - 1] == "COMMIT"
            assert statements[position + 1] == "BEGIN"
    else:
        assert f"CREATE INDEX {migration.INDEX} ON {migration.TABLE} ({columns})" in statements
        assert f"DROP INDEX {migration.INDEX} ON {migration.TABLE}" in statements
        assert "CONCURRENTLY" not in sql


@pytest.mark.parametrize("database_uri", ["postgresql://", "mysql+pymysql://"])
def test_alembic_offline_upgrade_and_downgrade_stamp_revision(
    database_uri: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    migration = load_migration()
    migrations = Path(__file__).resolve().parents[4] / "migrations"
    versions = tmp_path / "versions"
    versions.mkdir()
    shutil.copyfile(migrations / "env.py", tmp_path / "env.py")
    shutil.copyfile(migrations / "versions" / FILENAME, versions / FILENAME)
    (versions / "parent.py").write_text(f'revision = "{migration.down_revision}"\ndown_revision = None\n')
    output = StringIO()
    config = Config(str(migrations / "alembic.ini"), output_buffer=output)
    config.set_main_option("script_location", str(tmp_path))
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = database_uri
    database = SQLAlchemy(app)
    Migrate(app, database)
    monkeypatch.setattr("logging.config.fileConfig", lambda *_args, **_kwargs: None)
    with app.app_context():
        command.upgrade(config, f"{migration.down_revision}:{migration.revision}", sql=True)
        command.downgrade(config, f"{migration.revision}:{migration.down_revision}", sql=True)
        database.engine.dispose()
    sql = output.getvalue()
    assert "-- Executing in offline mode: cannot inspect existing indexes" in sql
    assert sql.count("CREATE INDEX") == 1
    assert sql.count("DROP INDEX") == 1
    upgrade_stamp = sql.index(f"UPDATE alembic_version SET version_num='{migration.revision}'")
    downgrade_stamp = sql.index(f"UPDATE alembic_version SET version_num='{migration.down_revision}'")
    assert sql.index("CREATE INDEX") < upgrade_stamp < sql.index("DROP INDEX")
    assert sql.index("DROP INDEX") < downgrade_stamp
