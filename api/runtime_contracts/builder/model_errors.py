"""Public Builder model failures shared by Console admission and worker events.

Only these fixed codes and messages may cross either boundary. Policy reasons
and provider diagnostics stay internal.
"""

from typing import NamedTuple


class BuilderModelFailure(NamedTuple):
    code: str
    message: str


MODEL_FAILURES = {
    "model_invocation_failed": BuilderModelFailure(
        "builder_model_invocation_failed", "Builder model invocation failed."
    ),
    "model_not_allowed": BuilderModelFailure(
        "builder_model_not_allowed", "This workspace does not allow the selected Builder model."
    ),
    "model_unavailable": BuilderModelFailure("builder_model_unavailable", "The selected Builder model is unavailable."),
    "model_availability_unknown": BuilderModelFailure(
        "builder_model_availability_unknown", "Builder could not check model availability."
    ),
}
