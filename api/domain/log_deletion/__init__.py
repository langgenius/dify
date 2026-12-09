"""Pure domain rules and invariants for per-application log deletion."""

from .errors import (
    ApiLogDeletionDisabledError,
    LogDeletionDomainError,
    LogDeletionPaidPlanRequiredError,
    LogDeletionPermissionDeniedError,
    LogDeletionUnsupportedAppModeError,
)
from .policy import (
    PRIVILEGED_LOG_DELETION_ROLES,
    SUPPORTED_LOG_DELETION_APP_MODES,
    can_manage_log_deletion,
    ensure_can_change_api_log_deletion_toggle,
    ensure_can_invoke_service_api_log_deletion,
    ensure_can_manage_log_deletion,
    ensure_supported_log_deletion_app_mode,
)

__all__ = [
    "PRIVILEGED_LOG_DELETION_ROLES",
    "SUPPORTED_LOG_DELETION_APP_MODES",
    "ApiLogDeletionDisabledError",
    "LogDeletionDomainError",
    "LogDeletionPaidPlanRequiredError",
    "LogDeletionPermissionDeniedError",
    "LogDeletionUnsupportedAppModeError",
    "can_manage_log_deletion",
    "ensure_can_change_api_log_deletion_toggle",
    "ensure_can_invoke_service_api_log_deletion",
    "ensure_can_manage_log_deletion",
    "ensure_supported_log_deletion_app_mode",
]
