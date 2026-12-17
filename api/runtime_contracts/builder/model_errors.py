"""Public Builder model failures for Console admission and worker events.

Only the worker invokes the model. Both boundaries report admission failures
with the same fixed codes and messages, without provider diagnostics.
"""

from enum import StrEnum
from typing import NamedTuple


class BuilderModelErrorCode(StrEnum):
    NOT_ALLOWED = "builder_model_not_allowed"
    UNAVAILABLE = "builder_model_unavailable"
    AVAILABILITY_UNKNOWN = "builder_model_availability_unknown"
    INVOCATION_FAILED = "builder_model_invocation_failed"


class BuilderModelFailure(NamedTuple):
    code: BuilderModelErrorCode
    message: str


MODEL_FAILURES = {
    "model_not_allowed": BuilderModelFailure(
        BuilderModelErrorCode.NOT_ALLOWED, "This workspace does not allow the selected Builder model."
    ),
    "model_unavailable": BuilderModelFailure(
        BuilderModelErrorCode.UNAVAILABLE, "The selected Builder model is unavailable."
    ),
    "model_availability_unknown": BuilderModelFailure(
        BuilderModelErrorCode.AVAILABILITY_UNKNOWN, "Builder could not check model availability."
    ),
    "model_invocation_failed": BuilderModelFailure(
        BuilderModelErrorCode.INVOCATION_FAILED, "Builder model invocation failed."
    ),
}
