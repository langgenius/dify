import csv
import json
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import StringIO
from operator import itemgetter
from sqlite3 import Connection
from tempfile import TemporaryFile
from typing import TextIO
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from dify_agent.layers.prompt import Config as PromptConfig
from dify_agent.layers.user_prompt import DifyUserPromptImageConfig, DifyUserPromptLayerConfig
from dify_agent.protocol.tool_call_limits import AGENT_TOOL_ACTIVITY_META_KEY, AgentToolActivity, ToolCallLimitMetadata
from psycopg2 import OperationalError as PostgresOperationalError
from psycopg2 import errors as postgres_errors
from sqlalchemy import Connection as SQLAlchemyConnection
from sqlalchemy import Engine, Select, event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

from core.app.entities.app_invoke_entities import InvokeFrom as _agent_observability_service_InvokeFrom
from core.app.workflow.file_runtime import DifyWorkflowFileRuntime
from core.tools.signature import sign_tool_file
from core.workflow.node_execution_process_data import WORKFLOW_AGENT_BINDING_ID_KEY
from extensions.ext_storage import storage
from extensions.storage.storage_type import StorageType
from fields.agent_fields import AgentLogListResponse, AgentLogMessageItemResponse, AgentLogMessageListResponse
from fields.conversation_fields import AgentThought
from fields.conversation_fields import MessageFile as MessageFileResponse
from graphon.enums import WorkflowNodeExecutionStatus
from graphon.file import FileTransferMethod, FileType
from graphon.file import helpers as file_helpers
from graphon.file.runtime import get_workflow_file_runtime
from libs.datetime_utils import naive_utc_now
from machinery.context import RequestContext
from models.agent import (
    Agent,
    AgentIconType,
    AgentScope,
    AgentSource,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_call import AgentCall, AgentCallContext
from models.agent_config_entities import WorkflowNodeJobConfig
from models.enums import (
    ConversationFromSource,
    CreatorUserRole,
    EndUserType,
    ExecutionOffLoadType,
    FeedbackFromSource,
    FeedbackRating,
    InvokeFrom,
    MessageFileBelongsTo,
    MessageStatus,
)
from models.model import (
    App,
    AppMode,
    Conversation,
    Message,
    MessageAgentThought,
    MessageFeedback,
    MessageFile,
    UploadFile,
)
from models.tools import ToolFile
from models.workflow import (
    Workflow,
    WorkflowExecutionStatus,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionOffload,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowRun,
    WorkflowRunTriggeredFrom,
    WorkflowType,
)
from repositories import log_export_queries
from repositories.agent import agent_observability_repository as observability_repository_module
from repositories.agent.agent_observability_repository import (
    AgentLogQueryParams,
    AgentObservabilityQueries,
    AgentStatisticsQueryParams,
    SQLAlchemyAgentObservabilityRepository,
)
from services.agent.log_command_service import AgentLogCommandService
from services.agent.observability_contracts import (
    AgentLogExportCounts,
    AgentLogExportQuery,
    AgentLogQuery,
    AgentObservabilityNotFoundError,
    AgentStatisticsQuery,
)
from services.agent.statistics_service import AgentStatisticsService
from services.entities.log_identity import ConsoleLogIdentity, ConsoleLogIdentitySource
from services.retention.agent.log_export_csv import AgentLogCsvWriter
from tests.helpers.unit.config_override import apply_config_overrides, config_overrides_context
from tests.helpers.unit.model_factories import (
    make_account,
    make_app,
    make_conversation,
    make_end_user,
    make_message,
    make_upload_file,
)


def test_log_message_thoughts_are_page_scoped_batched_and_detached(
    sqlite_session: Session, sqlite_engine: Engine
) -> None:
    app = _agent_observability_service_app()
    conversation = _agent_observability_service_conversation()
    sqlite_session.add_all([app, conversation])
    for index in range(5):
        message = _agent_observability_service_message(
            message_id=f"message-{index}", created_at=datetime(2026, 1, 1) + timedelta(minutes=index)
        )
        activity = AgentToolActivity(
            id=f"run-{index}:call-4",
            run_id=f"run-{index}",
            tool_call_id="call-4",
            tool_name="search",
            status="not_executed",
            error="Quota reached",
            call_limit=ToolCallLimitMetadata(
                tool_identity="provider-operation",
                limit=3,
                used=3,
                execution_status="not_executed",
                reason="call_limit_reached",
            ),
        )
        sqlite_session.add_all(
            [
                message,
                MessageAgentThought(
                    message_id=message.id,
                    position=2,
                    tool="search",
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="account-1",
                    tool_meta_str=json.dumps({AGENT_TOOL_ACTIVITY_META_KEY: activity.model_dump(mode="json")}),
                ),
                MessageAgentThought(
                    message_id=message.id,
                    position=1,
                    tool="legacy",
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by="account-1",
                    observation="3/3 not executed",
                ),
            ]
        )
    sqlite_session.commit()
    thought_queries: list[str] = []

    def capture_thought_query(
        _connection: SQLAlchemyConnection,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        if "FROM message_agent_thoughts" in statement:
            thought_queries.append(statement)

    event.listen(sqlite_engine, "before_cursor_execute", capture_thought_query)
    try:
        repository = AgentObservabilityQueries(sqlite_session)
        payload = repository.list_log_messages(
            app=app,
            agent_id="agent-1",
            conversation_id=conversation.id,
            params=AgentLogQueryParams(limit=2, sources=("console",)),
        )
        assert len(thought_queries) == 1
        response = AgentLogMessageListResponse.model_validate(payload)
        assert [message.id for message in response.data] == ["message-4", "message-3"]
        assert [thought.position for thought in response.data[0].agent_thoughts] == [1, 2]
        assert response.data[0].agent_thoughts[0].tool_activity is None
        activity = response.data[0].agent_thoughts[1].tool_activity
        assert activity is not None
        assert activity.call_limit is not None
        assert activity.tool_call_id == "call-4"
        assert activity.status == "not_executed"
        assert (activity.call_limit.limit, activity.call_limit.used, activity.call_limit.reason) == (
            3,
            3,
            "call_limit_reached",
        )
        assert response.data[0].status == "success"

        thought_queries.clear()
        larger = repository.list_log_messages(
            app=app,
            agent_id="agent-1",
            conversation_id=conversation.id,
            params=AgentLogQueryParams(limit=5, sources=("console",)),
        )
        assert len(thought_queries) == 1
        assert len(larger.data) == 5
        foreign = make_app(app_id=app.id, tenant_id="another-tenant", name="Foreign", mode=AppMode.AGENT_CHAT)
        assert (
            repository._list_agent_thoughts(app=foreign, conversation_id=conversation.id, message_ids=["message-4"])
            == {}
        )
        assert (
            repository._list_agent_thoughts(app=app, conversation_id="another-conversation", message_ids=["message-4"])
            == {}
        )
        sqlite_session.expunge_all()
        assert len(AgentLogMessageListResponse.model_validate(payload).data[0].agent_thoughts) == 2
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", capture_thought_query)


@pytest.mark.parametrize(
    ("sort_by", "sort_order", "expected"),
    [
        ("created_at", "asc", ["c", "d"]),
        ("created_at", "desc", ["c", "b"]),
        ("updated_at", "asc", ["e", "a"]),
        ("updated_at", "desc", ["e", "d"]),
    ],
)
def test_log_message_page_loads_only_selected_messages_and_feedback(
    sqlite_session_factory: sessionmaker[Session], sort_by: str, sort_order: str, expected: list[str]
) -> None:
    """Overlapping selectors and subsecond ties must not duplicate rows or hydrate other pages."""
    start = datetime(2026, 1, 1)
    with sqlite_session_factory.begin() as session:
        session.add_all([_agent_observability_service_app(), _agent_observability_service_conversation()])
        for index, message_id in enumerate("abcde"):
            # The old Console order used epoch seconds, so IDs win over reversed microseconds.
            message = _agent_observability_service_message(
                message_id=message_id, created_at=start + timedelta(microseconds=999999 - index)
            )
            message.updated_at = start + timedelta(seconds=[3, 4, 0, 1, 2][index])
            session.add_all([message, _feedback(message_id=message_id, content=message_id)])
        debugger = _agent_observability_service_message(message_id="debug", created_at=start)
        debugger.invoke_from = InvokeFrom.DEBUGGER
        session.add(debugger)

    loaded_messages: list[str] = []
    loaded_feedbacks: list[str] = []
    with sqlite_session_factory() as session:

        @event.listens_for(session, "loaded_as_persistent")
        def record_loaded(_session: Session, row: object) -> None:
            """Track ORM loads in this read session, including any later-discarded rows."""
            if isinstance(row, Message):
                loaded_messages.append(row.id)
            elif isinstance(row, MessageFeedback):
                loaded_feedbacks.append(row.message_id)

        logs = AgentObservabilityQueries(session)
        params = AgentLogQueryParams(
            page=2, limit=2, sort_by=sort_by, sort_order=sort_order, sources=("console", "webapp", "explore")
        )
        page = logs.list_log_messages(
            app=_agent_observability_service_app(), agent_id="agent-1", conversation_id="conversation-1", params=params
        )
    assert loaded_messages == expected
    assert sorted(loaded_feedbacks) == sorted(expected)
    assert (page.page, page.limit, page.total, page.has_more) == (2, 2, 5, True)
    assert [row.message_id for row in page.data] == expected
    assert [row.feedbacks[0].content for row in page.data] == expected


@pytest.mark.parametrize(
    ("error", "metadata", "outcome", "description"),
    [
        (None, {"agent_stop_confirmed": True}, "stopped", "The Agent execution was stopped."),
        ("native_run_stopped", {}, "stopped", "The Agent execution was stopped."),
        (None, {"agent_stop_requested": True}, "success", "A stop was requested for this Agent run."),
        (None, {"agent_stop_confirmed": "true"}, "success", None),
        (None, {"agent_stop_requested": "false"}, "success", None),
    ],
)
def test_paged_agent_log_preserves_stopped_outcome(
    sqlite_session_factory: sessionmaker[Session],
    error: str | None,
    metadata: dict[str, bool | str],
    outcome: str,
    description: str | None,
) -> None:
    """Read a fresh page so a missing outcome column cannot be masked by a cached message."""
    app = _agent_observability_service_app()
    conversation = _agent_observability_service_conversation()
    message = _agent_observability_service_message()
    message.error = error
    message.message_metadata = json.dumps(metadata)
    with sqlite_session_factory.begin() as session:
        session.add_all([app, conversation, message])

    with sqlite_session_factory() as session:
        page = AgentObservabilityQueries(session).list_log_messages(
            app=app, agent_id="agent-1", conversation_id=conversation.id, params=AgentLogQueryParams()
        )
    assert page.total == 1
    assert page.data[0].status == outcome
    assert page.data[0].error == description
    assert page.data[0].answer == "hi"


def _seed_agent_log_pages(
    sqlite_session_factory: sessionmaker[Session],
) -> tuple[RequestContext, AgentLogQuery, Conversation, Message]:
    """Seed an unread conversation with a matching Workflow execution on page one and a WebApp message on page two."""
    app = _agent_observability_service_app(mode=AppMode.AGENT)
    conversation = _agent_observability_service_conversation()
    execution = _agent_observability_service_node_execution(execution_id=conversation.id)
    message = _agent_observability_service_message(created_at=execution.created_at + timedelta(minutes=1))
    message.invoke_from = InvokeFrom.WEB_APP
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                app,
                Agent(
                    id="agent-1",
                    tenant_id=app.tenant_id,
                    name="Iris",
                    app_id=app.id,
                    created_by="account-1",
                    scope=AgentScope.ROSTER,
                    source=AgentSource.AGENT_APP,
                ),
                conversation,
                message,
                _agent_observability_service_app(app_id="workflow-app-1", mode=AppMode.WORKFLOW),
                _agent_observability_service_workflow_run(),
                _agent_observability_service_workflow_binding(),
                execution,
            ]
        )
    context = RequestContext(
        request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="tenant-1"
    )
    query = AgentLogQuery(
        page=1,
        limit=1,
        keyword=None,
        statuses=(),
        sources=(),
        sort_by="created_at",
        sort_order="asc",
        start=None,
        end=None,
    )
    return context, query, conversation, message


def test_only_an_explicit_read_of_a_webapp_page_marks_the_conversation(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    """A Workflow page and a WebApp query alone both leave the matching conversation unread."""
    context, query, conversation, message = _seed_agent_log_pages(sqlite_session_factory)
    logs = SQLAlchemyAgentObservabilityRepository(
        session_factory=sqlite_session_factory, visible_agent_ids=lambda _: None
    )
    commands = AgentLogCommandService(store=logs)
    workflow_page = logs.list_log_messages(context, "agent-1", conversation.id, query)
    assert AgentLogMessageListResponse.model_validate(workflow_page).data[0].id == conversation.id
    assert not workflow_page.webapp_sources
    commands.mark_console_read(context, workflow_page)

    webapp_page = logs.list_log_messages(context, "agent-1", conversation.id, replace(query, page=2))
    assert AgentLogMessageListResponse.model_validate(webapp_page).data[0].id == message.id
    assert webapp_page.webapp_sources == {InvokeFrom.WEB_APP.value}
    with sqlite_session_factory() as session:
        assert session.get_one(Conversation, conversation.id).read_at is None

    commands.mark_console_read(context, webapp_page)
    with sqlite_session_factory() as session:
        assert session.get_one(Conversation, conversation.id).read_account_id == context.account_id


@pytest.mark.parametrize("descending", [False, True])
def test_log_message_pages_include_a_workflow_execution_once(
    sqlite_session_factory: sessionmaker[Session], descending: bool
) -> None:
    """An execution can share the timestamp of a message across a page boundary in either direction."""
    context, query, conversation, message = _seed_agent_log_pages(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        execution = session.get_one(WorkflowNodeExecutionModel, conversation.id)
        execution.finished_at = message.updated_at
        for message_id, minutes in (("a", -1), ("b", 0), ("z", 1)):
            session.add(
                _agent_observability_service_message(
                    message_id=message_id, created_at=message.updated_at + timedelta(minutes=minutes)
                )
            )

    logs = SQLAlchemyAgentObservabilityRepository(
        session_factory=sqlite_session_factory, visible_agent_ids=lambda _: None
    )
    query = replace(query, limit=2, sort_by="updated_at", sort_order="desc" if descending else "asc")
    pages = [logs.list_log_messages(context, "agent-1", conversation.id, replace(query, page=n)) for n in range(1, 5)]
    expected = ["a", "b", conversation.id, message.id, "z"]
    if descending:
        expected.reverse()
    assert [row.message_id for page in pages for row in page.data] == expected
    assert [(page.total, page.has_more) for page in pages] == [(5, True), (5, True), (5, False), (5, False)]
    assert [len(page.data) for page in pages] == [2, 2, 1, 0]
    assert not pages[-1].webapp_sources


def test_log_detail_rejects_a_runtime_rebound_during_render(sqlite_session_factory: sessionmaker[Session]) -> None:
    """A valid WebApp page cannot mark a conversation read if its Agent switches runtime Apps during rendering."""
    context, query, conversation, message = _seed_agent_log_pages(sqlite_session_factory)
    logs = SQLAlchemyAgentObservabilityRepository(
        session_factory=sqlite_session_factory, visible_agent_ids=lambda _: None
    )
    page = logs.list_log_messages(context, "agent-1", conversation.id, replace(query, page=2))
    assert AgentLogMessageListResponse.model_validate(page).data[0].id == message.id
    with sqlite_session_factory.begin() as session:
        replacement = _agent_observability_service_app(app_id="app-2", mode=AppMode.AGENT)
        session.add(replacement)
        session.get_one(Agent, "agent-1").app_id = replacement.id

    with pytest.raises(AgentObservabilityNotFoundError):
        AgentLogCommandService(store=logs).mark_console_read(context, page)

    with sqlite_session_factory() as session:
        stored = session.get_one(Conversation, conversation.id)
        assert stored.read_at is None
        assert stored.read_account_id is None


def _agent_observability_service_app(
    *, app_id: str = "app-1", name: str = "Iris", mode: AppMode = AppMode.AGENT_CHAT
) -> App:
    return make_app(app_id=app_id, name=name, mode=mode, icon_background="#fff", enable_site=False, enable_api=False)


def _agent_observability_service_conversation(
    *, conversation_id: str = "conversation-1", app_id: str = "app-1"
) -> Conversation:
    return make_conversation(
        conversation_id=conversation_id,
        app_id=app_id,
        mode=AppMode.AGENT_CHAT,
        name="Debug conversation",
        inputs={},
        from_source=ConversationFromSource.CONSOLE,
        from_end_user_id="end-user-1",
    )


def _agent_observability_service_message(
    *,
    message_id: str = "message-1",
    conversation_id: str = "conversation-1",
    app_id: str = "app-1",
    created_at: datetime | None = None,
) -> Message:
    timestamp = created_at or naive_utc_now()
    message = make_message(
        message_id=message_id,
        app_id=app_id,
        conversation_id=conversation_id,
        inputs={},
        query="hello",
        message={},
        answer="hi",
        status=MessageStatus.NORMAL,
        message_unit_price=Decimal(0),
        answer_unit_price=Decimal(0),
        total_price=Decimal("0.0001"),
        currency="USD",
        from_source=ConversationFromSource.CONSOLE,
        from_account_id="account-1",
        invoke_from=_agent_observability_service_InvokeFrom.EXPLORE,
        message_tokens=3,
        answer_tokens=4,
        provider_response_latency=1.25,
    )
    message.created_at = timestamp
    message.updated_at = timestamp
    return message


def _feedback(
    *,
    message_id: str = "message-1",
    conversation_id: str = "conversation-1",
    source: FeedbackFromSource = FeedbackFromSource.USER,
    rating: FeedbackRating = FeedbackRating.LIKE,
    content: str | None = "Useful",
) -> MessageFeedback:
    return MessageFeedback(
        app_id="app-1",
        conversation_id=conversation_id,
        message_id=message_id,
        rating=rating,
        from_source=source,
        content=content,
    )


def _agent_observability_service_workflow_run(*, workflow_type: WorkflowType = WorkflowType.WORKFLOW) -> WorkflowRun:
    created_at = datetime(2026, 7, 21, 7, 0, 19)
    workflow_record = WorkflowRun(
        id="workflow-run-1",
        tenant_id="tenant-1",
        app_id="workflow-app-1",
        workflow_id="workflow-1",
        type=workflow_type,
        triggered_from=WorkflowRunTriggeredFrom.APP_RUN,
        version="v1",
        graph="{}",
        inputs="{}",
        status=WorkflowExecutionStatus.SUCCEEDED,
        outputs="{}",
        error=None,
        elapsed_time=59.93,
        total_tokens=454_064,
        total_steps=1,
        created_by_role=CreatorUserRole.END_USER,
        created_by="end-user-1",
        finished_at=created_at,
    )
    workflow_record.created_at = created_at
    return workflow_record


def _agent_observability_service_node_execution(
    *,
    execution_id: str = "node-execution-1",
    status: WorkflowNodeExecutionStatus = WorkflowNodeExecutionStatus.SUCCEEDED,
) -> WorkflowNodeExecutionModel:
    created_at = datetime(2026, 7, 23, 7, 0, 19, tzinfo=UTC)
    node_record = WorkflowNodeExecutionModel(
        id=execution_id,
        tenant_id="tenant-1",
        app_id="workflow-app-1",
        workflow_id="workflow-1",
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        workflow_run_id="workflow-run-1",
        index=1,
        predecessor_node_id=None,
        node_execution_id=execution_id,
        node_id="node-1",
        node_type="agent",
        title="Agent",
        inputs="{}",
        process_data="{}",
        outputs="{}",
        status=status,
        error=None,
        elapsed_time=59.93,
        execution_metadata=json.dumps(
            {
                "agent_log": {
                    "agent_backend": {
                        "usage": {
                            "prompt_tokens": 451_938,
                            "completion_tokens": 2_126,
                            "total_tokens": 454_064,
                            "total_price": "2.323470",
                            "currency": "USD",
                            "latency": 59.93,
                        }
                    }
                }
            }
        ),
        created_by_role=CreatorUserRole.END_USER,
        created_by="end-user-1",
        finished_at=None,
    )
    node_record.created_at = created_at
    return node_record


def _agent_observability_service_workflow_binding(
    *, app_id: str = "workflow-app-1", binding_id: str | None = None, node_id: str = "node-1"
) -> WorkflowAgentNodeBinding:
    return WorkflowAgentNodeBinding(
        id=binding_id or f"binding-{app_id}-{node_id}",
        tenant_id="tenant-1",
        app_id=app_id,
        workflow_id="workflow-1",
        workflow_version="v1",
        node_id=node_id,
        binding_type=WorkflowAgentBindingType.ROSTER_AGENT,
        agent_id="agent-1",
        current_snapshot_id="snapshot-1",
        node_job_config=WorkflowNodeJobConfig(),
        created_by="account-1",
    )


# spec: agent-v2-conversation-runtime/hide-an-unavailable-caller-name
def test_caller_display_lookup_is_batched_scoped_and_fails_closed(
    sqlite_session_factory: sessionmaker[Session], sqlite_engine: Engine
) -> None:
    """Resolve the same visible inline caller and its signed image only once for the page."""
    context = RequestContext("request", None, "reader", "tenant-1")
    ids = ("first", "second", "bad-icon", "hidden", "other-target", "other-tenant", "foreign-caller", "missing")
    with sqlite_session_factory.begin() as session:
        icon = make_upload_file(mime_type="image/png", extension="png")
        session.add(icon)
        inline = Agent(
            tenant_id="tenant-1",
            name="Inline",
            scope=AgentScope.WORKFLOW_ONLY,
            source=AgentSource.WORKFLOW,
            icon_type=AgentIconType.IMAGE,
            icon=icon.id,
        )
        icon_id = icon.id
        restricted = Agent(tenant_id="tenant-1", name="Private", scope=AgentScope.ROSTER, source=AgentSource.ROSTER)
        foreign = Agent(tenant_id="tenant-2", name="Private", scope=AgentScope.ROSTER, source=AgentSource.ROSTER)
        foreign_icon = make_upload_file(tenant_id="tenant-2", mime_type="image/png", extension="png")
        bad_icon = Agent(
            tenant_id="tenant-1",
            name="Bad icon",
            scope=AgentScope.ROSTER,
            source=AgentSource.ROSTER,
            icon_type=AgentIconType.IMAGE,
            icon=foreign_icon.id,
        )
        session.add_all((inline, restricted, foreign, foreign_icon, bad_icon))
        session.flush()
        parent_ids = {
            "hidden": restricted.id,
            "foreign-caller": foreign.id,
            "missing": "removed",
            "bad-icon": bad_icon.id,
        }
        visible = {inline.id, foreign.id, bad_icon.id}
        for key in (*ids, "off-page"):
            session.add(
                AgentCallContext(
                    id=key,
                    tenant_id="tenant-2" if key == "other-tenant" else "tenant-1",
                    app_id="workflow-app",
                    parent_agent_id=parent_ids.get(key, inline.id),
                    principal_kind="account",
                    principal_id="initiator",
                    surface="workflow",
                    target_kind="dify",
                    target_id="other" if key == "other-target" else "target",
                )
            )

    queries: list[str] = []

    def capture(_connection: SQLAlchemyConnection, _cursor: object, sql: str, *_args: object) -> None:
        if "FROM agent_call_contexts" in sql or "FROM upload_files" in sql:
            queries.append(sql)

    repository = SQLAlchemyAgentObservabilityRepository(
        session_factory=sqlite_session_factory, visible_agent_ids=lambda _: visible
    )
    event.listen(sqlite_engine, "before_cursor_execute", capture)
    try:
        callers = repository._caller_displays(context, "target", ids)
        assert set(callers) == {"first", "second", "bad-icon"}
        assert callers["bad-icon"].name == "Bad icon"
        assert callers["bad-icon"].icon is None
        assert callers["first"] == callers["second"]
        assert callers["first"].name == "Inline"
        url = callers["first"].icon
        assert url is not None
        parsed = urlsplit(url)
        assert parsed.path == f"/files/{icon_id}/file-preview"
        query = parse_qs(parsed.query)
        assert file_helpers.verify_file_signature(
            upload_file_id=icon_id,
            timestamp=query["timestamp"][0],
            nonce=query["nonce"][0],
            sign=query["sign"][0],
        )
        visible.clear()
        assert repository._caller_displays(context, "target", ids) == {}
        assert len(queries) == 2
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", capture)

    def unavailable(_context: RequestContext) -> set[str]:
        raise TimeoutError

    denied = SQLAlchemyAgentObservabilityRepository(
        session_factory=sqlite_session_factory, visible_agent_ids=unavailable
    )
    assert denied._caller_displays(context, "target", ids) == {}


class TestAgentObservabilityQueriesCases:
    @staticmethod
    def test_resolve_source_accepts_frontend_aliases() -> None:
        assert AgentObservabilityQueries.resolve_source(None) is None
        assert AgentObservabilityQueries.resolve_source("all") is None
        assert AgentObservabilityQueries.resolve_source("console") == _agent_observability_service_InvokeFrom.EXPLORE
        assert AgentObservabilityQueries.resolve_source("api") == _agent_observability_service_InvokeFrom.SERVICE_API
        assert AgentObservabilityQueries.resolve_source("web_app") == _agent_observability_service_InvokeFrom.WEB_APP

        with pytest.raises(ValueError, match="Unsupported source"):
            AgentObservabilityQueries.resolve_source("unknown")

    @staticmethod
    def test_resolve_source_filter_accepts_structured_sources() -> None:
        assert AgentObservabilityQueries.resolve_source_filter(None).kind == "all"
        assert AgentObservabilityQueries.resolve_source_filter("webapp").kind == "webapp"
        assert AgentObservabilityQueries.resolve_source_filter("webapp:app-1").app_id == "app-1"

        workflow_app_filter = AgentObservabilityQueries.resolve_source_filter("workflow:app-2")
        assert workflow_app_filter.kind == "workflow"
        assert workflow_app_filter.app_id == "app-2"
        assert workflow_app_filter.workflow_id is None

        workflow_filter = AgentObservabilityQueries.resolve_source_filter("workflow:app-2:workflow-1:v1:node-1")
        assert workflow_filter.kind == "workflow"
        assert workflow_filter.app_id == "app-2"
        assert workflow_filter.workflow_id == "workflow-1"
        assert workflow_filter.workflow_version == "v1"
        assert workflow_filter.node_id == "node-1"

        timestamp_version_filter = AgentObservabilityQueries.resolve_source_filter(
            "workflow:app-2:workflow-1:2026-07-06 02:17:12.910515:node-1"
        )
        assert timestamp_version_filter.workflow_version == "2026-07-06 02:17:12.910515"
        assert timestamp_version_filter.node_id == "node-1"

        legacy_filter = AgentObservabilityQueries.resolve_source_filter("console")
        assert legacy_filter.kind == "webapp"
        assert legacy_filter.invoke_from == _agent_observability_service_InvokeFrom.EXPLORE

        with pytest.raises(ValueError, match="Unsupported source"):
            AgentObservabilityQueries.resolve_source_filter("workflow:")
        with pytest.raises(ValueError, match="Unsupported source"):
            AgentObservabilityQueries.resolve_source_filter("workflow:app-2:incomplete")

    @staticmethod
    def test_resolve_source_filters_accepts_multiple_structured_sources() -> None:
        filters = AgentObservabilityQueries.resolve_source_filters(
            ("webapp:app-1", "workflow:app-2:workflow-1:v1:node-1")
        )

        assert [source_filter.kind for source_filter in filters] == ["webapp", "workflow"]
        assert filters[0].app_id == "app-1"
        assert filters[1].node_id == "node-1"
        assert AgentObservabilityQueries.resolve_source_filters(())[0].kind == "all"
        assert AgentObservabilityQueries.resolve_source_filters(("all", "webapp:app-1"))[0].kind == "all"

    @staticmethod
    def test_statistics_all_source_includes_debugger_messages() -> None:
        source_filter = AgentObservabilityQueries.resolve_source_filter("all")

        scope_sql = AgentObservabilityQueries._statistics_webapp_message_scope_sql(source_filter)

        assert "m.app_id = :app_id" in scope_sql
        assert "m.invoke_from != :debugger" not in scope_sql

    @staticmethod
    def test_statistics_explicit_source_filters_invoke_from() -> None:
        source_filter = AgentObservabilityQueries.resolve_source_filter("debugger")

        scope_sql = AgentObservabilityQueries._statistics_webapp_message_scope_sql(source_filter)

        assert "m.invoke_from = :source" in scope_sql

    @staticmethod
    def test_workflow_metadata_numeric_sql_supports_postgresql_and_mysql(monkeypatch: pytest.MonkeyPatch) -> None:
        apply_config_overrides(monkeypatch, DB_TYPE="postgresql")

        postgres_sql = AgentObservabilityQueries._workflow_execution_metadata_numeric_sql(
            ("agent_log", "agent_backend", "usage", "total_tokens"), "BIGINT"
        )

        assert "CAST(wne.execution_metadata AS JSONB)" in postgres_sql
        assert "#>> '{agent_log,agent_backend,usage,total_tokens}'" in postgres_sql

        apply_config_overrides(monkeypatch, DB_TYPE="mysql")

        mysql_sql = AgentObservabilityQueries._workflow_execution_metadata_numeric_sql(("total_tokens",), "BIGINT")

        assert "JSON_EXTRACT(wne.execution_metadata, '$.total_tokens')" in mysql_sql
        assert " AS UNSIGNED)" in mysql_sql

    @staticmethod
    @pytest.mark.usefixtures("_statistics_sql")
    def test_workflow_statistics_include_run_without_message(sqlite_session: Session) -> None:
        sqlite_session.add_all(
            [
                _agent_observability_service_app(app_id="workflow-app-1", mode=AppMode.WORKFLOW),
                _agent_observability_service_workflow_run(),
                _agent_observability_service_node_execution(),
                _agent_observability_service_workflow_binding(),
            ]
        )
        sqlite_session.commit()

        rows = AgentObservabilityQueries(sqlite_session).load_daily_statistics(
            app=_agent_observability_service_app(app_id="agent-app"),
            agent_id="agent-1",
            params=AgentStatisticsQueryParams(source="workflow:workflow-app-1"),
        )
        assert not rows.webapp
        assert not rows.chatflow
        day = rows.workflow["2026-07-21"]
        assert day.message_count == 1
        assert day.conversation_count == 1
        assert day.end_user_count == 1
        assert day.token_count == 454_064
        assert day.total_price == Decimal("2.323470")

    @staticmethod
    def test_apply_status_filter_accepts_multiple_statuses() -> None:
        stmt = select(Message)

        result = AgentObservabilityQueries._apply_status_filter(stmt, ("success", "failed", "paused"))

        assert isinstance(result, Select)
        assert len(result._where_criteria) == 1
        with pytest.raises(ValueError, match="Unsupported status"):
            AgentObservabilityQueries._apply_status_filter(select(Message), ("unknown",))

    @staticmethod
    def test_list_logs_sorts_by_requested_field(monkeypatch: pytest.MonkeyPatch, sqlite_session: Session) -> None:
        service = AgentObservabilityQueries(sqlite_session)
        app = _agent_observability_service_app()
        rows = [
            {"id": "old", "source": {"id": "webapp:app-1"}, "created_at": 10, "updated_at": 100, "is_sub_agent": False},
            {"id": "new", "source": {"id": "webapp:app-1"}, "created_at": 20, "updated_at": 50, "is_sub_agent": False},
        ]
        monkeypatch.setattr(service, "_list_webapp_conversation_logs", lambda **kwargs: rows)
        monkeypatch.setattr(service, "_list_workflow_conversation_logs", lambda **kwargs: [])

        payload = service.list_logs(
            app=app,
            agent_id="agent-1",
            params=AgentLogQueryParams(sources=("webapp:app-1",), sort_by="created_at", sort_order="asc"),
        )

        assert [item["id"] for item in payload["data"]] == ["old", "new"]

    @staticmethod
    def test_list_logs_keeps_filter_ids_and_resolves_session_ids_within_each_source(sqlite_session: Session) -> None:
        """Resolve each end user in the owning app and tenant, even when another source or account shares the ID."""
        app = _agent_observability_service_app(mode=AppMode.AGENT)
        host = _agent_observability_service_app(app_id="workflow-app-1", mode=AppMode.WORKFLOW)
        customer = make_end_user(app_id=app.id, end_user_type=EndUserType.SERVICE_API, session_id=" customer-001 ")
        visitor = make_end_user(
            end_user_id="d653b0af-e245-4d40-9dcc-5581459c0d5d", app_id=host.id, session_id="workflow-001"
        )
        foreign = make_end_user(end_user_id="foreign", tenant_id="other-tenant", app_id=host.id, session_id="private")
        conversation = make_conversation(
            mode=AppMode.AGENT,
            from_source=ConversationFromSource.API,
            from_end_user_id=customer.id,
            invoke_from=InvokeFrom.SERVICE_API,
        )
        message = make_message(
            query="hello",
            message={},
            answer="hi",
            from_source=ConversationFromSource.API,
            from_end_user_id=customer.id,
            invoke_from=InvokeFrom.SERVICE_API,
        )
        sqlite_session.add_all([app, host, customer, visitor, foreign, conversation, message])
        sqlite_session.add_all(
            [_agent_observability_service_workflow_run(), _agent_observability_service_workflow_binding()]
        )
        for execution_id, role, creator in (
            ("host-user", CreatorUserRole.END_USER, visitor.id),
            ("different-app", CreatorUserRole.END_USER, customer.id),
            ("different-tenant", CreatorUserRole.END_USER, foreign.id),
            ("missing-user", CreatorUserRole.END_USER, "deleted"),
            ("member", CreatorUserRole.ACCOUNT, visitor.id),
        ):
            execution = _agent_observability_service_node_execution(execution_id=execution_id)
            execution.created_by_role = role
            execution.created_by = creator
            sqlite_session.add(execution)
        sqlite_session.flush()

        queries = AgentObservabilityQueries(sqlite_session)
        payload = queries.list_logs(app=app, agent_id="agent-1", params=AgentLogQueryParams())
        rows = AgentLogListResponse.model_validate(payload).data
        assert {row.id: (row.end_user_id, row.end_user_session_id, row.account_id) for row in rows} == {
            conversation.id: (customer.id, " customer-001 ", None),
            "host-user": (visitor.id, "workflow-001", None),
            "different-app": (customer.id, None, None),
            "different-tenant": (foreign.id, None, None),
            "missing-user": ("deleted", None, None),
            "member": (None, None, visitor.id),
        }

        filtered = queries.list_logs(
            app=app, agent_id="agent-1", params=AgentLogQueryParams(end_user_ids=(visitor.id,))
        )
        assert [row["id"] for row in filtered["data"]] == ["host-user"]

    @staticmethod
    @pytest.mark.parametrize(
        ("sources", "webapp_wins"),
        [
            ((), False),
            (("webapp:app-1", "workflow:workflow-app-1"), False),
            (("workflow", "webapp:app-1"), True),
            (("web", "workflow", "console"), False),
            (("workflow", "web", "workflow:other-app"), True),
        ],
    )
    def test_list_log_messages_deduplicates_by_last_matching_source(
        sqlite_session_factory: sessionmaker[Session], sources: tuple[str, ...], webapp_wins: bool
    ) -> None:
        """An execution and a message sharing an ID contribute only the winning source's data and receipt."""
        context, query, conversation, message = _seed_agent_log_pages(sqlite_session_factory)
        with sqlite_session_factory.begin() as session:
            collision = _agent_observability_service_message(
                message_id=conversation.id, created_at=message.created_at - timedelta(minutes=2)
            )
            collision.invoke_from = InvokeFrom.WEB_APP
            session.add_all([collision, _feedback(message_id=collision.id)])

        logs = SQLAlchemyAgentObservabilityRepository(
            session_factory=sqlite_session_factory, visible_agent_ids=lambda _: None
        )
        page = logs.list_log_messages(context, "agent-1", conversation.id, replace(query, sources=sources))
        assert (page.page, page.limit, page.total, page.has_more) == (1, 1, 2, True)
        assert page.webapp_sources == ({InvokeFrom.WEB_APP.value} if webapp_wins else set())
        (winner,) = page.data
        assert winner.message_id == conversation.id
        assert winner.feedback_enabled is webapp_wins
        assert bool(winner.feedbacks) is webapp_wins
        assert winner.query == ("hello" if webapp_wins else "Agent")

    @staticmethod
    def test_count_export_logs_matches_both_sources_and_deduplicates_overlapping_filters(
        sqlite_session: Session,
    ) -> None:
        app = _agent_observability_service_app()
        workflow_app = _agent_observability_service_app(app_id="workflow-app-1", mode=AppMode.WORKFLOW)
        timestamp = datetime(2026, 7, 23, 7, 0, 19)
        account_execution = _agent_observability_service_node_execution(execution_id="account-execution")
        account_execution.created_by_role = CreatorUserRole.ACCOUNT
        debug_message = _agent_observability_service_message(message_id="debug-message", created_at=timestamp)
        debug_message.invoke_from = InvokeFrom.DEBUGGER
        sqlite_session.add_all(
            [
                app,
                workflow_app,
                _agent_observability_service_conversation(),
                _agent_observability_service_message(created_at=timestamp),
                _agent_observability_service_message(message_id="second-message", created_at=timestamp),
                debug_message,
                _agent_observability_service_workflow_run(),
                _agent_observability_service_node_execution(),
                account_execution,
                _agent_observability_service_workflow_binding(),
            ]
        )
        sqlite_session.flush()
        queries = AgentObservabilityQueries(sqlite_session)

        assert queries.count_export_logs(
            app=app, agent_id="agent-1", params=AgentLogQueryParams()
        ) == AgentLogExportCounts(log_count=3, row_count=4)
        for source in ("webapp:", "webapp:invalid", "workflow:"):
            with pytest.raises(ValueError, match="Invalid structured log source ID"):
                queries.count_export_logs(
                    app=app, agent_id="agent-1", params=AgentLogQueryParams(sources=("all", source))
                )
        assert queries.count_export_logs(
            app=app,
            agent_id="agent-1",
            params=AgentLogQueryParams(
                sources=("webapp", "console", "workflow", "workflow"),
                end_user_ids=("end-user-1",),
                start=timestamp,
            ),
        ) == AgentLogExportCounts(log_count=2, row_count=3)
        assert queries.count_export_logs(
            app=app, agent_id="agent-1", params=AgentLogQueryParams(end=timestamp)
        ) == AgentLogExportCounts(log_count=0, row_count=0)

    @staticmethod
    @pytest.mark.parametrize(
        "retry_page", [None, "ids", "rows"], ids=["baseline", "staging-conflict", "batch-disconnect"]
    )
    def test_write_agent_log_csv_matches_preview_across_sources_and_batches(
        sqlite_session_factory: sessionmaker[Session],
        sqlite_engine: Engine,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        retry_page: str | None,
    ) -> None:
        """Keep the mixed-source CSV ordered and complete when staging or a batch is retried."""
        monkeypatch.setattr(observability_repository_module, "_LOG_EXPORT_BATCH_SIZE", 2)
        timestamp = datetime(2026, 7, 23, 7, 0, 19)
        app = _agent_observability_service_app(mode=AppMode.AGENT)
        workflow_app = _agent_observability_service_app(app_id="workflow-app-1", mode=AppMode.WORKFLOW)
        agent = Agent(
            id="agent-1",
            tenant_id=app.tenant_id,
            name="Iris",
            app_id=app.id,
            created_by="account-1",
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
        )
        message = _agent_observability_service_message(created_at=timestamp)
        message.query = "=1+1"
        debug_message = _agent_observability_service_message(message_id="debug-message", created_at=timestamp)
        debug_message.invoke_from = InvokeFrom.DEBUGGER
        execution = _agent_observability_service_node_execution()
        execution.created_at = datetime(2026, 7, 23, 7, 0, 18)
        execution.inputs = json.dumps(
            {
                "agent_backend_request": {
                    "composition": {"layers": [{"name": "user_prompt", "config": {"text": "Workflow question"}}]}
                }
            }
        )
        execution.outputs = '{"output":"Workflow answer"}'
        account_execution = _agent_observability_service_node_execution(execution_id="account-execution")
        account_execution.created_at = datetime(2026, 7, 23, 7, 0, 20)
        account_execution.created_by_role = CreatorUserRole.ACCOUNT
        account_execution.created_by = "account-1"
        old_feedback = _feedback(rating=FeedbackRating.DISLIKE)
        old_feedback.updated_at = timestamp
        latest_feedback = _feedback(content="Useful, thanks!\nI have a follow-up.")
        latest_feedback.updated_at = datetime(2026, 7, 23, 7, 1)
        with sqlite_session_factory.begin() as session:
            session.add_all(
                [
                    app,
                    workflow_app,
                    agent,
                    make_end_user(session_id="customer-001"),
                    _agent_observability_service_conversation(),
                    message,
                    debug_message,
                    _agent_observability_service_message(message_id="old-message", created_at=datetime(2025, 7, 23)),
                    old_feedback,
                    latest_feedback,
                    _feedback(source=FeedbackFromSource.ADMIN, content="Operator feedback"),
                    _agent_observability_service_workflow_run(),
                    _agent_observability_service_workflow_binding(),
                    execution,
                    account_execution,
                ]
            )
        logs = SQLAlchemyAgentObservabilityRepository(
            session_factory=sqlite_session_factory, visible_agent_ids=lambda _: None
        )
        context = RequestContext(
            request_id="request-1", trace_id=None, account_id="account-1", active_workspace_id="tenant-1"
        )
        filters = AgentLogExportQuery(
            sources=("webapp", "console", "workflow"),
            end_user_ids=("end-user-1",),
            account_ids=("account-1",),
            start="2026-07-23 07:00",
            end="2026-07-23 07:01",
        )
        assert logs.count_export_logs(context, agent.id, filters) == AgentLogExportCounts(log_count=3, row_count=3)
        resolved_filters = logs.resolve_log_export_filters(context, agent.id, filters)
        writer = AgentLogCsvWriter(logs=logs)
        output = StringIO(newline="")
        assert writer.write_csv(context, agent.id, filters=resolved_filters, output=output) == 3
        with sqlite_session_factory() as session:
            assert session.get_one(Conversation, message.conversation_id).read_at is None

        if retry_page is not None:
            progress: list[int] = []
            staging_attempts: list[int] = []
            detail_attempts: list[tuple[str, tuple[object, ...], int]] = []
            connections: list[object] = []
            monkeypatch.setattr(log_export_queries, "sleep", lambda _delay: None)
            monkeypatch.setattr(
                log_export_queries, "_log_export_requires_standby", lambda _session: retry_page == "rows"
            )

            @contextmanager
            def partial_scratch_file(*, mode: str, encoding: str) -> Generator[TextIO]:
                assert mode == "w+t"
                with TemporaryFile(mode="w+t", encoding=encoding) as scratch:
                    write_lines = scratch.writelines

                    def interrupt_first_write(lines: Iterable[str]) -> None:
                        staging_attempts.append(len(progress))
                        if len(staging_attempts) == 1:
                            scratch.write(next(iter(lines)))
                            assert scratch.tell() > 0
                            error = postgres_errors.SerializationFailure(
                                "canceling statement due to conflict with recovery"
                            )
                            error.__setstate__({"pgcode": "40001"})
                            raise OperationalError(None, None, error)
                        assert scratch.tell() == 0
                        assert scratch.read(1) == ""
                        write_lines(lines)

                    monkeypatch.setattr(scratch, "writelines", interrupt_first_write)
                    yield scratch

            def interrupt_second_batch(
                connection: SQLAlchemyConnection,
                _cursor: object,
                statement: str,
                parameters: tuple[object, ...],
                _context: object,
                _executemany: object,
            ) -> None:
                if "workflow_node_executions.id IN" not in statement:
                    return
                detail_attempts.append((statement, parameters, len(progress)))
                connections.append(connection.connection.dbapi_connection)
                if len(detail_attempts) == 2:
                    error = PostgresOperationalError("connection reset by peer")
                    raise OperationalError(statement, parameters, error, connection_invalidated=True)

            if retry_page == "ids":
                monkeypatch.setattr(observability_repository_module, "TemporaryFile", partial_scratch_file)
            else:
                event.listen(sqlite_engine, "before_cursor_execute", interrupt_second_batch)
            retried_csv = StringIO(newline="")
            try:
                assert (
                    writer.write_csv(
                        context, agent.id, filters=resolved_filters, output=retried_csv, report_rows=progress.append
                    )
                    == 3
                )
            finally:
                if retry_page == "rows":
                    event.remove(sqlite_engine, "before_cursor_execute", interrupt_second_batch)

            if retry_page == "ids":
                assert staging_attempts == [0, 0]
                reason = "recovery conflict"
            else:
                assert detail_attempts[1] == detail_attempts[2]
                assert detail_attempts[1][2] == 2
                assert connections[1] is not connections[2]
                reason = "standby disconnect"
            assert progress == [1, 2, 3]
            assert retried_csv.getvalue() == output.getvalue()
            assert (
                f"Retrying agent log export page after PostgreSQL {reason}: agent=agent-1 page={retry_page}"
                in caplog.text
            )

        assert output.getvalue().startswith("\ufeff")
        reader = csv.DictReader(StringIO(output.getvalue().removeprefix("\ufeff")))
        assert reader.fieldnames == [
            "app_type",
            "end_user_id",
            "account_id",
            "conversation_id",
            "message_id",
            "created_at",
            "user_input",
            "app_response",
            "feedback_rating",
            "feedback_content",
            "status",
            "source",
            "agent_id",
        ]
        rows = {row["message_id"]: row for row in reader}

        assert list(rows) == [execution.id, message.id, account_execution.id]
        assert rows[message.id]["source"] == "WebApp"
        assert rows[execution.id]["source"] == rows[account_execution.id]["source"] == "Workflow"
        assert all(row["agent_id"] == agent.id and row["app_type"] == "New Agent" for row in rows.values())
        webapp = rows[message.id]
        assert webapp["end_user_id"] == "customer-001"
        assert webapp["message_id"] == message.id
        assert webapp["conversation_id"] == message.conversation_id
        assert webapp["created_at"] == "2026-07-23T07:00:19+00:00"
        assert webapp["user_input"] == "'=1+1"
        assert webapp["app_response"] == "hi"
        assert webapp["feedback_rating"] == "like"
        assert webapp["feedback_content"] == "Useful, thanks!\nI have a follow-up."
        workflow = rows[execution.id]
        assert workflow["end_user_id"] == "customer-001"
        assert workflow["conversation_id"] == workflow["message_id"] == execution.id
        assert workflow["user_input"] == "Workflow question"
        assert workflow["app_response"] == "Workflow answer"
        assert workflow["feedback_rating"] == workflow["feedback_content"] == ""
        assert rows[account_execution.id]["account_id"] == "account-1"
        assert rows[account_execution.id]["end_user_id"] == ""

    @staticmethod
    def test_search_log_identities_matches_both_sources_and_excludes_unrelated_identities(
        sqlite_session: Session,
    ) -> None:
        app = _agent_observability_service_app()
        workflow_app = _agent_observability_service_app(app_id="workflow-app-1", mode=AppMode.WORKFLOW)
        web_user = make_end_user(end_user_id="d653b0af-e245-4d40-9dcc-5581459c0d5d", session_id="customer-001")
        workflow_user = make_end_user(end_user_id="workflow-user", session_id="workflow-001")
        debug_user = make_end_user(end_user_id="debug-user", session_id="debug-001")
        account = make_account(account_id="fb08850e-415d-4dd0-9daf-47ef2d146791", name="Operator-001")
        account_user = make_end_user(end_user_id=account.id, session_id="account-001")
        foreign_account = make_account(account_id="foreign-account", name="Foreign-001", email="foreign@example.com")
        foreign_app = _agent_observability_service_app(app_id="foreign-app")
        foreign_app.tenant_id = "other-tenant"
        foreign_conversation = _agent_observability_service_conversation(
            conversation_id="foreign-conversation", app_id=foreign_app.id
        )
        foreign_conversation.from_end_user_id = None
        foreign_conversation.from_account_id = foreign_account.id
        foreign_user = make_end_user(end_user_id="foreign-user", tenant_id="other-tenant", session_id="foreign-001")
        unrelated_user = make_end_user(end_user_id="unrelated-user", session_id="unrelated-001")

        web_conversation = _agent_observability_service_conversation()
        web_conversation.from_end_user_id = web_user.id
        debug_conversation = _agent_observability_service_conversation(conversation_id="debug-conversation")
        debug_conversation.from_end_user_id = debug_user.id
        debug_message = _agent_observability_service_message(
            message_id="debug-message", conversation_id=debug_conversation.id
        )
        debug_message.invoke_from = InvokeFrom.DEBUGGER

        executions = []
        for user in (web_user, workflow_user, account_user, foreign_user):
            execution = _agent_observability_service_node_execution(execution_id=f"execution-{user.id}")
            execution.created_by = user.id
            execution.created_by_role = CreatorUserRole.ACCOUNT if user is account_user else CreatorUserRole.END_USER
            executions.append(execution)
        sqlite_session.add_all(
            [
                app,
                workflow_app,
                web_user,
                workflow_user,
                debug_user,
                account,
                account_user,
                foreign_account,
                foreign_app,
                foreign_conversation,
                _agent_observability_service_message(
                    message_id="foreign-message", conversation_id=foreign_conversation.id, app_id=foreign_app.id
                ),
                foreign_user,
                unrelated_user,
                web_conversation,
                debug_conversation,
                _agent_observability_service_message(),
                debug_message,
                _agent_observability_service_workflow_run(),
                _agent_observability_service_workflow_binding(),
                *executions,
            ]
        )
        sqlite_session.flush()
        queries = AgentObservabilityQueries(sqlite_session)
        web_option = ConsoleLogIdentity(web_user.id, "customer-001", ConsoleLogIdentitySource.END_USER)
        workflow_option = ConsoleLogIdentity(workflow_user.id, "workflow-001", ConsoleLogIdentitySource.END_USER)
        account_option = ConsoleLogIdentity(account.id, account.name, ConsoleLogIdentitySource.ACCOUNT)

        assert queries.search_log_identities(app=app, agent_id="agent-1", keyword="001") == (
            web_option,
            workflow_option,
            account_option,
        )
        assert queries.search_log_identities(app=app, agent_id="agent-1", keyword="CUSTOMER") == (web_option,)
        assert queries.search_log_identities(app=app, agent_id="agent-1", keyword=web_user.id) == (web_option,)
        assert queries.search_log_identities(app=app, agent_id="agent-1", keyword=account.id) == (account_option,)
        assert queries.search_log_identities(app=app, agent_id="agent-1", keyword="%") == ()

    @staticmethod
    @pytest.mark.parametrize(
        "mismatch", ["tenant", "target", "temporary", "external", "context", "message", "app", "deleted", "debugger"]
    )
    # spec: agent-v2-conversation-runtime/reject-an-unrelated-delegation
    def test_unverified_or_hidden_child_message_cannot_enter_default_logs(
        sqlite_session: Session, mismatch: str
    ) -> None:
        """An untrusted association must grant neither a conversation nor access to its messages."""
        app = _agent_observability_service_app()
        conversation = _agent_observability_service_conversation()
        conversation.is_deleted = mismatch == "deleted"
        message = _agent_observability_service_message(app_id="other-app" if mismatch == "app" else app.id)
        message.invoke_from = InvokeFrom.DEBUGGER if mismatch == "debugger" else None
        call = AgentCall(
            id="other-message" if mismatch == "message" else message.id,
            tenant_id="other-tenant" if mismatch == "tenant" else app.tenant_id,
            parent_run_id="parent",
            root_run_id="root",
            target_kind=mismatch if mismatch in {"temporary", "external"} else "dify",
            target_id="other-agent" if mismatch == "target" else "agent-1",
            context_id="other-context" if mismatch == "context" else conversation.id,
            idempotency_digest="digest",
            request_fingerprint="fingerprint",
            status="succeeded",
        )
        sqlite_session.add_all([app, conversation, message, call])
        sqlite_session.flush()
        queries = AgentObservabilityQueries(sqlite_session)
        params = AgentLogQueryParams()
        assert queries.list_logs(app=app, agent_id="agent-1", params=params)["total"] == 0
        detail = queries.list_log_messages(app=app, agent_id="agent-1", conversation_id=conversation.id, params=params)
        assert detail.data == ()

    @staticmethod
    def test_list_webapp_conversation_logs_includes_feedback_rates(sqlite_session: Session) -> None:
        timestamp = datetime(2026, 7, 23, 7, 0, 19)
        app = _agent_observability_service_app(name="Agent WebApp")
        conversation = _agent_observability_service_conversation()
        conversation.name = "Feedback conversation"
        conversation.from_end_user_id = None
        conversation.from_account_id = "account-1"
        first_message = _agent_observability_service_message(created_at=timestamp)
        second_message = _agent_observability_service_message(message_id="message-2", created_at=timestamp)
        sqlite_session.add_all(
            [
                app,
                conversation,
                first_message,
                second_message,
                _feedback(message_id=first_message.id),
                _feedback(message_id=second_message.id, rating=FeedbackRating.DISLIKE),
                _feedback(message_id=first_message.id, source=FeedbackFromSource.ADMIN),
            ]
        )
        sqlite_session.commit()
        service = AgentObservabilityQueries(sqlite_session)

        rows = service._list_webapp_conversation_logs(
            app=app,
            agent_id="agent-1",
            params=AgentLogQueryParams(),
            source_filter=AgentObservabilityQueries.resolve_source_filter("webapp"),
        )

        assert rows[0]["user_rate"] == 0.5
        assert rows[0]["is_sub_agent"] is False
        assert rows[0]["operation_rate"] == 1.0
        assert rows[0]["account_id"] == "account-1"

    @staticmethod
    @pytest.mark.parametrize("source_identity", ["persisted-binding", "source-version", "unique-legacy-binding"])
    def test_nested_agent_logs_and_messages_keep_source_identity(sqlite_session: Session, source_identity: str) -> None:
        source_app = _agent_observability_service_app(
            app_id="workflow-app-1", name="Source workflow", mode=AppMode.WORKFLOW
        )
        source = Workflow(
            id="workflow-1",
            tenant_id="tenant-1",
            app_id=source_app.id,
            type=WorkflowType.WORKFLOW,
            version="v1",
            graph="{}",
            _features="{}",
            created_by="account-1",
        )
        run = _agent_observability_service_workflow_run()
        run.app_id, run.workflow_id, run.version = "caller-app", "caller-workflow", "caller-version"
        execution = _agent_observability_service_node_execution()
        execution.triggered_from = WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
        binding = _agent_observability_service_workflow_binding()
        if source_identity == "persisted-binding":
            execution.process_data = json.dumps({"workflow_agent_binding_id": binding.id})
        unused_binding = _agent_observability_service_workflow_binding(binding_id="unused-binding")
        unused_binding.workflow_version = "v2"
        sqlite_session.add_all([source_app, run, execution, binding])
        if source_identity != "unique-legacy-binding":
            sqlite_session.add_all([source, unused_binding])
        sqlite_session.commit()
        service = AgentObservabilityQueries(sqlite_session)
        params = AgentLogQueryParams(sources=("workflow:workflow-app-1",))

        logs = service.list_logs(
            app=_agent_observability_service_app(app_id="agent-app"), agent_id="agent-1", params=params
        )
        messages = service.list_log_messages(
            app=_agent_observability_service_app(app_id="agent-app"),
            agent_id="agent-1",
            conversation_id=execution.id,
            params=params,
        )

        assert logs["total"] == messages.total == 1
        assert logs["data"][0]["id"] == messages.data[0].message_id == execution.id
        assert logs["data"][0]["source"]["id"] == "workflow:workflow-app-1:workflow-1:v1:node-1"
        assert messages.data[0].total_tokens == 454_064
        for source_filter in ("workflow:caller-app", "workflow:workflow-app-1:workflow-1:v2:node-1"):
            params = AgentLogQueryParams(sources=(source_filter,))
            assert (
                service.list_logs(
                    app=_agent_observability_service_app(app_id="agent-app"), agent_id="agent-1", params=params
                )["total"]
                == 0
            )
            assert (
                service.list_log_messages(
                    app=_agent_observability_service_app(app_id="agent-app"),
                    agent_id="agent-1",
                    conversation_id=execution.id,
                    params=params,
                ).total
                == 0
            )

        if source_identity == "unique-legacy-binding":
            # Without a captured binding or source Workflow, another Agent/version
            # makes attribution ambiguous, even when filtering for only agent-1.
            unused_binding.agent_id = "another-agent"
            sqlite_session.add(unused_binding)
            sqlite_session.commit()
            params = AgentLogQueryParams(sources=("workflow",))
            assert (
                service.list_logs(
                    app=_agent_observability_service_app(app_id="agent-app"), agent_id="agent-1", params=params
                )["total"]
                == 0
            )
            assert (
                service.list_log_messages(
                    app=_agent_observability_service_app(app_id="agent-app"),
                    agent_id="agent-1",
                    conversation_id=execution.id,
                    params=params,
                ).total
                == 0
            )

    @staticmethod
    @pytest.mark.parametrize("mismatch", ["run-tenant", "source-tenant", "binding-id", "unrelated-run"])
    def test_workflow_agent_observability_rejects_mismatched_ownership(sqlite_session: Session, mismatch: str) -> None:
        source_app = _agent_observability_service_app(app_id="workflow-app-1", mode=AppMode.WORKFLOW)
        run, execution, binding = (
            _agent_observability_service_workflow_run(),
            _agent_observability_service_node_execution(),
            _agent_observability_service_workflow_binding(),
        )
        execution.process_data = json.dumps({"workflow_agent_binding_id": binding.id})
        if mismatch == "run-tenant":
            run.tenant_id = "other-tenant"
        elif mismatch == "source-tenant":
            source_app.tenant_id = "other-tenant"
        elif mismatch == "binding-id":
            execution.process_data = json.dumps({"workflow_agent_binding_id": "missing-binding"})
        else:
            run.app_id, run.workflow_id = "unrelated-app", "unrelated-workflow"
        sqlite_session.add_all([source_app, run, execution, binding])
        sqlite_session.commit()
        service = AgentObservabilityQueries(sqlite_session)
        params = AgentLogQueryParams(sources=("workflow",))

        assert (
            service.list_logs(
                app=_agent_observability_service_app(app_id="agent-app"), agent_id="agent-1", params=params
            )["total"]
            == 0
        )
        assert (
            service.list_log_messages(
                app=_agent_observability_service_app(app_id="agent-app"),
                agent_id="agent-1",
                conversation_id=execution.id,
                params=params,
            ).total
            == 0
        )

    @staticmethod
    def test_list_workflow_messages_uses_node_execution_identity(sqlite_session: Session) -> None:
        """A selected execution is exactly one message even when two selectors address it."""
        execution = _agent_observability_service_node_execution()
        sqlite_session.add_all(
            [
                _agent_observability_service_app(app_id="workflow-app-1", mode=AppMode.WORKFLOW),
                _agent_observability_service_workflow_run(),
                execution,
                _agent_observability_service_workflow_binding(),
            ]
        )
        sqlite_session.commit()
        logs = AgentObservabilityQueries(sqlite_session)
        params = AgentLogQueryParams(sources=("workflow", "workflow:workflow-app-1"), limit=1)
        app = _agent_observability_service_app(app_id="agent-app")
        first = logs.list_log_messages(app=app, agent_id="agent-1", conversation_id=execution.id, params=params)
        assert first.total == 1
        assert not first.has_more
        assert first.data[0].message_id == first.data[0].conversation_id == execution.id
        assert not first.webapp_sources
        second = logs.list_log_messages(
            app=app, agent_id="agent-1", conversation_id=execution.id, params=replace(params, page=2)
        )
        assert second.total == 1
        assert not second.has_more
        assert not second.data

    @staticmethod
    def test_apply_workflow_node_filters_supports_time_keyword_and_status() -> None:
        stmt = select(WorkflowNodeExecutionModel)
        params = AgentLogQueryParams(
            start=datetime(2026, 7, 1, tzinfo=UTC),
            end=datetime(2026, 8, 1, tzinfo=UTC),
            keyword="meeting_100%",
            statuses=("success",),
        )

        result = AgentObservabilityQueries._apply_workflow_node_filters(
            stmt,
            params=params,
            workflow_app=observability_repository_module.App,
        )

        assert isinstance(result, Select)
        assert len(result._where_criteria) == 4

    @staticmethod
    def test_apply_workflow_node_status_filter_supports_all_status_groups() -> None:
        stmt = select(WorkflowNodeExecutionModel)

        result = AgentObservabilityQueries._apply_workflow_node_status_filter(stmt, ("normal", "error", "paused"))

        assert isinstance(result, Select)
        assert len(result._where_criteria) == 1
        empty_stmt = select(WorkflowNodeExecutionModel)
        assert AgentObservabilityQueries._apply_workflow_node_status_filter(empty_stmt, ()) is empty_stmt
        assert empty_stmt._where_criteria == ()
        with pytest.raises(ValueError, match="Unsupported status"):
            AgentObservabilityQueries._apply_workflow_node_status_filter(
                select(WorkflowNodeExecutionModel), ("unknown",)
            )

    @staticmethod
    def test_source_serializers_return_structured_frontend_shape() -> None:
        app = _agent_observability_service_app()

        webapp_source = AgentObservabilityQueries._serialize_webapp_source(app)
        workflow_app_source = AgentObservabilityQueries._serialize_workflow_app_source(app=app)
        workflow_source = AgentObservabilityQueries._serialize_workflow_source(
            app=app,
            workflow_id="workflow-1",
            workflow_version="v1",
            node_id="node-1",
        )

        assert webapp_source == {
            "id": "webapp:app-1",
            "type": "webapp",
            "app_id": "app-1",
            "app_name": "Iris",
            "app_icon_type": "emoji",
            "app_icon": "robot",
            "app_icon_background": "#fff",
            "workflow_id": None,
            "workflow_version": None,
            "node_id": None,
        }
        assert workflow_app_source == {
            "id": "workflow:app-1",
            "type": "workflow",
            "app_id": "app-1",
            "app_name": "Iris",
            "app_icon_type": "emoji",
            "app_icon": "robot",
            "app_icon_background": "#fff",
            "workflow_id": None,
            "workflow_version": None,
            "node_id": None,
        }
        assert workflow_source["id"] == "workflow:app-1:workflow-1:v1:node-1"
        assert workflow_source["type"] == "workflow"
        assert workflow_source["workflow_id"] == "workflow-1"

    @staticmethod
    def test_list_workflow_sources_deduplicates_versions_and_nodes_by_app(sqlite_session: Session) -> None:
        app_a = _agent_observability_service_app(app_id="app-a", name="Alpha", mode=AppMode.WORKFLOW)
        app_b = _agent_observability_service_app(app_id="app-b", name="Beta", mode=AppMode.WORKFLOW)
        sqlite_session.add_all(
            [
                app_a,
                app_b,
                _agent_observability_service_workflow_binding(app_id="app-a", node_id="node-a-1"),
                _agent_observability_service_workflow_binding(app_id="app-a", node_id="node-a-2"),
                _agent_observability_service_workflow_binding(app_id="app-b", node_id="node-b-1"),
            ]
        )
        sqlite_session.commit()
        service = AgentObservabilityQueries(sqlite_session)

        sources = service._list_workflow_sources(
            app=_agent_observability_service_app(app_id="agent-app"),
            agent_id="agent-1",
        )

        assert [source["id"] for source in sources] == ["workflow:app-a", "workflow:app-b"]

    @staticmethod
    def test_serialize_log_message_returns_frontend_log_shape() -> None:
        created_at = datetime(2026, 6, 17, 1, 2, 3, tzinfo=UTC)
        updated_at = datetime(2026, 6, 17, 1, 3, 3, tzinfo=UTC)
        message = _agent_observability_service_message(created_at=created_at)
        message.updated_at = updated_at
        feedbacks = [
            _feedback(),
            _feedback(
                rating=FeedbackRating.DISLIKE,
                content="Needs more detail",
                source=FeedbackFromSource.ADMIN,
            ),
        ]

        record = AgentObservabilityQueries._webapp_message(message, feedbacks, ())
        payload = AgentLogMessageItemResponse.model_validate(record).model_dump(mode="json")

        assert payload == {
            "id": "message-1",
            "message_id": "message-1",
            "conversation_id": "conversation-1",
            "query": "hello",
            "answer": "hi",
            "status": "success",
            "error": None,
            "from_end_user_id": None,
            "from_account_id": "account-1",
            "feedback_enabled": True,
            "agent_thoughts": [],
            "message_files": [],
            "feedbacks": [
                {"rating": "like", "content": "Useful", "from_source": "user"},
                {"rating": "dislike", "content": "Needs more detail", "from_source": "admin"},
            ],
            "message_tokens": 3,
            "answer_tokens": 4,
            "total_tokens": 7,
            "total_price": "0.0001",
            "currency": "USD",
            "latency": 1.25,
            "created_at": int(created_at.timestamp()),
            "updated_at": int(updated_at.timestamp()),
        }

    @staticmethod
    @pytest.mark.parametrize("multimodal", [False, True])
    def test_serialize_workflow_node_message_returns_frontend_log_shape(multimodal: bool) -> None:
        created_at = datetime(2026, 7, 23, 7, 0, 19, tzinfo=UTC)
        finished_at = datetime(2026, 7, 23, 7, 0, 28, tzinfo=UTC)
        node_execution = _agent_observability_service_node_execution()
        context_config = (
            DifyUserPromptLayerConfig(
                text="Focus on action items",
                files=[
                    DifyUserPromptImageConfig(
                        filename="meeting.png", mime_type="image/png", format="png", base64_data="aW1hZ2U="
                    )
                ],
            ).model_dump(mode="json")
            if multimodal
            else PromptConfig(user="Focus on action items").model_dump(mode="json")
        )
        node_execution.inputs = json.dumps(
            {
                "agent_backend_request": {
                    "composition": {
                        "layers": [
                            {"name": "workflow_node_job_prompt", "config": {"user": "Summarize the meeting"}},
                            {"name": "user_prompt" if multimodal else "workflow_user_prompt", "config": context_config},
                        ]
                    }
                }
            }
        )
        node_execution.outputs = '{"output":"Alice owns the follow-up."}'
        node_execution.execution_metadata = (
            '{"agent_log":{"agent_backend":{"usage":{"prompt_tokens":10,"completion_tokens":5,'
            '"total_tokens":15,"total_price":"0.0015","currency":"USD","latency":1.25}}}}'
        )
        node_execution.elapsed_time = 1.5
        node_execution.created_at = created_at
        node_execution.finished_at = finished_at

        record = AgentObservabilityQueries._workflow_message(node_execution)
        payload = AgentLogMessageItemResponse.model_validate(record).model_dump(mode="json")

        assert payload == {
            "id": "node-execution-1",
            "message_id": "node-execution-1",
            "conversation_id": "node-execution-1",
            "query": "Summarize the meeting\n\nFocus on action items",
            "answer": "Alice owns the follow-up.",
            "status": "success",
            "error": None,
            "from_end_user_id": "end-user-1",
            "from_account_id": None,
            "feedback_enabled": False,
            "agent_thoughts": [],
            "message_files": [],
            "feedbacks": [],
            "message_tokens": 10,
            "answer_tokens": 5,
            "total_tokens": 15,
            "total_price": "0.0015",
            "currency": "USD",
            "latency": 1.25,
            "created_at": int(created_at.timestamp()),
            "updated_at": int(finished_at.timestamp()),
        }

    @staticmethod
    def test_serialize_workflow_node_message_handles_sparse_runtime_data() -> None:
        created_at = datetime(2026, 7, 23, 7, 0, 19, tzinfo=UTC)
        node_execution = _agent_observability_service_node_execution(
            execution_id="node-execution-2", status=WorkflowNodeExecutionStatus.PAUSED
        )
        node_execution.title = "Fallback prompt"
        node_execution.inputs = json.dumps(
            {
                "agent_backend_request": {
                    "composition": {
                        "layers": [
                            None,
                            {"name": "unrelated", "config": {"user": "ignored"}},
                            {"name": "workflow_user_prompt", "config": {"user": "  "}},
                        ]
                    }
                }
            }
        )
        node_execution.outputs = json.dumps({"output": {"structured": True}})
        node_execution.execution_metadata = json.dumps(
            {
                "agent_log": {
                    "agent_backend": {
                        "usage": {
                            "prompt_tokens": "2",
                            "completion_tokens": 3,
                        }
                    }
                }
            }
        )
        node_execution.elapsed_time = 2
        node_execution.created_by_role = CreatorUserRole.ACCOUNT
        node_execution.created_by = "account-1"
        node_execution.created_at = created_at
        node_execution.finished_at = None

        record = AgentObservabilityQueries._workflow_message(node_execution)
        payload = AgentLogMessageItemResponse.model_validate(record).model_dump(mode="json")

        assert payload["query"] == "Fallback prompt"
        assert payload["answer"] == '{"output": {"structured": true}}'
        assert payload["status"] == "paused"
        assert payload["from_end_user_id"] is None
        assert payload["from_account_id"] == "account-1"
        assert payload["total_tokens"] == 5
        assert payload["total_price"] == "0"
        assert payload["currency"] == ""
        assert payload["latency"] == 2.0
        assert payload["updated_at"] == int(created_at.timestamp())

    @staticmethod
    def test_positive_feedback_rate_uses_rated_messages_as_denominator() -> None:
        assert AgentObservabilityQueries._positive_feedback_rate(like_count=2, total_count=4) == 0.5
        assert AgentObservabilityQueries._positive_feedback_rate(like_count=0, total_count=1) == 0
        assert AgentObservabilityQueries._positive_feedback_rate(like_count=None, total_count=0) is None

    @staticmethod
    def test_list_message_feedbacks_groups_feedbacks_by_message(sqlite_session: Session) -> None:
        first_message = _agent_observability_service_message()
        second_message = _agent_observability_service_message(message_id="message-2")
        feedbacks = [
            _feedback(),
            _feedback(rating=FeedbackRating.DISLIKE),
            _feedback(message_id="message-2"),
        ]
        sqlite_session.add_all(
            [
                _agent_observability_service_app(),
                _agent_observability_service_conversation(),
                first_message,
                second_message,
                *feedbacks,
            ]
        )
        sqlite_session.commit()
        service = AgentObservabilityQueries(sqlite_session)

        grouped_feedbacks = service._list_message_feedbacks(
            app=_agent_observability_service_app(),
            messages=[first_message, second_message],
        )

        assert {feedback.id for feedback in grouped_feedbacks["message-1"]} == {
            feedbacks[0].id,
            feedbacks[1].id,
        }
        assert grouped_feedbacks["message-2"] == [feedbacks[2]]
        assert service._list_message_feedbacks(app=_agent_observability_service_app(), messages=[]) == {}

    @staticmethod
    def test_workflow_node_serialization_helpers_handle_invalid_values() -> None:
        assert AgentObservabilityQueries._json_mapping(None) == {}
        assert AgentObservabilityQueries._json_mapping("not-json") == {}
        assert AgentObservabilityQueries._json_mapping("[]") == {}
        assert AgentObservabilityQueries._mapping_value({"value": []}, "value") == {}
        assert AgentObservabilityQueries._int_value(None) == 0
        assert AgentObservabilityQueries._int_value("not-a-number") == 0
        assert (
            AgentObservabilityQueries._workflow_node_query(
                {"agent_backend_request": {"composition": {"layers": "invalid"}}}, fallback="fallback"
            )
            == "fallback"
        )
        assert (
            AgentObservabilityQueries._workflow_node_answer({"output": 1, "text": "fallback text"}) == "fallback text"
        )
        assert AgentObservabilityQueries._workflow_node_answer({}) == ""

    @staticmethod
    def test_serialize_workflow_execution_log_uses_node_execution_identity() -> None:
        created_at = datetime(2026, 7, 23, 7, 0, 19, tzinfo=UTC)
        node_execution = _agent_observability_service_node_execution(status=WorkflowNodeExecutionStatus.FAILED)
        node_execution.created_by_role = CreatorUserRole.ACCOUNT
        node_execution.created_by = "account-1"
        node_execution.created_at = created_at

        payload = AgentObservabilityQueries._serialize_workflow_execution_log(
            node_execution_id=node_execution.id,
            title=node_execution.title,
            status=node_execution.status,
            created_by_role=node_execution.created_by_role,
            created_by=node_execution.created_by,
            created_at=node_execution.created_at,
            finished_at=node_execution.finished_at,
            source=AgentObservabilityQueries._serialize_workflow_source(
                app=_agent_observability_service_app(),
                workflow_id="workflow-1",
                workflow_version="v1",
                node_id="node-1",
            ),
        )

        assert payload["id"] == "node-execution-1"
        assert payload["conversation_id"] == "node-execution-1"
        assert payload["message_count"] == 1
        assert payload["end_user_id"] is None
        assert payload["account_id"] == "account-1"
        assert payload["status"] == "failed"
        assert payload["unread"] is False


@pytest.fixture
def _statistics_sql(sqlite_engine: Engine) -> Generator[None]:
    """Run the production MySQL queries against SQLite for UTC-only fixtures."""

    def install_functions(connection: Connection, _record: object, _proxy: object) -> None:
        connection.create_function("CONVERT_TZ", 3, lambda value, _source, _target: value)
        connection.create_function("JSON_UNQUOTE", 1, lambda value: value)

    event.listen(sqlite_engine, "checkout", install_functions)
    try:
        with config_overrides_context(DB_TYPE="mysql"):
            yield
    finally:
        event.remove(sqlite_engine, "checkout", install_functions)


@pytest.fixture
def statistics_service(_statistics_sql: None, sqlite_session_factory: sessionmaker[Session]) -> AgentStatisticsService:
    """Use the production store over the isolated UTC database."""
    return AgentStatisticsService(
        store=SQLAlchemyAgentObservabilityRepository(
            session_factory=sqlite_session_factory, visible_agent_ids=lambda _: None
        )
    )


def test_statistics_combine_sources_by_local_day_before_rendering(
    sqlite_session_factory: sessionmaker[Session],
    statistics_service: AgentStatisticsService,
) -> None:
    """The two sources contribute separate counts and message-weighted latency to a single day."""
    context, _, _, _ = _seed_agent_log_pages(sqlite_session_factory)
    with sqlite_session_factory.begin() as session:
        # Six short WebApp messages plus the 59.93s Workflow execution put
        # the period average on a rounding boundary when the next day is added.
        for index in range(6):
            message = _agent_observability_service_message(
                message_id=f"same-day-{index}", created_at=datetime(2026, 7, 21, 10, index)
            )
            message.provider_response_latency = 0.100003
            message.total_price = Decimal("0.001")
            message.from_account_id = None
            message.from_end_user_id = "end-user-1"
            message.from_source = ConversationFromSource.API
            message.invoke_from = InvokeFrom.WEB_APP
            session.add(message)
        session.add(_feedback(message_id="same-day-0"))

    report = statistics_service.summary(context, "agent-1", AgentStatisticsQuery(source=None, start=None, end=None))

    assert report.source == "all"
    assert [date for date, _ in report.daily] == ["2026-07-21", "2026-07-23"]
    _, first = report.daily[0]
    assert first.total_messages == 7
    assert first.total_conversations == 2
    assert first.total_end_users == 2
    assert first.total_tokens == 454_106
    assert first.total_price == "2.32947"
    assert first.average_session_interactions == 3.5
    assert first.average_response_time == 8647.1454
    assert first.tokens_per_second == 35.5196
    assert first.user_satisfaction_rate == 14.29
    assert report.summary.total_messages == 8
    assert report.summary.total_conversations == 3
    assert report.summary.total_end_users == 2
    assert report.summary.total_tokens == 454_113
    assert report.summary.total_price == "2.32957"
    assert report.summary.average_session_interactions == 2.67
    assert report.summary.average_response_time == 7722.5023
    assert report.summary.tokens_per_second == 34.8656
    assert report.summary.user_satisfaction_rate == 12.5


_workflow_tool_agent_statistics_app = _agent_observability_service_app
_workflow_tool_agent_statistics_conversation = _agent_observability_service_conversation
_workflow_tool_agent_statistics_message = _agent_observability_service_message
_workflow_tool_agent_statistics_node_execution = _agent_observability_service_node_execution
_workflow_tool_agent_statistics_workflow_binding = _agent_observability_service_workflow_binding
_workflow_tool_agent_statistics_workflow_run = _agent_observability_service_workflow_run


def _seed_nested_agent(sqlite_session: Session, *, workflow_type: WorkflowType) -> RequestContext:
    """Persist a roster Agent used by a nested workflow and return its workspace context."""
    agent_app = _workflow_tool_agent_statistics_app(app_id="agent-app", mode=AppMode.AGENT)
    sqlite_session.add(
        Agent(
            id="agent-1",
            tenant_id=agent_app.tenant_id,
            name="Iris",
            app_id=agent_app.id,
            created_by="account-1",
            scope=AgentScope.ROSTER,
            source=AgentSource.AGENT_APP,
        )
    )
    outer_app = _workflow_tool_agent_statistics_app(
        app_id="outer-app", mode=AppMode.ADVANCED_CHAT if workflow_type == WorkflowType.CHAT else AppMode.WORKFLOW
    )
    source_app = _workflow_tool_agent_statistics_app(app_id="source-app", mode=AppMode.WORKFLOW)
    run = _workflow_tool_agent_statistics_workflow_run(workflow_type=workflow_type)
    run.app_id = outer_app.id
    run.workflow_id = "outer-workflow"
    run.version = "outer-v1"
    source_binding = _workflow_tool_agent_statistics_workflow_binding(
        app_id=source_app.id, binding_id="source-binding-v1", node_id="agent-node"
    )
    source_binding.workflow_id = "source-workflow"
    source_binding.workflow_version = "source-v1"
    unused_binding = _workflow_tool_agent_statistics_workflow_binding(
        app_id=source_app.id, binding_id="source-binding-v2", node_id="agent-node"
    )
    unused_binding.workflow_id = source_binding.workflow_id
    unused_binding.workflow_version = "source-v2"
    outer_binding = _workflow_tool_agent_statistics_workflow_binding(app_id=outer_app.id, node_id="agent-node")
    outer_binding.workflow_id = run.workflow_id
    outer_binding.workflow_version = run.version
    other_agent_binding = _workflow_tool_agent_statistics_workflow_binding(
        app_id=source_app.id, node_id="other-agent-node"
    )
    other_agent_binding.workflow_id = source_binding.workflow_id
    other_agent_binding.workflow_version = source_binding.workflow_version
    other_agent_binding.agent_id = "other-agent"
    sqlite_session.add_all(
        [agent_app, outer_app, source_app, run, source_binding, unused_binding, outer_binding, other_agent_binding]
    )

    for index, (binding, tokens, completion_tokens, price, latency) in enumerate(
        [
            (source_binding, 7, 2, "0.01", 2.0),
            (source_binding, 11, 4, "0.02", 3.0),
            (other_agent_binding, 900, 800, "9.00", 90.0),
        ]
    ):
        execution = _workflow_tool_agent_statistics_node_execution(execution_id=f"tool-agent-execution-{index}")
        execution.app_id = source_app.id
        execution.workflow_id = source_binding.workflow_id
        execution.node_id = binding.node_id
        execution.triggered_from = WorkflowNodeExecutionTriggeredFrom.WORKFLOW_TOOL
        execution.process_data = json.dumps({WORKFLOW_AGENT_BINDING_ID_KEY: binding.id})
        execution.elapsed_time = latency
        execution.execution_metadata = json.dumps(
            {
                "agent_log": {
                    "agent_backend": {
                        "usage": {"total_tokens": tokens, "completion_tokens": completion_tokens, "total_price": price}
                    }
                }
            }
        )
        sqlite_session.add(execution)

    if workflow_type == WorkflowType.CHAT:
        conversation = _workflow_tool_agent_statistics_conversation(app_id=outer_app.id)
        conversation.mode = AppMode.ADVANCED_CHAT
        conversation.from_source = ConversationFromSource.API
        message = _workflow_tool_agent_statistics_message(app_id=outer_app.id, created_at=datetime(2026, 7, 22, 8, 0))
        message.workflow_run_id = run.id
        message.from_source = ConversationFromSource.API
        message.invoke_from = InvokeFrom.WEB_APP
        message.from_account_id = None
        message.from_end_user_id = "end-user-1"
        sqlite_session.add_all([conversation, message])
    sqlite_session.commit()
    return RequestContext("request-1", None, "account-1", "tenant-1")


class TestWorkflowToolAgentStatisticsCases:
    @staticmethod
    @pytest.mark.parametrize("workflow_type", [WorkflowType.WORKFLOW, WorkflowType.CHAT])
    def test_nested_agent_daily_statistics_preserve_source_usage_and_date(
        sqlite_session: Session, statistics_service: AgentStatisticsService, workflow_type: WorkflowType
    ) -> None:
        context = _seed_nested_agent(sqlite_session, workflow_type=workflow_type)
        # Workflow metrics remain grouped by the outer run's date; Chatflow metrics
        # retain the original message's date and usage. Child nodes executed July 23.
        day = 22 if workflow_type == WorkflowType.CHAT else 21
        date = f"2026-07-{day}"
        expected_tokens = 7 if workflow_type == WorkflowType.CHAT else 18
        expected_price = Decimal("0.0001") if workflow_type == WorkflowType.CHAT else Decimal("0.03")
        expected_latency_ms = 1250.0 if workflow_type == WorkflowType.CHAT else 5000.0
        expected_tps = 3.2 if workflow_type == WorkflowType.CHAT else 1.2

        for source in ("workflow:source-app", "workflow:source-app:source-workflow:source-v1:agent-node", "workflow"):
            report = statistics_service.summary(
                context,
                "agent-1",
                AgentStatisticsQuery(source=source, start=f"{date} 00:00", end=f"2026-07-{day + 1} 00:00"),
            )
            assert report.source == source
            assert report.summary.total_messages == 1
            assert report.summary.total_conversations == 1
            assert report.summary.total_end_users == 1
            assert report.summary.total_tokens == expected_tokens
            assert Decimal(report.summary.total_price) == expected_price
            assert report.summary.average_response_time == expected_latency_ms
            assert report.summary.tokens_per_second == expected_tps
            assert report.daily == ((date, report.summary),)

        for unrelated_source in (
            "workflow:outer-app",
            "workflow:source-app:source-workflow:source-v2:agent-node",
            "workflow:source-app:source-workflow:source-v1:other-agent-node",
        ):
            report = statistics_service.summary(
                context, "agent-1", AgentStatisticsQuery(source=unrelated_source, start=None, end=None)
            )
            assert report.summary.total_messages == 0
            assert report.summary.total_tokens == 0
            assert report.daily == ()

    @staticmethod
    @pytest.mark.parametrize("workflow_type", [WorkflowType.WORKFLOW, WorkflowType.CHAT])
    @pytest.mark.parametrize(
        "invalid_owner", ["outer_tenant", "source_tenant", "node_app", "node_workflow", "binding_id"]
    )
    def test_nested_agent_statistics_reject_mismatched_ownership(
        sqlite_session: Session,
        statistics_service: AgentStatisticsService,
        workflow_type: WorkflowType,
        invalid_owner: str,
    ) -> None:
        context = _seed_nested_agent(sqlite_session, workflow_type=workflow_type)
        if invalid_owner == "outer_tenant":
            run = sqlite_session.get(WorkflowRun, "workflow-run-1")
            assert run is not None
            run.tenant_id = "other-tenant"
        elif invalid_owner == "source_tenant":
            source_app = sqlite_session.get(App, "source-app")
            assert source_app is not None
            source_app.tenant_id = "other-tenant"
        else:
            executions = sqlite_session.scalars(
                select(WorkflowNodeExecutionModel).where(
                    WorkflowNodeExecutionModel.id.in_(["tool-agent-execution-0", "tool-agent-execution-1"])
                )
            ).all()
            assert len(executions) == 2
            for execution in executions:
                if invalid_owner == "node_app":
                    execution.app_id = "other-app"
                elif invalid_owner == "node_workflow":
                    execution.workflow_id = "other-workflow"
                else:
                    execution.process_data = json.dumps(
                        {WORKFLOW_AGENT_BINDING_ID_KEY: "binding-source-app-other-agent-node"}
                    )
        sqlite_session.commit()

        report = statistics_service.summary(
            context, "agent-1", AgentStatisticsQuery(source="workflow:source-app", start=None, end=None)
        )
        assert report.summary.total_messages == 0
        assert report.summary.total_tokens == 0
        assert report.daily == ()

    @staticmethod
    def test_nested_agent_chat_statistics_reject_message_from_another_app(
        sqlite_session: Session, statistics_service: AgentStatisticsService
    ) -> None:
        context = _seed_nested_agent(sqlite_session, workflow_type=WorkflowType.CHAT)
        message = sqlite_session.get(Message, "message-1")
        assert message is not None
        message.app_id = "other-app"
        sqlite_session.commit()

        report = statistics_service.summary(
            context, "agent-1", AgentStatisticsQuery(source="workflow:source-app", start=None, end=None)
        )
        assert report.summary.total_messages == 0
        assert report.summary.total_tokens == 0
        assert report.daily == ()

    @staticmethod
    def test_serialize_workflow_execution_log_accepts_legacy_end_user_role() -> None:
        item = AgentObservabilityQueries._serialize_workflow_execution_log(
            node_execution_id="exec-1",
            title="Agent node",
            status=WorkflowNodeExecutionStatus.SUCCEEDED,
            created_by_role="end-user",
            created_by="end-user-1",
            created_at=datetime(2026, 7, 23, 7, 0, 19),
            finished_at=datetime(2026, 7, 23, 7, 0, 20),
            source=AgentObservabilityQueries._serialize_workflow_source(
                app=_agent_observability_service_app(),
                workflow_id="workflow-1",
                workflow_version="v1",
                node_id="node-1",
            ),
        )

        assert item["end_user_id"] == "end-user-1"
        assert item["account_id"] is None

    @staticmethod
    def test_log_filters_bind_naive_utc_timestamps() -> None:
        start = datetime(2026, 7, 23, 8, 0, tzinfo=UTC)
        end = datetime(2026, 7, 24, 8, 0, tzinfo=UTC)
        params = AgentLogQueryParams(start=start, end=end)

        message_stmt = AgentObservabilityQueries._apply_message_filters(select(Message), params=params)
        node_stmt = AgentObservabilityQueries._apply_workflow_node_filters(
            select(WorkflowNodeExecutionModel), params=params, workflow_app=App
        )

        for stmt in (message_stmt, node_stmt):
            bound_datetimes = [value for value in stmt.compile().params.values() if isinstance(value, datetime)]
            assert bound_datetimes == [datetime(2026, 7, 23, 8, 0), datetime(2026, 7, 24, 8, 0)]
            assert all(dt.tzinfo is None for dt in bound_datetimes)


def _workflow_thought(*, position: int, thought_id: str) -> dict[str, object]:
    return {
        "id": thought_id,
        "chain_id": "agent-run-1",
        "position": position,
        "created_at": int(datetime(2026, 7, 23, 7, 0, 19, tzinfo=UTC).timestamp()),
        "thought": "Look up the result",
        "answer": "Intermediate answer",
        "tool": "search",
        "tool_labels": {},
        "tool_input": '{"query":"hello"}',
        "observation": "https://files.example.com/files/tools/unowned.txt?timestamp=0&nonce=old&sign=old",
        "files": [],
    }


def _workflow_process_data() -> dict[str, list[dict[str, object]]]:
    # Equal positions must retain their stored order, not be sorted by ID.
    return {
        "agent_thoughts": [
            _workflow_thought(position=2, thought_id="thought-c"),
            _workflow_thought(position=1, thought_id="thought-b"),
            {**_workflow_thought(position=1, thought_id="thought-a"), "message_id": "untrusted-message"},
        ]
    }


def _process_data_offload(execution: WorkflowNodeExecutionModel) -> tuple[WorkflowNodeExecutionOffload, UploadFile]:
    file = UploadFile(
        tenant_id=execution.tenant_id,
        storage_type=StorageType.LOCAL,
        key=f"offload/{execution.id}/process-data.json",
        name="process-data.json",
        size=4096,
        extension="json",
        mime_type="application/json",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        created_at=naive_utc_now(),
        used=True,
    )
    offload = WorkflowNodeExecutionOffload(
        tenant_id=execution.tenant_id,
        app_id=execution.app_id,
        node_execution_id=execution.id,
        type_=ExecutionOffLoadType.PROCESS_DATA,
        file_id=file.id,
    )
    return offload, file


def _message_file(message: Message, *, transfer_method: FileTransferMethod, file_id: str) -> MessageFile:
    return MessageFile(
        message_id=message.id,
        type=FileType.DOCUMENT,
        transfer_method=transfer_method,
        upload_file_id=file_id,
        belongs_to=MessageFileBelongsTo.ASSISTANT,
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
    )


def _stored_file(message: Message, *, transfer_method: FileTransferMethod) -> UploadFile | ToolFile:
    if transfer_method == FileTransferMethod.TOOL_FILE:
        return ToolFile(
            tenant_id="tenant-1",
            user_id="account-1",
            conversation_id=message.conversation_id,
            file_key="tools/result.txt",
            mimetype="text/plain",
            name="result.txt",
            size=24,
        )
    return UploadFile(
        tenant_id="tenant-1",
        storage_type=StorageType.LOCAL,
        key="upload_files/report.txt",
        name="report.txt",
        size=12,
        extension="txt",
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        created_at=naive_utc_now(),
        used=True,
    )


@pytest.mark.parametrize(
    ("app_mode", "workflow_type"),
    [(AppMode.WORKFLOW, WorkflowType.WORKFLOW), (AppMode.ADVANCED_CHAT, WorkflowType.CHAT)],
)
@pytest.mark.parametrize(
    ("status", "log_status"),
    [
        (WorkflowNodeExecutionStatus.SUCCEEDED, "success"),
        (WorkflowNodeExecutionStatus.FAILED, "failed"),
        (WorkflowNodeExecutionStatus.PAUSED, "paused"),
    ],
)
@pytest.mark.parametrize("offloaded", [False, True])
def test_list_workflow_messages_returns_persisted_process(
    sqlite_session: Session,
    app_mode: AppMode,
    workflow_type: WorkflowType,
    status: WorkflowNodeExecutionStatus,
    log_status: str,
    offloaded: bool,
) -> None:
    execution = _agent_observability_service_node_execution(status=status)
    process_data = _workflow_process_data()
    if status != WorkflowNodeExecutionStatus.SUCCEEDED:
        process_data["agent_thoughts"][0]["observation"] = ""
    stored_process = json.dumps(process_data)
    # The SQL preview is deliberately not parseable; only the offloaded JSON is authoritative.
    execution.process_data = '{"agent_thoughts":[{"id":"truncated' if offloaded else stored_process
    answer = "Normalized terminal output" if status == WorkflowNodeExecutionStatus.SUCCEEDED else ""
    execution.outputs = json.dumps({"output": answer})
    execution.error = "Tool failed" if status == WorkflowNodeExecutionStatus.FAILED else None
    original_outputs, original_metadata, original_process = (
        execution.outputs,
        execution.execution_metadata,
        execution.process_data,
    )
    sqlite_session.add_all(
        [
            _agent_observability_service_app(app_id="workflow-app-1", mode=app_mode),
            _agent_observability_service_workflow_run(workflow_type=workflow_type),
            execution,
            _agent_observability_service_workflow_binding(),
        ]
    )
    storage_contents: dict[str, bytes] = {}
    if offloaded:
        offload, file = _process_data_offload(execution)
        sqlite_session.add_all([offload, file])
        storage_contents[file.key] = stored_process.encode()
    sqlite_session.commit()
    sqlite_session.expunge_all()

    runtime = get_workflow_file_runtime()
    assert isinstance(runtime, DifyWorkflowFileRuntime)
    with (
        patch.object(storage, "load", side_effect=storage_contents.__getitem__) as load,
        patch.object(runtime, "resolve_upload_file_uri", wraps=runtime.resolve_upload_file_uri) as sign_upload,
        patch.object(runtime, "resolve_tool_file_uri", wraps=runtime.resolve_tool_file_uri) as sign_tool,
    ):
        page = AgentObservabilityQueries(sqlite_session).list_log_messages(
            app=_agent_observability_service_app(app_id="agent-app"),
            agent_id="agent-1",
            conversation_id=execution.id,
            params=AgentLogQueryParams(sources=("workflow:workflow-app-1",), statuses=(log_status,)),
        )

    response = AgentLogMessageListResponse.model_validate(page)
    assert response.total == 1
    item = response.model_dump(mode="json")["data"][0]
    expected_thoughts = [
        {**thought, "message_id": execution.id}
        for thought in sorted(process_data["agent_thoughts"], key=itemgetter("position"))
    ]
    assert item["agent_thoughts"] == expected_thoughts
    assert [thought.id for thought in response.data[0].agent_thoughts] == ["thought-b", "thought-a", "thought-c"]
    assert isinstance(response.data[0].agent_thoughts[0], AgentThought)
    assert item["id"] == item["message_id"] == item["conversation_id"] == execution.id
    assert item["status"] == log_status
    assert item["error"] == execution.error
    assert item["query"] == "Agent"
    assert item["answer"] == answer
    assert item["feedback_enabled"] is False
    assert item["feedbacks"] == item["message_files"] == []
    sign_upload.assert_not_called()
    sign_tool.assert_not_called()
    if offloaded:
        load.assert_called_once_with(next(iter(storage_contents)))
    else:
        load.assert_not_called()
    persisted = sqlite_session.get(WorkflowNodeExecutionModel, execution.id)
    assert persisted is not None
    assert (persisted.outputs, persisted.execution_metadata, persisted.process_data) == (
        original_outputs,
        original_metadata,
        original_process,
    )
    assert not sqlite_session.dirty


@pytest.mark.parametrize("process_source", ["stored", "supplied", "empty"])
def test_workflow_message_uses_authoritative_process(sqlite_session: Session, process_source: str) -> None:
    execution = _agent_observability_service_node_execution()
    process_data = _workflow_process_data()
    execution.process_data = json.dumps(process_data)
    if process_source == "supplied":
        execution.process_data = '{"agent_thoughts":[{"id":"truncated'
    # Metadata is not an alternate source of thoughts.
    execution.execution_metadata = json.dumps(process_data)
    sqlite_session.add(execution)
    sqlite_session.commit()
    sqlite_session.expunge_all()
    persisted = sqlite_session.get(WorkflowNodeExecutionModel, execution.id)
    assert persisted is not None

    if process_source == "stored":
        record = AgentObservabilityQueries._workflow_message(persisted)
    else:
        record = AgentObservabilityQueries._workflow_message(
            persisted, process_data={} if process_source == "empty" else process_data
        )
    payload = AgentLogMessageItemResponse.model_validate(record).model_dump(mode="json")

    assert payload["agent_thoughts"] == (
        []
        if process_source == "empty"
        else [
            {**thought, "message_id": execution.id}
            for thought in sorted(process_data["agent_thoughts"], key=itemgetter("position"))
        ]
    )
    assert not sqlite_session.dirty


@pytest.mark.parametrize("message_count", [1, 4])
@pytest.mark.parametrize("files_url", ["https://files.example.com", "", "/api"])
def test_list_log_messages_batches_signed_files(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, message_count: int, files_url: str
) -> None:
    app = _agent_observability_service_app()
    upload = UploadFile(
        tenant_id=app.tenant_id,
        storage_type=StorageType.LOCAL,
        key="upload_files/report.txt",
        name="report.txt",
        size=12,
        extension="txt",
        mime_type="text/plain",
        created_by_role=CreatorUserRole.ACCOUNT,
        created_by="account-1",
        created_at=naive_utc_now(),
        used=True,
    )
    tool_file = ToolFile(
        tenant_id=app.tenant_id,
        user_id="account-1",
        conversation_id="conversation-1",
        file_key="tools/result.txt",
        mimetype="text/plain",
        name="result.txt",
        size=24,
    )
    sqlite_session.add_all([app, _agent_observability_service_conversation(), upload, tool_file])
    file_ids_by_message: dict[str, set[str]] = {}
    for index in range(message_count):
        message = _agent_observability_service_message(message_id=f"message-{index}")
        files = [
            _message_file(message, transfer_method=FileTransferMethod.LOCAL_FILE, file_id=upload.id),
            _message_file(message, transfer_method=FileTransferMethod.TOOL_FILE, file_id=tool_file.id),
            _message_file(message, transfer_method=FileTransferMethod.REMOTE_URL, file_id=upload.id),
        ]
        file_ids_by_message[message.id] = {file.id for file in files}
        sqlite_session.add_all([message, *files])
    sqlite_session.commit()
    sqlite_session.refresh(app)
    upload_id, tool_file_id = upload.id, tool_file.id
    apply_config_overrides(monkeypatch, SECRET_KEY="test-signing-key", FILES_URL=files_url)

    page = AgentObservabilityQueries(sqlite_session).list_log_messages(
        app=app,
        agent_id="agent-1",
        conversation_id="conversation-1",
        params=AgentLogQueryParams(sources=("webapp",)),
    )
    response = AgentLogMessageListResponse.model_validate(page)
    dumped = response.model_dump(mode="json")

    assert len(dumped["data"]) == message_count
    for item, dto in zip(dumped["data"], response.data, strict=True):
        assert isinstance(dto.message_files[0], MessageFileResponse)
        assert {file["id"] for file in item["message_files"]} == file_ids_by_message[item["id"]]
        assert {urlsplit(file["url"]).path for file in item["message_files"]} == {
            f"{urlsplit(files_url).path}/files/{upload_id}/file-preview",
            f"{urlsplit(files_url).path}/files/tools/{tool_file_id}.txt",
        }
        for file in item["message_files"]:
            url = urlsplit(file["url"])
            assert url.netloc == urlsplit(files_url).netloc
            signature = {key: values[0] for key, values in parse_qs(url.query).items()}
            assert {"timestamp", "nonce", "sign"} <= signature.keys()
            if file["transfer_method"] != "tool_file":
                assert file_helpers.verify_file_signature(upload_file_id=upload_id, **signature)
        assert {file["filename"] for file in item["message_files"]} == {"report.txt", "result.txt"}
        assert {file["size"] for file in item["message_files"]} == {12, 24}
        assert all(file["belongs_to"] == "assistant" for file in item["message_files"])


@pytest.mark.parametrize("transfer_method", [FileTransferMethod.LOCAL_FILE, FileTransferMethod.TOOL_FILE])
@pytest.mark.parametrize("files_url", ["https://files.example.com/api", "", "/api"])
def test_log_message_answer_reuses_only_authorized_attachment_urls(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, transfer_method: FileTransferMethod, files_url: str
) -> None:
    apply_config_overrides(monkeypatch, SECRET_KEY="test-signing-key", FILES_URL=files_url)
    app, message = _agent_observability_service_app(), _agent_observability_service_message()
    record = _stored_file(message, transfer_method=transfer_method)
    resource = (
        f"/files/tools/{record.id}.txt"
        if transfer_method == FileTransferMethod.TOOL_FILE
        else f"/files/{record.id}/file-preview"
    )
    expired = "?timestamp=0&nonce=expired&sign=expired"
    urls = [f"https://internal.example.com{resource}{expired}", f"/api{resource}{expired}", f"{resource}{expired}"]
    unrelated = [
        f"https://files.example.com{resource}.extra{expired}",
        f"https://files.example.com{resource}/extra{expired}",
        f"https://example.com/redirect?url={urls[0]}",
        f"https://files.example.com/files/tools/unattached.txt{expired}",
        "https://[invalid/files/tools/malformed.txt",
    ]
    message.answer = (
        f"[result]({urls[0]})\n`{urls[1]}`\n{urls[2]}。请查收\n{urls[0]}，另见https://example.com/help\n"
        f"{urls[2]}, then " + "\n".join(unrelated)
    )
    remote = _message_file(message, transfer_method=FileTransferMethod.REMOTE_URL, file_id="unused")
    remote.upload_file_id = None
    remote.url = unrelated[3]
    sqlite_session.add_all(
        [
            app,
            _agent_observability_service_conversation(),
            message,
            record,
            _message_file(message, transfer_method=transfer_method, file_id=record.id),
            remote,
        ]
    )
    sqlite_session.commit()
    queries = AgentObservabilityQueries(sqlite_session)
    files = queries._list_message_files(app=app, conversation_id=message.conversation_id, message_ids=[message.id])[
        message.id
    ]
    signed = next(file.url for file in files if file.upload_file_id == record.id)
    assert signed is not None
    expected = (
        f"[result]({signed})\n`{signed}`\n{signed}。请查收\n{signed}，另见https://example.com/help\n"
        f"{signed}, then " + "\n".join(unrelated)
    )

    with (
        patch("models.model.sign_tool_file", wraps=sign_tool_file) as sign_tool,
        patch.object(file_helpers, "get_signed_file_url", wraps=file_helpers.get_signed_file_url) as sign_upload,
        patch.object(sqlite_session, "execute", wraps=sqlite_session.execute) as execute,
    ):
        detached = queries._webapp_message(message, (), (), files)

    sign_tool.assert_not_called()
    sign_upload.assert_not_called()
    execute.assert_not_called()
    assert detached.answer == expected
    assert all(url in detached.answer for url in unrelated)
    assert "nonce=expired" in message.answer
    assert not sqlite_session.dirty


@pytest.mark.parametrize("transfer_method", [FileTransferMethod.LOCAL_FILE, FileTransferMethod.TOOL_FILE])
@pytest.mark.parametrize("scope", ["foreign-tenant", "raw-id", "unattached"])
def test_log_message_answer_never_signs_unowned_file_ids(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch, transfer_method: FileTransferMethod, scope: str
) -> None:
    apply_config_overrides(monkeypatch, SECRET_KEY="test-signing-key", FILES_URL="https://files.example.com")
    app, message = _agent_observability_service_app(), _agent_observability_service_message()
    record = _stored_file(message, transfer_method=transfer_method)
    resource = (
        f"/files/tools/{record.id}.txt"
        if transfer_method == FileTransferMethod.TOOL_FILE
        else f"/files/{record.id}/file-preview"
    )
    message.answer = f"[secret](https://files.example.com{resource}?timestamp=0&nonce=expired&sign=expired)"
    if scope == "foreign-tenant":
        record.tenant_id = "other-tenant"
        sqlite_session.add(_message_file(message, transfer_method=transfer_method, file_id=record.id))
    if scope != "raw-id":
        sqlite_session.add(record)
    sqlite_session.add_all([app, _agent_observability_service_conversation(), message])
    sqlite_session.commit()

    with (
        patch("models.model.sign_tool_file", wraps=sign_tool_file) as sign_tool,
        patch.object(file_helpers, "get_signed_file_url", wraps=file_helpers.get_signed_file_url) as sign_upload,
    ):
        page = AgentObservabilityQueries(sqlite_session).list_log_messages(
            app=app,
            agent_id="agent-1",
            conversation_id=message.conversation_id,
            params=AgentLogQueryParams(sources=("webapp",)),
        )

    sign_tool.assert_not_called()
    sign_upload.assert_not_called()
    assert page.data[0].message_files == ()
    assert page.data[0].answer == message.answer


def test_log_files_support_legacy_tool_ids_and_url_only_attachments(
    sqlite_session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    apply_config_overrides(monkeypatch, SECRET_KEY="test-signing-key", FILES_URL="https://files.example.com")
    app, message = _agent_observability_service_app(), _agent_observability_service_message()
    record = ToolFile(
        tenant_id=app.tenant_id,
        user_id="account-1",
        conversation_id=message.conversation_id,
        file_key="tools/result.txt",
        mimetype="text/plain",
        name="result.txt",
        size=24,
    )
    tool = _message_file(message, transfer_method=FileTransferMethod.TOOL_FILE, file_id=record.id)
    tool.upload_file_id = None
    tool.url = f"https://files.example.com/files/tools/{record.id}.txt"
    remote = _message_file(message, transfer_method=FileTransferMethod.REMOTE_URL, file_id="unused")
    remote.upload_file_id = None
    remote.url = "https://example.com/report%20one.txt"
    sqlite_session.add_all([app, _agent_observability_service_conversation(), message, record, tool, remote])
    sqlite_session.commit()

    files = AgentObservabilityQueries(sqlite_session)._list_message_files(
        app=app, conversation_id=message.conversation_id, message_ids=[message.id]
    )[message.id]

    by_id = {file.id: file for file in files}
    assert by_id[tool.id].url is not None
    assert urlsplit(by_id[tool.id].url).path == f"/files/tools/{record.id}.txt"
    assert by_id[tool.id].upload_file_id == record.id
    assert by_id[remote.id].url == remote.url
    assert by_id[remote.id].filename == "report one.txt"
    assert tool.upload_file_id is None
    assert not sqlite_session.dirty
