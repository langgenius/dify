"""Migration, additive quota counting, and timestamp-preservation tests for SNP-1304."""

from __future__ import annotations

import importlib.util
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from threading import Event
from types import ModuleType
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy.dialects import mysql, postgresql
from sqlalchemy.engine import Dialect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from domain.app_quota import AppQuotaAllowance
from models.account import Tenant
from models.agent import Agent, AgentKind, AgentScope, AgentSource, AgentStatus
from models.enums import AppStatus, AppTriggerStatus, AppTriggerType
from models.model import App, AppMode
from models.trigger import AppTrigger
from repositories.app_quota_repository import (
    count_app_quota_resources,
    create_roster_agent_record,
    set_agent_quota_status,
    set_app_quota_status,
)
from services.errors.base import NoPermissionError

API = Path(__file__).resolve().parents[3]
MIGRATION = API / "migrations/versions/2026_12_03_1500-d4e8a91c2b3f_reserve_disabled_roster_names.py"
REVISION = "d4e8a91c2b3f"
PARENT_REVISION = "bd78540f31e2"


def _load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("app_quota_migration", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_revision_follows_run_recency_and_reaches_single_head() -> None:
    scripts = ScriptDirectory(str(API / "migrations"))
    assert len(scripts.get_heads()) == 1
    assert REVISION in {revision.revision for revision in scripts.walk_revisions()}
    current = scripts.get_revision(REVISION)
    assert current is not None
    assert current.down_revision == PARENT_REVISION


def test_sqlite_upgrade_downgrade_reupgrade_preserves_rows() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TABLE agents (
                id INTEGER PRIMARY KEY, tenant_id TEXT NOT NULL, name TEXT NOT NULL,
                scope TEXT NOT NULL, status TEXT NOT NULL,
                roster_unique_name VARCHAR(255) GENERATED ALWAYS AS (
                    CASE WHEN scope = 'roster' AND status = 'active' THEN name ELSE NULL END
                ) VIRTUAL,
                CONSTRAINT agents_tenant_id_key UNIQUE (tenant_id, roster_unique_name)
            )
        """)
        connection.exec_driver_sql("CREATE INDEX agent_tenant_scope_idx ON agents (tenant_id, scope)")
        connection.exec_driver_sql("INSERT INTO agents VALUES (1, 'workspace', 'Support', 'roster', 'active')")
        context = MigrationContext.configure(connection)
        with Operations.context(context):
            migration = _load_migration()
            for migrate, expected in (
                (migration.upgrade, "Support"),
                (migration.downgrade, None),
                (migration.upgrade, "Support"),
            ):
                migrate()
                connection.exec_driver_sql("UPDATE agents SET status = 'disabled' WHERE id = 1")
                assert (
                    connection.exec_driver_sql("SELECT roster_unique_name FROM agents WHERE id = 1").scalar_one()
                    == expected
                )
                if expected is not None:
                    with pytest.raises(IntegrityError):
                        connection.exec_driver_sql(
                            "INSERT INTO agents VALUES (2, 'workspace', 'Support', 'roster', 'active')"
                        )
                connection.exec_driver_sql("UPDATE agents SET status = 'active' WHERE id = 1")
            connection.exec_driver_sql("UPDATE agents SET status = 'archived' WHERE id = 1")
            connection.exec_driver_sql("INSERT INTO agents VALUES (2, 'workspace', 'Support', 'roster', 'active')")
            assert sa.inspect(connection).get_indexes("agents")[0]["name"] == "agent_tenant_scope_idx"
    engine.dispose()


@pytest.mark.parametrize("dialect", [postgresql.dialect(), mysql.dialect()])
def test_migration_ddl_compiles_for_supported_dialects(dialect: Dialect) -> None:
    migration = _load_migration()
    upgrade_buffer = io.StringIO()
    upgrade_context = MigrationContext.configure(
        dialect=dialect,
        opts={"as_sql": True, "output_buffer": upgrade_buffer},
    )
    with Operations.context(upgrade_context):
        migration.upgrade()
    upgrade_sql = upgrade_buffer.getvalue()
    assert "status IN ('active', 'disabled')" in upgrade_sql
    assert "quota_status" not in upgrade_sql
    assert "CREATE TABLE _alembic_tmp_agents" not in upgrade_sql

    downgrade_buffer = io.StringIO()
    downgrade_context = MigrationContext.configure(
        dialect=dialect,
        opts={"as_sql": True, "output_buffer": downgrade_buffer},
    )
    with Operations.context(downgrade_context):
        migration.downgrade()
    downgrade_sql = downgrade_buffer.getvalue()
    assert "status = 'active'" in downgrade_sql


def _make_app(
    *,
    tenant_id: str,
    mode: AppMode,
    status: AppStatus = AppStatus.NORMAL,
    is_universal: bool = False,
    enable_site: bool = True,
    enable_api: bool = True,
    updated_at: datetime | None = None,
) -> App:
    app = App()
    app.id = str(uuid4())
    app.tenant_id = tenant_id
    app.name = f"App-{app.id[:8]}"
    app.mode = mode
    app.status = status
    app.is_universal = is_universal
    app.enable_site = enable_site
    app.enable_api = enable_api
    app.api_rpm = 10
    app.api_rph = 100
    if updated_at is not None:
        app.updated_at = updated_at
    return app


def _make_tenant(*, tenant_id: str, name: str) -> Tenant:
    tenant = Tenant(name=name)
    tenant.id = tenant_id
    return tenant


def test_only_external_agent_can_be_added_to_a_full_workspace(sqlite_session: Session) -> None:
    tenant_id = str(uuid4())
    sqlite_session.add(_make_tenant(tenant_id=tenant_id, name="Full"))
    sqlite_session.add(_make_app(tenant_id=tenant_id, mode=AppMode.WORKFLOW))
    sqlite_session.commit()
    quota = AppQuotaAllowance(limit=1)
    with pytest.raises(NoPermissionError):
        create_roster_agent_record(
            sqlite_session, tenant_id=tenant_id, name="Native", source=AgentSource.ROSTER, quota=quota
        )
    create_roster_agent_record(
        sqlite_session,
        tenant_id=tenant_id,
        name="External",
        source=AgentSource.ROSTER,
        agent_kind=AgentKind.EXTERNAL_A2A,
        quota=quota,
    )
    assert count_app_quota_resources(sqlite_session, tenant_id=tenant_id) == 1


def test_app_quota_count_adds_apps_and_roster_agents_accurately(sqlite_session: Session) -> None:
    tenant_id = str(uuid4())
    other_tenant_id = str(uuid4())
    sqlite_session.add_all(
        [_make_tenant(tenant_id=tenant_id, name="Primary"), _make_tenant(tenant_id=other_tenant_id, name="Other")]
    )

    # Counted: 1 ordinary workflow App (normal), 1 disabled legacy agent-chat App
    workflow_app = _make_app(tenant_id=tenant_id, mode=AppMode.WORKFLOW, status=AppStatus.NORMAL)
    disabled_legacy_agent = _make_app(tenant_id=tenant_id, mode=AppMode.AGENT_CHAT, status=AppStatus.DISABLED)

    # Excluded Apps: backing mode=agent App, hidden runtime mode=agent App, Universal App, other tenant's App
    backing_app = _make_app(tenant_id=tenant_id, mode=AppMode.AGENT)
    hidden_runtime_app = _make_app(tenant_id=tenant_id, mode=AppMode.AGENT)
    universal_app = _make_app(tenant_id=tenant_id, mode=AppMode.WORKFLOW, is_universal=True)
    other_tenant_app = _make_app(tenant_id=other_tenant_id, mode=AppMode.WORKFLOW)

    # Counted Agents: 1 backed Roster Agent (normal), 1 unbacked Roster Agent (disabled)
    backed_roster_agent = Agent(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="Backed Roster",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.AGENT_APP,
        app_id=backing_app.id,
        backing_app_id=backing_app.id,
        status=AgentStatus.ACTIVE,
    )
    unbacked_roster_agent = Agent(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="Unbacked Native",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        app_id=None,
        backing_app_id=None,
        status=AgentStatus.DISABLED,
    )

    external = Agent(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="External",
        agent_kind=AgentKind.EXTERNAL_A2A,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ACTIVE,
    )
    # Excluded Agents: workflow_only Agent pointing at parent workflow_app + hidden runtime App,
    # archived Roster Agent, and other tenant's Roster Agent
    workflow_only_agent = Agent(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="Inline Agent",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        app_id=workflow_app.id,
        backing_app_id=hidden_runtime_app.id,
        status=AgentStatus.ACTIVE,
    )
    archived_roster_agent = Agent(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="Archived Roster",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ARCHIVED,
    )
    other_tenant_agent = Agent(
        id=str(uuid4()),
        tenant_id=other_tenant_id,
        name="Other Tenant Roster",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        status=AgentStatus.ACTIVE,
    )

    sqlite_session.add_all(
        [
            workflow_app,
            disabled_legacy_agent,
            backing_app,
            hidden_runtime_app,
            universal_app,
            other_tenant_app,
            backed_roster_agent,
            unbacked_roster_agent,
            external,
            workflow_only_agent,
            archived_roster_agent,
            other_tenant_agent,
        ]
    )
    sqlite_session.commit()

    # Acceptance: 1 ordinary Workflow App + 1 disabled legacy agent-chat + 2 Roster Agents = 4 slots.
    assert count_app_quota_resources(sqlite_session, tenant_id=tenant_id) == 4
    for excluded in (external, workflow_only_agent, archived_roster_agent, other_tenant_agent):
        assert not set_agent_quota_status(
            sqlite_session, tenant_id=tenant_id, agent_id=excluded.id, status=AgentStatus.DISABLED
        )

    # Archiving the quota-disabled unbacked Roster Agent releases exactly one slot.
    unbacked_roster_agent.status = AgentStatus.ARCHIVED
    sqlite_session.commit()
    assert count_app_quota_resources(sqlite_session, tenant_id=tenant_id) == 3

    # Other tenant has its own independent count (1 App + 1 Roster Agent = 2).
    assert count_app_quota_resources(sqlite_session, tenant_id=other_tenant_id) == 2


def test_quota_status_updates_preserve_timestamps_settings_and_lifecycle(sqlite_session: Session) -> None:
    tenant_id = str(uuid4())
    fixed_time = datetime(2025, 1, 15, 12, 30, 45)
    sqlite_session.add(_make_tenant(tenant_id=tenant_id, name="Primary"))

    app = _make_app(
        tenant_id=tenant_id,
        mode=AppMode.WORKFLOW,
        status=AppStatus.NORMAL,
        enable_site=True,
        enable_api=True,
        updated_at=fixed_time,
    )
    trigger = AppTrigger(
        tenant_id=tenant_id,
        app_id=app.id,
        node_id="trigger-1",
        trigger_type=AppTriggerType.TRIGGER_WEBHOOK,
        title="Webhook",
        provider_name="webhook",
        status=AppTriggerStatus.ENABLED,
    )
    unbacked_agent = Agent(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="Unbacked Roster",
        agent_kind=AgentKind.DIFY_AGENT,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        app_id=None,
        backing_app_id=None,
        active_config_is_published=True,
        status=AgentStatus.ACTIVE,
        updated_at=fixed_time,
    )
    sqlite_session.add_all([app, trigger, unbacked_agent])
    sqlite_session.commit()

    # Disable then restore App: only apps.status changes.
    assert set_app_quota_status(sqlite_session, tenant_id=tenant_id, app_id=app.id, status=AppStatus.DISABLED) is True
    sqlite_session.commit()
    sqlite_session.expire_all()
    reloaded_app = sqlite_session.get(App, app.id)
    reloaded_trigger = sqlite_session.get(AppTrigger, trigger.id)
    assert reloaded_app is not None
    assert reloaded_trigger is not None
    assert reloaded_app.status == AppStatus.DISABLED
    assert reloaded_app.updated_at == fixed_time
    assert reloaded_app.enable_site is True
    assert reloaded_app.enable_api is True
    assert reloaded_trigger.status == AppTriggerStatus.ENABLED
    assert count_app_quota_resources(sqlite_session, tenant_id=tenant_id) == 2

    assert set_app_quota_status(sqlite_session, tenant_id=tenant_id, app_id=app.id, status=AppStatus.NORMAL) is True
    sqlite_session.commit()
    sqlite_session.expire_all()
    reloaded_app = sqlite_session.get(App, app.id)
    assert reloaded_app is not None
    assert reloaded_app.status == AppStatus.NORMAL
    assert reloaded_app.updated_at == fixed_time

    def transition(status: AgentStatus) -> bool:
        return set_agent_quota_status(sqlite_session, tenant_id=tenant_id, agent_id=unbacked_agent.id, status=status)

    for target in (AgentStatus.DISABLED, AgentStatus.ACTIVE, AgentStatus.DISABLED):
        assert transition(target)
        assert not transition(target)
        sqlite_session.commit()
        sqlite_session.expire_all()
        agent = sqlite_session.get_one(Agent, unbacked_agent.id)
        assert agent.status == target
        assert agent.active_config_is_published
        assert agent.backing_app_id is None
        assert agent.updated_at == fixed_time
        assert agent.archived_at is None
        assert count_app_quota_resources(sqlite_session, tenant_id=tenant_id) == 2

    with pytest.raises(ValueError, match="cannot archive"):
        transition(AgentStatus.ARCHIVED)
    unbacked_agent.status = AgentStatus.ARCHIVED
    sqlite_session.commit()
    assert not transition(AgentStatus.ACTIVE)
    assert not transition(AgentStatus.DISABLED)
    assert count_app_quota_resources(sqlite_session, tenant_id=tenant_id) == 1


@pytest.mark.parametrize("archive_first", [True, False])
def test_archive_wins_against_concurrent_restore(tmp_path: Path, archive_first: bool) -> None:
    engine = sa.create_engine(sa.URL.create("sqlite", database=str(tmp_path / "agent.db")))
    tenant_id, agent_id = str(uuid4()), str(uuid4())
    second_started = Event()

    def apply(session: Session, *, archive: bool) -> bool:
        if archive:
            agent = session.get_one(Agent, agent_id)
            agent.status = AgentStatus.ARCHIVED
            session.flush()
            return True
        return set_agent_quota_status(session, tenant_id=tenant_id, agent_id=agent_id, status=AgentStatus.ACTIVE)

    def second_writer() -> bool:
        with Session(engine) as session, session.begin():
            second_started.set()
            return apply(session, archive=not archive_first)

    try:
        table = Agent.__table__
        assert isinstance(table, sa.Table)
        table.create(engine)
        with Session(engine) as session, session.begin():
            session.add(
                Agent(
                    id=agent_id,
                    tenant_id=tenant_id,
                    name="Roster",
                    scope=AgentScope.ROSTER,
                    source=AgentSource.ROSTER,
                    status=AgentStatus.DISABLED,
                )
            )
        with ThreadPoolExecutor(max_workers=1) as executor:
            with Session(engine) as session, session.begin():
                assert apply(session, archive=archive_first)
                second = executor.submit(second_writer)
                assert second_started.wait(timeout=5)
            assert second.result(timeout=5) == (not archive_first)
        with Session(engine) as session:
            assert session.get_one(Agent, agent_id).status == AgentStatus.ARCHIVED
    finally:
        engine.dispose()
