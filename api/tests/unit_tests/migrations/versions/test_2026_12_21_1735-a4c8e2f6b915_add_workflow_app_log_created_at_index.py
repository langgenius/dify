import importlib.util
import shutil
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager, nullcontext
from io import StringIO
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.runtime.environment import EnvironmentContext
from alembic.script import ScriptDirectory
from flask import Flask
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import Connection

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


def _log_table(metadata: sa.MetaData, migration: ModuleType) -> sa.Table:
    return sa.Table(
        migration.TABLE,
        metadata,
        *(sa.Column(column, sa.String, nullable=False) for column in migration.COLUMNS),
        sa.Column("other", sa.String),
    )


def _index_summary(connection: Connection, table: str) -> list[tuple[str | None, list[str | None], bool]]:
    return [
        (index["name"], index["column_names"], index["unique"]) for index in sa.inspect(connection).get_indexes(table)
    ]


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


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("populated", [False, True])
def test_upgrade_preserves_rows_and_reuses_the_index(existing: bool, populated: bool) -> None:
    migration = load_migration()
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    table = _log_table(metadata, migration)
    if existing:
        sa.Index(migration.INDEX, *(table.c[column] for column in migration.COLUMNS))
    metadata.create_all(engine)
    ddl: list[str] = []

    @event.listens_for(engine, "before_cursor_execute")
    def record_ddl(_conn, _cursor, statement: str, _parameters, _context, _executemany) -> None:
        if statement.strip().startswith(("CREATE INDEX", "DROP INDEX")):
            ddl.append(statement)

    with engine.begin() as connection:
        if populated:
            connection.execute(table.insert().values(tenant_id="tenant", app_id="app", created_at="2026-12-16"))
        migration.__dict__["op"] = Operations(MigrationContext.configure(connection))
        migration.upgrade()
        migration.upgrade()
        assert len(ddl) == int(not existing)
        indexes = sa.inspect(connection).get_indexes(migration.TABLE)
        assert [(index["name"], index["column_names"]) for index in indexes] == [
            (migration.INDEX, list(migration.COLUMNS))
        ]
        assert connection.scalar(sa.select(sa.func.count()).select_from(table)) == int(populated)
        migration.downgrade()
        migration.downgrade()
        assert len(ddl) == 1 + int(not existing)
        assert sa.inspect(connection).get_indexes(migration.TABLE) == []
    engine.dispose()


@pytest.mark.parametrize("kind", ["wrong_columns", "wrong_order", "unique", "partial"])
def test_conflicting_index_fails_without_changing_it(kind: str) -> None:
    migration = load_migration()
    engine = sa.create_engine("sqlite://")
    metadata = sa.MetaData()
    table = _log_table(metadata, migration)
    tenant_id, app_id, created_at = (table.c[column] for column in migration.COLUMNS)
    columns = {
        "wrong_columns": (tenant_id, app_id, table.c.other),
        "wrong_order": (app_id, tenant_id, created_at),
    }.get(kind, (tenant_id, app_id, created_at))
    sa.Index(
        migration.INDEX,
        *columns,
        unique=kind == "unique",
        **({"sqlite_where": created_at.is_not(None)} if kind == "partial" else {}),
    )
    metadata.create_all(engine)
    with engine.begin() as connection:
        before = _index_summary(connection, migration.TABLE)
        migration.__dict__["op"] = Operations(MigrationContext.configure(connection))
        with pytest.raises(RuntimeError, match="conflicts with"):
            migration.upgrade()
        with pytest.raises(RuntimeError, match="conflicts with"):
            migration.downgrade()
        assert _index_summary(connection, migration.TABLE) == before
    engine.dispose()


@pytest.mark.parametrize(
    ("index_spec", "expected"),
    [
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "dialect_options": {},
            },
            "present_asc",
            id="plain_asc",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "type": "BTREE",
                "dialect_options": {"mysql_using": "BTREE", "sqlite_where": None},
                "column_sorting": {"created_at": ("asc",)},
            },
            "present_asc",
            id="benign_btree_dialect_options_and_asc",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"created_at": ("desc",)},
            },
            "present_trailing_desc",
            id="trailing_desc",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"created_at": ("desc", "nulls_last")},
            },
            "present_trailing_desc",
            id="trailing_desc_nulls_last",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"tenant_id": ("desc",)},
            },
            None,
            id="leading_tenant_desc_rejected",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"app_id": ("desc",)},
            },
            None,
            id="leading_app_desc_rejected",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"created_at": ("asc", "nulls_first")},
            },
            None,
            id="asc_nulls_first_rejected",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "dialect_options": {"mysql_length": {"tenant_id": 10}},
            },
            None,
            id="mysql_prefix_length_rejected",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "dialect_options": {"mysql_prefix": "FULLTEXT"},
            },
            None,
            id="mysql_fulltext_rejected",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "dialect_options": {"mysql_with_parser": "ngram"},
            },
            None,
            id="mysql_parser_rejected",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "dialect_options": {"mysql_using": "HASH"},
            },
            None,
            id="mysql_hash_rejected",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "type": "FULLTEXT",
            },
            None,
            id="fulltext_type_rejected",
        ),
    ],
)
def test_portable_index_classification_handles_column_sorting_and_dialect_options(
    index_spec: Mapping[str, object], expected: str | None
) -> None:
    migration = load_migration()
    result = migration._classify_portable_index(index_spec)
    assert (result.value if result is not None else None) == expected


def test_model_index_matches_migration() -> None:
    migration = load_migration()
    assert WorkflowAppLog.__tablename__ == migration.TABLE
    model_table = WorkflowAppLog.__table__
    assert isinstance(model_table, sa.Table)
    index = next(index for index in model_table.indexes if index.name == migration.INDEX)
    assert [column.name for column in index.columns] == list(migration.COLUMNS)
    assert not index.unique
    assert model_table.c["created_at"].nullable is False


@pytest.mark.parametrize(
    ("reflected_index", "expect_diff"),
    [
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "include_columns": [],
                "dialect_options": {"postgresql_include": []},
            },
            False,
            id="pg_asc_matches",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"created_at": ("desc",)},
                "include_columns": [],
                "dialect_options": {"postgresql_include": []},
            },
            False,
            id="pg_desc_nulls_first_no_drift",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"created_at": ("desc", "nulls_last")},
                "include_columns": [],
                "dialect_options": {"postgresql_include": []},
            },
            False,
            id="pg_desc_nulls_last_no_drift",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"tenant_id": ("desc",)},
                "include_columns": [],
                "dialect_options": {"postgresql_include": []},
            },
            True,
            id="pg_leading_desc_still_drifts",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"created_at": ("nulls_first",)},
                "include_columns": [],
                "dialect_options": {"postgresql_include": []},
            },
            True,
            id="pg_asc_nulls_first_still_drifts",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": True,
                "column_sorting": {"created_at": ("desc",)},
                "include_columns": [],
                "dialect_options": {"postgresql_include": []},
            },
            True,
            id="pg_unique_desc_still_drifts",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"created_at": ("desc",)},
                "include_columns": [],
                "dialect_options": {"postgresql_include": [], "postgresql_where": "created_at IS NOT NULL"},
            },
            True,
            id="pg_partial_desc_still_drifts",
        ),
        pytest.param(
            {
                "name": "workflow_app_log_app_created_at_idx",
                "column_names": ["tenant_id", "app_id", "created_at"],
                "unique": False,
                "column_sorting": {"created_at": ("desc",)},
                "include_columns": ["id"],
                "dialect_options": {"postgresql_include": ["id"]},
            },
            True,
            id="pg_include_desc_still_drifts",
        ),
        pytest.param(
            None,
            True,
            id="pg_missing_index_still_drifts",
        ),
    ],
)
def test_env_include_object_prevents_autogenerate_drift_for_reused_pg_desc_index(
    monkeypatch: pytest.MonkeyPatch,
    reflected_index: dict[str, object] | None,
    expect_diff: bool,
) -> None:
    metadata = sa.MetaData()
    target_table = sa.Table(
        "workflow_app_logs",
        metadata,
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("tenant_id", sa.String, nullable=False),
        sa.Column("app_id", sa.String, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Index("workflow_app_log_app_created_at_idx", "tenant_id", "app_id", "created_at"),
    )

    pg_dialect = postgresql.dialect()
    pg_dialect.default_schema_name = "public"
    monkeypatch.setattr(pg_dialect, "has_table", lambda *_args, **_kwargs: True)

    class _EmptyRows:
        def fetchall(self) -> list[tuple[object, ...]]:
            return []

        def __iter__(self) -> Iterator[tuple[object, ...]]:
            return iter(())

    class _PGEnvStub:
        url = sa.engine.make_url("postgresql://")
        dialect = pg_dialect
        default_schema_name = "public"
        configure_args: dict[str, object] = {}

        @property
        def db(self) -> "_PGEnvStub":
            return self

        @property
        def engine(self) -> "_PGEnvStub":
            return self

        @property
        def bind(self) -> "_PGEnvStub":
            return self

        def connect(self) -> AbstractContextManager["_PGEnvStub"]:
            return nullcontext(self)

        def begin(self) -> AbstractContextManager["_PGEnvStub"]:
            return nullcontext(self)

        def get_transaction(self) -> None:
            return None

        def in_transaction(self) -> bool:
            return False

        def execute(self, *_args: object, **_kwargs: object) -> _EmptyRows:
            return _EmptyRows()

        def _run_ddl_visitor(self, *_args: object, **_kwargs: object) -> None:
            return None

        def get_table_names(self, schema: str | None = None) -> list[str]:
            del schema
            return ["workflow_app_logs"]

        def get_columns(self, table_name: str, schema: str | None = None) -> list[dict[str, object]]:
            del table_name, schema
            return [
                {"name": col.name, "type": col.type, "nullable": col.nullable, "default": None}
                for col in target_table.columns
            ]

        def get_pk_constraint(self, table_name: str, schema: str | None = None) -> dict[str, object]:
            del table_name, schema
            return {"constrained_columns": ["id"], "name": None}

        def get_foreign_keys(self, table_name: str, schema: str | None = None) -> list[dict[str, object]]:
            del table_name, schema
            return []

        def get_unique_constraints(self, table_name: str, schema: str | None = None) -> list[dict[str, object]]:
            del table_name, schema
            return []

        def get_check_constraints(self, table_name: str, schema: str | None = None) -> list[dict[str, object]]:
            del table_name, schema
            return []

        def get_indexes(self, table_name: str, schema: str | None = None) -> list[dict[str, object]]:
            del table_name, schema
            return [] if reflected_index is None else [reflected_index]

        def get_table_comment(self, table_name: str, schema: str | None = None) -> dict[str, object]:
            del table_name, schema
            return {"text": None}

        def reflect_table(self, table: sa.Table, *_args: object, **_kwargs: object) -> None:
            for col in target_table.columns:
                table.append_column(col._copy())

    env_stub = _PGEnvStub()
    migrations = Path(__file__).resolve().parents[4] / "migrations"
    monkeypatch.setattr("alembic.autogenerate.api.inspect", lambda _bind: env_stub)
    monkeypatch.setattr("alembic.autogenerate.compare.inspect", lambda _bind: env_stub)
    monkeypatch.setattr("logging.config.fileConfig", lambda *_args, **_kwargs: None)

    app = Flask(__name__)
    app.extensions["migrate"] = env_stub
    config = Config(str(migrations / "alembic.ini"))
    config.set_main_option("script_location", str(migrations))
    script = ScriptDirectory.from_config(config)

    diffs: list[object] = []

    def capture_compare(_rev: object, migration_context: MigrationContext) -> list[object]:
        diffs.extend(compare_metadata(migration_context, metadata))
        return []

    with app.app_context(), EnvironmentContext(config, script, fn=capture_compare):
        script.run_env()

    assert bool(diffs) is expect_diff


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_offline_migration_emits_ddl_without_silently_skipping_an_existing_index(dialect: str) -> None:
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
    # Exercise the real env.py and this revision without loading unrelated
    # local migration branches. The parent is only a starting revision marker.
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
    assert sql.count("CREATE INDEX") == 1
    assert sql.count("DROP INDEX") == 1
    upgrade_stamp = sql.index(f"UPDATE alembic_version SET version_num='{migration.revision}'")
    downgrade_stamp = sql.index(f"UPDATE alembic_version SET version_num='{migration.down_revision}'")
    assert sql.index("CREATE INDEX") < upgrade_stamp < sql.index("DROP INDEX")
    assert sql.index("DROP INDEX") < downgrade_stamp
