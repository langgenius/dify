"""Application services and contracts for per-application log deletion."""

from .errors import (
    LogDeletionApiDisabledAppError,
    LogDeletionAppNotFoundError,
    LogDeletionEntitlementUnavailableError,
    LogDeletionError,
    LogDeletionForbiddenError,
    LogDeletionPaidPlanRequiredAppError,
    LogDeletionUnsupportedAppModeAppError,
)
from .settings_service import (
    AppApiLogDeletionSettings,
    AppApiLogDeletionSettingsService,
    AppApiLogDeletionSettingsStore,
    AppLogDeletionTarget,
    LogDeletionEntitlementPolicy,
    WorkspaceMemberRoleQuery,
)

__all__ = [
    "AppApiLogDeletionSettings",
    "AppApiLogDeletionSettingsService",
    "AppApiLogDeletionSettingsStore",
    "AppLogDeletionTarget",
    "LogDeletionApiDisabledAppError",
    "LogDeletionAppNotFoundError",
    "LogDeletionEntitlementPolicy",
    "LogDeletionEntitlementUnavailableError",
    "LogDeletionError",
    "LogDeletionForbiddenError",
    "LogDeletionPaidPlanRequiredAppError",
    "LogDeletionUnsupportedAppModeAppError",
    "WorkspaceMemberRoleQuery",
]
