"""Regression tests for the plugin OAuth setup CLI transaction boundary."""

import json

import click
import pytest
from click.testing import CliRunner
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from commands.plugin import (
    setup_datasource_oauth_client,
    setup_system_tool_oauth_client,
    setup_system_trigger_oauth_client,
)
from core.tools.utils.system_encryption import decrypt_system_params, encrypt_system_params
from models.oauth import DatasourceOauthParamConfig
from models.tools import ToolOAuthSystemClient
from models.trigger import TriggerOAuthSystemClient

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


def test_system_tool_oauth_setup_uses_shared_session_factory(
    sqlite_session_factory: sessionmaker[Session],
    sqlite_engine: Engine,
) -> None:
    runner = CliRunner()
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)

    first = runner.invoke(
        setup_system_tool_oauth_client,
        ["--provider", _PROVIDER_ID, "--client-params", json.dumps({"client_id": "first"})],
    )
    assert first.exit_code == 0, first.exception
    assert pool.checkedout() == 0
    with sqlite_session_factory() as session:
        created = session.scalars(
            select(ToolOAuthSystemClient).where(
                ToolOAuthSystemClient.plugin_id == _PLUGIN_ID, ToolOAuthSystemClient.provider == _PROVIDER
            )
        ).one()
        created_id = created.id
        assert decrypt_system_params(created.encrypted_oauth_params) == {"client_id": "first"}
        assert f"OAuth Client parameters saved. id: {created_id}" in first.output

    second = runner.invoke(
        setup_system_tool_oauth_client,
        ["--provider", _PROVIDER_ID, "--client-params", json.dumps({"client_id": "second"})],
    )
    assert second.exit_code == 0, second.exception
    assert pool.checkedout() == 0
    with sqlite_session_factory() as session:
        rows = list(session.scalars(select(ToolOAuthSystemClient)))
        assert len(rows) == 1
        assert rows[0].id == created_id
        assert decrypt_system_params(rows[0].encrypted_oauth_params) == {"client_id": "second"}
        assert f"OAuth Client parameters saved. id: {created_id}" in second.output
