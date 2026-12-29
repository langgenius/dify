from collections.abc import Sequence

from constants import UUID_NIL
from models import Message


def extract_thread_messages(messages: Sequence[Message]) -> list[Message]:
    """Return the newest message's available parent chain from newest-first input without modifying it.

    Only a matched root ends the chain. Legacy UUID_NIL links accept the next older message.
    """
    thread_messages: list[Message] = []
    next_message_id = None

    for message in messages:
        if next_message_id in (None, UUID_NIL, message.id):
            thread_messages.append(message)
            next_message_id = message.parent_message_id
            if not next_message_id:
                return thread_messages

    return thread_messages
