"""Exercise synthetic seeding and recovery of Service API tasks on the gray image."""

import json
from collections.abc import Callable
from datetime import timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from click.testing import Result
from flask import Flask
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from commands import log_deletion_test as gray
from domain.log_deletion import (
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    LogDeletionActorType,
    LogDeletionKind,
)
from enums import DeploymentEdition
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from extensions.ext_storage import storage
from libs.datetime_utils import naive_utc_now
from models import AppLogDeletionTask, AppMode, Conversation, EndUser, Message, UploadFile
from repositories.file import reference_queries
from services.log_deletion.contracts import CreateLogDeletionTaskCommand
from services.log_deletion.queue_adapters import RedisLogDeletionWorkspaceQueue
from services.log_deletion.task_service import LogDeletionTaskService
from tasks.log_deletion_tasks import execute_log_deletion_task
from tests.helpers.unit.model_factories import make_app

_TENANT = str(uuid4())
_APP = str(uuid4())
_OWNER = str(uuid4())


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]) -> Flask:
    """Bind the normal services without connecting to a shared Redis, worker or storage."""
    monkeypatch.setattr(storage, "delete", MagicMock())
    app = Flask(__name__)
    app.cli.add_command(gray.log_deletion_test)
    monkeypatch.setattr(gray, "get_session_maker", lambda: sqlite_session_factory)
    monkeypatch.setattr(gray, "create_session", sqlite_session_factory)
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "enqueue", lambda _self, **_kwargs: True)
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "reserve_head", lambda _self, **_kwargs: None)
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "release_and_peek_next", lambda _self, **_kwargs: None)
    app.extensions["application_services"] = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=DeploymentEdition.COMMUNITY,
        initialization_password="",
        redis=MagicMock(spec=RedisClientWrapper),
    )
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT, app_id=_APP, mode=AppMode.ADVANCED_CHAT))
    return app


@pytest.fixture
def invoke(app: Flask) -> Callable[..., Result]:
    runner = app.test_cli_runner()

    def call(*args: str) -> Result:
        with app.app_context():
            return runner.invoke(args=["log-deletion-test", "--tenant-id", _TENANT, "--app-id", _APP, *args])

    return call


def _submit(app: Flask, seed: Result) -> str:
    """Submit the same session filter and owner attribution as the Service API, leaving dispatch pending."""
    assert seed.exit_code == 0, seed.exception
    marker = seed.output.split("session_id=")[1].split()[0]
    now = naive_utc_now()
    tasks: LogDeletionTaskService = app.extensions["application_services"].log_deletion_tasks
    task = tasks.create_task(
        CreateLogDeletionTaskCommand(
            tenant_id=_TENANT,
            app_id=_APP,
            app_mode=AppMode.ADVANCED_CHAT,
            log_kind=LogDeletionKind.CONVERSATION,
            actor_type=LogDeletionActorType.SERVICE_API_TOKEN,
            requested_by=_OWNER,
            filters=ConversationLogDeletionFilters(
                now - timedelta(days=7), now, ConversationAnnotationFilter.ALL, end_user_session_ids=(marker,)
            ),
        )
    )
    return task.task_id


def test_seed_requires_precreated_task_table(
    invoke: Callable[..., Result], sqlite_session_factory: sessionmaker[Session]
) -> None:
    with sqlite_session_factory.begin() as session:
        session.connection().exec_driver_sql("DROP TABLE app_log_deletion_tasks")
    result = invoke("seed", "--count", "1", "--apply")
    assert result.exit_code != 0
    assert "app_log_deletion_tasks" in result.output
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(EndUser)) == 0


def test_seed_and_resume_service_api_task(
    app: Flask,
    invoke: Callable[..., Result],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # SQLite limits expressions to depth 1,000. Keep real 100-file groups but split the LIKE predicates.
    monkeypatch.setattr(reference_queries, "REFERENCE_QUERY_BATCH_SIZE", 20)
    assert "Dry run" in invoke("seed").output
    assert invoke("seed", "--count", "10001", "--apply").exit_code != 0
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(EndUser)) == 0
    seed = invoke("seed", "--count", "101", "--with-files", "--apply")
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AppLogDeletionTask)) == 0
        assert session.scalar(select(func.count()).select_from(UploadFile)) == 102
    task_id = _submit(app, seed)
    assert json.loads(invoke("task", task_id).output)["status"] == "pending"
    execution = invoke("task", task_id, "--action", "resume", "--apply")
    assert execution.exit_code == 0, (execution.output, execution.exception)
    task = json.loads(execution.output)
    assert task["status"] == "completed"
    assert task["deleted"] == 101
    assert task["lease_expires_at"] is None
    assert json.loads(invoke("task", task_id).output) == task
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Conversation)) == 0
        assert session.scalar(select(func.count()).select_from(UploadFile)) == 0
        row = session.scalars(select(AppLogDeletionTask)).one()
        assert (row.actor_type, row.requested_by) == ("service_api_token", _OWNER)


def test_resume_requires_head_and_recovers_an_expired_lease(
    app: Flask,
    invoke: Callable[..., Result],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert getattr(execute_log_deletion_task, "queue", None) == "log_deletion_gray"
    task_id = _submit(app, invoke("seed", "--count", "1", "--apply"))
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "enqueue", lambda _self, **_kwargs: False)
    assert json.loads(invoke("task", task_id, "--action", "resume", "--apply").output)["status"] == "pending"
    with sqlite_session_factory.begin() as session:
        task = session.scalars(select(AppLogDeletionTask)).one()
        assert task.attempt == 0
        task.status = "processing"
        task.claim_token = "interrupted"
        task.lease_expires_at = naive_utc_now() - timedelta(seconds=10)
        task.attempt = 1
    assert invoke("task", task_id, "--action", "resume").exit_code != 0
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "enqueue", lambda _self, **_kwargs: True)
    result = invoke("task", task_id, "--action", "resume", "--apply")
    assert result.exit_code == 0, result.exception
    assert json.loads(result.output)["attempt"] == 2
    assert json.loads(result.output)["status"] == "completed"


def test_gray_task_uses_the_normal_blob_deletion_callback(
    app: Flask,
    invoke: Callable[..., Result],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    delete = MagicMock()
    monkeypatch.setattr(storage, "delete", delete)
    task_id = _submit(app, invoke("seed", "--count", "1", "--with-files", "--apply"))
    with sqlite_session_factory.begin() as session:
        session.scalars(select(UploadFile)).one().key = "unrelated/key"
    result = invoke("task", task_id, "--action", "resume", "--apply")
    assert result.exit_code == 0, result.exception
    assert json.loads(result.output)["deleted"] == 1
    with sqlite_session_factory() as session:
        assert session.scalar(select(UploadFile.id)) is None
    delete.assert_called_once_with("unrelated/key")


def test_cancel_gray_task_before_worker_claim(
    app: Flask, invoke: Callable[..., Result], sqlite_session_factory: sessionmaker[Session]
) -> None:
    task_id = _submit(app, invoke("seed", "--count", "1", "--apply"))
    assert invoke("task", task_id, "--action", "cancel").exit_code != 0
    result = invoke("task", task_id, "--action", "cancel", "--apply")
    assert json.loads(result.output)["status"] == "canceled"
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Conversation)) == 1


def test_cli_seed_supports_distributed_chatflow_history(
    app: Flask, invoke: Callable[..., Result], sqlite_session_factory: sessionmaker[Session]
) -> None:
    args = (
        "seed",
        "--count",
        "3",
        "--messages-per-conversation",
        "2",
        "--nodes-per-run",
        "4",
        "--spread-hours",
        "72",
        "--with-details",
    )
    plan = invoke(*args)
    assert plan.exit_code == 0, plan.exception
    assert "Dry run" in plan.output
    assert "messages_per_conversation=2 nodes_per_run=4" in plan.output
    task_id = _submit(app, invoke(*args, "--apply"))
    with sqlite_session_factory.begin() as session:
        session.scalars(select(EndUser)).one().name = "ordinary"
    assert invoke("seed", "--count", "1", "--apply").exit_code == 0
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Message)) == 7
    result = invoke("task", task_id, "--action", "resume", "--apply")
    assert json.loads(result.output)["deleted"] == 3
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Conversation)) == 1
        assert session.scalar(select(func.count()).select_from(Message)) == 1
