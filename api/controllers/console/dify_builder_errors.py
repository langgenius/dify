"""Translate Builder application failures at the Console transport boundary."""

from core.dify_builder.errors import BadRequestError, BusyError, ConflictError, ModelUnavailableError, NotFoundError
from libs.exception import BaseHTTPException
from runtime_contracts.builder.execution import BuilderExecutionPolicyError
from runtime_contracts.builder.model_errors import MODEL_FAILURES
from services.dify_builder.application.cognition_policy import CognitionPolicyDeniedError


class BuilderModelInvocationFailedError(BaseHTTPException):
    code = 400
    error_code, description = MODEL_FAILURES["model_invocation_failed"]


class BuilderModelNotAllowedError(BaseHTTPException):
    code = 400
    error_code, description = MODEL_FAILURES["model_not_allowed"]


class BuilderModelUnavailableError(BaseHTTPException):
    code = 400
    error_code, description = MODEL_FAILURES["model_unavailable"]


class BuilderModelAvailabilityUnknownError(BaseHTTPException):
    code = 400
    error_code, description = MODEL_FAILURES["model_availability_unknown"]


MODEL_ERRORS = (
    BuilderModelInvocationFailedError,
    BuilderModelNotAllowedError,
    BuilderModelUnavailableError,
    BuilderModelAvailabilityUnknownError,
)
_MODEL_HTTP_ERRORS = {error.error_code: error for error in MODEL_ERRORS}


def dify_builder_error_response(exc: Exception) -> tuple[dict, int] | None:
    """Raise documented model errors and preserve unrelated legacy Builder responses.

    Unknown exceptions return None so the caller can re-raise the original failure.
    Model diagnostics are never included in the public body.
    """
    if isinstance(exc, ModelUnavailableError):
        raise BuilderModelUnavailableError() from exc
    if isinstance(exc, CognitionPolicyDeniedError):
        failure = MODEL_FAILURES.get(exc.reason)
        if failure is not None:
            raise _MODEL_HTTP_ERRORS[failure.code]() from exc
        return {
            "code": "model_unavailable",
            "message": "Workspace Builder configuration requires administrator attention",
            "reason_code": exc.reason,
            "recoverable": True,
        }, 400
    if isinstance(exc, BuilderExecutionPolicyError):
        reason = exc.reason_code
        if reason in {"native_owner_mismatch", "execution_owner_mismatch"}:
            return {"code": "not_found"}, 404
        if reason == "execution_permission_denied":
            return {"code": "bad_request", "message": "Test permission denied", "reason_code": reason}, 403
        unavailable = reason in {
            "native_runtime_unavailable",
            "native_profile_unavailable",
            "native_binding_unavailable",
            "native_disclosure_unavailable",
        }
        return {
            "code": "feature_unavailable" if unavailable else "conflict",
            "message": "Test capability unavailable"
            if unavailable
            else "Test state changed; refresh before continuing",
            "reason_code": reason,
            "recoverable": True,
        }, 503 if unavailable else 409
    if isinstance(exc, BadRequestError):
        return {"code": "bad_request"}, 400
    # NotFoundError ALWAYS maps to a generic 404 regardless of message text
    # (owner-mismatch must be indistinguishable from a missing session).
    if isinstance(exc, NotFoundError):
        return {"code": "not_found"}, 404
    if isinstance(exc, ConflictError):
        return {"code": "conflict"}, 409
    if isinstance(exc, BusyError):
        return {"code": "session_busy"}, 409
    return None
