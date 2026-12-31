import sys
import threading
import types
import uuid
from collections.abc import Callable
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from click.testing import CliRunner
from sqlalchemy import event, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import commands
from commands import system as system_commands
from core.db import session_factory as session_factory_mod
from core.tools.entities.tool_entities import ApiProviderSchemaType
from enums import DeploymentEdition
from graphon.model_runtime.entities.model_entities import ModelType
from libs.db_migration_lock import LockNotOwnedError, RedisError
from models import Tenant as _reset_encrypt_key_pair_Tenant
from models.account import Account, TenantAccountJoin, TenantAccountRole
from models.account import Tenant as _fix_app_site_missing_Tenant
from models.enums import ConversationFromSource, CustomizeTokenStrategy
from models.model import App, AppMode, AppModelConfig, Conversation, IconType, Site
from models.provider import Provider, ProviderModel, ProviderType
from models.tools import ApiToolProvider, BuiltinToolProvider, MCPToolProvider
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_app, make_conversation, make_tenant


def _persist_missing_site_owner(session: Session) -> tuple[Account, App]:
    """Persist an app without a Site and its complete tenant owner chain."""
    tenant = _fix_app_site_missing_Tenant(name="Command workspace")
    account = Account(name="Owner", email=f"owner-{uuid.uuid4()}@example.com")
    membership = TenantAccountJoin(
        tenant_id=tenant.id,
        account_id=account.id,
        current=True,
        role=TenantAccountRole.OWNER,
    )
    app = App(
        id=str(uuid.uuid4()),
        tenant_id=tenant.id,
        name="Missing Site App",
        mode=AppMode.CHAT,
        icon_type=IconType.EMOJI,
        icon="chat",
        icon_background="#FFFFFF",
        enable_site=True,
        enable_api=False,
        created_by=account.id,
    )
    session.add_all([tenant, account, membership, app])
    session.commit()
    return account, app


def _site_for(app: App) -> Site:
    return Site(
        app_id=app.id,
        title=app.name,
        default_language="en-US",
        customize_token_strategy=CustomizeTokenStrategy.UUID,
        code=f"site-{app.id}",
    )


def _run_fix_app_site_missing() -> None:
    """Invoke the command callback through a narrowed, non-optional reference."""
    callback = system_commands.fix_app_site_missing.callback
    assert callback is not None
    callback()


def _run_convert_to_agent_apps() -> None:
    """Invoke the convert-to-agent-apps command callback directly."""
    callback = system_commands.convert_to_agent_apps.callback
    assert callback is not None
    callback()


def test_fix_app_site_missing_passes_loaded_session_to_signal(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    account, app = _persist_missing_site_owner(sqlite_session)
    _bind_command_to_sqlite(monkeypatch, sqlite_session)
    phase_events: list[str] = []
    signal_sessions: list[Session] = []

    def _on_commit(session: Session) -> None:
        if session in signal_sessions:
            phase_events.append("commit")

    def create_site(sender: App, *, account: Account, session: Session) -> None:
        phase_events.append("signal")
        signal_sessions.append(session)
        assert sender.id == app.id
        assert account.id == account_id
        session.add(_site_for(sender))

    account_id = account.id
    send = MagicMock(side_effect=create_site)
    monkeypatch.setattr(system_commands.app_was_created, "send", send)
    event.listen(Session, "after_commit", _on_commit)

    try:
        _run_fix_app_site_missing()
    finally:
        event.remove(Session, "after_commit", _on_commit)

    send.assert_called_once()
    assert phase_events == ["signal", "commit"]
    sqlite_session.expire_all()
    persisted_site = sqlite_session.query(Site).filter_by(app_id=app.id).one()
    assert persisted_site.title == app.name


def test_fix_app_site_missing_rolls_back_when_signal_fails(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    _account, app = _persist_missing_site_owner(sqlite_session)
    _bind_command_to_sqlite(monkeypatch, sqlite_session)
    phase_events: list[str] = []
    signal_sessions: list[Session] = []

    def _on_rollback(session: Session) -> None:
        if session in signal_sessions:
            phase_events.append("rollback")

    def fail_signal(_sender: App, *, session: Session, **_kwargs: object) -> None:
        phase_events.append("signal")
        signal_sessions.append(session)
        raise RuntimeError("failed")

    monkeypatch.setattr(system_commands.app_was_created, "send", MagicMock(side_effect=fail_signal))
    event.listen(Session, "after_rollback", _on_rollback)

    try:
        _run_fix_app_site_missing()
    finally:
        event.remove(Session, "after_rollback", _on_rollback)

    assert phase_events == ["signal", "rollback"]
    sqlite_session.expire_all()
    assert sqlite_session.get(App, app.id) is not None
    assert sqlite_session.query(Site).filter_by(app_id=app.id).first() is None


def test_fix_app_site_missing_skips_app_when_tenant_has_no_accounts(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    tenant = _fix_app_site_missing_Tenant(name="Orphan workspace")
    app = make_app(
        app_id=str(uuid.uuid4()),
        tenant_id=tenant.id,
        name="Orphan Missing Site App",
        mode=AppMode.CHAT,
    )
    sqlite_session.add_all([tenant, app])
    sqlite_session.commit()
    _bind_command_to_sqlite(monkeypatch, sqlite_session)

    called = False

    def unexpected_signal(_sender: App, **_kwargs: object) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(system_commands.app_was_created, "send", unexpected_signal)

    _run_fix_app_site_missing()

    assert not called
    sqlite_session.expire_all()
    assert sqlite_session.query(Site).filter_by(app_id=app.id).first() is None


def _seed_legacy_chat_app(
    session: Session,
    *,
    tenant_id: str,
    name: str,
    agent_mode: str | None,
    created_at: datetime | None = None,
) -> tuple[App, Conversation]:
    app_id = str(uuid.uuid4())
    app_record = make_app(app_id=app_id, tenant_id=tenant_id, name=name, mode=AppMode.CHAT)
    if created_at is not None:
        app_record.created_at = created_at
    config = AppModelConfig(app_id=app_record.id, agent_mode=agent_mode)
    app_record.app_model_config_id = config.id
    conversation = make_conversation(
        conversation_id=str(uuid.uuid4()),
        app_id=app_record.id,
        mode=AppMode.CHAT,
        name=f"{name}-conv",
        from_source=ConversationFromSource.CONSOLE,
    )
    session.add_all([app_record, config, conversation])
    session.commit()
    return app_record, conversation


def test_convert_to_agent_apps_converts_matching_apps_and_conversations(
    monkeypatch: pytest.MonkeyPatch,
    sqlite_session: Session,
) -> None:
    tenant_id = str(uuid.uuid4())
    fc_app, fc_conv = _seed_legacy_chat_app(
        sqlite_session,
        tenant_id=tenant_id,
        name="FunctionCall Agent",
        agent_mode='{"enabled": true, "strategy": "function_call"}',
    )
    react_app, react_conv = _seed_legacy_chat_app(
        sqlite_session,
        tenant_id=tenant_id,
        name="ReAct Agent",
        agent_mode='{"max_iteration": 5, "strategy": "react"}',
    )
    plain_app, plain_conv = _seed_legacy_chat_app(
        sqlite_session,
        tenant_id=tenant_id,
        name="Plain Chat",
        agent_mode=None,
    )
    _bind_command_to_sqlite(monkeypatch, sqlite_session)

    _run_convert_to_agent_apps()

    sqlite_session.expire_all()
    assert sqlite_session.get_one(App, fc_app.id).mode == AppMode.AGENT_CHAT
    assert sqlite_session.get_one(Conversation, fc_conv.id).mode == AppMode.AGENT_CHAT
    assert sqlite_session.get_one(App, react_app.id).mode == AppMode.AGENT_CHAT
    assert sqlite_session.get_one(Conversation, react_conv.id).mode == AppMode.AGENT_CHAT
    assert sqlite_session.get_one(App, plain_app.id).mode == AppMode.CHAT
    assert sqlite_session.get_one(Conversation, plain_conv.id).mode == AppMode.CHAT


def test_convert_to_agent_apps_rolls_back_atomically_on_conversation_update_failure(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    sqlite_engine: Engine,
    sqlite_session: Session,
) -> None:
    tenant_id = str(uuid.uuid4())
    # convert_to_agent_apps orders by created_at DESC, so assign the failing app
    # a strictly newer timestamp to guarantee it is processed before the healthy app.
    healthy_app, healthy_conv = _seed_legacy_chat_app(
        sqlite_session,
        tenant_id=tenant_id,
        name="Healthy Agent",
        agent_mode='{"enabled": true, "strategy": "react"}',
        created_at=datetime(2025, 1, 1, 0, 0, 0),
    )
    failing_app, failing_conv = _seed_legacy_chat_app(
        sqlite_session,
        tenant_id=tenant_id,
        name="Failing Agent",
        agent_mode='{"enabled": true, "strategy": "function_call"}',
        created_at=datetime(2025, 1, 2, 0, 0, 0),
    )
    _bind_command_to_sqlite(monkeypatch, sqlite_session)

    with sqlite_engine.begin() as conn:
        conn.execute(
            text(
                f"""
                CREATE TRIGGER fail_conv_update
                BEFORE UPDATE ON conversations
                WHEN NEW.app_id = '{failing_app.id}'
                BEGIN
                    SELECT RAISE(ABORT, 'simulated conversation update failure');
                END;
                """
            )
        )

    try:
        _run_convert_to_agent_apps()
    finally:
        with sqlite_engine.begin() as conn:
            conn.execute(text("DROP TRIGGER IF EXISTS fail_conv_update"))

    output = capsys.readouterr().out
    assert output.index(f"Converting app: {failing_app.id}") < output.index(f"Converting app: {healthy_app.id}")

    sqlite_session.expire_all()
    # Failing app must roll back both App.mode and Conversation.mode atomically.
    assert sqlite_session.get_one(App, failing_app.id).mode == AppMode.CHAT
    assert sqlite_session.get_one(Conversation, failing_conv.id).mode == AppMode.CHAT
    # Subsequent apps must still convert cleanly in their own sessions.
    assert sqlite_session.get_one(App, healthy_app.id).mode == AppMode.AGENT_CHAT
    assert sqlite_session.get_one(Conversation, healthy_conv.id).mode == AppMode.AGENT_CHAT


"""SQLite-backed tests for the reset-encrypt-key-pair CLI command (#35396).

The command must purge every table that stores ciphertext encrypted with the
tenant's asymmetric key, otherwise stale rows cause downstream API failures
such as `/console/api/workspaces/current/tool-providers` returning 500.
Tests bind the command-owned transaction to the fixture engine and assert the
committed state rather than inspecting fabricated ``Session.execute`` calls.
"""


def _invoke_reset() -> int:
    callback = commands.reset_encrypt_key_pair.callback
    assert callback is not None
    try:
        callback()
    except SystemExit as e:
        return int(e.code or 0)
    return 0


TENANT_ID = "11111111-1111-1111-1111-111111111111"
OTHER_TENANT_ID = "11111111-1111-1111-1111-111111111112"
USER_ID = "22222222-2222-2222-2222-222222222222"


def _tenant(tenant_id: str, *, name: str = "Test tenant") -> _reset_encrypt_key_pair_Tenant:
    return make_tenant(tenant_id=tenant_id, name=name, encrypt_public_key="old-key")


def _encrypted_rows(tenant_id: str, *, suffix: str = "1") -> tuple[object, ...]:
    """Build one persisted credential-bearing row for every purge target."""
    return (
        Provider(tenant_id=tenant_id, provider_name=f"provider-{suffix}"),
        ProviderModel(
            tenant_id=tenant_id,
            provider_name=f"provider-{suffix}",
            model_name=f"model-{suffix}",
            model_type=ModelType.LLM,
        ),
        BuiltinToolProvider(
            name=f"builtin-credential-{suffix}",
            tenant_id=tenant_id,
            user_id=USER_ID,
            provider=f"builtin-{suffix}",
            encrypted_credentials="ciphertext",
        ),
        ApiToolProvider(
            name=f"api-{suffix}",
            icon="icon",
            schema="{}",
            schema_type_str=ApiProviderSchemaType.OPENAPI,
            user_id=USER_ID,
            tenant_id=tenant_id,
            description="description",
            tools_str="[]",
            credentials_str="{}",
        ),
        MCPToolProvider(
            name=f"mcp-{suffix}",
            server_identifier=f"server-{suffix}",
            server_url="ciphertext",
            server_url_hash=f"hash-{suffix}",
            icon=None,
            tenant_id=tenant_id,
            user_id=USER_ID,
            encrypted_credentials="ciphertext",
        ),
    )


def _bind_command_to_sqlite(monkeypatch: pytest.MonkeyPatch, session: Session) -> None:
    monkeypatch.setattr(system_commands, "db", SimpleNamespace(engine=session.get_bind()))
    monkeypatch.setattr(
        session_factory_mod,
        "_session_maker",
        sessionmaker(bind=session.get_bind(), expire_on_commit=False),
    )


# spec: tenant-key-management/cloud-deployment-refuses-key-reset
def test_reset_aborts_when_not_self_hosted(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    exit_code = _invoke_reset()
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "only for SELF_HOSTED" in captured.out


@pytest.mark.parametrize(
    "sqlite_session",
    [(_reset_encrypt_key_pair_Tenant, Provider, ProviderModel, BuiltinToolProvider, ApiToolProvider, MCPToolProvider)],
    indirect=True,
)
def test_reset_purges_provider_and_tool_tables_for_each_tenant(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], sqlite_session: Session
) -> None:
    """The command must purge LLM provider rows AND every tool provider table
    that stores ciphertext encrypted under the tenant key (#35396)."""
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    monkeypatch.setattr(system_commands, "generate_key_pair", lambda tenant_id: f"new-key-{tenant_id}")
    _bind_command_to_sqlite(monkeypatch, sqlite_session)

    tenant = _tenant(TENANT_ID)
    other_tenant = _tenant(OTHER_TENANT_ID, name="Other tenant")
    system_provider = Provider(
        tenant_id=TENANT_ID,
        provider_name="system-provider",
        provider_type=ProviderType.SYSTEM,
    )
    sqlite_session.add_all((tenant, other_tenant, system_provider, *_encrypted_rows(TENANT_ID)))
    sqlite_session.commit()

    exit_code = _invoke_reset()

    captured = capsys.readouterr()
    assert exit_code == 0
    assert TENANT_ID in captured.out

    sqlite_session.expire_all()
    tenant_after = sqlite_session.get(_reset_encrypt_key_pair_Tenant, TENANT_ID)
    other_tenant_after = sqlite_session.get(_reset_encrypt_key_pair_Tenant, OTHER_TENANT_ID)
    assert tenant_after is not None
    assert other_tenant_after is not None
    assert tenant_after.encrypt_public_key == f"new-key-{TENANT_ID}"
    assert other_tenant_after.encrypt_public_key == f"new-key-{OTHER_TENANT_ID}"
    assert sqlite_session.scalars(select(Provider).where(Provider.provider_type == ProviderType.CUSTOM)).all() == []
    assert sqlite_session.scalars(select(ProviderModel)).all() == []
    assert sqlite_session.scalars(select(BuiltinToolProvider)).all() == []
    assert sqlite_session.scalars(select(ApiToolProvider)).all() == []
    assert sqlite_session.scalars(select(MCPToolProvider)).all() == []
    assert (
        sqlite_session.scalar(select(Provider).where(Provider.provider_type == ProviderType.SYSTEM)) is system_provider
    )


@pytest.mark.parametrize(
    "sqlite_session",
    [(_reset_encrypt_key_pair_Tenant, Provider, ProviderModel, BuiltinToolProvider, ApiToolProvider, MCPToolProvider)],
    indirect=True,
)
def test_reset_iterates_all_tenants(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
    """Multi-tenant deployments must purge every tenant, not just the first."""
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.COMMUNITY)
    monkeypatch.setattr(system_commands, "generate_key_pair", lambda tenant_id: f"new-key-{tenant_id}")

    _bind_command_to_sqlite(monkeypatch, sqlite_session)
    tenant_ids = [f"11111111-1111-1111-1111-{index:012d}" for index in range(3)]
    tenants = [_tenant(tenant_id, name=f"Tenant {index}") for index, tenant_id in enumerate(tenant_ids)]
    for index, tenant in enumerate(tenants):
        sqlite_session.add(tenant)
        sqlite_session.add_all(_encrypted_rows(tenant.id, suffix=str(index)))
    sqlite_session.commit()

    assert _invoke_reset() == 0

    sqlite_session.expire_all()
    persisted_tenants = sqlite_session.scalars(
        select(_reset_encrypt_key_pair_Tenant).order_by(_reset_encrypt_key_pair_Tenant.id)
    ).all()
    assert [tenant.encrypt_public_key for tenant in persisted_tenants] == [
        f"new-key-{tenant_id}" for tenant_id in tenant_ids
    ]
    for model in (Provider, ProviderModel, BuiltinToolProvider, ApiToolProvider, MCPToolProvider):
        assert sqlite_session.scalars(select(model)).all() == []


HEARTBEAT_WAIT_TIMEOUT_SECONDS = 5.0


def _install_fake_flask_migrate(monkeypatch: pytest.MonkeyPatch, upgrade_impl: Callable[[], None]) -> None:
    module = types.ModuleType("flask_migrate")
    # ModuleType does not declare `upgrade`; write it through the namespace mapping.
    module.__dict__["upgrade"] = upgrade_impl
    monkeypatch.setitem(sys.modules, "flask_migrate", module)


def _redis_client_mock() -> MagicMock:
    client = system_commands.redis_client
    assert isinstance(client, MagicMock)
    return client


def _invoke_upgrade_db() -> int:
    callback = commands.upgrade_db.callback
    assert callback is not None
    try:
        callback()
    except SystemExit as e:
        return int(e.code or 0)
    return 0


def test_builder_origin_cutover_requires_explicit_confirmation() -> None:
    """Reject accidental use without entering the database migration lock."""
    result = CliRunner().invoke(commands.finalize_builder_origin_backfill)
    assert result.exit_code == 2
    assert "--confirm-before-cutover" in result.output
    _redis_client_mock().lock.assert_not_called()


def test_upgrade_db_skips_when_lock_not_acquired(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(system_commands, "DB_UPGRADE_LOCK_TTL_SECONDS", 1234)

    lock = MagicMock()
    lock.acquire.return_value = False
    _redis_client_mock().lock.return_value = lock

    exit_code = _invoke_upgrade_db()
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "Database migration skipped" in captured.out

    _redis_client_mock().lock.assert_called_once_with(name="db_upgrade_lock", timeout=1234, thread_local=False)
    lock.acquire.assert_called_once_with(blocking=False)
    lock.release.assert_not_called()


def test_upgrade_db_failure_not_masked_by_lock_release(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(system_commands, "DB_UPGRADE_LOCK_TTL_SECONDS", 321)

    lock = MagicMock()
    lock.acquire.return_value = True
    lock.release.side_effect = LockNotOwnedError("simulated")
    _redis_client_mock().lock.return_value = lock

    def _upgrade() -> None:
        raise RuntimeError("boom")

    _install_fake_flask_migrate(monkeypatch, _upgrade)

    exit_code = _invoke_upgrade_db()
    captured = capsys.readouterr()

    assert exit_code == 1
    assert "Database migration failed: boom" in captured.out

    _redis_client_mock().lock.assert_called_once_with(name="db_upgrade_lock", timeout=321, thread_local=False)
    lock.acquire.assert_called_once_with(blocking=False)
    lock.release.assert_called_once()


def test_upgrade_db_success_ignores_lock_not_owned_on_release(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(system_commands, "DB_UPGRADE_LOCK_TTL_SECONDS", 999)

    lock = MagicMock()
    lock.acquire.return_value = True
    lock.release.side_effect = LockNotOwnedError("simulated")
    _redis_client_mock().lock.return_value = lock

    _install_fake_flask_migrate(monkeypatch, lambda: None)

    exit_code = _invoke_upgrade_db()
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "Database migration successful!" in captured.out

    _redis_client_mock().lock.assert_called_once_with(name="db_upgrade_lock", timeout=999, thread_local=False)
    lock.acquire.assert_called_once_with(blocking=False)
    lock.release.assert_called_once()


def test_upgrade_db_renews_lock_during_migration(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """
    Ensure the lock is renewed while migrations are running, so the base TTL can stay short.
    """

    # Use a small TTL so the heartbeat interval triggers quickly.
    monkeypatch.setattr(system_commands, "DB_UPGRADE_LOCK_TTL_SECONDS", 0.3)

    lock = MagicMock()
    lock.acquire.return_value = True
    _redis_client_mock().lock.return_value = lock

    renewed = threading.Event()

    def _reacquire() -> bool:
        renewed.set()
        return True

    lock.reacquire.side_effect = _reacquire

    def _upgrade() -> None:
        assert renewed.wait(HEARTBEAT_WAIT_TIMEOUT_SECONDS)

    _install_fake_flask_migrate(monkeypatch, _upgrade)

    exit_code = _invoke_upgrade_db()
    _ = capsys.readouterr()

    assert exit_code == 0
    assert lock.reacquire.call_count >= 1


def test_upgrade_db_ignores_reacquire_errors(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Use a small TTL so heartbeat runs during the upgrade call.
    monkeypatch.setattr(system_commands, "DB_UPGRADE_LOCK_TTL_SECONDS", 0.3)

    lock = MagicMock()
    lock.acquire.return_value = True
    _redis_client_mock().lock.return_value = lock

    attempted = threading.Event()

    def _reacquire() -> None:
        attempted.set()
        raise RedisError("simulated")

    lock.reacquire.side_effect = _reacquire

    def _upgrade() -> None:
        assert attempted.wait(HEARTBEAT_WAIT_TIMEOUT_SECONDS)

    _install_fake_flask_migrate(monkeypatch, _upgrade)

    exit_code = _invoke_upgrade_db()
    _ = capsys.readouterr()

    assert exit_code == 0
    assert lock.reacquire.call_count >= 1
