"""Application-layer error hierarchy for per-application log deletion."""


class LogDeletionError(Exception):
    """Base application error translated at transport boundaries."""


class LogDeletionAppNotFoundError(LogDeletionError):
    """The target application does not exist in the caller's workspace."""


class LogDeletionForbiddenError(LogDeletionError):
    """The caller lacks the required workspace role for log deletion."""


class LogDeletionPaidPlanRequiredAppError(LogDeletionError):
    """A paid Cloud subscription plan is required for this log-deletion operation."""


class LogDeletionEntitlementUnavailableError(LogDeletionError):
    """Billing entitlement could not be verified; fail closed."""


class LogDeletionUnsupportedAppModeAppError(LogDeletionError):
    """The target application mode does not support log deletion."""


class LogDeletionApiDisabledAppError(LogDeletionError):
    """Per-application Service API log deletion is disabled."""


class LogDeletionInvalidFilterAppError(LogDeletionError):
    """Submitted log-deletion filter parameters are invalid."""


class LogDeletionTaskInProgressError(LogDeletionError):
    """Another active log-deletion task already exists for this application."""


class LogDeletionTaskNotFoundError(LogDeletionError):
    """The requested log-deletion task does not exist in the target application scope."""


class LogDeletionTaskNotCancelableAppError(LogDeletionError):
    """The log-deletion task is already terminal and cannot be canceled."""


class LogDeletionRetryableError(LogDeletionError):
    """Transient failure during batch deletion that should be retried on a later attempt."""

    def __init__(self, message: str, *, error_code: str = "log_deletion_transient_error") -> None:
        super().__init__(message)
        self.error_code = error_code


class LogDeletionExecutorNotConfiguredError(LogDeletionError):
    """No batch deleter is registered yet for the task's log kind."""
