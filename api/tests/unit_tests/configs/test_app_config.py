from collections.abc import Callable
from pathlib import Path
from typing import cast, override

import pytest
from flask import Flask
from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource
from sqlalchemy.dialects.mysql.pymysql import MySQLDialect_pymysql
from sqlalchemy.engine import make_url
from yarl import URL

from configs.app_config import DifyConfig
from configs.feature import EvaluationConfig, OpsTraceConfig
from enums import DeploymentEdition


def test_ops_trace_export_attempts_must_be_positive() -> None:
    with pytest.raises(ValidationError, match="OPS_TRACE_EXPORT_MAX_ATTEMPTS"):
        OpsTraceConfig(OPS_TRACE_EXPORT_MAX_ATTEMPTS=0)


@pytest.mark.parametrize("queue", ["", " ", "ops_trace,ops_trace_v2", "ops trace", "ops_trace\n"])
def test_ops_trace_queue_requires_one_shell_safe_queue_name(queue: str) -> None:
    with pytest.raises(ValidationError, match="OPS_TRACE_QUEUE"):
        OpsTraceConfig(OPS_TRACE_QUEUE=queue)


def test_evaluation_config_rejects_heartbeat_interval_not_shorter_than_lease() -> None:
    with pytest.raises(ValidationError, match="heartbeat interval must be shorter than the lease timeout"):
        EvaluationConfig(
            EVALUATION_RUN_HEARTBEAT_INTERVAL=60,
            EVALUATION_RUN_LEASE_TIMEOUT=60,
        )


def test_evaluation_config_accepts_heartbeat_interval_shorter_than_lease() -> None:
    config = EvaluationConfig(
        EVALUATION_RUN_HEARTBEAT_INTERVAL=30,
        EVALUATION_RUN_LEASE_TIMEOUT=180,
    )

    assert config.EVALUATION_RUN_MAX_RETRIES == 3
    assert config.EVALUATION_RUN_RETRY_DELAY == 30
    assert config.EVALUATION_APP_CONCURRENCY_WAIT_TIMEOUT == 300


class _IsolatedDifyConfig(DifyConfig):
    """Load explicit test values and packaging metadata without consulting process state."""

    @classmethod
    @override
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        production_sources = super().settings_customise_sources(
            settings_cls,
            init_settings,
            env_settings,
            dotenv_settings,
            file_secret_settings,
        )
        return init_settings, production_sources[-1]


def _make_config(**values: object) -> DifyConfig:
    values.setdefault("HUMAN_INPUT_IM_EVENT_TRANSPORT_MODE", "WEBHOOK")
    # Pydantic exposes a generated field-wise signature, while this helper intentionally forwards heterogeneous input.
    factory = cast(Callable[..., _IsolatedDifyConfig], _IsolatedDifyConfig)
    return factory(**values)


def test_dify_config_keeps_secret_key_empty_when_missing(tmp_path: Path) -> None:
    config = _make_config(OPENDAL_FS_ROOT=str(tmp_path))

    assert config.SECRET_KEY == ""
    assert not hasattr(config, "OPENDAL_FS_ROOT")
    assert not (tmp_path / ".dify_secret_key").exists()


def test_request_id_secret_stays_out_of_config_exports() -> None:
    config = _make_config(REQUEST_ID_TRUSTED_PROXY_SECRET="private-request-id-key")

    assert config.REQUEST_ID_TRUSTED_PROXY_SECRET == "private-request-id-key"
    assert "private-request-id-key" not in repr(config)
    assert "REQUEST_ID_TRUSTED_PROXY_SECRET" not in config.model_dump()
    assert "private-request-id-key" not in config.model_dump_json()


def test_dify_config_preserves_explicit_secret_key(tmp_path: Path) -> None:
    config = _make_config(SECRET_KEY="explicit", OPENDAL_FS_ROOT=str(tmp_path))

    assert config.SECRET_KEY == "explicit"
    assert not (tmp_path / ".dify_secret_key").exists()


def test_dify_config_ignores_removed_trace_dispatch_settings() -> None:
    removed = {
        "OPS_TRACE_UNIFIED_ENABLED": "true",
        "OPS_TRACE_RETRYABLE_DISPATCH_MAX_RETRIES": "780",
        "OPS_TRACE_RETRYABLE_DISPATCH_DELAY_SECONDS": "5",
        # Shorter than the old retry window, which used to fail startup.
        "OPS_TRACE_PARENT_CONTEXT_TTL_SECONDS": "19",
    }

    config = _make_config(**removed)

    assert not any(hasattr(config, name) for name in removed)
    assert config.OPS_TRACE_EXPORT_MAX_ATTEMPTS == 6


@pytest.mark.parametrize(
    ("edition", "allow_anonymous", "passport_enabled"),
    [("COMMUNITY", True, False), ("ENTERPRISE", False, False), ("CLOUD", False, True)],
)
def test_end_user_auth_defaults_and_explicit_overrides(
    edition: str, allow_anonymous: bool, passport_enabled: bool
) -> None:
    defaults = _make_config(DEPLOYMENT_EDITION=edition)
    assert defaults.END_USER_AUTH_ALLOW_ANONYMOUS is allow_anonymous
    assert defaults.WEBAPP_ACCOUNT_PASSPORT_ENABLED is passport_enabled

    overrides = _make_config(
        DEPLOYMENT_EDITION=edition,
        END_USER_AUTH_ALLOW_ANONYMOUS=not allow_anonymous,
        WEBAPP_ACCOUNT_PASSPORT_ENABLED=not passport_enabled,
    )
    assert overrides.END_USER_AUTH_ALLOW_ANONYMOUS is not allow_anonymous
    assert overrides.WEBAPP_ACCOUNT_PASSPORT_ENABLED is not passport_enabled


def test_new_user_default_plugin_ids_are_parsed() -> None:
    config = _make_config(
        NEW_USER_DEFAULT_PLUGIN_IDS="langgenius/openai, langgenius/gemini",
    )

    assert config.NEW_USER_DEFAULT_PLUGIN_ID_LIST == [
        "langgenius/openai",
        "langgenius/gemini",
    ]


def test_turnstile_config_is_parsed() -> None:
    config = _make_config(
        TURNSTILE_SECRET_KEY=" test-secret ",
        TURNSTILE_ALLOWED_HOSTNAMES="dify.dev, Login.Example.COM. ",
        TURNSTILE_EMAIL_CODE_VERIFY_REQUIRED="true",
    )

    assert isinstance(config.TURNSTILE_SECRET_KEY, SecretStr)
    assert config.TURNSTILE_SECRET_KEY.get_secret_value() == "test-secret"
    assert frozenset({"dify.dev", "login.example.com"}) == config.TURNSTILE_ALLOWED_HOSTNAME_SET
    assert config.TURNSTILE_EMAIL_CODE_VERIFY_REQUIRED is True


@pytest.mark.parametrize(
    ("raw_value", "expected"),
    [
        pytest.param(None, frozenset(), id="unset"),
        pytest.param("", frozenset(), id="empty"),
        pytest.param(" , , ", frozenset(), id="whitespace_only"),
        pytest.param(
            "en-US, zh-Hans , ja-JP, ",
            frozenset({"en-US", "zh-Hans", "ja-JP"}),
            id="allowlist",
        ),
    ],
)
def test_email_enabled_locales_is_parsed(raw_value: str | None, expected: frozenset[str]) -> None:
    values = {} if raw_value is None else {"EMAIL_ENABLED_LOCALES": raw_value}
    config = _make_config(**values)

    assert expected == config.EMAIL_ENABLED_LOCALE_SET


def test_plugin_remote_install_port_rejects_host_port_spec() -> None:
    """A 'host:port' compose publish spec must produce an actionable error, not an opaque int_parsing traceback."""
    with pytest.raises(ValueError, match="must be a bare port number"):
        _make_config(PLUGIN_REMOTE_INSTALL_PORT="127.0.0.1:5003")


def test_plugin_remote_install_port_accepts_bare_port() -> None:
    config = _make_config(PLUGIN_REMOTE_INSTALL_PORT="5003")

    assert config.PLUGIN_REMOTE_INSTALL_PORT == 5003


def test_new_user_default_models_are_parsed() -> None:
    config = _make_config(
        NEW_USER_DEFAULT_MODELS=(
            "llm:langgenius/openai/openai:gpt-4o-mini, "
            "text-embedding:langgenius/openai/openai:text-embedding-3-small, "
            "rerank:langgenius/ollama/ollama:reranker:latest"
        ),
    )

    assert config.NEW_USER_DEFAULT_MODEL_LIST == [
        ("llm", "langgenius/openai/openai", "gpt-4o-mini"),
        ("text-embedding", "langgenius/openai/openai", "text-embedding-3-small"),
        ("rerank", "langgenius/ollama/ollama", "reranker:latest"),
    ]


def test_new_user_default_models_reject_duplicate_model_types() -> None:
    config = _make_config(
        NEW_USER_DEFAULT_MODELS=(
            "llm:langgenius/openai/openai:gpt-4o-mini,llm:langgenius/anthropic/anthropic:claude-sonnet-4"
        ),
    )

    with pytest.raises(ValueError, match="duplicate model type: llm"):
        _ = config.NEW_USER_DEFAULT_MODEL_LIST


def test_internal_files_url_falls_back_to_server_console_api_url() -> None:
    config = _make_config(SERVER_CONSOLE_API_URL="http://api:5001")

    assert config.INTERNAL_FILES_URL == "http://api:5001"


def test_internal_files_url_prefers_explicit_value() -> None:
    config = _make_config(
        INTERNAL_FILES_URL="http://files-internal:5001",
        SERVER_CONSOLE_API_URL="http://api:5001",
    )

    assert config.INTERNAL_FILES_URL == "http://files-internal:5001"


def test_empty_files_url_overrides_console_api_url_for_relative_browser_uris() -> None:
    config = _make_config(FILES_URL="", CONSOLE_API_URL="http://api:5001")

    assert config.FILES_URL == ""


def test_flask_configs() -> None:
    flask_app = Flask("app")
    flask_app.config.from_mapping(
        _make_config(
            CONSOLE_API_URL="https://example.com",
            CONSOLE_WEB_URL="https://example.com",
            DB_TYPE="postgresql",
            DB_USERNAME="postgres",
            DB_PASSWORD="postgres",
            DB_HOST="localhost",
            DB_PORT="5432",
            DB_DATABASE="dify",
            WEB_API_CORS_ALLOW_ORIGINS="http://127.0.0.1:3000,*",
            CODE_EXECUTION_ENDPOINT="http://127.0.0.1:8194/",
        ).model_dump()
    )
    config = flask_app.config

    # configs read from pydantic-settings
    assert config["LOG_LEVEL"] == "INFO"
    assert config["COMMIT_SHA"] == ""
    assert config["DEPLOYMENT_EDITION"] is DeploymentEdition.COMMUNITY
    assert config["API_COMPRESSION_ENABLED"] is False
    assert config["SENTRY_TRACES_SAMPLE_RATE"] == 1.0

    # value from env file
    assert config["CONSOLE_API_URL"] == "https://example.com"
    # fallback to alias choices value as CONSOLE_API_URL
    assert config["FILES_URL"] == "https://example.com"

    assert config["SQLALCHEMY_DATABASE_URI"] == "postgresql://postgres:postgres@localhost:5432/dify"
    assert config["SQLALCHEMY_ENGINE_OPTIONS"] == {
        "connect_args": {
            "options": "-c timezone=UTC",
        },
        "max_overflow": 10,
        "pool_pre_ping": False,
        "pool_recycle": 3600,
        "pool_size": 30,
        "pool_use_lifo": False,
        "pool_timeout": 30,
        "pool_reset_on_return": "rollback",
    }

    assert config["CONSOLE_WEB_URL"] == "https://example.com"
    assert config["CONSOLE_CORS_ALLOW_ORIGINS"] == ["https://example.com"]
    assert config["WEB_API_CORS_ALLOW_ORIGINS"] == ["http://127.0.0.1:3000", "*"]

    assert str(config["CODE_EXECUTION_ENDPOINT"]) == "http://127.0.0.1:8194/"
    assert str(URL(str(config["CODE_EXECUTION_ENDPOINT"])) / "v1") == "http://127.0.0.1:8194/v1"


def test_db_extras_options_merging() -> None:
    """Test that DB_EXTRAS options are merged with the default timezone startup option."""
    config = _make_config(DB_EXTRAS="options=-c search_path=myschema")

    options = config.SQLALCHEMY_ENGINE_OPTIONS["connect_args"]["options"]
    assert "search_path=myschema" in options
    assert "timezone=UTC" in options


def test_db_session_timezone_override_can_disable_app_level_timezone_injection() -> None:
    config = _make_config(
        DB_EXTRAS="options=-c search_path=myschema",
        DB_SESSION_TIMEZONE_OVERRIDE="",
    )

    assert config.SQLALCHEMY_ENGINE_OPTIONS["connect_args"] == {
        "options": "-c search_path=myschema",
    }


def test_pubsub_redis_url_default() -> None:
    config = _make_config(
        REDIS_HOST="redis.example.com",
        REDIS_PORT="6380",
        REDIS_USERNAME="user",
        REDIS_PASSWORD="pass@word",
        REDIS_DB="2",
        REDIS_USE_SSL="true",
    )

    assert config.normalized_pubsub_redis_url == "rediss://user:pass%40word@redis.example.com:6380/2"
    assert config.PUBSUB_REDIS_CHANNEL_TYPE == "pubsub"


def test_pubsub_redis_url_override() -> None:
    config = _make_config(PUBSUB_REDIS_URL="redis://pubsub-host:6381/5")

    assert config.normalized_pubsub_redis_url == "redis://pubsub-host:6381/5"


def test_pubsub_redis_url_required_when_default_unavailable() -> None:
    config = _make_config(REDIS_HOST="")
    with pytest.raises(ValueError, match="PUBSUB_REDIS_URL must be set"):
        _ = config.normalized_pubsub_redis_url


@pytest.mark.parametrize("edition", list(DeploymentEdition))
def test_console_end_user_auth_defaults_to_disabled_independent_of_webapp_policies(
    edition: DeploymentEdition,
) -> None:
    config = _make_config(
        DEPLOYMENT_EDITION=edition,
        WEBAPP_ACCOUNT_PASSPORT_ENABLED=True,
        END_USER_AUTH_ALLOW_ANONYMOUS=False,
    )

    assert config.CONSOLE_END_USER_AUTH_ENABLED is False
    assert "CONSOLE_END_USER_AUTH_ENABLED" not in config.model_fields_set


@pytest.mark.parametrize("enabled", [False, True])
def test_explicit_console_end_user_auth_setting_is_independent_of_webapp_policies(enabled: bool) -> None:
    config = _make_config(
        DEPLOYMENT_EDITION=DeploymentEdition.CLOUD,
        CONSOLE_END_USER_AUTH_ENABLED=enabled,
        WEBAPP_ACCOUNT_PASSPORT_ENABLED=not enabled,
        END_USER_AUTH_ALLOW_ANONYMOUS=not enabled,
    )

    assert config.CONSOLE_END_USER_AUTH_ENABLED is enabled
    assert config.WEBAPP_ACCOUNT_PASSPORT_ENABLED is not enabled
    assert config.END_USER_AUTH_ALLOW_ANONYMOUS is not enabled


@pytest.mark.parametrize(("value", "expected"), [("true", True), ("false", False)])
def test_console_end_user_auth_loads_environment_setting(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: bool
) -> None:
    monkeypatch.setenv("CONSOLE_END_USER_AUTH_ENABLED", value)

    assert DifyConfig(_env_file=None).CONSOLE_END_USER_AUTH_ENABLED is expected


def test_mysql_engine_options_pin_read_committed_isolation() -> None:
    config = _make_config(DB_TYPE="mysql")

    assert config.SQLALCHEMY_ENGINE_OPTIONS["isolation_level"] == "READ COMMITTED"


@pytest.mark.parametrize("db_type", ["postgresql", "oceanbase", "seekdb"])
def test_non_mysql_engine_options_omit_isolation_level(db_type: str) -> None:
    config = _make_config(DB_TYPE=db_type)

    assert "isolation_level" not in config.SQLALCHEMY_ENGINE_OPTIONS


@pytest.mark.parametrize("db_type", ["oceanbase", "seekdb"])
def test_oceanbase_and_seekdb_engine_options_disable_session_autocommit(db_type: str) -> None:
    # OceanBase and SeekDB can omit SERVER_STATUS_AUTOCOMMIT during handshake while keeping session autocommit=1,
    # causing PyMySQL to skip SET AUTOCOMMIT=0 and breaking SAVEPOINT release (#38312).
    default_config = _make_config(DB_TYPE=db_type)
    assert default_config.SQLALCHEMY_ENGINE_OPTIONS["connect_args"] == {
        "init_command": "SET SESSION autocommit=0",
    }

    extras_config = _make_config(DB_TYPE=db_type, DB_EXTRAS="charset=utf8mb4")
    _, connect_params = MySQLDialect_pymysql().create_connect_args(make_url(extras_config.SQLALCHEMY_DATABASE_URI))
    connect_params.update(extras_config.SQLALCHEMY_ENGINE_OPTIONS["connect_args"])
    assert connect_params["charset"] == "utf8mb4"
    assert connect_params["init_command"] == "SET SESSION autocommit=0"


@pytest.mark.parametrize("db_type", ["oceanbase", "seekdb"])
def test_oceanbase_and_seekdb_engine_options_preserve_explicit_init_command(db_type: str) -> None:
    config = _make_config(
        DB_TYPE=db_type,
        DB_EXTRAS="init_command=SET%20SESSION%20time_zone%3D%27%2B00%3A00%27",
    )

    assert config.SQLALCHEMY_ENGINE_OPTIONS["connect_args"] == {}
    _, connect_params = MySQLDialect_pymysql().create_connect_args(make_url(config.SQLALCHEMY_DATABASE_URI))
    connect_params.update(config.SQLALCHEMY_ENGINE_OPTIONS["connect_args"])
    assert connect_params["init_command"] == "SET SESSION time_zone='+00:00'"


def test_mysql_engine_options_omit_init_command() -> None:
    config = _make_config(DB_TYPE="mysql")

    assert config.SQLALCHEMY_ENGINE_OPTIONS["connect_args"] == {}
