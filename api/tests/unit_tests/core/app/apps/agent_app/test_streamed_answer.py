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
    MessageReplaceStreamResponse,
    MessageStreamResponse,
    PingStreamResponse,
)
from services.agent.streamed_answer import FileReplyText, without_transfer_links


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "[Download report.csv](https://files.example/files/agent-call/download?ticket=.test.stub)",
            "Download report.csv",
        ),
        (
            "Report: [a](/files/agent-call/download?ticket=[redacted]) and [b](https://example.org/)",
            "Report: a and [b](https://example.org/)",
        ),
        ("File: https://files.example/files/agent-call/download?ticket=opaque_token", "File: "),
        ("Finished. /files/agent-call/upload?ticket=abc Done", "Finished.  Done"),
        (
            "Ordinary [file](https://test.invalid/other?ticket=test).",
            "Ordinary [file](https://test.invalid/other?ticket=test).",
        ),
    ],
)
# spec: agent-v2-conversation-runtime/download-delivered-files-from-a-parent-reply
def test_reply_strips_only_runtime_transfers_at_any_chunk_boundary(raw: str, expected: str) -> None:
    assert without_transfer_links(raw) == expected
    for offset in range(len(raw) + 1):
        stream = FileReplyText()
        prefix = stream.push(raw[:offset])
        assert expected.startswith(prefix)
        assert prefix + stream.push(raw[offset:]) + stream.finish() == expected
        assert stream.finish() == ""
    stream = FileReplyText()
    assert "".join(stream.push(ch) for ch in raw) + stream.finish() == expected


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


def test_replacement_resets_answer_folding_without_mutating_the_authoritative_frame() -> None:
    final = MessageStreamResponse(task_id="t", id="m", answer="full answer")

    def events() -> Generator[AppStreamResponse]:
        for event in (
            AgentMessageStreamResponse(task_id="t", id="m", answer="full answer"),
            MessageReplaceStreamResponse(task_id="t", answer="replacement", reason="moderation"),
            MessageStreamResponse(task_id="t", id="m", answer="full answer"),
            AgentMessageStreamResponse(task_id="t", id="m", answer="full "),
            final,
        ):
            yield ChatbotAppStreamResponse(conversation_id="c", message_id="m", created_at=1, stream_response=event)

    frames = list(AgentAppGenerateResponseConverter.convert_stream_full_response(events()))
    assert [(frame["event"], frame["answer"]) for frame in frames if isinstance(frame, dict)] == [
        ("agent_message", "full answer"),
        ("message_replace", "replacement"),
        ("message", "full answer"),
        ("agent_message", "full "),
        ("message", "answer"),
    ]
    assert final.answer == "full answer"
