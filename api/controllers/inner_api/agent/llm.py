"""Trusted streaming LLM gateway for dify-agent runs."""

from __future__ import annotations

import json
from collections.abc import Generator
from http import HTTPStatus

from flask import Response, stream_with_context
from flask_restx import Resource
from pydantic import ValidationError

from controllers.common.schema import register_schema_models
from controllers.inner_api import inner_api_ns
from controllers.inner_api.wraps import agent_inner_api_only
from core.errors.error import QuotaExceededError
from extensions.ext_application_services import application_services
from libs.exception import BaseHTTPException
from services.entities.agent_llm_inner import AgentLLMInnerServiceError, AgentLLMInvokeRequest


class AgentLLMInvokeHttpError(BaseHTTPException):
    error_code = "agent_llm_invoke_failed"
    description = "Agent LLM invocation failed."
    code = HTTPStatus.INTERNAL_SERVER_ERROR

    def __init__(self, *, error_code: str, description: str, status_code: int) -> None:
        self.error_code = error_code
        self.description = description
        self.code = status_code
        super().__init__(description)


register_schema_models(inner_api_ns, AgentLLMInvokeRequest)


@inner_api_ns.route("/agent/llm/invoke")
class AgentLLMInvokeApi(Resource):
    """Resolve one dify-agent model request before proxying it."""

    @agent_inner_api_only
    @inner_api_ns.doc("inner_agent_llm_invoke")
    @inner_api_ns.expect(inner_api_ns.models[AgentLLMInvokeRequest.__name__])
    @inner_api_ns.produces(["text/event-stream"])
    def post(self) -> Response:
        try:
            payload = AgentLLMInvokeRequest.model_validate(inner_api_ns.payload or {})
        except ValidationError as exc:
            raise AgentLLMInvokeHttpError(
                error_code="invalid_request",
                description=str(exc),
                status_code=HTTPStatus.BAD_REQUEST,
            ) from exc

        service = application_services().agent_llm
        try:
            prepared = service.prepare(payload)
        except AgentLLMInnerServiceError as exc:
            raise AgentLLMInvokeHttpError(
                error_code=exc.error_code,
                description=exc.description,
                status_code=exc.status_code,
            ) from exc
        except QuotaExceededError as exc:
            raise AgentLLMInvokeHttpError(
                error_code="agent_llm_quota_exceeded",
                description=str(exc) or "Insufficient AI Credits.",
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
            ) from exc
        except ValueError as exc:
            raise AgentLLMInvokeHttpError(
                error_code="invalid_model_request",
                description=str(exc),
                status_code=HTTPStatus.BAD_REQUEST,
            ) from exc

        def generate() -> Generator[str]:
            try:
                for chunk in service.invoke(prepared):
                    # Agent owns its history. Do not reserialize opaque request
                    # messages through the runtime's typed PromptMessage field.
                    envelope = {
                        "code": 0,
                        "message": "",
                        "data": chunk.model_dump(mode="json", exclude={"prompt_messages"}),
                    }
                    yield f"data: {json.dumps(envelope, ensure_ascii=False, separators=(',', ':'))}\n\n"
            except GeneratorExit:
                raise
            except QuotaExceededError as exc:
                error = {
                    "error_type": "AgentLLMQuotaExceededError",
                    "message": str(exc) or "Insufficient hosted model quota remaining.",
                }
                envelope = {
                    "code": -429,
                    "message": json.dumps(error, ensure_ascii=False, separators=(",", ":")),
                    "data": None,
                }
                yield f"data: {json.dumps(envelope, ensure_ascii=False, separators=(',', ':'))}\n\n"
            except Exception as exc:
                error = {
                    "error_type": type(exc).__name__,
                    "message": str(exc) or "Agent LLM invocation failed.",
                }
                envelope = {
                    "code": -500,
                    "message": json.dumps(error, ensure_ascii=False, separators=(",", ":")),
                    "data": None,
                }
                yield f"data: {json.dumps(envelope, ensure_ascii=False, separators=(',', ':'))}\n\n"

        return Response(
            stream_with_context(generate()),  # pyrefly: ignore[no-matching-overload]
            content_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )


__all__ = ["AgentLLMInvokeApi", "AgentLLMInvokeHttpError"]
