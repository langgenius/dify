"""Gray image only. Allow an admitted application's live logs without a grant or billing check."""

from dataclasses import dataclass
from typing import Protocol

from domain.log_deletion import (
    LogDeletionKind,
    LogDeletionPermissionDeniedError,
    LogDeletionUnsupportedAppModeError,
    ensure_app_mode_matches_log_kind,
    ensure_can_manage_log_deletion,
    ensure_supported_log_deletion_app_mode,
)
from machinery.context import RequestContext

from .errors import (
    LogDeletionAppNotFoundError,
    LogDeletionForbiddenError,
    LogDeletionUnsupportedAppModeAppError,
)


@dataclass(frozen=True, slots=True)
class AppLogDeletionTarget:
    """Detached application metadata required to evaluate log-deletion settings policies."""

    tenant_id: str
    app_id: str
    mode: str


@dataclass(frozen=True, slots=True)
class AppApiLogDeletionSettings:
    """Effective Service API log-deletion setting in this build."""

    app_id: str
    enable_api_log_deletion: bool


class AppApiLogDeletionSettingsStore(Protocol):
    """Read application identity and mode in a session scoped by workspace and application."""

    def get_target(self, *, tenant_id: str, app_id: str) -> AppLogDeletionTarget | None: ...


class WorkspaceMemberRoleQuery(Protocol):
    """Read-only port returning the caller's role in an active workspace, or None if unavailable."""

    def get_role(self, *, tenant_id: str, account_id: str) -> str | None: ...


class LogDeletionEntitlementPolicy(Protocol):
    """Deployment and subscription entitlement port for log deletion.

    ``has_paid_plan`` raises ``LogDeletionEntitlementUnavailableError`` when the
    billing backend cannot confirm entitlement (fail closed).
    """

    def requires_paid_plan(self) -> bool: ...

    def has_paid_plan(self, *, tenant_id: str) -> bool: ...


class AppApiLogDeletionSettingsService:
    """Gray access is fixed on. Console inspection still requires the application's workspace owner."""

    def __init__(
        self,
        *,
        store: AppApiLogDeletionSettingsStore,
        member_roles: WorkspaceMemberRoleQuery,
    ) -> None:
        """Bind read-only app and membership queries without loading app or billing state."""
        self._store = store
        self._member_roles = member_roles

    def get_settings(self, context: RequestContext, app_id: str) -> AppApiLogDeletionSettings:
        """Return the fixed gray setting after checking app visibility, mode and workspace ownership."""
        tenant_id = context.active_workspace_id
        role = self._member_roles.get_role(tenant_id=tenant_id, account_id=context.account_id)
        try:
            ensure_can_manage_log_deletion(role)
        except LogDeletionPermissionDeniedError as exc:
            raise LogDeletionForbiddenError(str(exc)) from exc

        target = self._store.get_target(tenant_id=tenant_id, app_id=app_id)
        if target is None:
            raise LogDeletionAppNotFoundError("App not found.")

        try:
            ensure_supported_log_deletion_app_mode(target.mode)
        except LogDeletionUnsupportedAppModeError as exc:
            raise LogDeletionUnsupportedAppModeAppError(str(exc)) from exc

        return AppApiLogDeletionSettings(app_id=target.app_id, enable_api_log_deletion=True)

    def set_enabled(self, context: RequestContext, app_id: str, *, enabled: bool) -> AppApiLogDeletionSettings:
        """Validate owner and app, then acknowledge enablement or explicitly reject disabling without any write."""
        settings = self.get_settings(context, app_id)
        if not enabled:
            raise LogDeletionForbiddenError("Service API log deletion cannot be disabled in the gray test build.")
        return settings

    def authorize_service_api_access(
        self,
        *,
        tenant_id: str,
        app_id: str,
        expected_log_kind: LogDeletionKind,
    ) -> AppLogDeletionTarget:
        """After Service API authentication, reject invisible apps and operations for the wrong log kind."""
        target = self._store.get_target(tenant_id=tenant_id, app_id=app_id)
        if target is None:
            raise LogDeletionAppNotFoundError("App not found.")

        try:
            ensure_app_mode_matches_log_kind(target.mode, expected_log_kind)
        except LogDeletionUnsupportedAppModeError as exc:
            raise LogDeletionUnsupportedAppModeAppError(str(exc)) from exc

        return target
