"""A scheduler upgrade preserves queued, claimed and historical Call identities."""

import importlib.util
from datetime import datetime
from io import StringIO
from pathlib import Path
from types import ModuleType

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

_MIGRATION = (
    Path(__file__).resolve().parents[3] / "migrations/versions/2026_12_04_0600-d7089be81204_schedule_agent_calls.py"
)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("agent_call_scheduling_migration", _MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
def test_scheduling_migration_compiles_for_supported_databases(dialect: str) -> None:
    output = StringIO()
    context = MigrationContext.configure(dialect_name=dialect, opts={"as_sql": True, "output_buffer": output})
    migration = _migration()
    with Operations.context(context):
        migration.upgrade()
        migration.downgrade()
    statements = output.getvalue()
    assert "ADD COLUMN app_task_id" in statements
    assert "ADD COLUMN agent_calls_closed_at" in statements
    assert "ADD COLUMN dispatch_lease_until" in statements
    assert "CREATE INDEX agent_call_queue_order_idx" in statements
    assert "DROP COLUMN dispatch_lease_until" in statements
    assert migration.down_revision == "c7086temp1204"


def test_scheduling_upgrade_preserves_the_existing_call_and_does_not_assign_a_lease() -> None:
    metadata = sa.MetaData()
    parents = sa.Table(
        "agent_call_parent_runs",
        metadata,
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("tenant_id", sa.String),
        sa.Column("app_id", sa.String),
    )
    workflows = sa.Table(
        "workflow_runs",
        metadata,
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("status", sa.String),
    )
    calls = sa.Table(
        "agent_calls",
        metadata,
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("tenant_id", sa.String),
        sa.Column("status", sa.String),
        sa.Column("target_kind", sa.String),
        sa.Column("created_at", sa.DateTime),
    )
    engine = sa.create_engine("sqlite://")
    try:
        with engine.begin() as connection:
            metadata.create_all(connection)
            connection.execute(parents.insert().values(id="parent", tenant_id="tenant", app_id="app"))
            connection.execute(workflows.insert().values(id="workflow", status="succeeded"))
            connection.execute(
                calls.insert().values(
                    id="call",
                    tenant_id="tenant",
                    status="dispatching",
                    target_kind="dify",
                    created_at=datetime(2026, 12, 4),
                )
            )
            migration = _migration()
            with Operations.context(MigrationContext.configure(connection)):
                migration.upgrade()
            workflow_records = sa.Table("workflow_runs", sa.MetaData(), autoload_with=connection)
            workflow = connection.execute(sa.select(workflow_records)).one()
            assert (workflow.status, workflow.agent_calls_closed_at) == ("succeeded", None)
            records = sa.Table("agent_calls", sa.MetaData(), autoload_with=connection)
            saved = connection.execute(sa.select(records)).one()
            assert (saved.id, saved.status) == ("call", "dispatching")
            assert saved.dispatch_lease_until is None
            assert saved.next_poll_at is None
            assert saved.stop_confirmed_source is None
            with Operations.context(MigrationContext.configure(connection)):
                migration.downgrade()
            assert connection.execute(sa.select(calls.c.id, calls.c.status)).one() == ("call", "dispatching")
    finally:
        engine.dispose()
