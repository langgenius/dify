"""Pure business-rule errors for per-application log deletion."""


class LogDeletionDomainError(Exception):
    """Base error for log-deletion domain policy and invariant violations."""


class LogDeletionPermissionDeniedError(LogDeletionDomainError):
    """The workspace member does not hold a role permitted to manage log deletion."""


class LogDeletionPaidPlanRequiredError(LogDeletionDomainError):
    """The requested log-deletion capability requires an active paid plan."""


class LogDeletionUnsupportedAppModeError(LogDeletionDomainError):
    """The target application's mode does not support log deletion."""


class ApiLogDeletionDisabledError(LogDeletionDomainError):
    """Service API log deletion is disabled for the target application."""
