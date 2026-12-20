"""Evaluation failures and the public representation of their diagnostics."""

import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Self, overload

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator


class EvaluationWorkflowVersionNotFoundError(Exception):
    """Raised when a workflow version pinned by an evaluation run no longer exists."""


class EvaluationErrorCode(StrEnum):
    """Stable categories permitted in evaluation results and API responses."""

    MODEL_REQUEST_FAILED = "EVAL_MODEL_REQUEST_FAILED"
    METRIC_FAILED = "EVAL_METRIC_FAILED"
    CONTEXT_MISSING = "EVAL_CONTEXT_MISSING"
    UNSUPPORTED_METRIC = "EVAL_UNSUPPORTED_METRIC"
    CUSTOM_EVALUATOR_FAILED = "EVAL_CUSTOM_EVALUATOR_FAILED"
    TARGET_FAILED = "EVAL_TARGET_FAILED"
    TARGET_DATA_MISSING = "EVAL_TARGET_DATA_MISSING"
    RETRIEVAL_FAILED = "EVAL_RETRIEVAL_FAILED"
    RUN_FAILED = "EVAL_RUN_FAILED"
    RUN_DISPATCH_FAILED = "EVAL_RUN_DISPATCH_FAILED"
    RUN_RETRYING = "EVAL_RUN_RETRYING"
    RUN_QUOTA_EXCEEDED = "EVAL_RUN_QUOTA_EXCEEDED"
    APP_CONCURRENCY_TIMEOUT = "EVAL_APP_CONCURRENCY_TIMEOUT"
    INVALID_CONFIG = "EVAL_INVALID_CONFIG"
    JUDGMENT_FAILED = "EVAL_JUDGMENT_FAILED"


_PUBLIC_MESSAGES = {
    EvaluationErrorCode.MODEL_REQUEST_FAILED: (
        "Evaluation model request failed. Check the model configuration and retry."
    ),
    EvaluationErrorCode.METRIC_FAILED: "Metric evaluation failed. Check the evaluation configuration and retry.",
    EvaluationErrorCode.CONTEXT_MISSING: (
        "This metric needs text context present in the model prompt or retrieval result, but none was eligible."
    ),
    EvaluationErrorCode.UNSUPPORTED_METRIC: "The selected metric is not supported by this evaluator.",
    EvaluationErrorCode.CUSTOM_EVALUATOR_FAILED: "Custom evaluator failed. Check its workflow and retry.",
    EvaluationErrorCode.TARGET_FAILED: "Target execution failed. Check the target configuration and retry.",
    EvaluationErrorCode.TARGET_DATA_MISSING: "The target run did not provide data required for this metric.",
    EvaluationErrorCode.RETRIEVAL_FAILED: "Knowledge retrieval failed. Check the knowledge base and retry.",
    EvaluationErrorCode.RUN_FAILED: "Evaluation run failed. Please retry or contact support.",
    EvaluationErrorCode.RUN_DISPATCH_FAILED: "Could not start evaluation. Please retry or contact support.",
    EvaluationErrorCode.RUN_RETRYING: "Evaluation is retrying after a temporary failure.",
    EvaluationErrorCode.RUN_QUOTA_EXCEEDED: (
        "Workflow execution quota was exhausted before the evaluation could finish."
    ),
    EvaluationErrorCode.APP_CONCURRENCY_TIMEOUT: (
        "Evaluation timed out while waiting for the target app concurrency limit. Please retry."
    ),
    EvaluationErrorCode.INVALID_CONFIG: "Evaluation configuration is invalid. Check it and retry.",
    EvaluationErrorCode.JUDGMENT_FAILED: "Evaluation judgment failed. Check its conditions and retry.",
}
_PUBLIC_ERROR_PATTERN = re.compile(r"(?P<code>EVAL_[A-Z_]+): .* \[error_id=(?P<error_id>[0-9a-f]{32})\]")
_LEGACY_ERROR_MESSAGE = "Evaluation failed. Please retry or contact support."
_SAFE_STATIC_ERRORS = frozenset(
    {
        "Agent evaluation row was already completed.",
        "Checkpointed Agent target result is missing.",
        "Checkpointed target workflow results are no longer available.",
        "Checkpointed target workflow run ID is missing.",
        "Evaluation run heartbeat lease expired.",
        "Metric 'tool_call_accuracy' requires non-empty expected_tool_calls.",
        "Missing evaluation result.",
        "No evaluation metrics were generated for this row.",
        "No evaluation result was generated for this row.",
        "Target execution produced no successful node results.",
        "Target execution produced no successful node results for this row.",
        "Target execution returned no workflow run ID.",
        "The customized evaluator app was deleted.",
    }
)


@dataclass(frozen=True, slots=True)
class PublicEvaluationError:
    """A fixed public message and its server-side diagnostic reference."""

    code: EvaluationErrorCode
    error_id: str

    @property
    def text(self) -> str:
        """Render an approved message and reference without exception data.

        Precondition: the code is a supported category and the reference is a UUID hex value.
        Postcondition: the result is canonical and safe for API and XLSX output.
        """
        return f"{self.code.value}: {_PUBLIC_MESSAGES[self.code]} [error_id={self.error_id}]"


def new_public_evaluation_error(code: EvaluationErrorCode) -> PublicEvaluationError:
    """Create a fresh diagnostic reference for an approved error category.

    Precondition: ``code`` is a member of ``EvaluationErrorCode``.
    Postcondition: the returned public text contains no exception data and the
    reference can be attached to the corresponding server-side log event.
    """
    return PublicEvaluationError(code=code, error_id=uuid.uuid4().hex)


class WorkflowTargetFailureReason(StrEnum):
    """Approved summaries for recognizable target workflow errors."""

    TIMEOUT = "The request timed out. Check the service status and timeout settings."
    RATE_LIMIT = "The service rate limit was reached. Check its quota and retry."
    AUTHORIZATION = "The service denied the request. Check the configured credentials and permissions."
    CONNECTION = "The service could not be reached. Check the endpoint and network connection."
    UNKNOWN = "Check the failed run and target configuration, then retry."


_WORKFLOW_FAILURE_REASONS = (
    (
        r"\b(?:(?:read|write|connect)?timeout(?:error|exception)?|timed out|deadline exceeded)\b",
        WorkflowTargetFailureReason.TIMEOUT,
    ),
    (
        r"\b(?:InvokeRateLimitError|rate[ _-]limit|too many requests|status code[: ]+429)\b",
        WorkflowTargetFailureReason.RATE_LIMIT,
    ),
    (
        r"\b(?:InvokeAuthorizationError|unauthorized|authentication failed|permission denied|invalid api key)\b",
        WorkflowTargetFailureReason.AUTHORIZATION,
    ),
    (
        r"\b(?:InvokeConnectionError|connection refused|connection reset|connection failed)\b",
        WorkflowTargetFailureReason.CONNECTION,
    ),
)


class WorkflowTargetFailure(BaseModel):
    """Public details from a failed target run, with no exception payload."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    error_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    workflow_run_id: uuid.UUID
    node_title: str | None = Field(max_length=255)
    reason: WorkflowTargetFailureReason
    search_app_logs: bool

    @field_validator("node_title", mode="before")
    @classmethod
    def _clean_node_title(cls, value: object) -> object:
        """Make a stored title safe to display as single-line spreadsheet text."""
        if isinstance(value, str):
            return re.sub(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff\ufffe\uffff]", " ", value).strip()[:255] or None
        return value

    @property
    def error_text(self) -> str:
        """Return the canonical public error associated with these details."""
        return PublicEvaluationError(EvaluationErrorCode.TARGET_FAILED, self.error_id).text

    @classmethod
    def from_execution(
        cls,
        error_id: str,
        workflow_run_id: str,
        node_title: str | None,
        execution_error: str,
        *,
        search_app_logs: bool,
    ) -> Self:
        """Classify a scoped failed run without retaining unrestricted runtime text.

        Precondition: the run ID and optional node title come from the target execution.
        Postcondition: the result contains only the title, identifiers and approved copy.
        """
        reason = next(
            (
                reason
                for pattern, reason in _WORKFLOW_FAILURE_REASONS
                if re.search(pattern, execution_error, re.IGNORECASE)
            ),
            WorkflowTargetFailureReason.UNKNOWN,
        )
        return cls(
            error_id=error_id,
            workflow_run_id=uuid.UUID(workflow_run_id),
            node_title=node_title,
            reason=reason,
            search_app_logs=search_app_logs,
        )

    def format_for_export(self) -> str:
        """Render approved details for the associated result cell."""
        node = f' at node "{self.node_title}"' if self.node_title else ""
        run_reference = f"Workflow run ID {self.workflow_run_id}."
        if self.search_app_logs:
            run_reference = f"Search the target app's Logs for workflow run ID {self.workflow_run_id} for details."
        return (
            f"{EvaluationErrorCode.TARGET_FAILED}: Target execution failed{node}. {self.reason} {run_reference} "
            f"[error_id={self.error_id}]"
        )


type WorkflowTargetError = str | WorkflowTargetFailure


WORKFLOW_TARGET_FAILURE_METADATA_KEY = "workflow_target_failure"


def load_workflow_target_failure(error: str | None, metadata: Mapping[str, object]) -> WorkflowTargetFailure | None:
    """Read diagnostics only when they match the row's canonical target error.

    Precondition: persisted fields may come from older runs or contain mixed public errors.
    Postcondition: absent, invalid, or unrelated details are ignored.
    """
    data = metadata.get(WORKFLOW_TARGET_FAILURE_METADATA_KEY)
    if not error or data is None:
        return None

    try:
        failure = WorkflowTargetFailure.model_validate(data)
    except ValidationError:
        return None
    return failure if failure.error_text in error.split("; ") else None


@overload
def safe_evaluation_error_text(error: None) -> None: ...


@overload
def safe_evaluation_error_text(error: str) -> str: ...


def safe_evaluation_error_text(error: str | None) -> str | None:
    """Allow only canonical public errors through a result serialization boundary.

    Precondition: ``error`` is absent or an untrusted persisted/result string.
    Postcondition: unknown, legacy, or mixed raw errors become a fixed generic
    message; known public errors retain their original diagnostic references.
    """
    if error is None:
        return None

    parts = error.split("; ")
    for part in parts:
        if part not in _SAFE_STATIC_ERRORS:
            match = _PUBLIC_ERROR_PATTERN.fullmatch(part)
            if match is None:
                return _LEGACY_ERROR_MESSAGE
            try:
                code = EvaluationErrorCode(match.group("code"))
            except ValueError:
                return _LEGACY_ERROR_MESSAGE
            if part != PublicEvaluationError(code=code, error_id=match.group("error_id")).text:
                return _LEGACY_ERROR_MESSAGE
    return error
