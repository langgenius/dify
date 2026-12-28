"""Verify scoped speech message reads against PostgreSQL."""

from collections.abc import Generator
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from models.account import TenantAccountJoin
from models.enums import ConversationFromSource, ConversationStatus, InvokeFrom, MessageStatus
from models.model import App, AppMode, Conversation, Message
from repositories.app.audio import speech_source
from services.entities.message_entities import MessageAccount
from tests.e2e_tests.containers.controllers.console.helpers import (
    create_console_account_and_tenant,
    create_console_app,
)


def _create_conversation(db_session: Session, app: App, account_id: str) -> Conversation:
    """Create a Conversation row via flush() so the rollback-based teardown can remove it."""
    conversation = Conversation(
        app_id=app.id,
        app_model_config_id=None,
        model_provider=None,
        model_id="",
        override_model_configs=None,
        mode=app.mode,
        name=f"Conversation {uuid4()}",
        summary="",
        _inputs={},
        introduction="",
        system_instruction="",
        system_instruction_tokens=0,
        status=ConversationStatus.NORMAL,
        invoke_from=InvokeFrom.WEB_APP,
        from_source=ConversationFromSource.CONSOLE,
        from_end_user_id=None,
        from_account_id=account_id,
        dialogue_count=0,
        is_deleted=False,
    )
    db_session.add(conversation)
    db_session.flush()
    return conversation


def _create_message(
    db_session: Session,
    app: App,
    conversation: Conversation,
    account_id: str,
    *,
    answer: str = "Message answer text",
    status: MessageStatus = MessageStatus.NORMAL,
) -> Message:
    """Create a Message row via flush() so the rollback-based teardown can remove it."""
    message = Message(
        app_id=app.id,
        model_provider=None,
        model_id="",
        override_model_configs=None,
        conversation_id=conversation.id,
        _inputs={},
        query="Test query",
        message={"messages": [{"role": "user", "content": "Test query"}]},
        message_tokens=0,
        message_unit_price=Decimal(0),
        message_price_unit=Decimal("0.001"),
        answer=answer,
        answer_tokens=0,
        answer_unit_price=Decimal(0),
        answer_price_unit=Decimal("0.001"),
        parent_message_id=None,
        provider_response_latency=0,
        total_price=Decimal(0),
        currency="USD",
        status=status,
        invoke_from=InvokeFrom.WEB_APP,
        from_source=ConversationFromSource.CONSOLE,
        from_end_user_id=None,
        from_account_id=account_id,
    )
    db_session.add(message)
    db_session.flush()
    return message


class TestSpeechMessageLookup:
    """The caller owns the short read session."""

    @pytest.fixture(autouse=True)
    def _setup_cleanup(self, db_session_with_containers: Session) -> Generator[None]:
        """Track rows created by shared helpers that commit, then clean up after the test.

        The shared console helpers (create_console_account_and_tenant, create_console_app)
        commit their inserts so the rows survive a simple rollback. This fixture records
        the app/account/tenant created per test and explicitly deletes them after the test
        so the DB does not accumulate state across tests. Conversation/Message rows are
        created via flush() only, so the trailing rollback removes them.
        """
        self._committed_rows: list = []
        yield
        db_session_with_containers.rollback()
        for entity in reversed(self._committed_rows):
            db_session_with_containers.execute(delete(type(entity)).where(type(entity).id == entity.id))
        db_session_with_containers.commit()

    def _setup_app_and_account(self, db_session: Session) -> tuple[App, str, str]:
        """Create committed app/account/tenant using shared helpers and track them for cleanup."""
        account, tenant = create_console_account_and_tenant(db_session)
        app = create_console_app(db_session, tenant_id=tenant.id, account_id=account.id, mode=AppMode.CHAT)

        # Track rows in the order they must be deleted (FK-safe: app and join before account/tenant)
        self._committed_rows.append(app)
        join = db_session.scalar(
            select(TenantAccountJoin).where(
                TenantAccountJoin.account_id == account.id,
                TenantAccountJoin.tenant_id == tenant.id,
            )
        )
        if join is not None:
            self._committed_rows.append(join)
        self._committed_rows.extend([account, tenant])
        return app, account.id, tenant.id

    @pytest.mark.parametrize("case", ["owned", "invalid", "missing", "empty", "deleted"])
    def test_scoped_speech_message(self, db_session_with_containers: Session, case: str) -> None:
        session = db_session_with_containers
        app, account_id, _ = self._setup_app_and_account(session)
        conversation = _create_conversation(session, app, account_id)
        conversation.is_deleted = case == "deleted"
        message = _create_message(session, app, conversation, account_id, answer="" if case == "empty" else "Hello")
        message_id = {"invalid": "invalid-uuid", "missing": str(uuid4())}.get(case, message.id)
        source = speech_source(session, app=app, actor=MessageAccount(account_id), message_id=message_id)
        assert source.message_answer == {"owned": "Hello", "empty": ""}.get(case)
