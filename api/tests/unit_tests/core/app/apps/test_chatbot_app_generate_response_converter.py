from __future__ import annotations

from collections.abc import Generator

from core.app.apps.chatbot_app_generate_response_converter import (
    ChatbotAppGenerateResponseConverter,
    ResponseMetadata,
)
from core.app.entities.task_entities import (
    AppStreamResponse,
    ChatbotAppBlockingResponse,
    ChatbotAppStreamResponse,
    ErrorStreamResponse,
    MessageEndStreamResponse,
    MessageStreamResponse,
    PingStreamResponse,
)


def _build_blocking_response(metadata: ResponseMetadata | None = None) -> ChatbotAppBlockingResponse:
    return ChatbotAppBlockingResponse(
        task_id="task-1",
        data=ChatbotAppBlockingResponse.Data(
            id="msg-1",
            mode="chat",
            conversation_id="conv-1",
            message_id="msg-1",
            answer="hello",
            metadata=metadata if metadata is not None else {},
            created_at=123456,
        ),
    )


def _build_stream_response() -> Generator[AppStreamResponse]:
    yield ChatbotAppStreamResponse(
        conversation_id="conv-1",
        message_id="msg-1",
        created_at=123456,
        stream_response=PingStreamResponse(task_id="task-1"),
    )
    yield ChatbotAppStreamResponse(
        conversation_id="conv-1",
        message_id="msg-1",
        created_at=123456,
        stream_response=MessageStreamResponse(task_id="task-1", id="msg-1", answer="hi"),
    )
    yield ChatbotAppStreamResponse(
        conversation_id="conv-1",
        message_id="msg-1",
        created_at=123456,
        stream_response=MessageEndStreamResponse(
            task_id="task-1",
            id="msg-1",
            metadata={
                "usage": {"total_tokens": 10},
                "retriever_resources": [
                    {
                        "dataset_id": "ds-1",
                        "dataset_name": "Dataset",
                        "document_id": "doc-1",
                        "document_name": "doc.txt",
                        "segment_id": "seg-1",
                        "position": 1,
                        "score": 0.9,
                        "content": "secret",
                    }
                ],
            },
        ),
    )
    yield ChatbotAppStreamResponse(
        conversation_id="conv-1",
        message_id="msg-1",
        created_at=123456,
        stream_response=ErrorStreamResponse(task_id="task-1", err=ValueError("boom")),
    )


def test_convert_blocking_full_and_simple_response() -> None:
    metadata: ResponseMetadata = {
        "usage": {"total_tokens": 5},
        "retriever_resources": [
            {
                "dataset_id": "ds-1",
                "dataset_name": "Dataset",
                "document_id": "doc-1",
                "document_name": "doc.txt",
                "segment_id": "seg-1",
                "position": 1,
                "score": 0.9,
                "content": "full-content",
            }
        ],
    }
    blocking = _build_blocking_response(metadata=metadata)

    full = ChatbotAppGenerateResponseConverter.convert_blocking_full_response(blocking)
    assert full["event"] == "message"
    assert full["task_id"] == "task-1"
    assert full["answer"] == "hello"
    assert full["metadata"] == metadata

    simple = ChatbotAppGenerateResponseConverter.convert_blocking_simple_response(blocking)
    assert simple["event"] == "message"
    assert "usage" not in simple["metadata"]
    resources = simple["metadata"]["retriever_resources"]
    assert isinstance(resources, list)
    assert len(resources) == 1
    assert resources[0]["content"] == "full-content"


def test_convert_stream_full_and_simple_response() -> None:
    full_chunks = list(ChatbotAppGenerateResponseConverter.convert_stream_full_response(_build_stream_response()))
    assert full_chunks[0] == "ping"
    assert isinstance(full_chunks[1], dict)
    assert full_chunks[1]["event"] == "message"
    assert full_chunks[1]["answer"] == "hi"
    assert isinstance(full_chunks[2], dict)
    assert full_chunks[2]["event"] == "message_end"
    assert "usage" in full_chunks[2]["metadata"]
    assert isinstance(full_chunks[3], dict)
    assert full_chunks[3]["event"] == "error"
    assert full_chunks[3]["status"] == 400

    simple_chunks = list(ChatbotAppGenerateResponseConverter.convert_stream_simple_response(_build_stream_response()))
    assert simple_chunks[0] == "ping"
    assert isinstance(simple_chunks[2], dict)
    assert simple_chunks[2]["event"] == "message_end"
    assert "usage" not in simple_chunks[2]["metadata"]
    assert isinstance(simple_chunks[3], dict)
    assert simple_chunks[3]["event"] == "error"
