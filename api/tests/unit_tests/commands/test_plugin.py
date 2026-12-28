"""Regression tests for plugin CLI transaction boundaries."""

import json

import click
import httpx
import pytest
from click.testing import CliRunner
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from commands.plugin import (
    _run_backfill_plugin_auto_upgrade,
    backfill_plugin_auto_upgrade,
    setup_datasource_oauth_client,
    setup_system_trigger_oauth_client,
)
from core.plugin.impl.plugin import PluginInstaller
from core.tools.utils.system_encryption import decrypt_system_params, encrypt_system_params
from models.account import (
    TenantPluginAutoUpgradeCategory,
    TenantPluginAutoUpgradeMode,
    TenantPluginAutoUpgradeStrategy,
    TenantPluginAutoUpgradeStrategySetting,
)
from models.oauth import DatasourceOauthParamConfig
from models.trigger import TriggerOAuthSystemClient
from tests.helpers.unit.plugin_auto_upgrade_fixtures import (
    build_daemon_plugin_payload,
    track_active_transactions,
)

type OAuthConfig = TriggerOAuthSystemClient | DatasourceOauthParamConfig

_COMMANDS = [
    pytest.param(setup_system_trigger_oauth_client, TriggerOAuthSystemClient, id="trigger"),
    pytest.param(setup_datasource_oauth_client, DatasourceOauthParamConfig, id="datasource"),
]
_PLUGIN_ID = "example/sample"
_PROVIDER = "oauth"
_PROVIDER_ID = f"{_PLUGIN_ID}/{_PROVIDER}"


def _config(model: type[OAuthConfig], plugin_id: str, provider: str, client_id: str) -> OAuthConfig:
    params = {"client_id": client_id}
    if model is TriggerOAuthSystemClient:
        return TriggerOAuthSystemClient(
            plugin_id=plugin_id, provider=provider, encrypted_oauth_params=encrypt_system_params(params)
        )
    return DatasourceOauthParamConfig(plugin_id=plugin_id, provider=provider, system_credentials=params)


def _client_id(config: OAuthConfig) -> str:
    if isinstance(config, TriggerOAuthSystemClient):
        return str(decrypt_system_params(config.encrypted_oauth_params)["client_id"])
    return str(config.system_credentials["client_id"])


@pytest.mark.parametrize(("command", "model"), _COMMANDS)
def test_oauth_setup_creates_and_replaces_only_the_requested_config(
    command: click.Command,
    model: type[OAuthConfig],
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    """Real command execution commits one matching configuration and releases its session."""
    other_plugin = _config(model, "example/other", _PROVIDER, "other-plugin")
    other_provider = _config(model, _PLUGIN_ID, "other", "other-provider")
    with sqlite_session_factory.begin() as session:
        session.add_all([other_plugin, other_provider])

    runner = CliRunner()
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    first = runner.invoke(command, ["--provider", _PROVIDER_ID, "--client-params", json.dumps({"client_id": "first"})])
    assert first.exit_code == 0, first.exception
    assert "Deleted " not in first.output
    assert pool.checkedout() == 0
    with sqlite_session_factory() as session:
        created = session.scalars(select(model).where(model.plugin_id == _PLUGIN_ID, model.provider == _PROVIDER)).one()
        created_id = created.id
        assert _client_id(created) == "first"
        assert f"id: {created_id}" in first.output

    second = runner.invoke(
        command, ["--provider", _PROVIDER_ID, "--client-params", json.dumps({"client_id": "second"})]
    )
    assert second.exit_code == 0, second.exception
    assert "Deleted 1 existing oauth client params." in second.output
    assert pool.checkedout() == 0
    with sqlite_session_factory() as session:
        rows = {(row.plugin_id, row.provider): row for row in session.scalars(select(model))}
        assert len(rows) == 3
        replacement = rows[_PLUGIN_ID, _PROVIDER]
        assert replacement.id != created_id
        assert _client_id(replacement) == "second"
        assert f"id: {replacement.id}" in second.output
        assert rows[other_plugin.plugin_id, other_plugin.provider].id == other_plugin.id
        assert _client_id(rows[other_plugin.plugin_id, other_plugin.provider]) == "other-plugin"
        assert rows[other_provider.plugin_id, other_provider.provider].id == other_provider.id
        assert _client_id(rows[other_provider.plugin_id, other_provider.provider]) == "other-provider"


@pytest.mark.parametrize(("command", "model"), _COMMANDS)
def test_oauth_setup_rolls_back_replacement_when_insert_fails(
    command: click.Command,
    model: type[OAuthConfig],
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    """A database failure after the delete leaves the previous configuration intact."""
    existing = _config(model, _PLUGIN_ID, _PROVIDER, "original")
    with sqlite_session_factory.begin() as session:
        session.add(existing)

    with sqlite_engine.begin() as connection:
        connection.exec_driver_sql(
            f"CREATE TRIGGER reject_oauth_insert BEFORE INSERT ON {model.__tablename__} "
            "BEGIN SELECT RAISE(ABORT, 'replacement rejected'); END"
        )

    result = CliRunner().invoke(
        command, ["--provider", _PROVIDER_ID, "--client-params", json.dumps({"client_id": "replacement"})]
    )
    assert result.exit_code != 0
    assert isinstance(result.exception, IntegrityError)
    assert "replacement rejected" in str(result.exception)
    assert "setup successfully" not in result.output
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.checkedout() == 0
    with sqlite_session_factory() as session:
        remaining = session.scalars(select(model)).one()
        assert remaining.id == existing.id
        assert _client_id(remaining) == "original"


@pytest.mark.parametrize(("command", "model"), _COMMANDS)
def test_oauth_setup_invalid_json_keeps_existing_config(
    command: click.Command,
    model: type[OAuthConfig],
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    """Validation failure retains the stored configuration."""
    existing = _config(model, _PLUGIN_ID, _PROVIDER, "original")
    with sqlite_session_factory.begin() as session:
        session.add(existing)

    result = CliRunner().invoke(command, ["--provider", _PROVIDER_ID, "--client-params", "not-json"])
    assert result.exit_code == 0, result.exception
    assert "Error parsing client params:" in result.output
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    assert pool.checkedout() == 0
    with sqlite_session_factory() as session:
        remaining = session.scalars(select(model)).one()
        assert remaining.id == existing.id
        assert _client_id(remaining) == "original"


_BACKFILL_TENANT_1 = "00000000-0000-0000-0000-000000000001"
_BACKFILL_TENANT_2 = "00000000-0000-0000-0000-000000000002"
_BACKFILL_TENANT_3 = "00000000-0000-0000-0000-000000000003"
_BACKFILL_TENANT_4 = "00000000-0000-0000-0000-000000000004"


def _legacy_strategy(
    tenant_id: str,
    *,
    strategy_setting: TenantPluginAutoUpgradeStrategySetting = TenantPluginAutoUpgradeStrategySetting.FIX_ONLY,
    exclude_plugins: list[str] | None = None,
    include_plugins: list[str] | None = None,
) -> TenantPluginAutoUpgradeStrategy:
    return TenantPluginAutoUpgradeStrategy(
        tenant_id=tenant_id,
        category=TenantPluginAutoUpgradeCategory.TOOL,
        strategy_setting=strategy_setting,
        upgrade_mode=TenantPluginAutoUpgradeMode.EXCLUDE,
        exclude_plugins=exclude_plugins if exclude_plugins is not None else [],
        include_plugins=include_plugins if include_plugins is not None else [],
        upgrade_time_of_day=0,
    )


def _seed_complete_tenant(session: Session, tenant_id: str) -> None:
    session.add_all(
        [
            TenantPluginAutoUpgradeStrategy(
                tenant_id=tenant_id,
                category=category,
                strategy_setting=TenantPluginAutoUpgradeStrategySetting.FIX_ONLY,
                upgrade_mode=TenantPluginAutoUpgradeMode.EXCLUDE,
                exclude_plugins=[],
                include_plugins=[],
                upgrade_time_of_day=0,
            )
            for category in TenantPluginAutoUpgradeCategory
        ]
    )


def test_backfill_plugin_auto_upgrade_dry_run_and_limit_release_connections(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _legacy_strategy(_BACKFILL_TENANT_1),
                _legacy_strategy(_BACKFILL_TENANT_2),
                _legacy_strategy(_BACKFILL_TENANT_3),
            ]
        )
        _seed_complete_tenant(session, _BACKFILL_TENANT_4)

    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    runner = CliRunner()

    full = runner.invoke(backfill_plugin_auto_upgrade, ["--dry-run"])
    assert full.exit_code == 0, full.exception
    assert "Found 3 candidate tenants." in full.output
    assert "Dry run completed." in full.output
    assert pool.checkedout() == 0

    limited = runner.invoke(backfill_plugin_auto_upgrade, ["--dry-run", "--limit", "2"])
    assert limited.exit_code == 0, limited.exception
    assert "Found 2 candidate tenants." in limited.output
    assert pool.checkedout() == 0

    with sqlite_session_factory() as session:
        rows = session.scalars(select(TenantPluginAutoUpgradeStrategy)).all()
        assert len(rows) == 9


def test_backfill_plugin_auto_upgrade_backfills_candidates_and_supports_limit_and_tenant_id(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _legacy_strategy(_BACKFILL_TENANT_1),
                _legacy_strategy(
                    _BACKFILL_TENANT_2,
                    strategy_setting=TenantPluginAutoUpgradeStrategySetting.LATEST,
                ),
            ]
        )
        _seed_complete_tenant(session, _BACKFILL_TENANT_3)

    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    runner = CliRunner()

    first = runner.invoke(backfill_plugin_auto_upgrade, ["--limit", "1"])
    assert first.exit_code == 0, first.exception
    assert "Found 1 candidate tenants." in first.output
    assert "backfilled=1, created_rows=5, normalized=0, skipped=0, failed=0" in first.output
    assert pool.checkedout() == 0

    with sqlite_session_factory() as session:
        t1_rows = {
            row.category: row.strategy_setting
            for row in session.scalars(
                select(TenantPluginAutoUpgradeStrategy).where(
                    TenantPluginAutoUpgradeStrategy.tenant_id == _BACKFILL_TENANT_1
                )
            )
        }
        assert set(t1_rows) == set(TenantPluginAutoUpgradeCategory)
        assert t1_rows[TenantPluginAutoUpgradeCategory.MODEL] == TenantPluginAutoUpgradeStrategySetting.LATEST
        assert all(
            setting == TenantPluginAutoUpgradeStrategySetting.FIX_ONLY
            for category, setting in t1_rows.items()
            if category != TenantPluginAutoUpgradeCategory.MODEL
        )
        t2_rows = session.scalars(
            select(TenantPluginAutoUpgradeStrategy).where(
                TenantPluginAutoUpgradeStrategy.tenant_id == _BACKFILL_TENANT_2
            )
        ).all()
        assert len(t2_rows) == 1

    second = runner.invoke(backfill_plugin_auto_upgrade, ["--tenant-id", _BACKFILL_TENANT_2])
    assert second.exit_code == 0, second.exception
    assert "Found 1 candidate tenants." in second.output
    assert "backfilled=1, created_rows=5, normalized=0, skipped=0, failed=0" in second.output
    assert pool.checkedout() == 0

    with sqlite_session_factory() as session:
        t2_rows = {
            row.category: row.strategy_setting
            for row in session.scalars(
                select(TenantPluginAutoUpgradeStrategy).where(
                    TenantPluginAutoUpgradeStrategy.tenant_id == _BACKFILL_TENANT_2
                )
            )
        }
        assert set(t2_rows) == set(TenantPluginAutoUpgradeCategory)
        assert all(setting == TenantPluginAutoUpgradeStrategySetting.LATEST for setting in t2_rows.values())
        t3_rows = session.scalars(
            select(TenantPluginAutoUpgradeStrategy).where(
                TenantPluginAutoUpgradeStrategy.tenant_id == _BACKFILL_TENANT_3
            )
        ).all()
        assert len(t3_rows) == len(TenantPluginAutoUpgradeCategory)


def test_backfill_plugin_auto_upgrade_paginates_across_pages_under_mutation(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _legacy_strategy(_BACKFILL_TENANT_1),
                _legacy_strategy(_BACKFILL_TENANT_2),
                _legacy_strategy(_BACKFILL_TENANT_3),
            ]
        )

    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)

    # Pass page_size=1 directly to force multiple keyset pages as processed tenants leave HAVING.
    _run_backfill_plugin_auto_upgrade(
        tenant_id=(),
        limit=None,
        batch_size=500,
        dry_run=False,
        session_maker=sqlite_session_factory,
        page_size=1,
    )
    output = capsys.readouterr().out
    assert "Found 3 candidate tenants." in output
    assert "backfilled=3, created_rows=15, normalized=0, skipped=0, failed=0" in output
    assert pool.checkedout() == 0

    with sqlite_session_factory() as session:
        for tid in (_BACKFILL_TENANT_1, _BACKFILL_TENANT_2, _BACKFILL_TENANT_3):
            categories = set(
                session.scalars(
                    select(TenantPluginAutoUpgradeStrategy.category).where(
                        TenantPluginAutoUpgradeStrategy.tenant_id == tid
                    )
                )
            )
            assert categories == set(TenantPluginAutoUpgradeCategory)


def test_backfill_plugin_auto_upgrade_releases_connection_before_daemon_call(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
    capsys: pytest.CaptureFixture[str],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(
            _legacy_strategy(
                _BACKFILL_TENANT_1,
                exclude_plugins=["tool-plugin", "model-plugin", "unknown-plugin"],
                include_plugins=["model-plugin", "tool-plugin"],
            )
        )

    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    daemon_requests: list[str] = []

    with track_active_transactions(sqlite_engine) as active_transactions:

        def handler(request: httpx.Request) -> httpx.Response:
            assert pool.checkedout() == 0
            assert active_transactions() == 0
            daemon_requests.append(request.url.path)
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "message": "",
                    "data": {
                        "list": [
                            build_daemon_plugin_payload(
                                "tool-plugin",
                                tenant_id=_BACKFILL_TENANT_1,
                                category=TenantPluginAutoUpgradeCategory.TOOL,
                            ),
                            build_daemon_plugin_payload(
                                "model-plugin",
                                tenant_id=_BACKFILL_TENANT_1,
                                category=TenantPluginAutoUpgradeCategory.MODEL,
                            ),
                        ],
                        "total": 2,
                    },
                },
            )

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            _run_backfill_plugin_auto_upgrade(
                tenant_id=(),
                limit=None,
                batch_size=500,
                dry_run=False,
                session_maker=sqlite_session_factory,
                plugin_installer=PluginInstaller(httpx_client=client),
            )
        assert active_transactions() == 0

    output = capsys.readouterr().out
    assert daemon_requests == [f"/plugin/{_BACKFILL_TENANT_1}/management/list"]
    assert "Found 1 candidate tenants." in output
    assert "backfilled=1, created_rows=5, normalized=1, skipped=0, failed=0" in output
    assert pool.checkedout() == 0

    with sqlite_session_factory() as session:
        rows = {
            row.category: row
            for row in session.scalars(
                select(TenantPluginAutoUpgradeStrategy).where(
                    TenantPluginAutoUpgradeStrategy.tenant_id == _BACKFILL_TENANT_1
                )
            )
        }
        assert set(rows) == set(TenantPluginAutoUpgradeCategory)
        assert rows[TenantPluginAutoUpgradeCategory.TOOL].exclude_plugins == ["tool-plugin"]
        assert rows[TenantPluginAutoUpgradeCategory.TOOL].include_plugins == ["tool-plugin"]
        assert rows[TenantPluginAutoUpgradeCategory.MODEL].exclude_plugins == ["model-plugin"]
        assert rows[TenantPluginAutoUpgradeCategory.MODEL].include_plugins == ["model-plugin"]
        for category, row in rows.items():
            if category not in {TenantPluginAutoUpgradeCategory.TOOL, TenantPluginAutoUpgradeCategory.MODEL}:
                assert row.exclude_plugins == []
                assert row.include_plugins == []


def test_backfill_plugin_auto_upgrade_isolates_tenant_failure_and_continues(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                _legacy_strategy(_BACKFILL_TENANT_1),
                _legacy_strategy(_BACKFILL_TENANT_2),
            ]
        )

    with sqlite_engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TRIGGER reject_backfill_insert BEFORE INSERT ON tenant_plugin_auto_upgrade_strategies "
            f"WHEN NEW.tenant_id = '{_BACKFILL_TENANT_1}' "
            "BEGIN SELECT RAISE(ABORT, 'backfill rejected'); END"
        )

    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    result = CliRunner().invoke(backfill_plugin_auto_upgrade)
    assert result.exit_code == 0, result.exception
    assert f"Failed tenant {_BACKFILL_TENANT_1}:" in result.output
    assert "backfilled=1, created_rows=5, normalized=0, skipped=0, failed=1" in result.output
    assert pool.checkedout() == 0

    with sqlite_session_factory() as session:
        failed_rows = session.scalars(
            select(TenantPluginAutoUpgradeStrategy).where(
                TenantPluginAutoUpgradeStrategy.tenant_id == _BACKFILL_TENANT_1
            )
        ).all()
        assert len(failed_rows) == 1
        assert failed_rows[0].category == TenantPluginAutoUpgradeCategory.TOOL

        succeeded_categories = set(
            session.scalars(
                select(TenantPluginAutoUpgradeStrategy.category).where(
                    TenantPluginAutoUpgradeStrategy.tenant_id == _BACKFILL_TENANT_2
                )
            )
        )
        assert succeeded_categories == set(TenantPluginAutoUpgradeCategory)
