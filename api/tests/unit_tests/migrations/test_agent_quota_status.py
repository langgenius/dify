"""Migration, additive quota counting, and timestamp-preservation tests for SNP-1304."""

from __future__ import annotations

import importlib.util
import io
from datetime import datetime
from pathlib import Path
from types import ModuleType
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy.dialects import mysql, postgresql, sqlite
from sqlalchemy.engine import Dialect
from sqlalchemy.orm import Session

from models.account import Tenant
from models.agent import Agent, AgentKind, AgentQuotaStatus, AgentScope, AgentSource, AgentStatus
from models.enums import AppStatus, AppTriggerStatus, AppTriggerType
from models.model import App, AppMode
from models.trigger import AppTrigger
from repositories.app_quota_repository import (
    count_app_quota_resources,
    set_agent_quota_status,
    set_app_quota_status,
)

API = Path(__file__).resolve().parents[3]
MIGRATION = API / "migrations/versions/2026_12_03_1500-d4e8a91c2b3f_add_agent_quota_status.py"
REVISION = "d4e8a91c2b3f"
PARENT_REVISION = "bd78540f31e2"


def _load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("app_quota_migration", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_revision_is_sole_head_after_run_recency_revision() -> None:
    scripts = ScriptDirectory(str(API / "migrations"))
    assert scripts.get_heads() == [REVISION]
    current = scripts.get_revision(REVISION)
    assert current is not None
    assert current.down_revision == PARENT_REVISION


def test_sqlite_upgrade_downgrade_reupgrade_preserves_rows() -> None:
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        # Build minimal pre-migration apps and agents tables without quota_status.
        connection.exec_driver_sql(
            """
            CREATE TABLE apps (
                id CHAR(36) PRIMARY KEY,
                tenant_id CHAR(36) NOT NULL,
                mode VARCHAR(255) NOT NULL,
                status VARCHAR(255) NOT NULL DEFAULT 'normal',
                is_universal BOOLEAN NOT NULL DEFAULT 0
            )
            """
        )
        connection.exec_driver_sql(
            """
            CREATE TABLE agents (
                id CHAR(36) PRIMARY KEY,
                tenant_id CHAR(36) NOT NULL,
                name VARCHAR(255) NOT NULL,
                scope VARCHAR(32) NOT NULL,
                status VARCHAR(32) NOT NULL DEFAULT 'active',
                roster_unique_name VARCHAR(255) GENERATED ALWAYS AS (
                    CASE WHEN scope = 'roster' AND status = 'active' THEN name ELSE NULL END
                ) VIRTUAL
            )
            """
        )
        tenant_id = str(uuid4())
        connection.execute(
            sa.text("INSERT INTO apps (id, tenant_id, mode, status, is_universal) VALUES (:id, :tid, :mode, :st, :u)"),
            {"id": str(uuid4()), "tid": tenant_id, "mode": "workflow", "st": "normal", "u": False},
        )
        connection.execute(
            sa.text(
                "INSERT INTO agents (id, tenant_id, name, scope, status) VALUES (:id, :tid, :name, 'roster', 'active')"
            ),
            {"id": str(uuid4()), "tid": tenant_id, "name": "Existing Roster"},
        )

        context = MigrationContext.configure(connection)
        migration = _load_migration()
        with Operations.context(context):
            migration.upgrade()

        inspector = sa.inspect(connection)
        assert "quota_status" in {col["name"] for col in inspector.get_columns("agents")}
        quota_status = connection.execute(
            sa.text("SELECT quota_status FROM agents WHERE tenant_id = :tid"),
            {"tid": tenant_id},
        ).scalar_one()
        assert quota_status == "normal"

        with Operations.context(context):
            migration.downgrade()

        inspector = sa.inspect(connection)
        assert "quota_status" not in {col["name"] for col in inspector.get_columns("agents")}

        with Operations.context(context):
            migration.upgrade()

        inspector = sa.inspect(connection)
        assert "quota_status" in {col["name"] for col in inspector.get_columns("agents")}
    engine.dispose()


@pytest.mark.parametrize("dialect", [postgresql.dialect(), mysql.dialect(), sqlite.dialect()])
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
    assert "ALTER TABLE agents ADD COLUMN quota_status" in upgrade_sql
    assert "CREATE TABLE _alembic_tmp_agents" not in upgrade_sql

    downgrade_buffer = io.StringIO()
    downgrade_context = MigrationContext.configure(
        dialect=dialect,
        opts={"as_sql": True, "output_buffer": downgrade_buffer},
    )
    with Operations.context(downgrade_context):
        migration.downgrade()
    downgrade_sql = downgrade_buffer.getvalue()
    assert "ALTER TABLE agents DROP COLUMN quota_status" in downgrade_sql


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

    # Counted Agents: 1 backed Roster Agent (normal), 1 unbacked Roster Agent (quota_status=disabled)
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
        quota_status=AgentQuotaStatus.NORMAL,
    )
    unbacked_roster_agent = Agent(
        id=str(uuid4()),
        tenant_id=tenant_id,
        name="Unbacked External",
        agent_kind=AgentKind.EXTERNAL_A2A,
        scope=AgentScope.ROSTER,
        source=AgentSource.ROSTER,
        app_id=None,
        backing_app_id=None,
        status=AgentStatus.ACTIVE,
        quota_status=AgentQuotaStatus.DISABLED,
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
            workflow_only_agent,
            archived_roster_agent,
            other_tenant_agent,
        ]
    )
    sqlite_session.commit()

    # Acceptance: 1 ordinary Workflow App + 1 disabled legacy agent-chat + 2 Roster Agents = 4 slots.
    assert count_app_quota_resources(sqlite_session, tenant_id=tenant_id) == 4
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
        quota_status=AgentQuotaStatus.NORMAL,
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

    # Disable unbacked Roster Agent: lifecycle, publication, updated_at, and slot count remain unchanged.
    assert (
        set_agent_quota_status(
            sqlite_session,
            tenant_id=tenant_id,
            agent_id=unbacked_agent.id,
            quota_status=AgentQuotaStatus.DISABLED,
        )
        is True
    )
    sqlite_session.commit()
    sqlite_session.expire_all()
    reloaded_agent = sqlite_session.get(Agent, unbacked_agent.id)
    assert reloaded_agent is not None
    assert reloaded_agent.quota_status == AgentQuotaStatus.DISABLED
    assert reloaded_agent.status == AgentStatus.ACTIVE
    assert reloaded_agent.active_config_is_published is True
    assert reloaded_agent.backing_app_id is None
    assert reloaded_agent.updated_at == fixed_time
    assert count_app_quota_resources(sqlite_session, tenant_id=tenant_id) == 2

    # Archiving releases its slot without changing quota_status.
    reloaded_agent.status = AgentStatus.ARCHIVED
    sqlite_session.commit()
    assert count_app_quota_resources(sqlite_session, tenant_id=tenant_id) == 1
