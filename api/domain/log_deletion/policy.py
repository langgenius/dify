"""Centralized domain authorization, mode, toggle, and entitlement policies for log deletion."""

from typing import Final

from .errors import (
    ApiLogDeletionDisabledError,
    LogDeletionPaidPlanRequiredError,
    LogDeletionPermissionDeniedError,
    LogDeletionUnsupportedAppModeError,
)

SUPPORTED_LOG_DELETION_APP_MODES: Final[frozenset[str]] = frozenset(
    {
        "completion",
        "chat",
        "agent-chat",
        "advanced-chat",
        "workflow",
        "agent",
    }
)

# Single centralized Console role gate so tightening to owner-only requires a one-line change.
PRIVILEGED_LOG_DELETION_ROLES: Final[frozenset[str]] = frozenset({"owner", "admin"})


def can_manage_log_deletion(role: str | None) -> bool:
    """Return whether a workspace role is allowed to manage or run Console log deletion."""
    return role is not None and role in PRIVILEGED_LOG_DELETION_ROLES


def ensure_can_manage_log_deletion(role: str | None) -> None:
    """Reject workspace members without a privileged log-deletion role."""
    if not can_manage_log_deletion(role):
        raise LogDeletionPermissionDeniedError("Insufficient workspace role to manage log deletion.")


def ensure_supported_log_deletion_app_mode(app_mode: str) -> None:
    """Reject internal or non-user-facing app modes that do not support log deletion."""
    if app_mode not in SUPPORTED_LOG_DELETION_APP_MODES:
        raise LogDeletionUnsupportedAppModeError(f"Log deletion is not supported for app mode '{app_mode}'.")


def ensure_can_change_api_log_deletion_toggle(
    *,
    role: str | None,
    app_mode: str,
    target_enabled: bool,
    requires_paid_plan: bool,
    has_paid_plan: bool,
) -> None:
    """Validate changing an application's per-app Service API log-deletion toggle.

    Disabling the toggle is always permitted for authorized workspace members even
    when a Cloud workspace has downgraded to a free plan.
    """
    ensure_can_manage_log_deletion(role)
    ensure_supported_log_deletion_app_mode(app_mode)
    if target_enabled and requires_paid_plan and not has_paid_plan:
        raise LogDeletionPaidPlanRequiredError("Enabling Service API log deletion requires a paid plan.")


def ensure_can_invoke_service_api_log_deletion(
    *,
    app_mode: str,
    enable_api_log_deletion: bool,
    requires_paid_plan: bool,
    has_paid_plan: bool,
) -> None:
    """Validate invoking Service API log deletion for an admitted application."""
    ensure_supported_log_deletion_app_mode(app_mode)
    if not enable_api_log_deletion:
        raise ApiLogDeletionDisabledError("Service API log deletion is disabled for this application.")
    if requires_paid_plan and not has_paid_plan:
        raise LogDeletionPaidPlanRequiredError("Service API log deletion requires an active paid plan.")
