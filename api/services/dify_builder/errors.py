"""Domain errors raised by the Dify Builder's Dify-service adapter.

These sit alongside (not instead of) ``core.dify_builder.errors`` --
they're specific to the OSS ``WorkflowService`` surface the adapter wraps,
so they live in this package rather than the I/O-free ``core`` layer.
"""

from dataclasses import dataclass

from core.dify_builder.contract import BuilderErrorCode
from core.dify_builder.errors import DraftWouldNotStartError, HashMismatchError

__all__ = [
    "CognitionPolicyErrorSpec",
    "HashMismatchError",
    "PreflightError",
    "WorkflowNotInitializedError",
    "describe_cognition_policy_error",
]


@dataclass(frozen=True, slots=True)
class CognitionPolicyErrorSpec:
    """Public wire error classification shared by HTTP and SSE worker error paths."""

    code: BuilderErrorCode
    message: str
    reason_code: str
    recoverable: bool = True


_COGNITION_POLICY_ERROR_SPECS: dict[str, CognitionPolicyErrorSpec] = {
    "model_invocation_failed": CognitionPolicyErrorSpec(
        code=BuilderErrorCode.MODEL_INVOCATION_FAILED,
        message="Builder model call failed",
        reason_code="model_invocation_failed",
    ),
    "model_not_allowed": CognitionPolicyErrorSpec(
        code=BuilderErrorCode.MODEL_NOT_ALLOWED,
        message="Selected model is not allowed by workspace policy",
        reason_code="model_not_allowed",
    ),
    "model_unavailable": CognitionPolicyErrorSpec(
        code=BuilderErrorCode.MODEL_UNAVAILABLE,
        message="Builder model is unavailable",
        reason_code="model_unavailable",
    ),
    "model_availability_unknown": CognitionPolicyErrorSpec(
        code=BuilderErrorCode.MODEL_AVAILABILITY_UNKNOWN,
        message="Unable to verify Builder model availability",
        reason_code="model_availability_unknown",
    ),
    "builder_disabled": CognitionPolicyErrorSpec(
        code=BuilderErrorCode.FEATURE_UNAVAILABLE,
        message="App Builder is disabled for this workspace",
        reason_code="builder_disabled",
    ),
    "feature_unavailable": CognitionPolicyErrorSpec(
        code=BuilderErrorCode.FEATURE_UNAVAILABLE,
        message="App Builder is unavailable for this workspace",
        reason_code="feature_unavailable",
    ),
    "policy_permission_denied": CognitionPolicyErrorSpec(
        code=BuilderErrorCode.FEATURE_UNAVAILABLE,
        message="Workspace Builder configuration requires administrator attention",
        reason_code="policy_permission_denied",
    ),
}


def describe_cognition_policy_error(reason: str) -> CognitionPolicyErrorSpec:
    """Map an internal ``CognitionPolicyDeniedError`` reason to a stable public code and safe message.

    Postcondition: never exposes raw provider exception text or secret details.
    """
    matched = _COGNITION_POLICY_ERROR_SPECS.get(reason)
    if matched is not None:
        return matched
    return CognitionPolicyErrorSpec(
        code=BuilderErrorCode.BAD_REQUEST,
        message="Workspace Builder configuration requires administrator attention",
        reason_code=reason,
    )


class WorkflowNotInitializedError(Exception):
    """Raised when an app has no draft workflow yet (``get_draft_workflow`` returns ``None``)."""


class PreflightError(DraftWouldNotStartError):
    """Raised by ``apply_repair`` when the graph it was about to write would
    not start: ``services.dify_builder.preflight.preflight_errors`` found a
    node ``Graph.init`` would reject. Subclasses the core
    ``DraftWouldNotStartError`` so the handlers (which cannot import
    ``services``) can tell it apart from a stale intent; still a
    ``ValueError`` underneath.
    """


class EnqueueAcknowledgementError(RuntimeError):
    """The broker may have accepted this command; never automatically enqueue it again."""
