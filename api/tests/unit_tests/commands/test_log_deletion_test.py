"""Exercise the gray image's Flask commands with real task storage, filters and deleters."""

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
from enums import DeploymentEdition
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from extensions.ext_storage import storage
from libs.datetime_utils import naive_utc_now
from models import AppLogDeletionTask, AppMode, Conversation, EndUser, UploadFile
from repositories.file import reference_queries
from services.log_deletion.queue_adapters import RedisLogDeletionWorkspaceQueue
from tasks.log_deletion_tasks import execute_log_deletion_task
from tests.helpers.unit.model_factories import make_app

_TENANT = str(uuid4())
_APP = str(uuid4())


@pytest.fixture
def invoke(monkeypatch: pytest.MonkeyPatch, sqlite_session_factory: sessionmaker[Session]) -> Callable[..., Result]:
    """Bind the image's normal application services. No shared Redis, worker or storage is needed."""
    monkeypatch.setattr(storage, "delete", MagicMock())
    app = Flask(__name__)
    app.cli.add_command(gray.log_deletion_test)
    monkeypatch.setattr(gray, "get_session_maker", lambda: sqlite_session_factory)
    monkeypatch.setattr(gray, "create_session", sqlite_session_factory)
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "enqueue", lambda _self, **_kwargs: True)
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "release_and_peek_next", lambda _self, **_kwargs: None)
    app.extensions["application_services"] = build_application_services(
        database_client=sqlite_session_factory,
        deployment_edition=DeploymentEdition.COMMUNITY,
        initialization_password="",
        redis=MagicMock(spec=RedisClientWrapper),
    )
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT, app_id=_APP, mode=AppMode.ADVANCED_CHAT))
    runner = app.test_cli_runner()

    def call(*args: str) -> Result:
        with app.app_context():
            return runner.invoke(args=["log-deletion-test", "--tenant-id", _TENANT, "--app-id", _APP, *args])

    return call


def test_gray_run_preview_and_apply(
    invoke: Callable[..., Result], sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    # SQLite limits expressions to depth 1,000. Keep real 100-file groups but split the LIKE predicates.
    monkeypatch.setattr(reference_queries, "REFERENCE_QUERY_BATCH_SIZE", 20)
    assert invoke("init-db", "--apply").exit_code == 0
    assert "Dry run" in invoke("seed").output
    assert invoke("seed", "--count", "10001", "--apply").exit_code != 0
    assert invoke("run", "--session-id", "ordinary", "--apply").exit_code != 0
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(EndUser)) == 0
    result = invoke("seed", "--count", "101", "--with-files", "--apply")
    assert result.exit_code == 0, result.exception
    marker = result.output.split("session_id=")[1].split()[0]
    assert "log_count=101" in invoke("run", "--session-id", marker).output
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(AppLogDeletionTask)) == 0
        assert session.scalar(select(func.count()).select_from(UploadFile)) == 102
    execution = invoke("run", "--session-id", marker, "--apply")
    assert execution.exit_code == 0, (execution.output, execution.exception)
    task = json.loads(execution.output.splitlines()[-1])
    assert task["status"] == "completed"
    assert task["deleted"] == 101
    assert task["remaining_test_uploads"] == 0
    assert task["lease_expires_at"] is None
    assert "log_count=0" in invoke("run", "--session-id", marker).output
    assert invoke("run", "--session-id", marker, "--apply").exit_code != 0
    assert json.loads(invoke("task", task["task_id"]).output) == task
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Conversation)) == 0
        assert session.scalar(select(func.count()).select_from(UploadFile)) == 0
        assert session.scalar(select(func.count()).select_from(AppLogDeletionTask)) == 1


def test_resume_requires_head_and_recovers_an_expired_lease(
    invoke: Callable[..., Result],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert getattr(execute_log_deletion_task, "queue", None) == "log_deletion_gray"
    marker = invoke("seed", "--count", "1", "--apply").output.split("session_id=")[1].split()[0]
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "enqueue", lambda _self, **_kwargs: False)
    pending = invoke("run", "--session-id", marker, "--apply")
    assert pending.exit_code != 0
    with sqlite_session_factory.begin() as session:
        task = session.scalars(select(AppLogDeletionTask)).one()
        assert task.status == "pending"
        assert task.attempt == 0
        task_id = task.id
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


def test_worker_uses_the_stored_id_after_end_user_rename(
    invoke: Callable[..., Result],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = invoke("seed", "--count", "1", "--apply").output.split("session_id=")[1].split()[0]
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "enqueue", lambda _self, **_kwargs: False)
    assert invoke("run", "--session-id", marker, "--apply").exit_code != 0
    with sqlite_session_factory.begin() as session:
        task_id = session.scalars(select(AppLogDeletionTask.id)).one()
        session.scalars(select(EndUser)).one().name = "ordinary"
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "enqueue", lambda _self, **_kwargs: True)
    result = invoke("task", task_id, "--action", "resume", "--apply")
    assert json.loads(result.output)["status"] == "completed"
    with sqlite_session_factory() as session:
        assert session.scalar(select(func.count()).select_from(Conversation)) == 0


def test_gray_task_uses_the_normal_blob_deletion_callback(
    invoke: Callable[..., Result], sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    delete = MagicMock()
    monkeypatch.setattr(storage, "delete", delete)
    marker = invoke("seed", "--count", "1", "--with-files", "--apply").output.split("session_id=")[1].split()[0]
    with sqlite_session_factory.begin() as session:
        session.scalars(select(UploadFile)).one().key = "unrelated/key"
    result = invoke("run", "--session-id", marker, "--apply")
    assert result.exit_code == 0, result.exception
    assert json.loads(result.output.splitlines()[-1])["deleted"] == 1
    with sqlite_session_factory() as session:
        assert session.scalar(select(UploadFile.id)) is None
    delete.assert_called_once_with("unrelated/key")


def test_cancel_gray_task_before_worker_claim(
    invoke: Callable[..., Result],
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    marker = invoke("seed", "--count", "1", "--apply").output.split("session_id=")[1].split()[0]
    monkeypatch.setattr(RedisLogDeletionWorkspaceQueue, "enqueue", lambda _self, **_kwargs: False)
    assert invoke("run", "--session-id", marker, "--apply").exit_code != 0
    with sqlite_session_factory() as session:
        task_id = session.scalars(select(AppLogDeletionTask.id)).one()
    assert invoke("task", task_id, "--action", "cancel").exit_code != 0
    result = invoke("task", task_id, "--action", "cancel", "--apply")
    assert json.loads(result.output)["status"] == "canceled"
    assert "log_count=1" in invoke("run", "--session-id", marker).output


def test_cli_seed_supports_distributed_chatflow_history(invoke: Callable[..., Result]) -> None:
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
    result = invoke(*args, "--apply")
    assert result.exit_code == 0, result.exception
    marker = result.output.split("session_id=")[1].split()[0]
    assert "log_count=3 row_count=6" in invoke("run", "--session-id", marker).output
    assert invoke("run", "--session-id", marker, "--apply").exit_code == 0
    assert "log_count=0" in invoke("run", "--session-id", marker).output
