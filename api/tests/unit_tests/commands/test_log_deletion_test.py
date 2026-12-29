from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from flask import Flask
from flask.testing import FlaskCliRunner
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from commands import log_deletion_test as gray
from domain.log_deletion import ConversationAnnotationFilter, ConversationLogDeletionFilters
from models import AppLogDeletionTask, AppMode, EndUser
from repositories.log_deletion import SQLAlchemyConversationLogDeleter
from tests.helpers.unit.model_factories import make_app

_TENANT = str(uuid4())
_APP = str(uuid4())


@pytest.fixture
def runner(monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]) -> FlaskCliRunner:
    app = Flask(__name__)
    app.cli.add_command(gray.log_deletion_test)
    monkeypatch.setattr(gray, "get_session_maker", lambda: sqlite_session_factory)
    monkeypatch.setattr(gray, "create_session", sqlite_session_factory)
    monkeypatch.setenv("LOG_DEL_TEST_TENANT_ID", _TENANT)
    monkeypatch.setenv("LOG_DEL_TEST_APP_ID", _APP)
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT, app_id=_APP, mode=AppMode.ADVANCED_CHAT))
    return app.test_cli_runner()


def test_seed_requires_precreated_task_table(
    runner: FlaskCliRunner, sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.connection().exec_driver_sql("DROP TABLE app_log_deletion_tasks")
    result = runner.invoke(args=["log-deletion-test", "seed", "--count", "1", "--apply"])
    assert result.exit_code != 0
    assert "app_log_deletion_tasks" in result.output
    with sqlite_session_factory() as session:
        assert session.scalar(select(EndUser.id)) is None


def test_seed_dry_run_and_console_preview(
    runner: FlaskCliRunner, sqlite_session_factory: sessionmaker[Session]
) -> None:
    args = [
        "log-deletion-test",
        "seed",
        "--count",
        "3",
        "--messages-per-conversation",
        "2",
        "--nodes-per-run",
        "3",
        "--spread-hours",
        "1",
    ]
    plan = runner.invoke(args=args)
    assert plan.exit_code == 0, plan.exception
    assert "Dry run" in plan.output
    assert "mode=advanced-chat count=3 rows=34" in plan.output
    assert "session_id=" not in plan.output
    with sqlite_session_factory() as session:
        assert session.scalar(select(EndUser.id)) is None
    result = runner.invoke(args=[*args, "--apply"])
    assert result.exit_code == 0, result.exception
    fields = dict(pair.split("=", 1) for pair in result.output.split())
    start = datetime.fromisoformat(fields["start"]).replace(tzinfo=None)
    end = datetime.fromisoformat(fields["end"]).replace(tzinfo=None)
    assert end - start == timedelta(hours=1)
    with sqlite_session_factory() as session:
        assert (
            session.scalar(select(EndUser.id).where(EndUser.session_id == fields["session_id"]))
            == fields["end_user_id"]
        )
        assert session.scalar(select(AppLogDeletionTask.id)) is None
    preview = SQLAlchemyConversationLogDeleter(
        session_factory=sqlite_session_factory, delete_blob=lambda _: None
    ).preview(
        tenant_id=_TENANT,
        app_id=_APP,
        filters=ConversationLogDeletionFilters(
            start=start,
            end=end,
            annotation_status=ConversationAnnotationFilter.ALL,
            end_user_ids=(fields["end_user_id"],),
        ),
        now=end + timedelta(days=2),
    )
    assert (preview.log_count, preview.row_count) == (3, 6)
