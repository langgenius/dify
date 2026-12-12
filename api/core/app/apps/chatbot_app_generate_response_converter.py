from collections.abc import Generator
from typing import Any, TypedDict, override

from pydantic import JsonValue

from core.app.apps.base_app_generate_response_converter import AppGenerateResponseConverter
from core.app.entities.task_entities import (
    AppStreamResponse,
    ChatbotAppBlockingResponse,
    ChatbotAppStreamResponse,
    ErrorStreamResponse,
    MessageEndStreamResponse,
    PingStreamResponse,
)


class RetrieverResource(TypedDict, total=False):
    dataset_id: str
    dataset_name: str
    document_id: str
    document_name: str
    segment_id: str
    position: int
    score: float
    content: str


class ResponseMetadata(TypedDict, total=False):
    usage: dict[str, int]
    retriever_resources: list[RetrieverResource]


class ChatbotAppGenerateResponseConverter(AppGenerateResponseConverter[ChatbotAppBlockingResponse]):
    """Shared response converter for chatbot-style apps (chat and agent_chat)."""

    @classmethod
    @override
    def convert_blocking_full_response(cls, blocking_response: ChatbotAppBlockingResponse):
        """
        Convert blocking full response.
        :param blocking_response: blocking response
        :return:
        """
        response = {
            "event": "message",
            "task_id": blocking_response.task_id,
            "id": blocking_response.data.id,
            "message_id": blocking_response.data.message_id,
            "conversation_id": blocking_response.data.conversation_id,
            "mode": blocking_response.data.mode,
            "answer": blocking_response.data.answer,
            "metadata": blocking_response.data.metadata,
            "created_at": blocking_response.data.created_at,
        }

        return response

    @classmethod
    @override
    def convert_blocking_simple_response(cls, blocking_response: ChatbotAppBlockingResponse):
        """
        Convert blocking simple response.
        :param blocking_response: blocking response
        :return:
        """
        response = cls.convert_blocking_full_response(blocking_response)

        metadata = blocking_response.data.metadata
        response["metadata"] = cls._get_simple_metadata(metadata) if isinstance(metadata, dict) else {}

        return response

    @classmethod
    @override
    def convert_stream_full_response(
        cls, stream_response: Generator[AppStreamResponse]
    ) -> Generator[dict[str, Any] | str]:
        """
        Convert stream full response.
        :param stream_response: stream response
        :return:
        """
        for chunk in stream_response:
            if not isinstance(chunk, ChatbotAppStreamResponse):
                continue
            sub_stream_response = chunk.stream_response

            if isinstance(sub_stream_response, PingStreamResponse):
                yield "ping"
                continue

            response_chunk: dict[str, JsonValue] = {
                "event": sub_stream_response.event.value,
                "conversation_id": chunk.conversation_id,
                "message_id": chunk.message_id,
                "created_at": chunk.created_at,
            }

            if isinstance(sub_stream_response, ErrorStreamResponse):
                data = cls._error_to_stream_response(sub_stream_response.err)
                response_chunk.update(data)
            else:
                response_chunk.update(sub_stream_response.model_dump(mode="json"))
            yield response_chunk

    @classmethod
    @override
    def convert_stream_simple_response(
        cls, stream_response: Generator[AppStreamResponse]
    ) -> Generator[dict[str, Any] | str]:
        """
        Convert stream simple response.
        :param stream_response: stream response
        :return:
        """
        for chunk in stream_response:
            if not isinstance(chunk, ChatbotAppStreamResponse):
                continue
            sub_stream_response = chunk.stream_response

            if isinstance(sub_stream_response, PingStreamResponse):
                yield "ping"
                continue

            response_chunk: dict[str, JsonValue] = {
                "event": sub_stream_response.event.value,
                "conversation_id": chunk.conversation_id,
                "message_id": chunk.message_id,
                "created_at": chunk.created_at,
            }

            match sub_stream_response:
                case MessageEndStreamResponse():
                    sub_stream_response_dict = sub_stream_response.model_dump(mode="json")
                    metadata = sub_stream_response_dict.get("metadata", {})
                    sub_stream_response_dict["metadata"] = cls._get_simple_metadata(metadata)
                    response_chunk.update(sub_stream_response_dict)
                case ErrorStreamResponse():
                    data = cls._error_to_stream_response(sub_stream_response.err)
                    response_chunk.update(data)
                case _:
                    response_chunk.update(sub_stream_response.model_dump(mode="json"))

            yield response_chunk
