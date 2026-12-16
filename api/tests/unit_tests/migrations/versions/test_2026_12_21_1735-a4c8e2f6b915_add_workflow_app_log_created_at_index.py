import importlib.util
import shutil
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from types import ModuleType
from typing import Protocol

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
from sqlalchemy.dialects import mysql, postgresql
from sqlalchemy.engine import Connection

from models.workflow import WorkflowAppLog

FILENAME = "2026_12_21_1735-a4c8e2f6b915_add_workflow_app_log_created_at_index.py"
EXPECTED_DOWN_REVISION = "0e655babba65"


class _Compilable(Protocol):
    def compile(self, *, dialect: sa.Dialect) -> object: ...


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


class _FakeMappingResult:
    """Minimal SQLAlchemy MappingResult stand-in for deterministic catalog unit tests."""

    def __init__(self, rows: Sequence[Mapping[str, object]]) -> None:
        self._rows = list(rows)

    def mappings(self) -> "_FakeMappingResult":
        return self

    def one_or_none(self) -> Mapping[str, object] | None:
        assert len(self._rows) <= 1
        return self._rows[0] if self._rows else None

    def all(self) -> list[Mapping[str, object]]:
        return list(self._rows)

    def fetchall(self) -> list[tuple[object, ...]]:
        return [tuple(row.values()) for row in self._rows]

    def __iter__(self) -> Iterator[tuple[object, ...]]:
        return iter(self.fetchall())


class _FakeOnlineConnection:
    """Minimal online SQLAlchemy connection double capturing compiled DDL and answering catalog queries."""

    def __init__(
        self,
        dialect: sa.Dialect,
        handler: Callable[[str, Mapping[str, object] | None], Sequence[Mapping[str, object]]],
    ) -> None:
        self.dialect = dialect
        self._handler = handler
        self.ddl: list[str] = []
        self.queries: list[tuple[str, Mapping[str, object] | None]] = []

    def execute(
        self, statement: _Compilable | str, parameters: Mapping[str, object] | None = None
    ) -> _FakeMappingResult:
        compiled = str(statement.compile(dialect=self.dialect)) if not isinstance(statement, str) else statement
        stripped = compiled.strip()
        if stripped.startswith(("CREATE INDEX", "DROP INDEX")):
            self.ddl.append(stripped)
            return _FakeMappingResult(())
        self.queries.append((stripped, parameters))
        return _FakeMappingResult(self._handler(stripped, parameters))

    def begin(self) -> AbstractContextManager["_FakeOnlineConnection"]:
        return nullcontext(self)

    def get_transaction(self) -> None:
        return None

    def in_transaction(self) -> bool:
        return False

    def _run_ddl_visitor(self, *_args: object, **_kwargs: object) -> None:
        return None


class _FakeMigrationContext:
    """Minimal online MigrationContext double exercising real ``Operations`` DDL compilation."""

    def __init__(self, connection: _FakeOnlineConnection) -> None:
        self.as_sql = False
        self.bind = connection
        self.dialect = connection.dialect
        self.opts: dict[str, object] = {}
        self.impl = MigrationContext.configure(dialect_name=connection.dialect.name).impl
        self.impl.connection = connection  # type: ignore[assignment]
        self.autocommit_blocks = 0

    def autocommit_block(self) -> AbstractContextManager[None]:
        context = self

        class _Block:
            def __enter__(self) -> None:
                context.autocommit_blocks += 1

            def __exit__(self, _exc_type: object, _exc: object, _tb: object) -> None:
                return None

        return _Block()


class _FakeInspector:
    """Minimal SQLAlchemy Inspector stand-in returning configured index definitions."""

    def __init__(self, indexes: Sequence[Mapping[str, object]]) -> None:
        self._indexes = list(indexes)

    def get_indexes(self, table_name: str, schema: str | None = None) -> list[Mapping[str, object]]:
        assert table_name == "workflow_app_logs"
        assert schema is None
        return list(self._indexes)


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


def test_pg_catalog_sql_enforces_to_regclass_and_strict_index_constraints() -> None:
    migration = load_migration()
    sql = migration._PG_INDEX.text
    assert "pg_catalog.to_regclass(:table_name)" in sql
    assert "current_schema" not in sql
    assert "ix.indrelid = target.oid" in sql
    assert "idx.relkind = 'i'" in sql
    assert "am.amname = 'btree'" in sql
    assert "NOT ix.indisunique" in sql
    assert "NOT ix.indisprimary" in sql
    assert "NOT ix.indisexclusion" in sql
    assert "ix.indimmediate" in sql
    assert "indnullsnotdistinct" in sql
    assert "ix.indnatts = :column_count" in sql
    assert "ix.indnkeyatts = :column_count" in sql
    assert "ix.indexprs IS NULL" in sql
    assert "ix.indpred IS NULL" in sql
    assert "ix.indoption[key.position] = 0" in sql
    assert "ix.indoption[key.position] IN (0, 1, 3)" in sql
    assert "opc.opcdefault" in sql
    assert "ix.indcollation[key.position] = attr.attcollation" in sql
    assert "ix.indisvalid AND ix.indisready AND ix.indislive" in sql


def test_pg_upgrade_and_downgrade_resolve_real_schema_on_multi_segment_search_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    migration = load_migration()
    monkeypatch.setattr(sa, "inspect", lambda *_args, **_kwargs: pytest.fail("PG path must not call sa.inspect"))
    present = False

    def handler(_sql: str, params: Mapping[str, object] | None) -> Sequence[Mapping[str, object]]:
        assert params == {
            "table_name": migration.TABLE,
            "index_name": migration.INDEX,
            "column_count": 3,
            "trailing_position": 2,
            "columns": list(migration.COLUMNS),
        }
        return [
            {
                "schema_name": "app_schema",
                "present": present,
                "healthy": present,
                "trailing_desc": False,
                "matches": present,
            }
        ]

    conn = _FakeOnlineConnection(postgresql.dialect(), handler)
    original_execute = conn.execute

    def tracking_execute(
        statement: _Compilable | str, parameters: Mapping[str, object] | None = None
    ) -> _FakeMappingResult:
        nonlocal present
        result = original_execute(statement, parameters)
        if conn.ddl:
            last = conn.ddl[-1]
            if last.startswith("CREATE INDEX"):
                present = True
            elif last.startswith("DROP INDEX"):
                present = False
        return result

    conn.execute = tracking_execute  # type: ignore[method-assign]
    ctx = _FakeMigrationContext(conn)
    migration.__dict__["op"] = Operations(ctx)  # type: ignore[arg-type]

    migration.upgrade()
    migration.upgrade()
    assert conn.ddl == [
        "CREATE INDEX CONCURRENTLY workflow_app_log_app_created_at_idx "
        "ON app_schema.workflow_app_logs (tenant_id, app_id, created_at)"
    ]
    assert ctx.autocommit_blocks == 1

    migration.downgrade()
    migration.downgrade()
    assert conn.ddl == [
        "CREATE INDEX CONCURRENTLY workflow_app_log_app_created_at_idx "
        "ON app_schema.workflow_app_logs (tenant_id, app_id, created_at)",
        "DROP INDEX CONCURRENTLY app_schema.workflow_app_log_app_created_at_idx",
    ]
    assert ctx.autocommit_blocks == 2


def test_pg_upgrade_fails_when_target_table_is_missing() -> None:
    migration = load_migration()
    conn = _FakeOnlineConnection(postgresql.dialect(), lambda _sql, _params: [])
    ctx = _FakeMigrationContext(conn)
    migration.__dict__["op"] = Operations(ctx)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match="Table workflow_app_logs does not exist"):
        migration.upgrade()
    with pytest.raises(RuntimeError, match="Table workflow_app_logs does not exist"):
        migration.downgrade()
    assert conn.ddl == []


@pytest.mark.parametrize(
    ("trailing_desc", "expected_drops"),
    [
        pytest.param(False, ["DROP INDEX CONCURRENTLY dify_custom.workflow_app_log_app_created_at_idx"], id="asc"),
        pytest.param(True, [], id="desc_preserved"),
    ],
)
def test_pg_reuses_healthy_asc_and_desc_indexes_and_downgrade_preserves_desc(
    trailing_desc: bool, expected_drops: list[str]
) -> None:
    migration = load_migration()
    row = {
        "schema_name": "dify_custom",
        "present": True,
        "healthy": True,
        "trailing_desc": trailing_desc,
        "matches": True,
    }
    conn = _FakeOnlineConnection(postgresql.dialect(), lambda _sql, _params: [row])
    ctx = _FakeMigrationContext(conn)
    migration.__dict__["op"] = Operations(ctx)  # type: ignore[arg-type]

    migration.upgrade()
    assert conn.ddl == []
    assert ctx.autocommit_blocks == 0

    migration.downgrade()
    assert conn.ddl == expected_drops
    assert ctx.autocommit_blocks == len(expected_drops)


@pytest.mark.parametrize(
    ("schema_name", "expected_qualified"),
    [
        pytest.param("dify_app", "dify_app.workflow_app_log_app_created_at_idx", id="lowercase_schema"),
        pytest.param("Acme", '"Acme".workflow_app_log_app_created_at_idx', id="mixed_case_schema"),
        pytest.param('my"schema', '"my""schema".workflow_app_log_app_created_at_idx', id="embedded_quote_schema"),
    ],
)
def test_pg_invalid_index_fails_closed_with_quoted_recovery_command(schema_name: str, expected_qualified: str) -> None:
    migration = load_migration()
    row = {
        "schema_name": schema_name,
        "present": True,
        "healthy": False,
        "trailing_desc": False,
        "matches": True,
    }
    conn = _FakeOnlineConnection(postgresql.dialect(), lambda _sql, _params: [row])
    ctx = _FakeMigrationContext(conn)
    migration.__dict__["op"] = Operations(ctx)  # type: ignore[arg-type]

    for action in (migration.upgrade, migration.downgrade):
        with pytest.raises(RuntimeError) as exc_info:
            action()
        assert f"DROP INDEX CONCURRENTLY {expected_qualified}" in str(exc_info.value)
        assert "pg_stat_progress_create_index" in str(exc_info.value)
    assert conn.ddl == []
    assert ctx.autocommit_blocks == 0


@pytest.mark.parametrize("healthy", [True, False], ids=["healthy_conflict", "unhealthy_conflict"])
def test_pg_conflicting_relation_fails_closed_on_upgrade_and_downgrade(healthy: bool) -> None:
    migration = load_migration()
    row = {
        "schema_name": "dify_app",
        "present": True,
        "healthy": healthy,
        "trailing_desc": False,
        "matches": False,
    }
    conn = _FakeOnlineConnection(postgresql.dialect(), lambda _sql, _params: [row])
    ctx = _FakeMigrationContext(conn)
    migration.__dict__["op"] = Operations(ctx)  # type: ignore[arg-type]

    for action in (migration.upgrade, migration.downgrade):
        with pytest.raises(RuntimeError, match=r"dify_app\.workflow_app_log_app_created_at_idx conflicts with"):
            action()
    assert conn.ddl == []
    assert ctx.autocommit_blocks == 0


def test_pg_upgrade_raises_if_post_create_verification_sees_absent_index() -> None:
    migration = load_migration()
    row = {
        "schema_name": "public",
        "present": False,
        "healthy": False,
        "trailing_desc": False,
        "matches": False,
    }
    conn = _FakeOnlineConnection(postgresql.dialect(), lambda _sql, _params: [row])
    ctx = _FakeMigrationContext(conn)
    migration.__dict__["op"] = Operations(ctx)  # type: ignore[arg-type]

    with pytest.raises(RuntimeError, match=r"public\.workflow_app_log_app_created_at_idx was not created"):
        migration.upgrade()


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


def _mysql_show_index_rows(
    *,
    collations: tuple[str, str, str] = ("A", "A", "A"),
    non_unique: int = 1,
    index_type: str = "BTREE",
    visible: str | None = "YES",
    ignored: str | None = None,
    sub_part: int | None = None,
    expression: str | None = None,
) -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for seq, (col, collation) in enumerate(zip(("tenant_id", "app_id", "created_at"), collations, strict=True), 1):
        row: dict[str, object] = {
            "Table": "workflow_app_logs",
            "Non_unique": non_unique,
            "Key_name": "workflow_app_log_app_created_at_idx",
            "Seq_in_index": seq,
            "Column_name": None if expression is not None else col,
            "Collation": collation,
            "Sub_part": sub_part if seq == 1 else None,
            "Index_type": index_type,
            "Expression": expression,
        }
        if visible is not None:
            row["Visible"] = visible
        if ignored is not None:
            row["Ignored"] = ignored
        rows.append(row)
    return rows


def test_mysql_online_absent_upgrade_and_downgrade_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify the MySQL online absent -> create -> post-create verify -> drop lifecycle."""
    migration = load_migration()
    present = False

    def inspect_fn(_bind: object) -> _FakeInspector:
        if not present:
            return _FakeInspector([])
        return _FakeInspector(
            [
                {
                    "name": migration.INDEX,
                    "column_names": list(migration.COLUMNS),
                    "unique": False,
                    "dialect_options": {"mysql_using": "BTREE"},
                }
            ]
        )

    monkeypatch.setattr(sa, "inspect", inspect_fn)

    def show_handler(_sql: str, _params: Mapping[str, object] | None) -> Sequence[Mapping[str, object]]:
        return _mysql_show_index_rows(collations=("A", "A", "A")) if present else []

    conn = _FakeOnlineConnection(mysql.dialect(), show_handler)
    original_execute = conn.execute

    def tracking_execute(
        statement: _Compilable | str, parameters: Mapping[str, object] | None = None
    ) -> _FakeMappingResult:
        nonlocal present
        result = original_execute(statement, parameters)
        if conn.ddl:
            last = conn.ddl[-1]
            if last.startswith("CREATE INDEX"):
                present = True
            elif last.startswith("DROP INDEX"):
                present = False
        return result

    conn.execute = tracking_execute  # type: ignore[method-assign]
    ctx = _FakeMigrationContext(conn)
    migration.__dict__["op"] = Operations(ctx)  # type: ignore[arg-type]

    migration.upgrade()
    migration.upgrade()
    assert conn.ddl == [
        "CREATE INDEX workflow_app_log_app_created_at_idx ON workflow_app_logs (tenant_id, app_id, created_at)"
    ]
    assert ctx.autocommit_blocks == 0

    migration.downgrade()
    migration.downgrade()
    assert conn.ddl == [
        "CREATE INDEX workflow_app_log_app_created_at_idx ON workflow_app_logs (tenant_id, app_id, created_at)",
        "DROP INDEX workflow_app_log_app_created_at_idx ON workflow_app_logs",
    ]


@pytest.mark.parametrize(
    ("collations", "expected_drops"),
    [
        pytest.param(
            ("A", "A", "A"),
            ["DROP INDEX workflow_app_log_app_created_at_idx ON workflow_app_logs"],
            id="asc",
        ),
        pytest.param(("A", "A", "D"), [], id="desc_preserved"),
    ],
)
def test_mysql_online_reuses_visible_asc_and_desc_and_preserves_desc_on_downgrade(
    monkeypatch: pytest.MonkeyPatch,
    collations: tuple[str, str, str],
    expected_drops: list[str],
) -> None:
    migration = load_migration()
    reflected = [
        {
            "name": migration.INDEX,
            "column_names": list(migration.COLUMNS),
            "unique": False,
            "dialect_options": {"mysql_using": "BTREE"},
        }
    ]
    monkeypatch.setattr(sa, "inspect", lambda _bind: _FakeInspector(reflected))
    show_rows = _mysql_show_index_rows(collations=collations)
    conn = _FakeOnlineConnection(mysql.dialect(), lambda _sql, _params: show_rows)
    ctx = _FakeMigrationContext(conn)
    migration.__dict__["op"] = Operations(ctx)  # type: ignore[arg-type]

    migration.upgrade()
    assert conn.ddl == []
    migration.downgrade()
    assert conn.ddl == expected_drops


@pytest.mark.parametrize(
    ("reflected", "show_rows"),
    [
        pytest.param(
            [
                {
                    "name": "workflow_app_log_app_created_at_idx",
                    "column_names": ["tenant_id", "app_id", "created_at"],
                    "unique": False,
                }
            ],
            _mysql_show_index_rows(visible="NO"),
            id="mysql_invisible",
        ),
        pytest.param(
            [
                {
                    "name": "workflow_app_log_app_created_at_idx",
                    "column_names": ["tenant_id", "app_id", "created_at"],
                    "unique": False,
                }
            ],
            _mysql_show_index_rows(visible=None, ignored="YES"),
            id="mariadb_ignored",
        ),
        pytest.param(
            [
                {
                    "name": "workflow_app_log_app_created_at_idx",
                    "column_names": ["tenant_id", "app_id", "created_at"],
                    "unique": False,
                }
            ],
            _mysql_show_index_rows(collations=("D", "A", "A")),
            id="mysql_leading_desc",
        ),
        pytest.param(
            [
                {
                    "name": "workflow_app_log_app_created_at_idx",
                    "column_names": ["tenant_id", "app_id", "created_at"],
                    "unique": False,
                }
            ],
            _mysql_show_index_rows(index_type="HASH"),
            id="mysql_hash",
        ),
        pytest.param(
            [
                {
                    "name": "workflow_app_log_app_created_at_idx",
                    "column_names": ["tenant_id", "app_id", "created_at"],
                    "unique": False,
                }
            ],
            _mysql_show_index_rows(sub_part=16),
            id="mysql_sub_part",
        ),
        pytest.param(
            [],
            _mysql_show_index_rows(expression="(`created_at` + interval 0 second)"),
            id="mysql_functional_index_skipped_by_inspector",
        ),
        pytest.param(
            [
                {
                    "name": "workflow_app_log_app_created_at_idx",
                    "column_names": ["tenant_id", "app_id", "created_at"],
                    "unique": False,
                }
            ],
            _mysql_show_index_rows(non_unique=0),
            id="mysql_unique",
        ),
    ],
)
def test_mysql_online_rejects_incompatible_show_index_states(
    monkeypatch: pytest.MonkeyPatch,
    reflected: list[dict[str, object]],
    show_rows: list[dict[str, object]],
) -> None:
    migration = load_migration()
    monkeypatch.setattr(sa, "inspect", lambda _bind: _FakeInspector(reflected))
    conn = _FakeOnlineConnection(mysql.dialect(), lambda _sql, _params: show_rows)
    ctx = _FakeMigrationContext(conn)
    migration.__dict__["op"] = Operations(ctx)  # type: ignore[arg-type]

    for action in (migration.upgrade, migration.downgrade):
        with pytest.raises(RuntimeError, match="conflicts with"):
            action()
    assert conn.ddl == []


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
    tmp_path: Path,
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
    fake_conn = _FakeOnlineConnection(pg_dialect, lambda _sql, _params: [])

    class _FakePGInspector:
        default_schema_name = "public"
        dialect = pg_dialect
        bind = fake_conn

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

    class _FakeConnectable:
        url = sa.engine.make_url("postgresql://")

        def __init__(self, conn: _FakeOnlineConnection) -> None:
            self._conn = conn

        def connect(self) -> AbstractContextManager[_FakeOnlineConnection]:
            return nullcontext(self._conn)

    @dataclass
    class _FakeDB:
        engine: _FakeConnectable

    class _FakeMigrateExtension:
        def __init__(self, engine: _FakeConnectable) -> None:
            self.db = _FakeDB(engine)
            self.configure_args: dict[str, object] = {}

    migrations = Path(__file__).resolve().parents[4] / "migrations"
    versions = tmp_path / "versions"
    versions.mkdir()
    shutil.copyfile(migrations / "env.py", tmp_path / "env.py")
    fake_inspector = _FakePGInspector()
    monkeypatch.setattr("alembic.autogenerate.api.inspect", lambda _bind: fake_inspector)
    monkeypatch.setattr("alembic.autogenerate.compare.inspect", lambda _bind: fake_inspector)
    monkeypatch.setattr("logging.config.fileConfig", lambda *_args, **_kwargs: None)

    app = Flask(__name__)
    app.extensions["migrate"] = _FakeMigrateExtension(_FakeConnectable(fake_conn))
    config = Config(str(migrations / "alembic.ini"))
    config.set_main_option("script_location", str(tmp_path))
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
