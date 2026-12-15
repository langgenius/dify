"""Gray-build fixtures must be removable via the actual scoped log-deletion queries."""

from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from domain.log_deletion import (
    SUPPORTED_LOG_DELETION_APP_MODES,
    AgentLogDeletionFilters,
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    WorkflowLogDeletionFilters,
)
from models import AppMode, Conversation, EndUser, Message, MessageFile, UploadFile
from models.workflow import WorkflowAppLog, WorkflowNodeExecutionModel, WorkflowRun
from repositories.log_deletion import (
    SQLAlchemyAgentLogDeleter,
    SQLAlchemyConversationLogDeleter,
    SQLAlchemyWorkflowLogDeleter,
    collect_workflow_run_cleanup_artifacts,
    delete_conversations_batch_in_session,
    delete_workflow_runs_in_session,
    gray_seed,
)
from repositories.log_deletion.gray_seed import GRAY_END_USER_NAME, MAX_SEED_COUNT, seed_gray_logs
from tests.helpers.unit.model_factories import make_app

_TENANT_ID = str(uuid4())
_APP_ID = str(uuid4())
_SESSION_ID = f"logdel-test-{uuid4().hex}"
_CREATED_AT = datetime(2026, 5, 10, 12)


def _seed(
    factory: sessionmaker[Session], *, count: int = 2, session_id: str = _SESSION_ID, with_files: bool = False
) -> str:
    return seed_gray_logs(
        factory,
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        session_id=session_id,
        count=count,
        created_at=_CREATED_AT.replace(tzinfo=UTC),
        with_files=with_files,
    )


@pytest.mark.parametrize("mode", [AppMode(mode) for mode in sorted(SUPPORTED_LOG_DELETION_APP_MODES)])
def test_seed_is_previewable_and_deletable_by_exact_session(
    sqlite_session_factory: sessionmaker[Session], mode: AppMode, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gray_seed, "_BATCH_SIZE", 1)
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT_ID, app_id=_APP_ID, mode=mode))

    end_user_id = _seed(sqlite_session_factory, with_files=True)
    assert end_user_id == str(UUID(_SESSION_ID.removeprefix("logdel-test-")))
    if mode == AppMode.WORKFLOW:
        deleter = SQLAlchemyWorkflowLogDeleter(session_factory=sqlite_session_factory, delete_blob=lambda _: None)
        filters = WorkflowLogDeletionFilters(
            created_at_after=_CREATED_AT,
            created_at_before=_CREATED_AT,
            status=None,
            end_user_session_ids=(_SESSION_ID,),
        )
    elif mode == AppMode.AGENT:
        deleter = SQLAlchemyAgentLogDeleter(session_factory=sqlite_session_factory, delete_blob=lambda _: None)
        filters = AgentLogDeletionFilters(start=_CREATED_AT, end=_CREATED_AT, end_user_session_ids=(_SESSION_ID,))
    else:
        deleter = SQLAlchemyConversationLogDeleter(session_factory=sqlite_session_factory, delete_blob=lambda _: None)
        filters = ConversationLogDeletionFilters(
            start=_CREATED_AT,
            end=_CREATED_AT,
            annotation_status=ConversationAnnotationFilter.ALL,
            end_user_session_ids=(_SESSION_ID,),
        )
    preview = deleter.preview(
        tenant_id=_TENANT_ID, app_id=_APP_ID, filters=filters, now=_CREATED_AT + timedelta(days=1)
    )
    assert preview.log_count == 2

    with sqlite_session_factory.begin() as session:
        assert session.scalar(select(EndUser.name).where(EndUser.id == end_user_id)) == GRAY_END_USER_NAME
        uploads = dict(session.execute(select(UploadFile.id, UploadFile.key)).tuples().all())
        assert len(uploads) == 3
        assert all(key == f"gray-log-deletion/{_SESSION_ID}/{file_id}.txt" for file_id, key in uploads.items())
        run_ids = session.scalars(select(WorkflowRun.id)).all()
        assert len(run_ids) == (2 if mode in (AppMode.WORKFLOW, AppMode.ADVANCED_CHAT) else 0)
        assert set(session.scalars(select(WorkflowNodeExecutionModel.workflow_run_id))) == set(run_ids)
        if mode == AppMode.WORKFLOW:
            assert set(session.scalars(select(WorkflowAppLog.workflow_run_id))) == set(run_ids)
            artifacts = collect_workflow_run_cleanup_artifacts(session, tenant_id=_TENANT_ID, run_ids=run_ids)
            delete_workflow_runs_in_session(session, tenant_id=_TENANT_ID, app_id=_APP_ID, run_ids=run_ids)
        else:
            assert len(session.scalars(select(MessageFile.id)).all()) == 2
            artifacts = delete_conversations_batch_in_session(
                session,
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                conversation_ids=session.scalars(select(Conversation.id)).all(),
                upper_bound=_CREATED_AT,
            )
        assert set(artifacts.candidate_upload_file_ids) == set(uploads)
        for table in (Conversation, Message, MessageFile, WorkflowRun, WorkflowNodeExecutionModel, WorkflowAppLog):
            assert session.scalar(select(table.id)) is None


@pytest.mark.parametrize(
    ("session_id", "count"),
    [("real-user", 1), ("logdel-test-" + "0" * 32, 1), (_SESSION_ID, 0), (_SESSION_ID, MAX_SEED_COUNT + 1)],
)
def test_rejects_invalid_seed_before_writing(
    sqlite_session_factory: sessionmaker[Session], session_id: str, count: int
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT_ID, app_id=_APP_ID))
    with pytest.raises(ValueError, match="UUID4|Seed count"):
        _seed(sqlite_session_factory, session_id=session_id, count=count)
    with sqlite_session_factory() as session:
        assert session.scalar(select(EndUser.id)) is None


def test_rejects_other_tenant_and_duplicate_session_without_overwriting(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT_ID, app_id=_APP_ID))
    with pytest.raises(ValueError, match="tenant"):
        seed_gray_logs(
            sqlite_session_factory,
            tenant_id=str(uuid4()),
            app_id=_APP_ID,
            session_id=_SESSION_ID,
            created_at=_CREATED_AT,
            count=1,
        )
    original = _seed(sqlite_session_factory, count=1)
    with pytest.raises(ValueError, match="already in use"):
        _seed(sqlite_session_factory, with_files=True)
    with sqlite_session_factory() as session:
        assert session.scalars(select(Message.from_end_user_id)).all() == [original]
        assert session.scalar(select(UploadFile.id)) is None


def test_late_batch_failure_rolls_back_the_entire_seed(
    sqlite_session_factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT_ID, app_id=_APP_ID))
    monkeypatch.setattr(gray_seed, "_BATCH_SIZE", 1)
    # Reuse every generated primary key in the second batch.
    duplicate_id = uuid4()
    monkeypatch.setattr(gray_seed, "uuid4", lambda: duplicate_id)
    with pytest.raises(IntegrityError):
        _seed(sqlite_session_factory)
    with sqlite_session_factory() as session:
        assert session.scalar(select(EndUser.id)) is None
        assert session.scalar(select(Conversation.id)) is None
        assert session.scalar(select(Message.id)) is None
