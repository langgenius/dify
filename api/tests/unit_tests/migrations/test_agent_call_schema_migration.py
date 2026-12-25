"""Verify the consolidated Agent Call schema and its published predecessor."""

from datetime import datetime
from io import StringIO
from pathlib import Path
from types import ModuleType
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory

from models.agent_call import (
    AgentCall,
    AgentCallContext,
    AgentCallExecutionUsage,
    AgentCallFile,
    AgentCallMessage,
    AgentCallParentRun,
)
from models.composer_candidate import ComposerCandidateOperation, ComposerDraftRevision
from models.types import StringUUID

_MIGRATIONS = Path(__file__).resolve().parents[3] / "migrations"
_PUBLISHED_MAIN_HEAD = "f4073687493a"
_AGENT_CALL_REVISION = "bcb16993f42e"
_INDEX_REVISION = "2c85aed4013a"
_FEATURE_TABLES = tuple(
    model.metadata.tables[model.__tablename__]
    for model in (
        AgentCallParentRun,
        AgentCallContext,
        AgentCall,
        AgentCallMessage,
        AgentCallFile,
        AgentCallExecutionUsage,
        ComposerDraftRevision,
        ComposerCandidateOperation,
    )
)
_ADDED_FIELDS = {
    "workflow_runs": ("agent_calls_closed_at",),
    "tool_files": ("agent_run_id",),
    "application_trace_runs": ("call_capture_enabled", "call_capture_content"),
    "application_trace_invocations": ("agent_call_id",),
}


def _migration(revision_id: str = _AGENT_CALL_REVISION) -> ModuleType:
    scripts = ScriptDirectory(str(_MIGRATIONS))
    revision = scripts.get_revision(revision_id)
    assert revision is not None
    return revision.module


def test_agent_call_schema_precedes_the_online_index() -> None:
    scripts = ScriptDirectory(str(_MIGRATIONS))
    plan = scripts.iterate_revisions(_INDEX_REVISION, _PUBLISHED_MAIN_HEAD)
    assert [revision.revision for revision in plan] == [_INDEX_REVISION, _AGENT_CALL_REVISION]
    assert _migration(_INDEX_REVISION).down_revision == _AGENT_CALL_REVISION
    assert _migration().down_revision == _PUBLISHED_MAIN_HEAD


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_agent_call_migration_compiles_upgrade_and_downgrade(dialect: str) -> None:
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    migration = _migration()

    index = _migration(_INDEX_REVISION)
    with Operations.context(context), context.begin_transaction():
        migration.upgrade()
        index.upgrade()
        index.downgrade()
        migration.downgrade()

    statements = output.getvalue()
    for table in _FEATURE_TABLES:
        assert f"CREATE TABLE {table.name}" in statements
        assert f"DROP TABLE {table.name}" in statements
    for table, fields in _ADDED_FIELDS.items():
        for field in fields:
            assert f"ALTER TABLE {table} ADD COLUMN {field}" in statements
            assert f"ALTER TABLE {table} DROP COLUMN {field}" in statements
    assert "CREATE INDEX agent_call_queue_order_idx" in statements
    assert "CREATE UNIQUE INDEX agent_call_parent_native_run_uq" in statements
    if dialect == "postgresql":
        lock = statements.index("SET LOCAL lock_timeout = '2s'")
        first = statements.index("ALTER TABLE workflow_runs ADD COLUMN")
        last = statements.index("ALTER TABLE application_trace_invocations ADD COLUMN")
        build = statements.index("CREATE INDEX CONCURRENTLY tool_file_agent_run_idx")
        assert lock < first < last < statements.index("COMMIT;", last) < build
        assert "BEGIN;" not in statements[statements.index("COMMIT;", last) : build]
        assert "CREATE INDEX tool_file_agent_run_idx" not in statements
        assert statements.index("DROP INDEX CONCURRENTLY tool_file_agent_run_idx") < statements.index(
            "ALTER TABLE tool_files DROP COLUMN agent_run_id"
        )
    else:
        assert "lock_timeout" not in statements
        assert "CONCURRENTLY" not in statements
        assert statements.count("CREATE INDEX tool_file_agent_run_idx") == 1
        assert statements.count("DROP INDEX tool_file_agent_run_idx") == 1
    result_revision_type = "UUID" if dialect == "postgresql" else "CHAR(36)"
    assert f"result_revision {result_revision_type} NOT NULL" in statements
    json_type = "JSONB" if dialect == "postgresql" else "JSON"
    timestamp_type = "TIMESTAMP WITHOUT TIME ZONE" if dialect == "postgresql" else "DATETIME(6)"
    assert "task_name VARCHAR(64)" in statements
    assert f"output_file_slots {json_type}" in statements
    for field in ("output_sealed_at", "input_closed_at", "question_seen_at"):
        assert f"{field} {timestamp_type}" in statements
    for table in _FEATURE_TABLES:
        assert f"ALTER TABLE {table.name} " not in statements


def _index_signature(index: sa.Index) -> tuple[str | None, tuple[str, ...], bool]:
    return index.name, tuple(column.name for column in index.columns), index.unique


def test_schema_round_trip_preserves_existing_runtime_records() -> None:
    legacy_metadata = sa.MetaData()
    predecessor_tables = {
        name: sa.Table(
            name,
            legacy_metadata,
            sa.Column("id", StringUUID(), primary_key=True),
            sa.Column("tenant_id", StringUUID(), nullable=False),
        )
        for name in _ADDED_FIELDS
    }
    sample = {"id": str(uuid4()), "tenant_id": str(uuid4())}
    migration = _migration()
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            legacy_metadata.create_all(connection)
            for table in predecessor_tables.values():
                connection.execute(table.insert().values(**sample))
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()

            calls = sa.Table("agent_calls", sa.MetaData(), autoload_with=connection)
            connection.execute(
                calls.insert().values(
                    **sample,
                    parent_run_id=str(uuid4()),
                    root_run_id=str(uuid4()),
                    target_kind="temporary",
                    target_id=str(uuid4()),
                    idempotency_digest="unnamed",
                    request_fingerprint="initial-request",
                    status="succeeded",
                    material_ids=[],
                    created_at=datetime(2026, 12, 7),
                )
            )
            row = connection.execute(sa.select(calls)).mappings().one()
            for field in ("task_name", "output_file_slots", "input_closed_sequence", "input_closed_at"):
                assert row[field] is None
            slots = [{"variable_name": "evidence", "variable_type": "array[file]", "variable_index": 0, "file_id": "a"}]
            connection.execute(calls.update().values(task_name="Quote comparison", output_file_slots=slots))
            assert connection.execute(sa.select(calls.c.task_name, calls.c.output_file_slots)).one() == (
                "Quote comparison",
                slots,
            )
            messages = sa.Table("agent_call_messages", sa.MetaData(), autoload_with=connection)
            connection.execute(
                messages.insert().values(
                    id=str(uuid4()),
                    tenant_id=sample["tenant_id"],
                    call_id=sample["id"],
                    sequence=1,
                    message_key="first-question",
                    message_key_digest="digest",
                    fingerprint="question",
                    kind="needs_input",
                    created_at=datetime(2026, 12, 7),
                )
            )
            assert connection.scalar(sa.select(messages.c.unavailable)) is False
            inspector = sa.inspect(connection)
            assert set(inspector.get_table_names()) == set(predecessor_tables) | {
                table.name for table in _FEATURE_TABLES
            }
            for table in _FEATURE_TABLES:
                columns = inspector.get_columns(table.name)
                assert {c["name"]: c["nullable"] for c in columns} == {c.name: c.nullable for c in table.columns}
                assert {column["name"] for column in columns if column["default"] is not None} == {
                    column.name for column in table.columns if column.server_default is not None
                }
                assert inspector.get_pk_constraint(table.name)["constrained_columns"] == list(
                    table.primary_key.columns.keys()
                )
                assert {
                    (index["name"], tuple(index["column_names"]), index["unique"])
                    for index in inspector.get_indexes(table.name)
                } == {_index_signature(index) for index in table.indexes}
                assert {
                    (constraint["name"], tuple(constraint["column_names"]))
                    for constraint in inspector.get_unique_constraints(table.name)
                } == {
                    (constraint.name, tuple(constraint.columns.keys()))
                    for constraint in table.constraints
                    if isinstance(constraint, sa.UniqueConstraint)
                }

            for table_name, added_fields in _ADDED_FIELDS.items():
                upgraded = sa.Table(table_name, sa.MetaData(), autoload_with=connection)
                row = connection.execute(sa.select(upgraded)).mappings().one()
                assert row == {**sample, **dict.fromkeys(added_fields)}

            with Operations.context(MigrationContext.configure(connection)):
                migration.downgrade()
            assert set(sa.inspect(connection).get_table_names()) == set(predecessor_tables)
            for table_name, table in predecessor_tables.items():
                assert {column["name"] for column in sa.inspect(connection).get_columns(table_name)} == set(
                    table.columns.keys()
                )
                assert connection.execute(sa.select(table)).mappings().one() == sample
    finally:
        engine.dispose()
