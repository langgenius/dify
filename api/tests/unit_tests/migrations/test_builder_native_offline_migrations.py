"""Builder migration exports the storage used by ordinary draft debugging."""

import logging
import logging.config
from io import StringIO

import pytest
from alembic import command
from alembic.config import Config
from flask import Flask
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy

from tests.helpers.builder_migration import BUILDER_MAIN_REVISION, BUILDER_REVISION, MIGRATIONS_DIR


@pytest.mark.parametrize("dialect", ["postgresql", "mysql"])
@pytest.mark.parametrize("upgrade", [True, False], ids=["upgrade", "downgrade"])
def test_builder_migration_exports_only_live_tables(
    dialect: str, upgrade: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = StringIO()
    # The real environment always applies the CLI log ini, which closes handlers
    # and disables unrelated application loggers. Only isolate that setup hook.
    config = Config(str(MIGRATIONS_DIR / "alembic.ini"), output_buffer=output)
    monkeypatch.setattr(logging.config, "fileConfig", lambda *_args, **_kwargs: None)
    loggers = [
        logging.getLogger(),
        *(logger for logger in logging.Logger.manager.loggerDict.copy().values() if isinstance(logger, logging.Logger)),
    ]
    routes = {
        logger: (logger.disabled, logger.level, logger.propagate, tuple(logger.handlers), tuple(logger.filters))
        for logger in loggers
    }
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = "postgresql://" if dialect == "postgresql" else "mysql+pymysql://"
    database = SQLAlchemy(app)
    Migrate(app, database)

    with app.app_context():
        try:
            if upgrade:
                command.upgrade(config, f"{BUILDER_MAIN_REVISION}:{BUILDER_REVISION}", sql=True)
            else:
                command.downgrade(config, f"{BUILDER_REVISION}:{BUILDER_MAIN_REVISION}", sql=True)
        finally:
            database.engine.dispose()

    assert {
        logger: (logger.disabled, logger.level, logger.propagate, tuple(logger.handlers), tuple(logger.filters))
        for logger in loggers
    } == routes
    sql = output.getvalue()
    assert "SELECT current_schema()" not in sql
    operation = "CREATE TABLE" if upgrade else "DROP TABLE"
    for table in (
        "dify_builder_sessions",
        "dify_builder_runs",
        "dify_builder_test_inputs",
        "dify_builder_workflow_writers",
    ):
        assert f"{operation} {table}" in sql
    for prefix in (
        "dify_builder_native_",
        "dify_builder_execution_requests",
        "dify_builder_real_call_consents",
        "workflow_draft_coordination",
    ):
        assert prefix not in sql
