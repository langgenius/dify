"""Pure business-rule errors for per-application log deletion."""


class LogDeletionDomainError(Exception):
    """Base error for log-deletion domain policy and invariant violations."""


class LogDeletionUnsupportedAppModeError(LogDeletionDomainError):
    """The target application's mode does not support log deletion."""


class InvalidLogDeletionFilterError(LogDeletionDomainError):
    """Submitted log-deletion filter bounds, identities, or status criteria are invalid."""


class InvalidLogDeletionStateTransitionError(LogDeletionDomainError):
    """Requested task state transition violates the log-deletion lifecycle invariants."""


class LogDeletionTaskNotCancelableError(InvalidLogDeletionStateTransitionError):
    """The deletion task has already reached a terminal state and cannot be canceled."""
