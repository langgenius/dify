import re
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import Engine, event
from sqlalchemy.orm import Session

from constants import UUID_NIL
from core.prompt.utils.extract_thread_messages import extract_thread_messages
from core.prompt.utils.get_thread_messages_length import get_thread_messages_length
from models.enums import ConversationFromSource
from models.model import Message

ID1 = "9b2f6c1e-4d7a-4e0b-8f53-2a6d1c7e9b04"
ID2 = "17c4e8a2-6b3d-4f95-a1e0-5d8b3f2c7a61"
ID3 = "e05a9d73-2c18-4b6f-9d42-7f1e6a3b8c25"
ID4 = "4a8d1f56-9e27-4c3b-b670-c3f5e2a19d78"
ID5 = "c36b7e90-5f41-4a8d-8e29-1b9d4c6f0a37"


def _persisted_message(
    *,
    message_id: str,
    conversation_id: str,
    parent_message_id: str,
    answer: str,
    created_at: datetime,
    answer_tokens: int = 0,
) -> Message:
    message = Message(
        id=message_id,
        app_id="app-id",
        conversation_id=conversation_id,
        query="question",
        message={"role": "user", "content": "question"},
        answer=answer,
        message_unit_price=Decimal("0.0001"),
        answer_unit_price=Decimal("0.0001"),
        currency="USD",
        from_source=ConversationFromSource.API,
        parent_message_id=parent_message_id,
        message_tokens=0,
        answer_tokens=answer_tokens,
    )
    message._inputs = {}
    message.created_at = created_at
    message.updated_at = created_at
    return message


def _unsaved_message(message_id: str, parent_message_id: str | None, answer: str = "answer") -> Message:
    """A Message that is never flushed, so only the thread fields need to be meaningful."""
    return Message(id=message_id, parent_message_id=parent_message_id, answer=answer)


@pytest.mark.parametrize(
    ("message_and_parent_ids", "expected_ids"),
    [
        pytest.param([], [], id="empty"),
        pytest.param([(ID1, UUID_NIL)], [ID1], id="single-message"),
        pytest.param(
            [(ID5, ID4), (ID4, ID3), (ID3, ID2), (ID2, ID1), (ID1, UUID_NIL)],
            [ID5, ID4, ID3, ID2, ID1],
            id="linear-thread",
        ),
        pytest.param([(ID4, ID2), (ID3, ID2), (ID2, ID1), (ID1, UUID_NIL)], [ID4, ID2, ID1], id="branched-thread"),
        pytest.param([(ID3, ID2), (ID2, ID1), (ID1, ID5)], [ID3, ID2, ID1], id="oldest-parent-not-loaded"),
        pytest.param([(ID3, UUID_NIL), (ID2, UUID_NIL), (ID1, UUID_NIL)], [ID3, ID2, ID1], id="legacy-messages"),
        pytest.param(
            [(ID5, ID4), (ID4, ID2), (ID3, ID2), (ID2, UUID_NIL), (ID1, UUID_NIL)],
            [ID5, ID4, ID2, ID1],
            id="branch-on-legacy-messages",
        ),
        pytest.param([(ID2, None), (ID1, UUID_NIL)], [ID2], id="regenerated-first-message-starts-new-thread"),
    ],
)
def test_extract_thread_messages(message_and_parent_ids: list[tuple[str, str | None]], expected_ids: list[str]) -> None:
    messages = {message_id: _unsaved_message(message_id, parent) for message_id, parent in message_and_parent_ids}

    result = extract_thread_messages(list(messages.values()))

    assert result == [messages[message_id] for message_id in expected_ids]


@pytest.mark.parametrize("sqlite_session", [(Message,)], indirect=True)
def test_get_thread_messages_length_excludes_newly_created_empty_answer(sqlite_session: Session) -> None:
    id1, id2 = str(uuid4()), str(uuid4())
    now = datetime.now()
    messages = [
        _persisted_message(
            message_id=id2,
            conversation_id="conversation-1",
            parent_message_id=id1,
            answer="",
            created_at=now,
        ),
        _persisted_message(
            message_id=id1,
            conversation_id="conversation-1",
            parent_message_id=UUID_NIL,
            answer="ok",
            created_at=now - timedelta(seconds=1),
        ),
        _persisted_message(
            message_id=str(uuid4()),
            conversation_id="other-conversation",
            parent_message_id=UUID_NIL,
            answer="unrelated",
            created_at=now + timedelta(seconds=1),
        ),
    ]
    sqlite_session.add_all(messages)
    sqlite_session.commit()

    length = get_thread_messages_length("conversation-1", session=sqlite_session)

    assert length == 1


@pytest.mark.parametrize("sqlite_session", [(Message,)], indirect=True)
def test_get_thread_messages_length_keeps_in_progress_message_with_tokens(sqlite_session: Session) -> None:
    # Regression for #37880: a streaming/in-progress message has an empty answer
    # but answer_tokens > 0, so it must not be excluded from the thread length.
    id1, id2 = str(uuid4()), str(uuid4())
    now = datetime.now()
    messages = [
        _persisted_message(
            message_id=id2,
            conversation_id="conversation-in-progress",
            parent_message_id=id1,
            answer="",
            created_at=now,
            answer_tokens=5,
        ),
        _persisted_message(
            message_id=id1,
            conversation_id="conversation-in-progress",
            parent_message_id=UUID_NIL,
            answer="ok",
            created_at=now - timedelta(seconds=1),
        ),
    ]
    sqlite_session.add_all(messages)
    sqlite_session.commit()

    length = get_thread_messages_length("conversation-in-progress", session=sqlite_session)

    assert length == 2


def test_get_thread_messages_length_skips_saved_prompt_column(sqlite_engine: Engine, sqlite_session: Session) -> None:
    """Message.message stores each turn's full prompt, so counting the thread must neither select nor lazy-load it."""
    id1, id2 = str(uuid4()), str(uuid4())
    now = datetime.now()
    sqlite_session.add_all(
        [
            _persisted_message(
                message_id=id2,
                conversation_id="conversation-3",
                parent_message_id=id1,
                answer="latest-answer",
                created_at=now,
            ),
            _persisted_message(
                message_id=id1,
                conversation_id="conversation-3",
                parent_message_id=UUID_NIL,
                answer="older-answer",
                created_at=now - timedelta(seconds=1),
            ),
        ]
    )
    sqlite_session.commit()
    # Reload rows from the database instead of reusing fully loaded instances from the identity map.
    sqlite_session.expunge_all()
    statements: list[str] = []

    def record_statement(
        _connection: object,
        _cursor: object,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        statements.append(statement)

    event.listen(sqlite_engine, "before_cursor_execute", record_statement)
    try:
        length = get_thread_messages_length("conversation-3", session=sqlite_session)
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", record_statement)

    assert length == 2
    message_selects = [sql for sql in statements if "FROM messages" in sql]
    assert len(message_selects) == 1
    assert re.search(r"\bmessages\.message\b", message_selects[0]) is None
