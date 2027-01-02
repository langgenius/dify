"""Stable HTTP error contracts for the Agent Inner API."""

from http import HTTPStatus

from libs.exception import BaseHTTPException
from services.errors.agent_inner import SandboxUsageError, SandboxUsageFailure


class InvalidAgentRequestError(BaseHTTPException):
    error_code = "invalid_request"
    description = "The Agent request is malformed."
    code = HTTPStatus.BAD_REQUEST


class AgentFileTenantNotFoundHttpError(BaseHTTPException):
    error_code = "tenant_not_found"
    description = "tenant not found"
    code = HTTPStatus.NOT_FOUND


class AgentFileUploadOwnerNotFoundHttpError(BaseHTTPException):
    error_code = "user_not_found"
    description = "user not found"
    code = HTTPStatus.NOT_FOUND


class AgentFileNotAccessibleHttpError(BaseHTTPException):
    error_code = "file_not_accessible"
    description = "File is not accessible."
    code = HTTPStatus.NOT_FOUND


class AgentInnerAppNotFoundHttpError(BaseHTTPException):
    error_code = "app_not_found"
    description = "App not found."
    code = HTTPStatus.NOT_FOUND


class AgentInnerAppTenantMismatchHttpError(BaseHTTPException):
    error_code = "app_tenant_mismatch"
    description = "App does not belong to the caller tenant."
    code = HTTPStatus.FORBIDDEN


class AgentLLMModelNotFoundHttpError(BaseHTTPException):
    error_code = "model_not_found"
    description = "Model not found."
    code = HTTPStatus.NOT_FOUND


class AgentLLMInvalidModelRequestHttpError(BaseHTTPException):
    error_code = "invalid_model_request"
    description = "Invalid model request."
    code = HTTPStatus.BAD_REQUEST


class AgentLLMQuotaExceededHttpError(BaseHTTPException):
    error_code = "agent_llm_quota_exceeded"
    description = "Insufficient AI Credits."
    code = HTTPStatus.TOO_MANY_REQUESTS


class AgentToolDeclarationNotFoundHttpError(BaseHTTPException):
    error_code = "agent_tool_declaration_not_found"
    description = "Tool declaration not found."
    code = HTTPStatus.NOT_FOUND


class AgentToolCredentialInvalidHttpError(BaseHTTPException):
    error_code = "agent_tool_credential_invalid"
    description = "Invalid tool credential."
    code = HTTPStatus.UNPROCESSABLE_ENTITY


class AgentToolParametersInvalidHttpError(BaseHTTPException):
    error_code = "tool_parameters_invalid"
    description = "Invalid tool parameters."
    code = HTTPStatus.UNPROCESSABLE_ENTITY


class AgentToolInvocationFailedHttpError(BaseHTTPException):
    error_code = "agent_tool_invoke_failed"
    description = "Agent tool invocation failed."
    code = HTTPStatus.UNPROCESSABLE_ENTITY


class AgentToolUnexpectedHttpError(BaseHTTPException):
    error_code = "agent_tool_invoke_unexpected_error"
    description = "Agent tool invocation failed unexpectedly."
    code = HTTPStatus.INTERNAL_SERVER_ERROR


class AgentToolFilePermissionDeniedHttpError(BaseHTTPException):
    error_code = "file_permission_denied"
    description = "File permission denied."
    code = HTTPStatus.FORBIDDEN


class SandboxUsageInvalidRequestError(BaseHTTPException):
    error_code = "sandbox_usage_invalid_request"
    description = "Invalid sandbox usage request."
    code = HTTPStatus.BAD_REQUEST


class SandboxUsageInvalidTimestampError(BaseHTTPException):
    error_code = SandboxUsageFailure.INVALID_TIMESTAMP.value
    description = error_code
    code = HTTPStatus.BAD_REQUEST


class SandboxUsageTimestampRequiresTimezoneError(BaseHTTPException):
    error_code = SandboxUsageFailure.TIMESTAMP_REQUIRES_TIMEZONE.value
    description = error_code
    code = HTTPStatus.BAD_REQUEST


class SandboxUsageInvalidProviderQuantityError(BaseHTTPException):
    error_code = SandboxUsageFailure.INVALID_PROVIDER_QUANTITY.value
    description = error_code
    code = HTTPStatus.BAD_REQUEST


class SandboxUsageProviderProjectMismatchError(BaseHTTPException):
    error_code = SandboxUsageFailure.PROVIDER_PROJECT_MISMATCH.value
    description = error_code
    code = HTTPStatus.FORBIDDEN


class SandboxUsageProviderEnvelopeMismatchError(BaseHTTPException):
    error_code = SandboxUsageFailure.PROVIDER_ENVELOPE_MISMATCH.value
    description = error_code
    code = HTTPStatus.BAD_REQUEST


class SandboxUsageInvalidProviderIdentifierError(BaseHTTPException):
    error_code = SandboxUsageFailure.INVALID_PROVIDER_IDENTIFIER.value
    description = error_code
    code = HTTPStatus.BAD_REQUEST


class SandboxMeteringDisabledError(BaseHTTPException):
    error_code = SandboxUsageFailure.SANDBOX_METERING_DISABLED.value
    description = error_code
    code = HTTPStatus.SERVICE_UNAVAILABLE


class SandboxMeteringProjectNotConfiguredError(BaseHTTPException):
    error_code = SandboxUsageFailure.SANDBOX_METERING_PROJECT_NOT_CONFIGURED.value
    description = error_code
    code = HTTPStatus.SERVICE_UNAVAILABLE


class SandboxMeteringProjectNotAllowedError(BaseHTTPException):
    error_code = SandboxUsageFailure.SANDBOX_METERING_PROJECT_NOT_ALLOWED.value
    description = error_code
    code = HTTPStatus.FORBIDDEN


class SandboxMeteringStartNotConfiguredError(BaseHTTPException):
    error_code = SandboxUsageFailure.SANDBOX_METERING_START_NOT_CONFIGURED.value
    description = error_code
    code = HTTPStatus.SERVICE_UNAVAILABLE


class SandboxMeteringStartRequiresWholeSecondError(BaseHTTPException):
    error_code = SandboxUsageFailure.SANDBOX_METERING_START_REQUIRES_WHOLE_SECOND.value
    description = error_code
    code = HTTPStatus.SERVICE_UNAVAILABLE


class SandboxMeteringStartIsImmutableError(BaseHTTPException):
    error_code = SandboxUsageFailure.SANDBOX_METERING_START_IS_IMMUTABLE.value
    description = error_code
    code = HTTPStatus.CONFLICT


class SandboxUsageTooManyEventsError(BaseHTTPException):
    error_code = SandboxUsageFailure.TOO_MANY_USAGE_EVENTS.value
    description = error_code
    code = HTTPStatus.BAD_REQUEST


class SandboxUsageUnsupportedApplicationEventError(BaseHTTPException):
    error_code = SandboxUsageFailure.UNSUPPORTED_APPLICATION_EVENT.value
    description = error_code
    code = HTTPStatus.BAD_REQUEST


class SandboxUsageInvalidCollectorRetentionGapError(BaseHTTPException):
    error_code = SandboxUsageFailure.INVALID_COLLECTOR_RETENTION_GAP.value
    description = error_code
    code = HTTPStatus.BAD_REQUEST


class SandboxUsageInvalidCollectorCheckpointError(BaseHTTPException):
    error_code = SandboxUsageFailure.INVALID_COLLECTOR_CHECKPOINT.value
    description = error_code
    code = HTTPStatus.BAD_REQUEST


_SANDBOX_USAGE_HTTP_ERRORS: dict[SandboxUsageFailure, type[BaseHTTPException]] = {
    SandboxUsageFailure.INVALID_TIMESTAMP: SandboxUsageInvalidTimestampError,
    SandboxUsageFailure.TIMESTAMP_REQUIRES_TIMEZONE: SandboxUsageTimestampRequiresTimezoneError,
    SandboxUsageFailure.INVALID_PROVIDER_QUANTITY: SandboxUsageInvalidProviderQuantityError,
    SandboxUsageFailure.PROVIDER_PROJECT_MISMATCH: SandboxUsageProviderProjectMismatchError,
    SandboxUsageFailure.PROVIDER_ENVELOPE_MISMATCH: SandboxUsageProviderEnvelopeMismatchError,
    SandboxUsageFailure.INVALID_PROVIDER_IDENTIFIER: SandboxUsageInvalidProviderIdentifierError,
    SandboxUsageFailure.SANDBOX_METERING_DISABLED: SandboxMeteringDisabledError,
    SandboxUsageFailure.SANDBOX_METERING_PROJECT_NOT_CONFIGURED: SandboxMeteringProjectNotConfiguredError,
    SandboxUsageFailure.SANDBOX_METERING_PROJECT_NOT_ALLOWED: SandboxMeteringProjectNotAllowedError,
    SandboxUsageFailure.SANDBOX_METERING_START_NOT_CONFIGURED: SandboxMeteringStartNotConfiguredError,
    SandboxUsageFailure.SANDBOX_METERING_START_REQUIRES_WHOLE_SECOND: SandboxMeteringStartRequiresWholeSecondError,
    SandboxUsageFailure.SANDBOX_METERING_START_IS_IMMUTABLE: SandboxMeteringStartIsImmutableError,
    SandboxUsageFailure.TOO_MANY_USAGE_EVENTS: SandboxUsageTooManyEventsError,
    SandboxUsageFailure.UNSUPPORTED_APPLICATION_EVENT: SandboxUsageUnsupportedApplicationEventError,
    SandboxUsageFailure.INVALID_COLLECTOR_RETENTION_GAP: SandboxUsageInvalidCollectorRetentionGapError,
    SandboxUsageFailure.INVALID_COLLECTOR_CHECKPOINT: SandboxUsageInvalidCollectorCheckpointError,
}

SANDBOX_USAGE_STATE_ERRORS = (
    SandboxMeteringProjectNotConfiguredError,
    SandboxMeteringProjectNotAllowedError,
    SandboxMeteringStartNotConfiguredError,
    SandboxMeteringStartRequiresWholeSecondError,
    SandboxMeteringStartIsImmutableError,
)

# The request schema reports oversized HTTP batches as SandboxUsageInvalidRequestError.
SANDBOX_USAGE_INGEST_ERRORS = (
    *SANDBOX_USAGE_STATE_ERRORS,
    SandboxMeteringDisabledError,
    SandboxUsageInvalidTimestampError,
    SandboxUsageTimestampRequiresTimezoneError,
    SandboxUsageInvalidProviderQuantityError,
    SandboxUsageProviderProjectMismatchError,
    SandboxUsageProviderEnvelopeMismatchError,
    SandboxUsageInvalidProviderIdentifierError,
    SandboxUsageUnsupportedApplicationEventError,
    SandboxUsageInvalidCollectorRetentionGapError,
    SandboxUsageInvalidCollectorCheckpointError,
)


def sandbox_usage_http_error(error: SandboxUsageError) -> BaseHTTPException:
    """Translate a known accounting failure into its stable HTTP code, status, and message."""
    return _SANDBOX_USAGE_HTTP_ERRORS[error.reason]()
