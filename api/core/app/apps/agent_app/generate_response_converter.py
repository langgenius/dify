"""Agent App clients append both process deltas and ordinary answer frames."""

from collections.abc import Generator
from typing import Any, override

from core.app.apps.agent_chat.generate_response_converter import AgentChatAppGenerateResponseConverter
from core.app.entities.task_entities import (
    AgentMessageStreamResponse,
    AgentThoughtStreamResponse,
    AppStreamResponse,
    ErrorStreamResponse,
    MessageEndStreamResponse,
    MessageReplaceStreamResponse,
    MessageStreamResponse,
)
from services.agent.streamed_answer import remaining_answer


def _project_answer(frames: Generator[AppStreamResponse]) -> Generator[AppStreamResponse]:
    """Fold the last live segment on validated events before either transport serializes them.

    The runner sends process text followed by one authoritative answer.
    Preserve pings, metadata and unrelated events, and never edit the original
    answer used by persistence and moderation.
    """
    text: list[str] = []
    for frame in frames:
        event = frame.stream_response
        match event:
            case AgentMessageStreamResponse():
                text.append(event.answer)
                yield frame
            case MessageStreamResponse() if text:
                remainder = remaining_answer("".join(text), event.answer)
                text.clear()
                if remainder:
                    yield frame.model_copy(update={"stream_response": event.model_copy(update={"answer": remainder})})
            case _:
                # Answer-only thoughts between chunks do not end the assistant segment.
                new_activity = isinstance(event, AgentThoughtStreamResponse) and any(
                    (event.tool, event.thought, event.tool_activity, event.observation)
                )
                if new_activity or isinstance(
                    event, (MessageEndStreamResponse, MessageReplaceStreamResponse, ErrorStreamResponse)
                ):
                    text.clear()
                yield frame


class AgentAppGenerateResponseConverter(AgentChatAppGenerateResponseConverter):
    @classmethod
    def error_message(cls, error: Exception) -> str:
        """Postcondition: the text the stream's error event carries for this error."""
        return str(cls._error_to_stream_response(error)["message"])

    @classmethod
    @override
    def convert_stream_full_response(
        cls, stream_response: Generator[AppStreamResponse]
    ) -> Generator[dict[str, Any] | str]:
        """Expose only new text to Console and API callers while keeping full metadata."""
        return super().convert_stream_full_response(_project_answer(stream_response))

    @classmethod
    @override
    def convert_stream_simple_response(
        cls, stream_response: Generator[AppStreamResponse]
    ) -> Generator[dict[str, Any] | str]:
        """Apply the same text contract to the WebApp's filtered response."""
        return super().convert_stream_simple_response(_project_answer(stream_response))


__all__ = ["AgentAppGenerateResponseConverter"]
