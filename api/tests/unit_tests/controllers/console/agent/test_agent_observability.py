"""Exercise Agent observability through Console admission and real SQLite queries."""

import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from sqlite3 import Connection
from threading import Thread
from typing import override
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from dify_agent.protocol import (
    PydanticAIStreamRunEvent,
    RunCancelledEvent,
    RunCancelledEventData,
    RunSucceededEvent,
    RunSucceededEventData,
)
from dify_agent.protocol.snapshot import SessionSnapshot
from dify_agent.protocol.tool_call_limits import (
    AGENT_TOOL_ACTIVITY_META_KEY,
    TOOL_CALL_LIMIT_METADATA_KEY,
    TOOL_VALIDATION_FAILED_METADATA_KEY,
    AgentToolActivity,
    ToolCallLimitMetadata,
    ToolCallLimitSnapshot,
)
from dify_agent.runtime.tool_call_limits import InMemoryToolCallLimitStore
from pydantic_ai.messages import FunctionToolCallEvent, FunctionToolResultEvent, ToolCallPart, ToolReturnPart
from sqlalchemy import Engine, event, select

from clients.agent_backend import (
    AgentBackendRunCancelledInternalEvent,
    AgentBackendRunEventAdapter,
    AgentBackendRunSucceededInternalEvent,
    AgentBackendStreamInternalEvent,
)
from core.app.apps.agent_app.app_runner import _AgentProcessRecorder
from core.app.apps.base_app_queue_manager import AppQueueManager
from core.app.apps.execution_coordinator import AppExecutionState
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import DifyRunContext, InvokeFrom, UserFrom
from machinery.context import RequestContext
from models import Account
from models.account import TenantAccountJoin, TenantAccountRole
from models.agent import Agent, AgentIconType, AgentScope, AgentSource, AgentStatus
from models.agent_call import AgentCall, AgentCallContext
from models.enums import ConversationFromSource, CreatorUserRole, MessageStatus
from models.enums import InvokeFrom as MessageInvokeFrom
from models.model import App, AppMode, Conversation, IconType, Message, MessageAgentThought
from repositories.agent.agent_observability_repository import SQLAlchemyAgentObservabilityRepository
from services.agent.observability_contracts import AgentLogExportQuery
from services.enterprise.base import EnterpriseRequest
from tests.helpers.unit.config_override import config_overrides_context
from tests.helpers.unit.model_factories import make_conversation, make_message
from tests.unit_tests.controllers.console.agent.test_api_access import Harness
from tests.unit_tests.core.app.apps.agent_app.test_app_runner import _StoppedQueueManager

pytest_plugins = ("tests.unit_tests.controllers.console.agent.test_api_access",)


def _persist_native_activity_message(harness: Harness) -> tuple[str, str, str, str]:
    """Commit an admitted account's real Agent conversation before recording events."""
    agent_id, app_id = harness.create_agent()
    conversation_id, message_id = str(uuid4()), str(uuid4())
    with harness.sessions.begin() as session:
        session.add(
            make_conversation(
                conversation_id=conversation_id,
                app_id=app_id,
                mode=AppMode.AGENT,
                name="Native activity",
                inputs={},
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=harness.account_id,
                invoke_from=InvokeFrom.EXPLORE,
            )
        )
        session.add(
            make_message(
                message_id=message_id,
                app_id=app_id,
                conversation_id=conversation_id,
                inputs={},
                query="Research",
                message={},
                answer="Available results",
                status=MessageStatus.NORMAL,
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=harness.account_id,
                invoke_from=InvokeFrom.EXPLORE,
                currency="USD",
            )
        )
    return agent_id, app_id, conversation_id, message_id


class _NativeActivityScenario(StrEnum):
    CANCELLED = "cancelled"
    REPLAY = "replay"
    VALIDATION = "validation"


@pytest.mark.parametrize("scenario", list(_NativeActivityScenario))
def test_native_terminal_activity_survives_into_fresh_history_and_logs_reads(
    harness: Harness, scenario: _NativeActivityScenario
) -> None:
    """Real native events, recorder SQL commits and HTTP reads share one activity.

    The run's sealed in-memory snapshot crosses the public terminal boundary.
    A stopped queue cannot discard cancellation metadata;
    replay cannot duplicate a thought; validation cannot manufacture usage.
    """
    agent_id, app_id, conversation_id, message_id = _persist_native_activity_message(harness)
    run_id, call_id, tool_identity = "run-owned-memory", "call-1", "provider-operation"
    adapter = AgentBackendRunEventAdapter()
    call = PydanticAIStreamRunEvent(
        run_id=run_id,
        data=FunctionToolCallEvent(part=ToolCallPart("search", {"query": "repositories"}, tool_call_id=call_id)),
    )
    call_event = adapter.adapt(call)[0]
    assert isinstance(call_event, AgentBackendStreamInternalEvent)

    async def sealed_run_snapshot() -> dict[str, ToolCallLimitSnapshot]:
        # The live counter is discarded before the API receives the terminal.
        # Subsequent reads must depend on the committed activity alone.
        memory = InMemoryToolCallLimitStore()
        if scenario != _NativeActivityScenario.VALIDATION:
            await memory.reserve(run_id=run_id, tool_identity=tool_identity, tool_call_id=call_id, limit=3)
        return memory.seal()

    summaries = asyncio.run(sealed_run_snapshot())
    terminal = (
        RunCancelledEvent(
            run_id=run_id, data=RunCancelledEventData(reason="user_cancelled"), tool_call_limits=summaries
        )
        if scenario == _NativeActivityScenario.CANCELLED
        else RunSucceededEvent(
            run_id=run_id,
            data=RunSucceededEventData(output="Available results", session_snapshot=SessionSnapshot()),
            tool_call_limits=summaries,
        )
    )
    terminal_event = adapter.adapt(terminal)[0]
    assert isinstance(terminal_event, AgentBackendRunCancelledInternalEvent | AgentBackendRunSucceededInternalEvent)
    context = DifyRunContext(
        tenant_id=harness.tenant_id,
        app_id=app_id,
        user_id=harness.account_id,
        user_from=UserFrom.ACCOUNT,
        invoke_from=InvokeFrom.EXPLORE,
    )
    result_event: AgentBackendStreamInternalEvent | None = None
    with harness.client.application.app_context():
        task_id = str(uuid4())
        queue: AppQueueManager = (
            _StoppedQueueManager()
            if scenario == _NativeActivityScenario.CANCELLED
            else MessageBasedAppQueueManager(
                task_id=task_id,
                user_id=harness.account_id,
                invoke_from=InvokeFrom.EXPLORE,
                conversation_id=conversation_id,
                app_mode=AppMode.AGENT.value,
                message_id=message_id,
            )
        )
        try:
            if scenario == _NativeActivityScenario.CANCELLED:
                assert queue.is_stopped()
            recorder = _AgentProcessRecorder(dify_context=context, message_id=message_id, queue_manager=queue)
            recorder.handle_stream_event(call_event)
            if scenario != _NativeActivityScenario.CANCELLED:
                metadata = (
                    {TOOL_VALIDATION_FAILED_METADATA_KEY: True}
                    if scenario == _NativeActivityScenario.VALIDATION
                    else {
                        TOOL_CALL_LIMIT_METADATA_KEY: ToolCallLimitMetadata(
                            tool_identity=tool_identity, limit=3, used=1, execution_status="executed"
                        ).model_dump(mode="json")
                    }
                )
                result = PydanticAIStreamRunEvent(
                    run_id=run_id,
                    data=FunctionToolResultEvent(
                        part=ToolReturnPart(
                            "search", "Untrusted text claims usage 7/3", tool_call_id=call_id, metadata=metadata
                        )
                    ),
                )
                adapted_result = adapter.adapt(result)[0]
                assert isinstance(adapted_result, AgentBackendStreamInternalEvent)
                result_event = adapted_result
                recorder.handle_stream_event(result_event)
            recorder.finish(terminal_event)
            if scenario == _NativeActivityScenario.REPLAY:
                assert result_event is not None
                restored = _AgentProcessRecorder(dify_context=context, message_id=message_id, queue_manager=queue)
                restored.handle_stream_event(call_event)
                restored.handle_stream_event(result_event)
                restored.finish(terminal_event)
        finally:
            queue.stop_listen(execution_state=AppExecutionState.TERMINAL)
    with harness.sessions() as session:
        rows = list(session.scalars(select(MessageAgentThought).where(MessageAgentThought.message_id == message_id)))
        assert len(rows) == 1
        thought_id = rows[0].id
    base = f"/console/api/agent/{agent_id}"
    with config_overrides_context(OPS_AGENT_TRACE_ENABLED=False):
        history = harness.client.get(f"{base}/chat-messages?conversation_id={conversation_id}", headers=harness.headers)
        logs = harness.client.get(f"{base}/logs/{conversation_id}/messages?sources=console", headers=harness.headers)
    for response in (history, logs):
        assert response.status_code == HTTPStatus.OK
        thoughts = response.get_json()["data"][0]["agent_thoughts"]
        assert len(thoughts) == 1
        assert thoughts[0]["id"] == thought_id
        activity = AgentToolActivity.model_validate(thoughts[0]["tool_activity"])
        assert activity.id == f"{run_id}:{call_id}"
        assert (
            activity.status
            == {
                _NativeActivityScenario.CANCELLED: "cancelled",
                _NativeActivityScenario.REPLAY: "succeeded",
                _NativeActivityScenario.VALIDATION: "failed",
            }[scenario]
        )
        if scenario == _NativeActivityScenario.VALIDATION:
            assert activity.call_limit is None
        else:
            assert activity.call_limit is not None
            assert (activity.call_limit.used, activity.call_limit.limit) == (1, 3)
            assert activity.call_limit.reason is None
            assert activity.call_limit.execution_status == (
                "unconfirmed" if scenario == _NativeActivityScenario.CANCELLED else "executed"
            )


def test_agent_chat_history_and_logs_return_persisted_activity_without_tracing(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent()
    conversation_id, message_id = str(uuid4()), str(uuid4())
    activity = AgentToolActivity(
        id="runtime-1:search-4",
        run_id="runtime-1",
        tool_call_id="search-4",
        tool_name="search",
        status="not_executed",
        error="Call limit reached (3 per run). This request was not executed.",
        call_limit=ToolCallLimitMetadata(
            tool_identity="provider-operation",
            limit=3,
            used=3,
            execution_status="not_executed",
            reason="call_limit_reached",
        ),
    )
    with harness.sessions.begin() as session:
        session.add(
            make_conversation(
                conversation_id=conversation_id,
                app_id=app_id,
                mode=AppMode.AGENT,
                name="With quota",
                inputs={},
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=harness.account_id,
                invoke_from=InvokeFrom.EXPLORE,
            )
        )
        session.add(
            make_message(
                message_id=message_id,
                app_id=app_id,
                conversation_id=conversation_id,
                inputs={},
                query="Research",
                message={},
                answer="Partial result",
                status=MessageStatus.NORMAL,
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=harness.account_id,
                invoke_from=InvokeFrom.EXPLORE,
                currency="USD",
            )
        )
        session.add_all(
            [
                MessageAgentThought(
                    message_id=message_id,
                    position=2,
                    tool="search",
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by=harness.account_id,
                    tool_meta_str=json.dumps(
                        {
                            AGENT_TOOL_ACTIVITY_META_KEY: activity.model_dump(mode="json"),
                            "old_tool_config": {"credential": "private-config"},
                        }
                    ),
                ),
                MessageAgentThought(
                    message_id=message_id,
                    position=1,
                    tool="legacy",
                    created_by_role=CreatorUserRole.ACCOUNT,
                    created_by=harness.account_id,
                    observation="3/3 not executed",
                ),
            ]
        )
    base = f"/console/api/agent/{agent_id}"
    with config_overrides_context(OPS_AGENT_TRACE_ENABLED=False):
        logs = harness.client.get(f"{base}/logs/{conversation_id}/messages?sources=console", headers=harness.headers)
        history = harness.client.get(f"{base}/chat-messages?conversation_id={conversation_id}", headers=harness.headers)
    for response in (logs, history):
        assert response.status_code == HTTPStatus.OK
        message = response.get_json()["data"][0]
        assert message["id"] == message_id
        assert [thought["position"] for thought in message["agent_thoughts"]] == [1, 2]
        assert "tool_activity" not in message["agent_thoughts"][0]
        assert message["agent_thoughts"][1]["tool_activity"] == activity.model_dump(mode="json")
        assert "private-config" not in response.get_data(as_text=True)
    assert logs.get_json()["data"][0]["status"] == "success"
    foreign_agent_id, _foreign_app_id = harness.create_agent(tenant_id=str(uuid4()))
    for path in (
        f"logs/{conversation_id}/messages?sources=console",
        f"chat-messages?conversation_id={conversation_id}",
    ):
        assert (
            harness.client.get(f"/console/api/agent/{foreign_agent_id}/{path}", headers=harness.headers).status_code
            == HTTPStatus.NOT_FOUND
        )


# spec: agent-v2-conversation-runtime/filter-delegated-logs-by-visible-caller
# spec: agent-v2-conversation-runtime/distinguish-direct-runs-from-incoming-delegations
# spec: agent-v2-conversation-runtime/read-a-continued-delegation
# spec: agent-v2-conversation-runtime/show-the-immediate-caller-in-a-nested-delegation
# spec: agent-v2-conversation-runtime/hide-an-unavailable-caller-name
def test_agent_logs_distinguish_direct_and_continued_child_conversations(
    harness: Harness, sqlite_engine: Engine
) -> None:
    """Attribute both turns to their immediate caller without disclosing its IDs or logs."""
    agent_id, app_id, direct_id, _ = _persist_native_activity_message(harness)
    caller, caller_app = harness.create_agent(name="Procurement")
    context_id, parent_run_id = str(uuid4()), str(uuid4())
    root_run_id = str(uuid4())
    first, follow = str(uuid4()), str(uuid4())
    with harness.sessions.begin() as session:
        target = session.get_one(App, app_id)
        target.name = "Research"
        target.icon_type = IconType.EMOJI
        target.icon = "🔍"
        target.icon_background = "#EEEEEE"
        parent = session.get_one(Agent, caller)
        parent.icon_type = AgentIconType.EMOJI
        parent.icon = "📦"
        parent.icon_background = "#FFEAD5"
        session.add(
            AgentCallContext(
                id=context_id,
                tenant_id=harness.tenant_id,
                app_id=caller_app,
                parent_agent_id=caller,
                principal_kind="account",
                principal_id=harness.account_id,
                surface="agent_app",
                target_kind="dify",
                target_id=agent_id,
                generation=2,
            )
        )
        session.add(
            make_conversation(
                conversation_id=context_id,
                app_id=app_id,
                mode=AppMode.AGENT,
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=harness.account_id,
            )
        )
        for call_id in (first, follow):
            session.add(
                AgentCall(
                    id=call_id,
                    tenant_id=harness.tenant_id,
                    parent_run_id=parent_run_id,
                    root_run_id=root_run_id,
                    target_kind="dify",
                    target_id=agent_id,
                    context_id=context_id,
                    previous_call_id=first if call_id == follow else None,
                    idempotency_digest=call_id,
                    request_fingerprint=call_id,
                    status="succeeded",
                )
            )
            session.add(
                make_message(
                    message_id=call_id,
                    app_id=app_id,
                    conversation_id=context_id,
                    query="Run again" if call_id == follow else "Run",
                    message={},
                    answer="Complete",
                    from_source=ConversationFromSource.CONSOLE,
                    from_account_id=harness.account_id,
                )
            )
        session.add(
            MessageAgentThought(
                message_id=first,
                position=1,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=harness.account_id,
                thought="Delegated task",
            )
        )
    base = f"/console/api/agent/{agent_id}/logs"
    listing = harness.client.get(base, headers=harness.headers)
    assert listing.status_code == HTTPStatus.OK
    assert listing.get_json()["total"] == 2
    rows = {row["conversation_id"]: row for row in listing.get_json()["data"]}
    assert rows[direct_id]["is_sub_agent"] is False
    assert rows[direct_id]["caller_agent_name"] is None
    assert rows[context_id]["is_sub_agent"] is True
    assert rows[context_id]["caller_agent_name"] == "Procurement"
    assert rows[context_id]["message_count"] == 2
    direct_source = rows[direct_id]["source"]
    assert direct_source["app_name"] == "Research"
    assert direct_source["app_icon"] == "🔍"
    source = rows[context_id]["source"]
    assert source == {
        **direct_source,
        "app_name": "Procurement",
        "app_icon_type": "emoji",
        "app_icon": "📦",
        "app_icon_background": "#FFEAD5",
    }
    assert source["id"] == f"webapp:{app_id}"
    assert source["app_id"] == app_id
    assert source["type"] == "webapp"
    detail_path = f"{base}/{context_id}/messages"
    detail = harness.client.get(detail_path, query_string={"sources": source["id"]}, headers=harness.headers)
    assert detail.status_code == HTTPStatus.OK
    messages = {message["id"]: message for message in detail.get_json()["data"]}
    assert set(messages) == {first, follow}
    assert messages[first]["agent_thoughts"][0]["thought"] == "Delegated task"
    with harness.sessions() as session:
        assert session.get_one(Conversation, context_id).read_at is not None
    for response in (listing, detail):
        assert parent_run_id not in response.get_data(as_text=True)
        assert caller not in response.get_data(as_text=True)
        assert caller_app not in response.get_data(as_text=True)
        assert root_run_id not in response.get_data(as_text=True)
    assert "caller_agent_name" not in detail.get_data(as_text=True)
    catalog_url = f"/console/api/agent/{agent_id}/log-sources"
    catalog = harness.client.get(catalog_url, headers=harness.headers)
    assert catalog.status_code == HTTPStatus.OK
    options = catalog.get_json()["groups"][0]["sources"]
    assert [item["app_name"] for item in options] == ["Research", "Procurement"]
    assert caller not in catalog.get_data(as_text=True)
    assert caller_app not in catalog.get_data(as_text=True)
    direct_key = options[0]["id"]
    assert direct_key == f"direct:{app_id}"
    caller_key = options[1]["id"]
    assert caller_key.startswith("caller:")
    assert options[1]["app_id"] == app_id
    for selectors, expected in (
        ([source["id"]], {context_id, direct_id}),
        ([direct_key], {direct_id}),
        ([caller_key], {context_id}),
        ([caller_key, direct_key], {context_id, direct_id}),
        (["caller:unknown"], set()),
    ):
        result = harness.client.get(
            base, query_string={"sources": selectors, "limit": 1}, headers=harness.headers
        ).get_json()
        assert result["total"] == len(expected)
        assert all(row["conversation_id"] in expected for row in result["data"])
    by_caller = harness.client.get(detail_path, query_string={"sources": caller_key}, headers=harness.headers)
    assert by_caller.get_json()["total"] == 2
    assert (
        harness.client.get(detail_path, query_string={"sources": direct_key}, headers=harness.headers).get_json()[
            "total"
        ]
        == 0
    )
    other_id, _ = harness.create_agent(name="Other")
    unrelated = harness.client.get(
        f"/console/api/agent/{other_id}/logs", query_string={"sources": caller_key}, headers=harness.headers
    )
    assert unrelated.get_json()["total"] == 0
    export = harness.client.get(
        f"/console/api/agent/{agent_id}/log-exports/preview",
        query_string={"sources": caller_key},
        headers=harness.headers,
    )
    assert export.get_json()["counts"] == {"log_count": 1, "row_count": 2}
    context = RequestContext("request", None, harness.account_id, harness.tenant_id)
    visible = {caller}
    repo = SQLAlchemyAgentObservabilityRepository(session_factory=harness.sessions, visible_agent_ids=lambda _: visible)

    def install_function(connection: Connection, _record: object, _proxy: object) -> None:
        connection.create_function("CONVERT_TZ", 3, lambda x, _from, _to: x)

    event.listen(sqlite_engine, "checkout", install_function)
    try:
        for selector, conversations, messages in (
            (caller_key, {context_id}, 2),
            (direct_key, {direct_id}, 1),
            (source["id"], {direct_id, context_id}, 3),
        ):
            query = AgentLogExportQuery(sources=(selector,), start=None, end=None, end_user_ids=())
            filters = repo.resolve_log_export_filters(context, agent_id, query)
            exported = list(repo.iter_export_rows(tenant_id=harness.tenant_id, agent_id=agent_id, filters=filters))
            assert len(exported) == messages
            assert {record.conversation_id for record in exported} == conversations
            with config_overrides_context(DB_TYPE="mysql"):
                response = harness.client.get(
                    f"/console/api/agent/{agent_id}/statistics/summary",
                    query_string={"source": selector},
                    headers=harness.headers,
                )
            assert response.status_code == HTTPStatus.OK
            assert response.get_json()["summary"]["total_messages"] == messages
    finally:
        event.remove(sqlite_engine, "checkout", install_function)

    visible.clear()
    denied_query = AgentLogExportQuery(sources=(caller_key,), start=None, end=None, end_user_ids=())
    counts = repo.count_export_logs(context, agent_id, denied_query)
    assert counts is not None
    assert counts.row_count == 0
    with pytest.raises(ValueError, match="Unsupported Agent log source"):
        repo.resolve_log_export_filters(context, agent_id, denied_query)
    assert "Procurement" not in json.dumps(repo.list_log_sources(context, agent_id))

    for path in (base, detail_path):
        filtered = harness.client.get(f"{path}?sources=webapp:{uuid4()}", headers=harness.headers)
        assert filtered.get_json()["total"] == 0

    # Search can select only a later direct message without changing how the conversation originated.
    with harness.sessions.begin() as session:
        parent = session.get_one(Agent, caller)
        parent.name = "采购助手"
        parent.icon_type = AgentIconType.LINK
        parent.icon = "https://example.org/purchase.png"
        parent.icon_background = None
        session.add(
            make_message(
                message_id=str(uuid4()),
                app_id=app_id,
                conversation_id=context_id,
                query="Review results",
                message={},
                answer="Reviewed",
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=harness.account_id,
                invoke_from=InvokeFrom.EXPLORE,
            )
        )
    for filters, count in (
        ("keyword=Reviewed", 1),
        ("sources=webapp&sources=explore", 3),
        ("sources=explore&sources=webapp", 3),
    ):
        result = harness.client.get(f"{base}?{filters}", headers=harness.headers).get_json()
        child = next(row for row in result["data"] if row["conversation_id"] == context_id)
        assert child["is_sub_agent"] is True
        assert child["caller_agent_name"] == "采购助手"
        assert child["source"] == {
            **source,
            "app_name": "采购助手",
            "app_icon_type": "link",
            "app_icon": "https://example.org/purchase.png",
            "app_icon_background": None,
        }
        assert child["message_count"] == count
        assert harness.client.get(f"{detail_path}?{filters}", headers=harness.headers).get_json()["total"] == count

    with harness.sessions.begin() as session:
        session.get_one(Agent, caller).status = AgentStatus.ARCHIVED
    assert len(harness.client.get(catalog_url, headers=harness.headers).get_json()["data"]) == 1
    assert (
        harness.client.get(base, query_string={"sources": caller_key}, headers=harness.headers).get_json()["total"] == 0
    )
    archived = harness.client.get(f"{base}?keyword=Reviewed", headers=harness.headers)
    (child,) = archived.get_json()["data"]
    assert child["is_sub_agent"] is True
    assert child["caller_agent_name"] is None
    assert child["source"] == {
        **source,
        "app_name": "—",
        "app_icon_type": None,
        "app_icon": None,
        "app_icon_background": None,
    }


def test_log_detail_records_the_first_read_only_when_the_agent_returns_messages(harness: Harness) -> None:
    """An admitted detail view clears only its conversation's unread marker without changing its order."""
    agent_id, app_id, conversation_id, message_id = _persist_native_activity_message(harness)
    other_agent_id, other_app_id = harness.create_agent(name="Other agent")
    base = f"/console/api/agent/{agent_id}/logs"
    detail = f"{base}/{conversation_id}/messages"
    assert harness.client.get(detail).status_code == HTTPStatus.UNAUTHORIZED
    invalid = harness.client.get(f"{detail}?sources=invalid", headers=harness.headers)
    assert invalid.status_code == HTTPStatus.BAD_REQUEST
    for path in (
        f"{detail}?page=2",
        f"{detail}?sources=workflow",
        f"{detail}?sources=webapp:{other_app_id}",
        f"/console/api/agent/{other_agent_id}/logs/{conversation_id}/messages",
    ):
        result = harness.client.get(path, headers=harness.headers)
        assert result.status_code == HTTPStatus.OK
        assert result.get_json()["data"] == []

    assert harness.client.get(base, headers=harness.headers).get_json()["data"][0]["unread"] is True
    with harness.sessions() as session:
        updated_at = session.get_one(Conversation, conversation_id).updated_at

    result = harness.client.get(f"{detail}?sources=webapp:{app_id}", headers=harness.headers)
    assert result.status_code == HTTPStatus.OK
    assert set(result.get_json()) == {"data", "page", "limit", "total", "has_more"}
    assert result.get_json()["data"][0]["id"] == message_id
    assert harness.client.get(base, headers=harness.headers).get_json()["data"][0]["unread"] is False
    with harness.sessions() as session:
        first_read = session.get_one(Conversation, conversation_id).read_at
        assert first_read is not None

    assert harness.client.get(detail, headers=harness.headers).status_code == HTTPStatus.OK
    with harness.sessions() as session:
        stored = session.get_one(Conversation, conversation_id)
        assert stored.read_at == first_read
        assert stored.read_account_id == harness.account_id
        assert stored.updated_at == updated_at


def test_log_detail_returns_debugger_messages_without_marking_the_conversation_read(harness: Harness) -> None:
    """Explicitly requesting a debugger message renders it but leaves the original conversation unread."""
    agent_id, _, conversation_id, message_id = _persist_native_activity_message(harness)
    with harness.sessions.begin() as session:
        session.get_one(Message, message_id).invoke_from = MessageInvokeFrom.DEBUGGER

    response = harness.client.get(
        f"/console/api/agent/{agent_id}/logs/{conversation_id}/messages?sources=debugger", headers=harness.headers
    )

    assert response.status_code == HTTPStatus.OK
    assert [row["id"] for row in response.get_json()["data"]] == [message_id]
    with harness.sessions() as session:
        conversation = session.get_one(Conversation, conversation_id)
        assert conversation.read_at is None
        assert conversation.read_account_id is None


def test_log_detail_preserves_validation_errors_and_leaves_the_conversation_unread(harness: Harness) -> None:
    """A stored thought with invalid file IDs must fail response validation before any read receipt is written."""
    agent_id, _, conversation_id, message_id = _persist_native_activity_message(harness)
    with harness.sessions.begin() as session:
        session.add(
            MessageAgentThought(
                message_id=message_id,
                position=1,
                created_by_role=CreatorUserRole.ACCOUNT,
                created_by=harness.account_id,
                message_files=json.dumps([{"id": "file-1"}]),
            )
        )

    response = harness.client.get(
        f"/console/api/agent/{agent_id}/logs/{conversation_id}/messages", headers=harness.headers
    )

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert response.get_json()["code"] == "invalid_param"
    assert "agent_thoughts.0.files" in response.get_json()["message"]
    with harness.sessions() as session:
        conversation = session.get_one(Conversation, conversation_id)
        assert conversation.read_at is None
        assert conversation.read_account_id is None


def test_logs_and_messages_respect_agent_scope_and_account_timezone(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent()
    other_id, other_app = harness.create_agent(tenant_id=str(uuid4()))
    conversation_id, message_id = str(uuid4()), str(uuid4())
    with harness.sessions.begin() as session:
        account = session.get(Account, harness.account_id)
        assert account is not None
        account.timezone = "Asia/Shanghai"
        session.add(
            make_conversation(
                conversation_id=conversation_id,
                app_id=app_id,
                mode=AppMode.AGENT,
                name="Example",
                inputs={},
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=harness.account_id,
                invoke_from=InvokeFrom.EXPLORE,
            )
        )
        session.add(
            make_message(
                message_id=message_id,
                app_id=app_id,
                conversation_id=conversation_id,
                inputs={},
                query="hello",
                message={},
                answer="world",
                status=MessageStatus.NORMAL,
                from_source=ConversationFromSource.CONSOLE,
                from_account_id=harness.account_id,
                invoke_from=InvokeFrom.EXPLORE,
                message_tokens=3,
                answer_tokens=4,
                created_at=datetime(2026, 1, 1, 4, tzinfo=UTC),
            )
        )
    base = f"/console/api/agent/{agent_id}"
    query = "?sources=webapp&start=2026-01-01%2011%3A00&end=2026-01-01%2013%3A00"
    response = harness.client.get(f"{base}/logs{query}", headers=harness.headers)
    assert response.status_code == HTTPStatus.OK
    body = response.get_json()
    assert body["total"] == 1
    assert [item["id"] for item in body["data"]] == [conversation_id]
    messages = harness.client.get(f"{base}/logs/{conversation_id}/messages{query}", headers=harness.headers)
    assert messages.status_code == HTTPStatus.OK
    assert [item["id"] for item in messages.get_json()["data"]] == [message_id]
    assert messages.get_json()["data"][0]["total_tokens"] == 7
    outside = harness.client.get(f"{base}/logs?sources=webapp&end=2026-01-01%2011%3A00", headers=harness.headers)
    assert outside.status_code == HTTPStatus.OK
    assert outside.get_json()["total"] == 0
    foreign = harness.client.get(f"/console/api/agent/{other_id}/logs?sources=webapp", headers=harness.headers)
    assert foreign.status_code == HTTPStatus.NOT_FOUND
    assert other_app != app_id


def test_sources_and_invalid_queries_use_real_http(harness: Harness) -> None:
    agent_id, app_id = harness.create_agent()
    base = f"/console/api/agent/{agent_id}"
    sources = harness.client.get(f"{base}/log-sources", headers=harness.headers)
    assert sources.status_code == HTTPStatus.OK
    assert sources.get_json()["data"][0]["app_id"] == app_id
    invalid_source = harness.client.get(f"{base}/statistics/summary?source=unknown", headers=harness.headers)
    assert invalid_source.status_code == HTTPStatus.BAD_REQUEST
    assert "Unsupported source" in invalid_source.get_json()["message"]
    invalid_date = harness.client.get(f"{base}/logs?sources=webapp&start=not-a-date", headers=harness.headers)
    assert invalid_date.status_code == HTTPStatus.BAD_REQUEST
    assert "Invalid start time" in invalid_date.get_json()["message"]
    invalid_sort = harness.client.get(f"{base}/logs?sort_by=invalid", headers=harness.headers)
    assert invalid_sort.status_code == HTTPStatus.BAD_REQUEST
    assert invalid_sort.get_json()["code"] == "invalid_param"
    assert harness.client.get(f"{base}/log-sources").status_code == HTTPStatus.UNAUTHORIZED


@pytest.mark.parametrize("has_backing_app", [True, False])
def test_workflow_only_agent_resolves_its_backing_app(harness: Harness, has_backing_app: bool) -> None:
    """Resolve an existing hidden App or persist one and reuse it on later requests."""
    agent_id, backing_app_id = harness.create_agent()
    workflow_app_id = str(uuid4())
    with harness.sessions.begin() as session:
        session.add(
            App(
                id=workflow_app_id,
                tenant_id=harness.tenant_id,
                name="Workflow",
                mode=AppMode.WORKFLOW,
                created_by=harness.account_id,
                maintainer=harness.account_id,
                enable_site=False,
                enable_api=False,
            )
        )
        agent = session.get(Agent, agent_id)
        assert agent is not None
        agent.scope = AgentScope.WORKFLOW_ONLY
        agent.source = AgentSource.WORKFLOW
        agent.app_id = workflow_app_id
        agent.backing_app_id = backing_app_id if has_backing_app else None
        agent.workflow_id = str(uuid4())
        agent.workflow_node_id = "node-1"
    url = f"/console/api/agent/{agent_id}/log-sources"
    response = harness.client.get(url, headers=harness.headers)
    assert response.status_code == HTTPStatus.OK
    resolved_app_id = response.get_json()["data"][0]["app_id"]
    assert (resolved_app_id == backing_app_id) is has_backing_app
    assert resolved_app_id != workflow_app_id
    with harness.sessions() as session:
        agent = session.get(Agent, agent_id)
        app = session.get(App, resolved_app_id)
        assert agent is not None
        assert agent.backing_app_id == resolved_app_id
        assert app is not None
        assert app.tenant_id == harness.tenant_id
        assert app.mode == AppMode.AGENT
        assert app.enable_api is False
        assert app.enable_site is False
    repeated = harness.client.get(url, headers=harness.headers)
    assert repeated.status_code == HTTPStatus.OK
    assert repeated.get_json()["data"][0]["app_id"] == resolved_app_id


# spec: agent-v2-conversation-runtime/restrict-agent-logs-without-rbac
@pytest.mark.parametrize("role", list(TenantAccountRole))
def test_legacy_agent_logs_require_an_editing_role(harness: Harness, role: TenantAccountRole) -> None:
    """Authorize log readers before looking up any resource, even with a known or forged Call ID."""
    agent_id, _, conversation_id, message_id = _persist_native_activity_message(harness)
    with harness.sessions.begin() as session:
        membership = session.scalars(
            select(TenantAccountJoin).where(
                TenantAccountJoin.tenant_id == harness.tenant_id, TenantAccountJoin.account_id == harness.account_id
            )
        ).one()
        membership.role = role
    base = f"/console/api/agent/{agent_id}"
    convo = f"{base}/logs/{conversation_id}/messages"
    calls = f"{convo}/{message_id}/agent-calls"
    app = f"/console/api/apps/{uuid4()}"
    node = f"{app}/workflow-app-logs/{uuid4()}"
    last = f"{app}/workflows/draft/nodes/node/last-run/{uuid4()}/agent-calls"
    log_paths = (f"{base}/logs", f"{base}/log-sources", convo)
    if role in (TenantAccountRole.OWNER, TenantAccountRole.ADMIN, TenantAccountRole.EDITOR):
        for path in log_paths:
            assert harness.client.get(path, headers=harness.headers).status_code == HTTPStatus.OK
    else:
        for path in (
            *log_paths,
            f"{base}/logs/identity-options",
            calls,
            f"{calls}?call_id={uuid4()}",
            f"{calls}?call_id={uuid4()}&view=internal_trace",
            f"{calls}/{uuid4()}/files/{uuid4()}",
            f"{base}/logs/agent-calls/{uuid4()}",
            f"{base}/logs/agent-calls/{uuid4()}/children/{uuid4()}/files/{uuid4()}",
            f"{node}/agent-call-node-executions",
            f"{node}/node-executions/{uuid4()}/agent-calls",
            f"{node}/agent-calls/{uuid4()}/files/{uuid4()}",
            last,
            f"{last}/{uuid4()}/files/{uuid4()}",
        ):
            response = harness.client.get(path, headers=harness.headers)
            assert response.status_code == HTTPStatus.FORBIDDEN, path


def test_rbac_denies_each_observability_route_before_query(harness: Harness) -> None:
    agent_id, _ = harness.create_agent()
    with harness.sessions.begin() as session:
        agent = session.get(Agent, agent_id)
        assert agent is not None
        agent.created_by = str(uuid4())
    scenes: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            assert self.path == "/rbac/check-access"
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            assert payload["tenant_id"] == harness.tenant_id
            assert payload["account_id"] == harness.account_id
            assert payload["resource_id"] == agent_id
            scenes.append(payload["scene"])
            data = b'{"allowed": false}'
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        @override
        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    previous_url = EnterpriseRequest.rbac_base_url
    EnterpriseRequest.rbac_base_url = f"http://127.0.0.1:{server.server_port}"
    try:
        with config_overrides_context(RBAC_ENABLED=True):
            base = f"/console/api/agent/{agent_id}"
            for path in ("logs", f"logs/{uuid4()}/messages", "log-sources", "statistics/summary"):
                assert harness.client.get(f"{base}/{path}", headers=harness.headers).status_code == HTTPStatus.FORBIDDEN
        assert scenes == [
            "agent_log_manage",
            "agent_log_manage",
            "agent_log_manage",
            "agent_monitor",
            "agent_monitor",
        ]
    finally:
        EnterpriseRequest.rbac_base_url = previous_url
        server.shutdown()
        thread.join()
        server.server_close()


def test_webapp_statistics_use_account_timezone(harness: Harness, sqlite_engine: Engine) -> None:
    """Run the MySQL-shaped aggregate in SQLite with a timezone conversion function."""
    agent_id, app_id = harness.create_agent()
    conversation_id = str(uuid4())
    with harness.sessions.begin() as session:
        account = session.get(Account, harness.account_id)
        assert account is not None
        account.timezone = "Asia/Shanghai"
        session.add(
            make_conversation(
                conversation_id=conversation_id,
                app_id=app_id,
                mode=AppMode.AGENT,
                inputs={},
                from_source=ConversationFromSource.CONSOLE,
            )
        )
        session.add(
            make_message(
                message_id=str(uuid4()),
                app_id=app_id,
                conversation_id=conversation_id,
                inputs={},
                query="hello",
                message={},
                answer="world",
                from_source=ConversationFromSource.CONSOLE,
                message_tokens=3,
                answer_tokens=4,
                total_price=Decimal("0.003"),
                provider_response_latency=1.25,
                created_at=datetime(2026, 1, 1, 20, tzinfo=UTC),
            )
        )

    def convert_tz(value: str, source: str, target: str) -> str:
        return (
            datetime.fromisoformat(value)
            .replace(tzinfo=ZoneInfo(source))
            .astimezone(ZoneInfo(target))
            .replace(tzinfo=None)
            .isoformat()
        )

    def install_function(connection: Connection, _record: object, _proxy: object) -> None:
        connection.create_function("CONVERT_TZ", 3, convert_tz)

    event.listen(sqlite_engine, "checkout", install_function)
    try:
        with config_overrides_context(DB_TYPE="mysql"):
            url = f"/console/api/agent/{agent_id}/statistics/summary"
            response = harness.client.get(url, query_string={"source": "webapp"}, headers=harness.headers)
            empty = harness.client.get(
                url, query_string={"source": "webapp", "start": "2026-01-03 00:00"}, headers=harness.headers
            )
        assert response.status_code == HTTPStatus.OK
        body = response.get_json()
        assert body["source"] == "webapp"
        assert body["summary"] == {
            "total_messages": 1,
            "total_conversations": 1,
            "total_end_users": 0,
            "total_tokens": 7,
            "total_price": "0.003",
            "currency": "USD",
            "average_session_interactions": 1,
            "average_response_time": 1250,
            "tokens_per_second": 3.2,
            "user_satisfaction_rate": 0,
        }
        day = "2026-01-02"
        assert body["charts"] == {
            "daily_messages": [{"date": day, "message_count": 1}],
            "daily_conversations": [{"date": day, "conversation_count": 1}],
            "daily_end_users": [{"date": day, "terminal_count": 0}],
            "token_usage": [{"date": day, "token_count": 7, "total_price": "0.003", "currency": "USD"}],
            "average_session_interactions": [{"date": day, "interactions": 1}],
            "average_response_time": [{"date": day, "latency": 1250}],
            "tokens_per_second": [{"date": day, "tps": 3.2}],
            "user_satisfaction_rate": [{"date": day, "rate": 0}],
        }
        assert empty.status_code == HTTPStatus.OK
        empty_body = empty.get_json()
        assert empty_body["summary"]["total_messages"] == 0
        assert empty_body["summary"]["total_price"] == "0"
        assert empty_body["summary"]["tokens_per_second"] == 0
        assert empty_body["charts"] == dict.fromkeys(body["charts"], [])
    finally:
        event.remove(sqlite_engine, "checkout", install_function)
