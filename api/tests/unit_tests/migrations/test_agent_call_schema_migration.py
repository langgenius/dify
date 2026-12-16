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
_AGENT_CALL_REVISION = "a3093tr1207"
_MULTI_AGENT_CHECKPOINT = "f41f02359a7d"
_TASK_NAME_REVISION = "c7d3137e1214"
_FILE_SLOTS_REVISION = "d3142f1214"
_QUESTION_REVISION = "d3151c1216"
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


def _migration(revision_id: str) -> ModuleType:
    revision = ScriptDirectory(str(_MIGRATIONS)).get_revision(revision_id)
    assert revision is not None
    return revision.module


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_agent_call_migration_compiles_upgrade_and_downgrade(dialect: str) -> None:
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    migration = _migration(_AGENT_CALL_REVISION)
    task_names = _migration(_TASK_NAME_REVISION)
    file_slots = _migration(_FILE_SLOTS_REVISION)
    questions = _migration(_QUESTION_REVISION)

    with Operations.context(context):
        migration.upgrade()
        task_names.upgrade()
        file_slots.upgrade()
        questions.upgrade()
        questions.downgrade()
        file_slots.downgrade()
        task_names.downgrade()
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
    assert "CREATE INDEX tool_file_agent_run_idx" in statements
    result_revision_type = "UUID" if dialect == "postgresql" else "CHAR(36)"
    assert f"result_revision {result_revision_type} NOT NULL" in statements
    assert migration.down_revision == "b7e4c9a21f58"
    assert _migration(_MULTI_AGENT_CHECKPOINT).down_revision == _AGENT_CALL_REVISION
    assert task_names.down_revision == _MULTI_AGENT_CHECKPOINT
    assert file_slots.down_revision == _TASK_NAME_REVISION
    assert questions.down_revision == _FILE_SLOTS_REVISION
    for owner, field in (
        ("agent_call_parent_runs", "output_sealed_at"),
        ("agent_calls", "input_closed_sequence"),
        ("agent_calls", "input_closed_at"),
        ("agent_call_messages", "question_seen_at"),
        ("agent_call_messages", "question_sequence"),
        ("agent_call_messages", "unavailable"),
    ):
        assert f"ALTER TABLE {owner} ADD COLUMN {field} " in statements
        assert f"ALTER TABLE {owner} DROP COLUMN {field}" in statements
    json_type = "JSONB" if dialect == "postgresql" else "JSON"
    assert f"ALTER TABLE agent_calls ADD COLUMN output_file_slots {json_type}" in statements
    assert "ALTER TABLE agent_calls DROP COLUMN output_file_slots" in statements
    assert "ALTER TABLE agent_calls ADD COLUMN task_name VARCHAR(64)" in statements
    assert "ALTER TABLE agent_calls DROP COLUMN task_name" in statements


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
    migration = _migration(_AGENT_CALL_REVISION)
    task_names = _migration(_TASK_NAME_REVISION)
    file_slots = _migration(_FILE_SLOTS_REVISION)
    questions = _migration(_QUESTION_REVISION)
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            legacy_metadata.create_all(connection)
            for table in predecessor_tables.values():
                connection.execute(table.insert().values(**sample))
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()

            old_calls = sa.Table("agent_calls", sa.MetaData(), autoload_with=connection)
            assert "task_name" not in old_calls.c
            connection.execute(
                old_calls.insert().values(
                    **sample,
                    parent_run_id=str(uuid4()),
                    root_run_id=str(uuid4()),
                    target_kind="temporary",
                    target_id=str(uuid4()),
                    idempotency_digest="legacy",
                    request_fingerprint="prior-request",
                    status="succeeded",
                    material_ids=[],
                    created_at=datetime(2026, 12, 7),
                )
            )
            existing = connection.execute(sa.select(old_calls)).mappings().one()
            with Operations.context(MigrationContext.configure(connection)):
                task_names.upgrade()
            new_calls = sa.Table("agent_calls", sa.MetaData(), autoload_with=connection)
            assert connection.execute(sa.select(new_calls)).mappings().one() == {**existing, "task_name": None}
            connection.execute(new_calls.update().values(task_name="Quote comparison"))
            assert connection.scalar(sa.select(new_calls.c.task_name)) == "Quote comparison"
            with Operations.context(MigrationContext.configure(connection)):
                file_slots.upgrade()
            grouped = sa.Table("agent_calls", sa.MetaData(), autoload_with=connection)
            assert connection.scalar(sa.select(grouped.c.output_file_slots)) is None
            slots = [{"variable_name": "evidence", "variable_type": "array[file]", "variable_index": 0, "file_id": "a"}]
            connection.execute(grouped.update().values(output_file_slots=slots))
            assert connection.scalar(sa.select(grouped.c.output_file_slots)) == slots

            with Operations.context(MigrationContext.configure(connection)):
                questions.upgrade()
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
                questions.downgrade()
                file_slots.downgrade()
            assert "output_file_slots" not in {c["name"] for c in sa.inspect(connection).get_columns("agent_calls")}
            assert connection.scalar(sa.select(new_calls.c.task_name)) == "Quote comparison"
            with Operations.context(MigrationContext.configure(connection)):
                task_names.downgrade()
            assert "task_name" not in {column["name"] for column in sa.inspect(connection).get_columns("agent_calls")}
            assert connection.execute(sa.select(old_calls)).mappings().one() == existing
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


def test_existing_multi_agent_checkpoint_only_needs_task_name_upgrade() -> None:
    scripts = ScriptDirectory(str(_MIGRATIONS))
    revisions = scripts.iterate_revisions(_TASK_NAME_REVISION, _MULTI_AGENT_CHECKPOINT)
    assert [revision.revision for revision in revisions] == [_TASK_NAME_REVISION]
