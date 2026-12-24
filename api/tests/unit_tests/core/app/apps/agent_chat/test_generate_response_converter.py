from collections.abc import Generator

import pytest

from core.app.apps.agent_chat.generate_response_converter import AgentChatAppGenerateResponseConverter
from core.app.entities.task_entities import (
    ChatbotAppBlockingResponse,
    ChatbotAppStreamResponse,
    ErrorStreamResponse,
    MessageEndStreamResponse,
    MessageStreamResponse,
    PingStreamResponse,
)


def _citation() -> dict[str, object]:
    """Return a new citation each time, so a converter that changes its input cannot change the expectation."""
    return {
        "dataset_id": "dataset-1",
        "dataset_name": "Dataset 1",
        "document_id": "document-1",
        "document_asset_id": None,
        "document_revision": None,
        "document_version": None,
        "segment_id": "s1",
        "position": 1,
        "data_source_type": "file",
        "document_name": "doc",
        "score": 0.9,
        "hit_count": 2,
        "word_count": 128,
        "segment_position": 3,
        "index_node_hash": "abc1234",
        "content": "content",
        "page": 5,
        "title": "Citation Title",
        "files": [{"id": "file-1"}],
    }


def _blocking(metadata: dict[str, object]) -> ChatbotAppBlockingResponse:
    return ChatbotAppBlockingResponse(
        task_id="task",
        data=ChatbotAppBlockingResponse.Data(
            id="id",
            mode="agent-chat",
            conversation_id="conv",
            message_id="msg",
            answer="answer",
            metadata=metadata,
            created_at=123,
        ),
    )


class TestAgentChatAppGenerateResponseConverterBlocking:
    def test_convert_blocking_full_response(self) -> None:
        result = AgentChatAppGenerateResponseConverter.convert_blocking_full_response(_blocking({"a": 1}))

        assert result == {
            "event": "message",
            "task_id": "task",
            "id": "id",
            "message_id": "msg",
            "conversation_id": "conv",
            "mode": "agent-chat",
            "answer": "answer",
            "metadata": {"a": 1},
            "created_at": 123,
        }

    def test_convert_blocking_simple_response_with_dict_metadata(self) -> None:
        blocking = _blocking(
            {
                "retriever_resources": [_citation()],
                "annotation_reply": {"id": "a"},
                "usage": {"prompt_tokens": 1},
            }
        )

        result = AgentChatAppGenerateResponseConverter.convert_blocking_simple_response(blocking)

        assert result == {
            "event": "message",
            "task_id": "task",
            "id": "id",
            "message_id": "msg",
            "conversation_id": "conv",
            "mode": "agent-chat",
            "answer": "answer",
            "metadata": {"retriever_resources": [_citation() | {"knowledge_fs_citation": None, "summary": None}]},
            "created_at": 123,
        }


class TestAgentChatAppGenerateResponseConverterStream:
    @pytest.mark.parametrize("simple", [False, True])
    def test_convert_stream_response(self, simple: bool) -> None:
        def metadata() -> dict[str, object]:
            return {
                "retriever_resources": [_citation() | {"summary": "summary", "extra": "ignored"}],
                "annotation_reply": {"id": "a"},
                "usage": {"prompt_tokens": 1},
            }

        def stream() -> Generator[ChatbotAppStreamResponse]:
            for created_at, stream_response in enumerate(
                (
                    PingStreamResponse(task_id="t"),
                    MessageStreamResponse(task_id="t", id="m1", answer="hi"),
                    MessageEndStreamResponse(task_id="t", id="m1", metadata=metadata()),
                    ErrorStreamResponse(task_id="t", err=RuntimeError("bad")),
                ),
                start=1,
            ):
                yield ChatbotAppStreamResponse(
                    conversation_id="conv", message_id="msg", created_at=created_at, stream_response=stream_response
                )

        converter = AgentChatAppGenerateResponseConverter
        convert = converter.convert_stream_simple_response if simple else converter.convert_stream_full_response
        simple_metadata = {"retriever_resources": [_citation() | {"knowledge_fs_citation": None, "summary": "summary"}]}

        expected: list[object] = [
            "ping",
            {
                "event": "message",
                "conversation_id": "conv",
                "message_id": "msg",
                "created_at": 2,
                "task_id": "t",
                "id": "m1",
                "answer": "hi",
                "from_variable_selector": [],
            },
            {
                "event": "message_end",
                "conversation_id": "conv",
                "message_id": "msg",
                "created_at": 3,
                "task_id": "t",
                "id": "m1",
                "metadata": simple_metadata if simple else metadata(),
                "files": [],
            },
            {
                "event": "error",
                "conversation_id": "conv",
                "message_id": "msg",
                "created_at": 4,
                "code": "internal_server_error",
                "message": "Internal Server Error, please contact support.",
                "status": 500,
            },
        ]
        assert list(convert(stream())) == expected
