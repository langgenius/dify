"""Nullable Temporary checkpoint receipts preserve existing Call contexts."""

import importlib.util
from io import StringIO
from pathlib import Path
from types import ModuleType
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from models.agent_call import AgentCallContext

_FIELDS = frozenset({"last_checkpoint_call_id", "native_checkpoint_fingerprint"})
_MIGRATION = (
    Path(__file__).resolve().parents[3]
    / "migrations/versions/2026_12_04_0400-c7086temp1204_fence_temporary_call_checkpoints.py"
)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("temporary_call_checkpoint_migration", _MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_temporary_checkpoint_migration_compiles_upgrade_and_downgrade(dialect: str) -> None:
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    migration = _migration()
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
    for field in _FIELDS:
        assert f"ADD COLUMN {field}" in output.getvalue()
        assert f"DROP COLUMN {field}" in output.getvalue()
    assert migration.down_revision == "b4087c1204ab"


def test_upgrade_keeps_legacy_context_claim_and_nullable_checkpoint_receipts() -> None:
    model = AgentCallContext.metadata.tables[AgentCallContext.__tablename__]
    legacy = sa.Table(
        model.name,
        sa.MetaData(),
        *[
            sa.Column(column.name, column.type, nullable=column.nullable, primary_key=column.primary_key)
            for column in model.columns
            if column.name not in _FIELDS
        ],
    )
    values: dict[str, object] = {
        column.name: str(uuid4())
        for column in legacy.columns
        if (column.name.endswith("_id") or column.name == "id") and not column.nullable
    }
    values.update(principal_kind="account", surface="workflow", target_kind="temporary", generation=3)
    engine = sa.create_engine("sqlite://")
    try:
        legacy.metadata.create_all(engine)
        with engine.begin() as connection:
            connection.execute(legacy.insert().values(**values))
            migration = _migration()
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
            row = connection.execute(sa.select(model)).one()
            assert row.id == values["id"]
            assert row.generation == 3
            assert row.last_checkpoint_call_id is None
            assert row.native_checkpoint_fingerprint is None
            columns = {column["name"]: column for column in sa.inspect(connection).get_columns(model.name)}
            assert all(columns[field]["nullable"] and columns[field]["default"] is None for field in _FIELDS)
            with Operations.context(MigrationContext.configure(connection)):
                migration.downgrade()
            assert not (_FIELDS & {column["name"] for column in sa.inspect(connection).get_columns(model.name)})
            assert connection.execute(sa.select(legacy.c.id, legacy.c.generation)).one() == (values["id"], 3)
    finally:
        engine.dispose()
