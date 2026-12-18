"""Verify the actual Agent App stream as consumed by append-only clients."""

from collections.abc import Generator

import pytest

from core.app.apps.agent_app.generate_response_converter import AgentAppGenerateResponseConverter
from core.app.entities.task_entities import (
    AgentMessageStreamResponse,
    AgentThoughtStreamResponse,
    AppStreamResponse,
    ChatbotAppStreamResponse,
    MessageEndStreamResponse,
    MessageStreamResponse,
    PingStreamResponse,
)


@pytest.mark.parametrize("simple", [True, False])
@pytest.mark.parametrize(
    ("parts", "answer", "tail"),
    [
        (["391", " CHILD-OK"], "391 CHILD-OK", ""),
        (["hello"], "hello agent", " agent"),
        (["intermediate final answer"], "final answer", ""),
        (["first"], " continued", " continued"),
        (["ok", "ok"], "okok", ""),
        ([], "standalone", "standalone"),
    ],
)
# spec: agent-v2-conversation-runtime/stream-a-terminal-answer-once
def test_agent_app_answer_delivery(simple: bool, parts: list[str], answer: str, tail: str) -> None:
    """Only subtract already delivered text from the same live segment."""

    def events() -> Generator[AppStreamResponse]:
        for response in (
            *(
                item
                for part in parts
                for item in (
                    AgentThoughtStreamResponse(task_id="t", id="answer", position=0, thought="", tool=""),
                    AgentMessageStreamResponse(task_id="t", id="m", answer=part),
                )
            ),
            PingStreamResponse(task_id="t"),
            MessageStreamResponse(task_id="t", id="m", answer=answer),
            MessageEndStreamResponse(task_id="t", id="m"),
            AgentMessageStreamResponse(task_id="t", id="m", answer="done"),
            AgentThoughtStreamResponse(task_id="t", id="tool", position=1, tool="lookup"),
            MessageStreamResponse(task_id="t", id="m", answer="done"),
        ):
            yield ChatbotAppStreamResponse(conversation_id="c", message_id="m", created_at=1, stream_response=response)

    converter = AgentAppGenerateResponseConverter
    frames = list(
        converter.convert_stream_simple_response(events())
        if simple
        else converter.convert_stream_full_response(events())
    )
    assert "ping" in frames
    assert [item["answer"] for item in frames if isinstance(item, dict) and "answer" in item] == [
        *parts,
        *([tail] if tail else []),
        "done",
        "done",
    ]
    assert sum(isinstance(frame, dict) and frame["event"] == "message_end" for frame in frames) == 1
