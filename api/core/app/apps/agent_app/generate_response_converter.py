"""Agent App clients append both process deltas and ordinary answer frames."""

from collections.abc import Generator
from typing import Any, override

from core.app.apps.agent_chat.generate_response_converter import AgentChatAppGenerateResponseConverter
from core.app.entities.task_entities import AppStreamResponse
from services.agent.streamed_answer import remaining_answer


def _project_answer(frames: Generator[dict[str, Any] | str]) -> Generator[dict[str, Any] | str]:
    """Fold only the last live text segment of a turn, after persistence and moderation.

    The Agent runner sends process text followed by one authoritative answer.
    Thought/tool boundaries start new text segments. Pings and call status updates
    carry no text. Never mutate the original answer, usage or replacement frames.
    """
    text: list[str] = []
    for frame in frames:
        if isinstance(frame, str):
            yield frame
        else:
            match frame["event"]:
                case "agent_message":
                    text.append(frame["answer"])
                    yield frame
                case "message" if text:
                    remainder = remaining_answer("".join(text), frame["answer"])
                    text.clear()
                    if remainder:
                        yield {**frame, "answer": remainder}
                case _:
                    # Answer-only thought updates come between agent_message
                    # chunks and do not end the current assistant segment.
                    new_activity = frame["event"] == "agent_thought" and any(
                        frame.get(key) for key in ("tool", "thought", "tool_activity", "observation")
                    )
                    if new_activity or frame["event"] in ("message_end", "message_replace", "error"):
                        text.clear()
                    yield frame


class AgentAppGenerateResponseConverter(AgentChatAppGenerateResponseConverter):
    @classmethod
    @override
    def convert_stream_full_response(
        cls, stream_response: Generator[AppStreamResponse]
    ) -> Generator[dict[str, Any] | str]:
        """Expose only new text to Console and API callers while keeping full metadata."""
        return _project_answer(super().convert_stream_full_response(stream_response))

    @classmethod
    @override
    def convert_stream_simple_response(
        cls, stream_response: Generator[AppStreamResponse]
    ) -> Generator[dict[str, Any] | str]:
        """Apply the same text contract to the WebApp's filtered response."""
        return _project_answer(super().convert_stream_simple_response(stream_response))


__all__ = ["AgentAppGenerateResponseConverter"]
