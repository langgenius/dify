"""Incremental Parent authority migration leaves legacy lifecycle rows unprivileged and intact."""

import importlib.util
from datetime import datetime
from io import StringIO
from pathlib import Path
from types import ModuleType
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

from models.agent_call import AgentCallParentRun

_MIGRATION = (
    Path(__file__).resolve().parents[3]
    / "migrations/versions/2026_12_04_0010-e4b3084c1204_bind_agent_call_parent_config.py"
)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("agent_call_parent_config_migration", _MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_parent_config_migration_supports_offline_upgrade_and_downgrade(dialect: str) -> None:
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    with Operations.context(context):
        _migration().upgrade()
        _migration().downgrade()
    assert "ADD COLUMN config" in output.getvalue()
    assert "DROP COLUMN config" in output.getvalue()
    assert _migration().down_revision == "c3082comp1202"


def test_nullable_upgrade_grants_no_authority_and_downgrade_preserves_old_lifecycle() -> None:
    metadata = sa.MetaData()
    model = AgentCallParentRun.metadata.tables[AgentCallParentRun.__tablename__]
    legacy = sa.Table(
        model.name,
        metadata,
        *[
            sa.Column(column.name, column.type, nullable=column.nullable, primary_key=column.primary_key)
            for column in model.columns
            if column.name != "config"
        ],
    )
    engine = sa.create_engine("sqlite://")
    metadata.create_all(engine)
    identifier = str(uuid4())
    deadline = datetime(2026, 12, 4, 1, 2, 3, 456789)
    values = {
        column.name: str(uuid4())
        for column in legacy.columns
        if (column.name.endswith("_id") or column.name == "id") and not column.nullable
    }
    try:
        with engine.begin() as connection:
            connection.execute(
                legacy.insert().values(
                    **{**values, "id": identifier},
                    principal_kind="account",
                    surface="agent_app",
                    deadline_at=deadline,
                    closed_at=deadline,
                )
            )
            context = MigrationContext.configure(connection)
            with Operations.context(context):
                _migration().upgrade()
            assert (
                connection.scalar(
                    sa.text("SELECT config IS NULL FROM agent_call_parent_runs WHERE id=:id"), {"id": identifier}
                )
                == 1
            )
            config = next(
                column for column in sa.inspect(connection).get_columns(model.name) if column["name"] == "config"
            )
            assert config["nullable"]
            assert config["default"] is None
            with Operations.context(context):
                _migration().downgrade()
            assert "config" not in {column["name"] for column in sa.inspect(connection).get_columns(model.name)}
            assert connection.scalar(sa.select(legacy.c.deadline_at).where(legacy.c.id == identifier)) == deadline
            assert connection.scalar(sa.select(legacy.c.closed_at).where(legacy.c.id == identifier)) == deadline
    finally:
        engine.dispose()
