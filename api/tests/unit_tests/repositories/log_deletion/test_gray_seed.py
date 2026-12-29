from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from domain.log_deletion import (
    AgentLogDeletionFilters,
    ConversationAnnotationFilter,
    ConversationLogDeletionFilters,
    WorkflowLogDeletionFilters,
    WorkflowTerminalStatus,
)
from machinery.context import RequestContext
from models import (
    AppMode,
    Conversation,
    EndUser,
    Message,
    MessageAgentThought,
    MessageAnnotation,
    MessageFeedback,
    MessageFile,
    UploadFile,
)
from models.workflow import WorkflowAppLog, WorkflowNodeExecutionModel, WorkflowRun
from repositories.conversation_repository import ConversationRepository
from repositories.log_deletion import (
    SQLAlchemyAgentLogDeleter,
    SQLAlchemyConversationLogDeleter,
    SQLAlchemyWorkflowLogDeleter,
    collect_workflow_run_cleanup_artifacts,
    delete_conversations_batch_in_session,
    delete_workflow_runs_in_session,
    gray_seed,
)
from repositories.log_deletion.gray_seed import GRAY_END_USER_NAME, MAX_SEED_COUNT, seed_gray_logs, validate_gray_seed
from repositories.workflow_app_log_query_repository import WorkflowAppLogQueryRepository
from services.entities.log_identity import ConsoleLogIdentity, ConsoleLogIdentitySource
from services.workflow_app_log_contracts import WorkflowLogScope
from tests.helpers.unit.model_factories import make_app

_TENANT_ID = str(uuid4())
_APP_ID = str(uuid4())
_SESSION_ID = f"logdel-test-{uuid4().hex}"
_CREATED_AT = datetime(2026, 5, 10, 12)
_MODES = (AppMode.CHAT, AppMode.COMPLETION, AppMode.AGENT_CHAT, AppMode.AGENT, AppMode.ADVANCED_CHAT, AppMode.WORKFLOW)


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


@pytest.mark.parametrize("mode", _MODES)
def test_seed_is_previewable_and_deletable_by_console_end_user(
    sqlite_session_factory: sessionmaker[Session], mode: AppMode, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gray_seed, "_BATCH_SIZE", 1)
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT_ID, app_id=_APP_ID, mode=mode))

    end_user_id = _seed(sqlite_session_factory, with_files=True)
    assert end_user_id == str(UUID(_SESSION_ID.removeprefix("logdel-test-")))
    if mode == AppMode.WORKFLOW:
        identities = WorkflowAppLogQueryRepository(session_factory=sqlite_session_factory).search_log_identities(
            scope=WorkflowLogScope(tenant_id=_TENANT_ID, app_id=_APP_ID, app_name="Test"), keyword=_SESSION_ID
        )
        assert identities == (ConsoleLogIdentity(end_user_id, _SESSION_ID, ConsoleLogIdentitySource.END_USER),)
        deleter = SQLAlchemyWorkflowLogDeleter(session_factory=sqlite_session_factory, delete_blob=lambda _: None)
        filters = WorkflowLogDeletionFilters(
            created_at_after=_CREATED_AT,
            created_at_before=_CREATED_AT,
            status=WorkflowTerminalStatus.SUCCEEDED,
            end_user_ids=(end_user_id,),
        )
    elif mode == AppMode.AGENT:
        deleter = SQLAlchemyAgentLogDeleter(session_factory=sqlite_session_factory, delete_blob=lambda _: None)
        filters = AgentLogDeletionFilters(start=_CREATED_AT, end=_CREATED_AT, end_user_ids=(end_user_id,))
    else:
        identities = ConversationRepository(session_factory=sqlite_session_factory).search_console_log_identities(
            RequestContext(request_id="test", trace_id=None, account_id=str(uuid4()), active_workspace_id=_TENANT_ID),
            _APP_ID,
            keyword=_SESSION_ID,
        )
        assert identities == (ConsoleLogIdentity(end_user_id, _SESSION_ID, ConsoleLogIdentitySource.END_USER),)
        deleter = SQLAlchemyConversationLogDeleter(session_factory=sqlite_session_factory, delete_blob=lambda _: None)
        filters = ConversationLogDeletionFilters(
            start=_CREATED_AT,
            end=_CREATED_AT,
            annotation_status=ConversationAnnotationFilter.ALL,
            end_user_ids=(end_user_id,),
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
                now=_CREATED_AT + timedelta(days=1),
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


@pytest.mark.parametrize("mode", _MODES)
def test_expanded_seed_matches_plan_and_real_cleanup(
    sqlite_session_factory: sessionmaker[Session], mode: AppMode, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gray_seed, "_BATCH_SIZE", 2)
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT_ID, app_id=_APP_ID, mode=mode))

    standalone = mode == AppMode.WORKFLOW
    nodes = 3 if mode in (AppMode.WORKFLOW, AppMode.ADVANCED_CHAT) else 1
    turns = 1 if standalone else 2
    expected_rows = validate_gray_seed(
        mode,
        count=3,
        with_files=True,
        messages_per_conversation=turns,
        nodes_per_run=nodes,
        spread_hours=24,
        with_details=not standalone,
    )
    seed_gray_logs(
        sqlite_session_factory,
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        session_id=_SESSION_ID,
        count=3,
        created_at=_CREATED_AT,
        with_files=True,
        messages_per_conversation=turns,
        nodes_per_run=nodes,
        spread_hours=24,
        with_details=not standalone,
    )
    tables = (
        EndUser,
        Conversation,
        Message,
        MessageFile,
        UploadFile,
        WorkflowRun,
        WorkflowNodeExecutionModel,
        WorkflowAppLog,
        MessageFeedback,
        MessageAnnotation,
        MessageAgentThought,
    )
    with sqlite_session_factory.begin() as session:
        assert sum(session.scalar(select(func.count()).select_from(t)) or 0 for t in tables) == expected_rows
        target = WorkflowRun if standalone else Conversation
        assert session.scalars(select(target.created_at).order_by(target.created_at)).all() == [
            _CREATED_AT - timedelta(hours=offset) for offset in (24, 12, 0)
        ]
        assert session.scalars(select(EndUser.created_at)).one() == _CREATED_AT - timedelta(hours=24)
        assert session.scalar(select(func.count()).select_from(UploadFile)) == 4
        run_ids = session.scalars(select(WorkflowRun.id)).all()
        expected_runs = 3 if standalone else 6 if mode == AppMode.ADVANCED_CHAT else 0
        assert len(run_ids) == expected_runs
        for run_id in run_ids:
            executions = session.scalars(
                select(WorkflowNodeExecutionModel)
                .where(WorkflowNodeExecutionModel.workflow_run_id == run_id)
                .order_by(WorkflowNodeExecutionModel.index)
            ).all()
            assert [e.index for e in executions] == [1, 2, 3]
            assert [e.predecessor_node_id for e in executions] == [None, "start", "node-2"]
        if standalone:
            assert session.scalar(select(func.count()).select_from(WorkflowAppLog)) == 3
            delete_workflow_runs_in_session(session, tenant_id=_TENANT_ID, app_id=_APP_ID, run_ids=run_ids)
        else:
            assert session.scalar(select(func.count()).select_from(MessageFile)) == 3
            assert session.scalar(select(func.count()).select_from(MessageFeedback)) == 6
            assert session.scalar(select(func.count()).select_from(MessageAnnotation)) == 2
            thoughts = session.scalars(select(MessageAgentThought.message_id)).all()
            assert len(thoughts) == (6 if mode in (AppMode.AGENT_CHAT, AppMode.AGENT) else 0)
            if mode == AppMode.ADVANCED_CHAT:
                assert set(session.scalars(select(Message.workflow_run_id))) == set(run_ids)
            conversations = session.scalars(select(Conversation)).all()
            assert len(conversations) == 3
            for conversation in conversations:
                messages = session.scalars(select(Message).where(Message.conversation_id == conversation.id)).all()
                assert len(messages) == conversation.dialogue_count == 2
                (first,) = [m for m in messages if m.parent_message_id is None]
                assert {m.parent_message_id for m in messages} == {None, first.id}
            artifacts = delete_conversations_batch_in_session(
                session,
                tenant_id=_TENANT_ID,
                app_id=_APP_ID,
                conversation_ids=[c.id for c in conversations],
                upper_bound=_CREATED_AT,
                now=_CREATED_AT + timedelta(days=1),
            )
            assert artifacts.deleted_conversations == 3
            assert artifacts.deleted_messages == 6
            assert len(artifacts.candidate_upload_file_ids) == 4
            annotations = session.scalars(select(MessageAnnotation)).all()
            assert len(annotations) == 2
            assert all(a.conversation_id is None and a.message_id is None for a in annotations)
            assert all(a.question.startswith(_SESSION_ID) for a in annotations)
        for model in (
            WorkflowRun,
            WorkflowNodeExecutionModel,
            WorkflowAppLog,
            Message,
            Conversation,
            MessageFeedback,
            MessageAgentThought,
            MessageFile,
        ):
            assert session.scalar(select(model.id)) is None


@pytest.mark.parametrize(
    ("mode", "messages", "nodes", "hours", "details", "count"),
    [
        (AppMode.RAG_PIPELINE, 1, 1, 0, False, 1),
        (AppMode.CHANNEL, 1, 1, 0, False, 1),
        (AppMode.WORKFLOW, 2, 1, 0, False, 1),
        (AppMode.WORKFLOW, 1, 1, 0, True, 1),
        (AppMode.CHAT, 1, 2, 0, False, 1),
        (AppMode.AGENT, 0, 1, 0, False, 1),
        (AppMode.ADVANCED_CHAT, 101, 1, 0, False, 1),
        (AppMode.ADVANCED_CHAT, 1, 101, 0, False, 1),
        (AppMode.ADVANCED_CHAT, 1, 0, 0, False, 1),
        (AppMode.ADVANCED_CHAT, 1, 1, -1, False, 1),
        (AppMode.ADVANCED_CHAT, 1, 1, 8761, False, 1),
        (AppMode.ADVANCED_CHAT, 100, 100, 0, True, 10),
    ],
)
def test_expanded_seed_rejects_invalid_or_oversized_workloads(
    mode: AppMode, messages: int, nodes: int, hours: int, details: bool, count: int
) -> None:
    with pytest.raises(ValueError, match="not supported|Workflow|between|100000 rows"):
        validate_gray_seed(
            mode,
            count=count,
            messages_per_conversation=messages,
            nodes_per_run=nodes,
            spread_hours=hours,
            with_details=details,
        )


def test_separate_seed_markers_allow_background_history_and_a_small_target(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        session.add(make_app(tenant_id=_TENANT_ID, app_id=_APP_ID))
    _seed(sqlite_session_factory, count=3)
    target = f"logdel-test-{uuid4().hex}"
    target_user_id = seed_gray_logs(
        sqlite_session_factory,
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        session_id=target,
        created_at=_CREATED_AT,
        count=1,
        spread_hours=24,
    )
    preview = SQLAlchemyConversationLogDeleter(
        session_factory=sqlite_session_factory, delete_blob=lambda _: None
    ).preview(
        tenant_id=_TENANT_ID,
        app_id=_APP_ID,
        filters=ConversationLogDeletionFilters(
            start=_CREATED_AT,
            end=_CREATED_AT,
            annotation_status=ConversationAnnotationFilter.ALL,
            end_user_ids=(target_user_id,),
        ),
        now=_CREATED_AT + timedelta(days=1),
    )
    assert preview.log_count == 1
