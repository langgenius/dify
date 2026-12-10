"""Framework-neutral errors for Agent Inner API use cases."""

from enum import StrEnum


class AgentInnerAppNotFoundError(Exception):
    """The requested runtime App does not exist."""


class AgentInnerAppTenantMismatchError(Exception):
    """The runtime App belongs to a different tenant."""


class AgentFileTenantNotFoundError(Exception):
    """The requested tenant is unavailable."""


class AgentFileUploadOwnerNotFoundError(Exception):
    """The upload owner cannot be resolved or the URI cannot be signed."""


class AgentFileDownloadUnavailableError(Exception):
    """The file cannot be resolved into an accessible download URI."""


class AgentLLMModelNotFoundError(Exception):
    """The requested provider model does not exist."""


class AgentToolDeclarationNotFoundError(Exception):
    """The requested tool provider or declaration is unavailable."""


class AgentToolCredentialInvalidError(Exception):
    """The tool credential failed validation."""


class AgentToolParametersInvalidError(Exception):
    """The tool invocation parameters failed validation."""


class AgentToolInvocationFailedError(Exception):
    """The tool invocation could not be completed."""


class AgentToolUnexpectedError(Exception):
    """The tool runtime raised an unexpected error."""


class SandboxUsageFailure(StrEnum):
    """Reasons for rejecting a request before acknowledging any usage."""

    INVALID_COLLECTOR_CHECKPOINT = "invalid_collector_checkpoint"
    INVALID_COLLECTOR_RETENTION_GAP = "invalid_collector_retention_gap"
    INVALID_PROVIDER_IDENTIFIER = "invalid_provider_identifier"
    INVALID_PROVIDER_QUANTITY = "invalid_provider_quantity"
    INVALID_TIMESTAMP = "invalid_timestamp"
    PROVIDER_ENVELOPE_MISMATCH = "provider_envelope_mismatch"
    PROVIDER_PROJECT_MISMATCH = "provider_project_mismatch"
    SANDBOX_METERING_DISABLED = "sandbox_metering_disabled"
    SANDBOX_METERING_PROJECT_NOT_ALLOWED = "sandbox_metering_project_not_allowed"
    SANDBOX_METERING_PROJECT_NOT_CONFIGURED = "sandbox_metering_project_not_configured"
    SANDBOX_METERING_START_IS_IMMUTABLE = "sandbox_metering_start_is_immutable"
    SANDBOX_METERING_START_NOT_CONFIGURED = "sandbox_metering_start_not_configured"
    SANDBOX_METERING_START_REQUIRES_WHOLE_SECOND = "sandbox_metering_start_requires_whole_second"
    TIMESTAMP_REQUIRES_TIMEZONE = "timestamp_requires_timezone"
    TOO_MANY_USAGE_EVENTS = "too_many_usage_events"
    UNSUPPORTED_APPLICATION_EVENT = "unsupported_application_event"


class SandboxUsageError(ValueError):
    """Reject usage that violates a project, activation, or event invariant."""

    def __init__(self, reason: SandboxUsageFailure) -> None:
        """Carry the specific failure independently of the transport."""
        self.reason = reason
        super().__init__(reason.value)
