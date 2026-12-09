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
