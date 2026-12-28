import logging
from abc import ABC, abstractmethod
from collections.abc import Generator, Iterable, Mapping
from typing import Any, cast

from dify_agent.protocol import RunFailureType
from dify_app_proto.application.v1.application_pb2 import ApplicationEvent
from pydantic import JsonValue

from clients.agent_backend.errors import (
    AgentBackendError,
    AgentBackendHTTPError,
    AgentBackendRunFailedError,
    AgentBackendStreamError,
    AgentBackendTransportError,
    AgentBackendValidationError,
    backend_error_detail,
    backend_reported_failure,
)
from core.app.apps.exc import ModerationInvocationError
from core.app.entities.app_invoke_entities import InvokeFrom
from core.app.entities.task_entities import AppBlockingResponse, AppStreamResponse
from core.app_runner.events import application_events, stream_response
from core.errors.error import ModelCurrentlyNotSupportError, ProviderTokenNotInitError, QuotaExceededError
from graphon.model_runtime.errors.invoke import InvokeError, InvokeRateLimitError
from libs.exception import BaseHTTPException

logger = logging.getLogger(__name__)


class ModerationRejectedHTTPError(BaseHTTPException):
    """Represent an unhandled rejection on a transport, never an app's successful preset reply."""

    error_code = "moderation_rejected"
    code = 400
    description = "The content was rejected by moderation."


class ModerationUnavailableHTTPError(BaseHTTPException):
    """Expose a safe retryable transport error without provider diagnostics."""

    error_code = "moderation_unavailable"
    code = 503
    description = "This message can’t be processed right now. Please try again later."


def moderation_http_exception(
    error: ModerationInvocationError,
) -> ModerationRejectedHTTPError | ModerationUnavailableHTTPError:
    """Convert a classified invocation failure only after app replacement handling; share HTTP/SSE semantics."""
    error_type = (
        ModerationUnavailableHTTPError
        if error.error_code == ModerationUnavailableHTTPError.error_code
        else ModerationRejectedHTTPError
    )
    return error_type(description=str(error))


class AppGenerateResponseConverter[TBlockingResponse: AppBlockingResponse](ABC):
    @classmethod
    def convert_application_events(
        cls, stream: Iterable[AppStreamResponse], *, detail: bool
    ) -> Generator[ApplicationEvent]:
        """Return the local runner's typed stream for the caller's already authorized visibility level."""
        yield from application_events(
            stream, detail=detail, format_error=cls._error_to_stream_response, filter_metadata=cls._get_simple_metadata
        )

    @classmethod
    def _application_stream(
        cls, stream: Generator[AppStreamResponse], *, detail: bool, chat: bool
    ) -> Generator[dict[str, Any] | str]:
        """Convert a workflow or advanced chat stream once, retaining its existing visibility policy."""
        for event in cls.convert_application_events(stream, detail=detail):
            yield stream_response(event, chat=chat)

    @classmethod
    def _cast_blocking_response(cls, response: AppBlockingResponse) -> TBlockingResponse:
        return cast(TBlockingResponse, response)

    @classmethod
    def convert(
        cls, response: AppBlockingResponse | Generator[AppStreamResponse, Any], invoke_from: InvokeFrom
    ) -> Mapping[str, Any] | Generator[str | Mapping[str, Any], Any]:
        if invoke_from in {InvokeFrom.DEBUGGER, InvokeFrom.SERVICE_API}:
            if isinstance(response, AppBlockingResponse):
                return cls.convert_blocking_full_response(cls._cast_blocking_response(response))
            else:

                def _generate_full_response() -> Generator[dict[str, Any] | str, Any]:
                    yield from cls.convert_stream_full_response(response)

                return _generate_full_response()
        else:
            if isinstance(response, AppBlockingResponse):
                return cls.convert_blocking_simple_response(cls._cast_blocking_response(response))
            else:

                def _generate_simple_response() -> Generator[dict[str, Any] | str, Any]:
                    yield from cls.convert_stream_simple_response(response)

                return _generate_simple_response()

    @classmethod
    @abstractmethod
    def convert_blocking_full_response(cls, blocking_response: TBlockingResponse) -> dict[str, Any]:
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def convert_blocking_simple_response(cls, blocking_response: TBlockingResponse) -> dict[str, Any]:
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def convert_stream_full_response(
        cls, stream_response: Generator[AppStreamResponse]
    ) -> Generator[dict[str, Any] | str]:
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def convert_stream_simple_response(
        cls, stream_response: Generator[AppStreamResponse]
    ) -> Generator[dict[str, Any] | str]:
        raise NotImplementedError

    @classmethod
    def _get_simple_metadata(cls, metadata: dict[str, Any]):
        """
        Get simple metadata.
        :param metadata: metadata
        :return:
        """
        # show_retrieve_source
        updated_resources = []
        if "retriever_resources" in metadata:
            for resource in metadata["retriever_resources"]:
                updated_resources.append(
                    {
                        "dataset_id": resource.get("dataset_id"),
                        "knowledge_fs_citation": resource.get("knowledge_fs_citation"),
                        "dataset_name": resource.get("dataset_name"),
                        "document_id": resource.get("document_id"),
                        "document_asset_id": resource.get("document_asset_id"),
                        "segment_id": resource.get("segment_id", ""),
                        "position": resource["position"],
                        "data_source_type": resource.get("data_source_type"),
                        "document_name": resource["document_name"],
                        "document_revision": resource.get("document_revision"),
                        "document_version": resource.get("document_version"),
                        "score": resource["score"],
                        "hit_count": resource.get("hit_count"),
                        "word_count": resource.get("word_count"),
                        "segment_position": resource.get("segment_position"),
                        "index_node_hash": resource.get("index_node_hash"),
                        "content": resource["content"],
                        "page": resource.get("page"),
                        "title": resource.get("title"),
                        "files": resource.get("files"),
                        "summary": resource.get("summary"),
                    }
                )
            metadata["retriever_resources"] = updated_resources

        # show annotation reply
        if "annotation_reply" in metadata:
            del metadata["annotation_reply"]

        # show usage
        if "usage" in metadata:
            del metadata["usage"]

        return metadata

    @classmethod
    def _error_to_stream_response(cls, e: Exception) -> dict[str, JsonValue]:
        """Return a fresh public error body, retaining backend status and logging unexpected causes."""
        if isinstance(e, AgentBackendRunFailedError) and e.error_type == RunFailureType.AGENT_RUN_LIMIT_EXCEEDED:
            return {
                "code": RunFailureType.AGENT_RUN_LIMIT_EXCEEDED.value,
                "status": 400,
                "message": str(e),
            }

        if isinstance(e, AgentBackendHTTPError):
            reported_failure = backend_reported_failure(e)
            return {
                "code": backend_error_detail(e)[0] if reported_failure else "agent_backend_error",
                "status": e.status_code if reported_failure else 502,
                "message": str(e),
            }

        if isinstance(e, AgentBackendTransportError | AgentBackendStreamError | AgentBackendValidationError):
            return {"code": "agent_backend_error", "status": 502, "message": str(e)}

        if isinstance(e, ModerationInvocationError):
            http_error = moderation_http_exception(e)
            return {
                "code": http_error.error_code,
                "status": http_error.code,
                "message": http_error.description,
            }

        error_responses: dict[type[Exception], dict[str, JsonValue]] = {
            ValueError: {"code": "invalid_param", "status": 400},
            ProviderTokenNotInitError: {"code": "provider_not_initialize", "status": 400},
            QuotaExceededError: {
                "code": "provider_quota_exceeded",
                "message": "Your quota for Dify Hosted Model Provider has been exhausted. "
                "Please go to Settings -> Model Provider to complete your own provider credentials.",
                "status": 400,
            },
            ModelCurrentlyNotSupportError: {"code": "model_currently_not_support", "status": 400},
            InvokeError: {"code": "completion_request_error", "status": 400},
            AgentBackendError: {"code": "completion_request_error", "status": 400},
            InvokeRateLimitError: {"code": "rate_limit_error", "status": 429},
        }

        # Determine the response based on the type of exception
        data: dict[str, JsonValue] | None = None
        for k, v in error_responses.items():
            if isinstance(e, k):
                data = v.copy()

        if data:
            data.setdefault("message", getattr(e, "description", None) or str(e))
        else:
            logger.error("Unhandled error in app generate stream", exc_info=e.__cause__ or e)
            data = {
                "code": "internal_server_error",
                "message": "Internal Server Error, please contact support.",
                "status": 500,
            }

        return data
