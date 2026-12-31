"""Exercise reply file visibility and ticket reauthorization with the real SQL and storage adapters."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from flask import Flask
from itsdangerous import TimestampSigner
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from adapters.agent_call_files import AgentCallFiles
from configs import dify_config
from core.app.apps.base_app_queue_manager import PublishFrom
from core.app.apps.execution_coordinator import AppExecutionState
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import InvokeFrom as RuntimeInvokeFrom
from core.app.entities.queue_entities import QueueAgentCallEvent
from core.app.entities.task_entities import AgentCallStreamResponse
from core.app.task_pipeline.easy_ui_based_generate_task_pipeline import EasyUIBasedGenerateTaskPipeline
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from libs.datetime_utils import naive_utc_now
from models.account import TenantAccountJoin, TenantAccountRole
from models.agent import AgentConfigRevision, AgentConfigRevisionOperation, AgentSource
from models.agent_call import AgentCall, AgentCallContext, AgentCallFile, AgentCallParentRun
from models.enums import ConversationFromSource, InvokeFrom, MessageStatus
from models.model import App, AppMode, Conversation, CustomizeTokenStrategy, Message, Site
from models.tools import ToolFile
from repositories.agent_calls.runtime_registration import agent_app_call_root_id
from services.agent_calls.contracts import CallStatus, ParentSurface, PrincipalKind, TargetKind
from services.agent_calls.files import CallFileError
from services.entities.message_entities import MessageAccount, MessageActor, MessageEndUser, MessageFileRecord
from tests.helpers.unit.agent_model_factories import make_test_agent, make_test_agent_snapshot
from tests.helpers.unit.model_factories import (
    make_account,
    make_app,
    make_conversation,
    make_end_user,
    make_message,
    make_tenant,
)
from tests.unit_tests.core.app.apps.agent_app.test_app_generator import _make_entity

if TYPE_CHECKING:
    from extensions.ext_application_services import ApplicationServices


def _id() -> str:
    return str(uuid4())


@dataclass(frozen=True)
class _Reply:
    files: AgentCallFiles
    sessions: sessionmaker[Session]
    tenant_id: str
    app_id: str
    conversation_id: str
    actor: MessageActor
    message_id: str
    other_message_id: str
    call_id: str
    delivery_id: str
    file_id: str
    storage_key: str

    def cards(self, *message_ids: str) -> dict[str, list[MessageFileRecord]]:
        return self.files.reply_files(
            tenant_id=self.tenant_id,
            app_id=self.app_id,
            conversation_id=self.conversation_id,
            actor=self.actor,
            message_ids=message_ids or (self.message_id,),
        )

    def ticket(self) -> str:
        cards = self.cards(self.other_message_id, self.message_id)
        assert set(cards) == {self.message_id}
        (card,) = cards[self.message_id]
        assert card.id == self.file_id
        assert (card.filename, card.mime_type, card.size) == ("report.txt", "text/plain", 5)
        assert (card.belongs_to, card.transfer_method, card.upload_file_id) == ("assistant", "tool_file", None)
        assert card.url
        assert self.storage_key not in card.url
        link = urlsplit(card.url)
        assert link.path == "/files/agent-call/download"
        return parse_qs(link.query)["ticket"][0]


@pytest.fixture(params=[PrincipalKind.ACCOUNT, PrincipalKind.END_USER], ids=["preview", "webapp"])
def reply(
    request: pytest.FixtureRequest,
    account_application_services: ApplicationServices,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> _Reply:
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    preview = request.param == PrincipalKind.ACCOUNT
    tenant_id, app_id, agent_id, actor_id, conversation_id, message_id, other_id = (_id() for _ in range(7))
    account_id = actor_id if preview else None
    end_user_id = None if preview else actor_id
    source = ConversationFromSource.CONSOLE if preview else ConversationFromSource.API
    origin = InvokeFrom.DEBUGGER if preview else InvokeFrom.WEB_APP
    root = agent_app_call_root_id(app_id, message_id)
    now = naive_utc_now()
    agent = make_test_agent(agent_id=agent_id, tenant_id=tenant_id, app_id=app_id, source=AgentSource.AGENT_APP)
    snapshot = make_test_agent_snapshot(snapshot_id=_id(), tenant_id=tenant_id, agent_id=agent_id)
    agent.active_config_snapshot_id = snapshot.id
    parent = AgentCallParentRun(
        id=root,
        root_run_id=root,
        tenant_id=tenant_id,
        app_id=app_id,
        conversation_id=conversation_id,
        parent_agent_id=agent_id,
        source_message_id=message_id,
        surface=ParentSurface.AGENT_APP,
        principal_kind=request.param,
        principal_id=actor_id,
        native_run_id=_id(),
        deadline_at=now + timedelta(minutes=5),
        closed_at=now,
        config={
            "configuration_id": snapshot.id,
            "configured_targets": [],
            "allow_temporary": True,
            "entry_point": None if preview else "web-app",
        },
    )
    context = AgentCallContext(
        id=_id(),
        tenant_id=tenant_id,
        app_id=app_id,
        parent_agent_id=agent_id,
        principal_id=actor_id,
        principal_kind=parent.principal_kind,
        surface=parent.surface,
        conversation_id=conversation_id,
        target_kind=TargetKind.TEMPORARY,
        target_id=_id(),
        generation=1,
    )
    call = AgentCall(
        id=_id(),
        tenant_id=tenant_id,
        root_run_id=root,
        parent_run_id=root,
        target_kind=context.target_kind,
        target_id=context.target_id,
        context_id=context.id,
        context_generation=context.generation,
        idempotency_digest=_id(),
        request_fingerprint=_id(),
        execution_ref=_id(),
        status=CallStatus.SUCCEEDED,
        delivery_consumed_at=now,
        terminal_at=now,
    )
    blob = ToolFile(
        tenant_id=tenant_id,
        user_id=actor_id,
        conversation_id=conversation_id,
        agent_run_id=call.execution_ref,
        file_key=f"private/{_id()}",
        name="report.txt",
        mimetype="text/plain",
        size=5,
    )
    delivery = AgentCallFile(
        id=_id(),
        tenant_id=tenant_id,
        call_id=call.id,
        file_id=blob.id,
        name=blob.name,
        mime_type=blob.mimetype,
        size=blob.size,
    )
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=tenant_id),
                make_app(app_id=app_id, tenant_id=tenant_id, mode=AppMode.AGENT),
                agent,
                snapshot,
                parent,
                context,
                call,
                blob,
                delivery,
            ]
        )
        if preview:
            session.add(make_account(account_id=actor_id))
            session.add(TenantAccountJoin(tenant_id=tenant_id, account_id=actor_id, role=TenantAccountRole.EDITOR))
        else:
            session.add(make_end_user(end_user_id=actor_id, tenant_id=tenant_id, app_id=app_id))
            session.add(
                AgentConfigRevision(
                    tenant_id=tenant_id,
                    agent_id=agent_id,
                    current_snapshot_id=snapshot.id,
                    revision=1,
                    operation=AgentConfigRevisionOperation.PUBLISH_DRAFT,
                )
            )
            session.add(
                Site(
                    app_id=app_id,
                    code=uuid4().hex,
                    title="Agent",
                    default_language="en-US",
                    customize_token_strategy=CustomizeTokenStrategy.UUID,
                )
            )
        session.add(
            make_conversation(
                conversation_id=conversation_id,
                app_id=app_id,
                mode=AppMode.AGENT,
                from_source=source,
                from_account_id=account_id,
                from_end_user_id=end_user_id,
                invoke_from=origin,
            )
        )
        for mid in (message_id, other_id):
            session.add(
                make_message(
                    message_id=mid,
                    app_id=app_id,
                    conversation_id=conversation_id,
                    query="Create report",
                    message={},
                    answer="Ready",
                    from_source=source,
                    from_account_id=account_id,
                    from_end_user_id=end_user_id,
                    invoke_from=origin,
                )
            )
    storage.save(blob.file_key, b"hello")
    return _Reply(
        account_application_services.agent_call_files,
        sqlite_session_factory,
        tenant_id,
        app_id,
        conversation_id,
        MessageAccount(actor_id) if preview else MessageEndUser(actor_id, is_web_app=True),
        message_id,
        other_id,
        call.id,
        delivery.id,
        blob.id,
        blob.file_key,
    )


# spec: agent-v2-conversation-runtime/download-delivered-files-from-a-parent-reply
def test_composed_history_reissues_the_delivered_card_only_on_its_turn(
    reply: _Reply, account_application_services: ApplicationServices, monkeypatch: pytest.MonkeyPatch
) -> None:
    queries = account_application_services.message_queries
    old = reply.ticket()
    expired = TimestampSigner("fixture").get_timestamp() + dify_config.FILES_ACCESS_TIMEOUT + 1
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda _: expired)
    if isinstance(reply.actor, MessageAccount):
        records = queries.get_console_page(
            app_id=reply.app_id,
            app_owner_tenant_id=reply.tenant_id,
            account_id=reply.actor.account_id,
            conversation_id=reply.conversation_id,
            first_id=None,
            limit=10,
        ).data
    else:
        records = queries.get_page(
            app_id=reply.app_id,
            app_owner_tenant_id=reply.tenant_id,
            actor=reply.actor,
            conversation_id=reply.conversation_id,
            first_id=None,
            limit=10,
        ).data
    turns = {record.id: record for record in records}
    assert turns[reply.other_message_id].message_files == []
    source = turns[reply.message_id]
    assert [item.call_id for item in source.agent_calls] == [reply.call_id]
    (card,) = source.message_files
    assert card.id == reply.file_id
    assert card.url
    ticket = parse_qs(urlsplit(card.url).query)["ticket"][0]
    assert ticket != old
    assert b"".join(reply.files.download(ticket)[1]) == b"hello"


# spec: agent-v2-conversation-runtime/download-delivered-files-from-a-parent-reply
def test_live_agent_message_end_attaches_a_downloadable_card_after_the_call_event(
    reply: _Reply, account_application_services: ApplicationServices
) -> None:
    app = Flask(__name__)
    app.extensions["application_services"] = account_application_services
    entity = _make_entity("Create report")
    entity.app_config.tenant_id = reply.tenant_id
    entity.app_config.app_id = reply.app_id
    if isinstance(reply.actor, MessageAccount):
        entity.invoke_from = RuntimeInvokeFrom.DEBUGGER
        entity.user_id = reply.actor.account_id
    else:
        entity.invoke_from = RuntimeInvokeFrom.WEB_APP
        entity.user_id = reply.actor.end_user_id
    work = account_application_services.native_call_work.get_native_work(reply.call_id)
    assert work is not None
    entity.agent_id = work.scope.parent_agent_id
    detail = account_application_services.agent_call_logs.detail(work.scope, reply.call_id)
    queue = MessageBasedAppQueueManager(
        task_id=entity.task_id,
        user_id=entity.user_id,
        invoke_from=entity.invoke_from,
        app_mode=AppMode.AGENT.value,
        message_id=reply.message_id,
        conversation_id=reply.conversation_id,
    )
    queue.publish(QueueAgentCallEvent(data=detail), PublishFrom.APPLICATION_MANAGER)
    queue.stop_listen(execution_state=AppExecutionState.TERMINAL)
    with app.app_context(), reply.sessions() as session:
        pipeline = EasyUIBasedGenerateTaskPipeline(
            entity,
            queue,
            session.get_one(Conversation, reply.conversation_id),
            session.get_one(Message, reply.message_id),
            stream=True,
            session_factory=reply.sessions,
        )
        # Delivery remains authoritative even if the optional Thinking observer misses its event.
        assert len(pipeline._message_end_to_stream_response().files) == 1
        (event,) = pipeline._process_stream_response(None)
        assert isinstance(event, AgentCallStreamResponse)
        end = pipeline._message_end_to_stream_response()
        assert end.id == reply.message_id
        (card,) = end.files
        assert card["related_id"] == reply.file_id
        assert (card["filename"], card["extension"], card["belongs_to"]) == ("report.txt", ".txt", "assistant")
        ticket = parse_qs(urlsplit(card["url"]).query)["ticket"][0]
        assert b"".join(reply.files.download(ticket)[1]) == b"hello"
        if isinstance(reply.actor, MessageEndUser):
            entity.invoke_from = RuntimeInvokeFrom.SERVICE_API
            assert not pipeline._message_end_to_stream_response().files


# spec: agent-v2-conversation-runtime/download-delivered-files-from-a-parent-reply
def test_reply_file_refreshes_a_scoped_ticket_after_expiry(reply: _Reply, monkeypatch: pytest.MonkeyPatch) -> None:
    ticket = reply.ticket()
    file, chunks = reply.files.download(ticket)
    assert file.id == reply.file_id
    assert b"".join(chunks) == b"hello"
    expired = TimestampSigner("fixture").get_timestamp() + dify_config.FILES_ACCESS_TIMEOUT + 1
    monkeypatch.setattr(TimestampSigner, "get_timestamp", lambda _: expired)
    with pytest.raises(CallFileError, match="link_expired"):
        reply.files.download(ticket)
    fresh = reply.ticket()
    assert fresh != ticket
    assert b"".join(reply.files.download(fresh)[1]) == b"hello"


# spec: agent-v2-conversation-runtime/download-delivered-files-from-a-parent-reply
def test_reply_files_require_the_exact_turn_and_sender(reply: _Reply) -> None:
    assert reply.cards()[reply.message_id]
    assert reply.cards(reply.other_message_id) == {}
    assert replace(reply, app_id=_id()).cards() == {}
    assert replace(reply, tenant_id=_id()).cards() == {}
    assert replace(reply, conversation_id=_id()).cards() == {}
    assert replace(reply, actor=MessageAccount(_id())).cards() == {}
    assert replace(reply, actor=MessageEndUser(_id(), is_web_app=True)).cards() == {}
    if isinstance(reply.actor, MessageEndUser):
        assert replace(reply, actor=MessageEndUser(reply.actor.end_user_id)).cards() == {}
        assert replace(reply, actor=MessageAccount(reply.actor.end_user_id)).cards() == {}
    else:
        assert replace(reply, actor=MessageEndUser(reply.actor.account_id, is_web_app=True)).cards() == {}


@pytest.mark.parametrize(
    "loss",
    [
        "file",
        "delivery",
        "receipt",
        "failed_call",
        "sender",
        "failed_reply",
        "conversation",
        "source_turn",
        "nested",
        "parent_run",
        "file_owner",
        "file_run",
        "wrong_file_run",
    ],
)
# spec: agent-v2-conversation-runtime/download-delivered-files-from-a-parent-reply
def test_reply_download_rechecks_the_delivery_and_access_after_ticket_issue(reply: _Reply, loss: str) -> None:
    ticket = reply.ticket()
    root = agent_app_call_root_id(reply.app_id, reply.message_id)
    with reply.sessions.begin() as session:
        if loss == "file":
            storage.delete(reply.storage_key)
        elif loss == "delivery":
            session.delete(session.get_one(AgentCallFile, reply.delivery_id))
        elif loss == "receipt":
            session.get_one(AgentCall, reply.call_id).delivery_consumed_at = None
        elif loss == "failed_call":
            session.get_one(AgentCall, reply.call_id).status = CallStatus.FAILED
        elif loss == "sender":
            msg = session.get_one(Message, reply.message_id)
            msg.from_account_id = msg.from_end_user_id = None
        elif loss == "failed_reply":
            session.get_one(Message, reply.message_id).status = MessageStatus.ERROR
        elif loss == "conversation":
            session.get_one(Conversation, reply.conversation_id).is_deleted = True
        elif loss == "source_turn":
            session.get_one(AgentCallParentRun, root).source_message_id = reply.other_message_id
        elif loss == "nested":
            session.get_one(AgentCallParentRun, root).parent_call_id = _id()
        elif loss == "parent_run":
            session.get_one(AgentCallParentRun, root).native_run_id = None
        elif loss == "file_owner":
            session.get_one(ToolFile, reply.file_id).user_id = _id()
        elif loss == "file_run":
            session.get_one(ToolFile, reply.file_id).agent_run_id = None
        elif loss == "wrong_file_run":
            session.get_one(ToolFile, reply.file_id).agent_run_id = _id()
    assert reply.cards() == {}
    with pytest.raises(CallFileError, match="file_deleted" if loss == "file" else "permission_denied"):
        reply.files.download(ticket)


# spec: agent-v2-conversation-runtime/download-delivered-files-from-a-parent-reply
def test_revoking_run_access_invalidates_existing_and_future_reply_links(reply: _Reply) -> None:
    ticket = reply.ticket()
    with reply.sessions.begin() as session:
        if isinstance(reply.actor, MessageEndUser):
            session.get_one(App, reply.app_id).enable_site = False
        else:
            membership = session.scalars(
                select(TenantAccountJoin).filter_by(tenant_id=reply.tenant_id, account_id=reply.actor.account_id)
            ).one()
            membership.role = TenantAccountRole.NORMAL
    assert reply.cards() == {}
    with pytest.raises(CallFileError, match="permission_denied"):
        reply.files.download(ticket)
