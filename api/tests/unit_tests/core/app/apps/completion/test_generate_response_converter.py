from collections.abc import Generator

import pytest

from core.app.apps.completion.generate_response_converter import CompletionAppGenerateResponseConverter
from core.app.entities.task_entities import (
    AppStreamResponse,
    CompletionAppBlockingResponse,
    CompletionAppStreamResponse,
    ErrorStreamResponse,
    MessageEndStreamResponse,
    MessageStreamResponse,
    PingStreamResponse,
)


def _blocking(metadata: dict[str, object]) -> CompletionAppBlockingResponse:
    return CompletionAppBlockingResponse(
        task_id="task",
        data=CompletionAppBlockingResponse.Data(
            id="id",
            mode="completion",
            message_id="msg",
            answer="answer",
            metadata=metadata,
            created_at=123,
        ),
    )


class TestCompletionAppGenerateResponseConverter:
    def test_convert_blocking_full_response(self) -> None:
        result = CompletionAppGenerateResponseConverter.convert_blocking_full_response(_blocking({"k": "v"}))

        assert result == {
            "event": "message",
            "task_id": "task",
            "id": "id",
            "message_id": "msg",
            "mode": "completion",
            "answer": "answer",
            "metadata": {"k": "v"},
            "created_at": 123,
        }

    def test_convert_blocking_simple_response_metadata_simplified(self) -> None:
        resource = {
            "dataset_id": "dataset-1",
            "dataset_name": "Dataset 1",
            "document_id": "document-1",
            "document_asset_id": "asset-1",
            "document_revision": 4,
            "document_version": 2,
            "segment_id": "s",
            "position": 1,
            "data_source_type": "file",
            "document_name": "doc",
            "score": 0.9,
            "hit_count": 2,
            "word_count": 128,
            "segment_position": 3,
            "index_node_hash": "abc1234",
            "content": "c",
            "page": 5,
            "title": "Citation Title",
            "files": [{"id": "file-1"}],
            "summary": "sum",
        }
        blocking = _blocking(
            {
                "retriever_resources": [resource | {"extra": "x"}],
                "annotation_reply": {"a": 1},
                "usage": {"t": 2},
            }
        )

        result = CompletionAppGenerateResponseConverter.convert_blocking_simple_response(blocking)

        assert result == {
            "event": "message",
            "task_id": "task",
            "id": "id",
            "message_id": "msg",
            "mode": "completion",
            "answer": "answer",
            "metadata": {"retriever_resources": [resource | {"knowledge_fs_citation": None}]},
            "created_at": 123,
        }

    def test_convert_blocking_simple_response_metadata_not_dict(self) -> None:
        # ``model_copy`` skips validation, so metadata can carry a non-mapping payload.
        data = _blocking({"k": "v"}).data.model_copy(update={"metadata": "bad"})
        blocking = CompletionAppBlockingResponse.model_construct(task_id="task", data=data)

        result = CompletionAppGenerateResponseConverter.convert_blocking_simple_response(blocking)

        assert result["metadata"] == {}

    @pytest.mark.parametrize("simple", [False, True])
    def test_convert_stream_response(self, simple: bool) -> None:
        resource = {
            "segment_id": "s",
            "position": 1,
            "document_name": "doc",
            "score": 0.9,
            "content": "c",
            "summary": "sum",
        }
        metadata = {"retriever_resources": [resource], "annotation_reply": {"a": 1}, "usage": {"t": 2}}
        # The simple form always sends every citation field, with None for the missing ones.
        absent_fields = (
            "dataset_id",
            "knowledge_fs_citation",
            "dataset_name",
            "document_id",
            "document_asset_id",
            "data_source_type",
            "document_revision",
            "document_version",
            "hit_count",
            "word_count",
            "segment_position",
            "index_node_hash",
            "page",
            "title",
            "files",
        )
        simple_metadata = {"retriever_resources": [resource | dict.fromkeys(absent_fields)]}

        def stream() -> Generator[AppStreamResponse]:
            for created_at, stream_response in enumerate(
                (
                    PingStreamResponse(task_id="t"),
                    MessageEndStreamResponse(task_id="t", id="end", metadata=metadata),
                    ErrorStreamResponse(task_id="t", err=ValueError("bad")),
                    MessageStreamResponse(task_id="t", id="1", answer="ok"),
                ),
                start=1,
            ):
                yield CompletionAppStreamResponse(
                    stream_response=stream_response, message_id="m", created_at=created_at
                )

        converter = CompletionAppGenerateResponseConverter
        convert = converter.convert_stream_simple_response if simple else converter.convert_stream_full_response

        expected: list[object] = [
            "ping",
            {
                "event": "message_end",
                "message_id": "m",
                "created_at": 2,
                "task_id": "t",
                "id": "end",
                "metadata": simple_metadata if simple else metadata,
                "files": [],
            },
            {
                "event": "error",
                "message_id": "m",
                "created_at": 3,
                "code": "invalid_param",
                "status": 400,
                "message": "bad",
            },
            # An error does not end the stream: later events are still converted.
            {
                "event": "message",
                "message_id": "m",
                "created_at": 4,
                "task_id": "t",
                "id": "1",
                "answer": "ok",
                "from_variable_selector": [],
            },
        ]
        assert list(convert(stream())) == expected
