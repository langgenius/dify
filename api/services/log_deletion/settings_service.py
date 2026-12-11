"""Application service for reading and updating per-app Service API log-deletion settings."""

from dataclasses import dataclass
from typing import Protocol

from domain.log_deletion import (
    ApiLogDeletionDisabledError,
    LogDeletionKind,
    LogDeletionPaidPlanRequiredError,
    LogDeletionPermissionDeniedError,
    LogDeletionUnsupportedAppModeError,
    ensure_app_mode_matches_log_kind,
    ensure_can_change_api_log_deletion_toggle,
    ensure_can_invoke_service_api_log_deletion,
    ensure_can_manage_log_deletion,
    ensure_supported_log_deletion_app_mode,
)
from machinery.context import RequestContext

from .errors import (
    LogDeletionApiDisabledAppError,
    LogDeletionAppNotFoundError,
    LogDeletionForbiddenError,
    LogDeletionPaidPlanRequiredAppError,
    LogDeletionUnsupportedAppModeAppError,
)


@dataclass(frozen=True, slots=True)
class AppLogDeletionTarget:
    """Detached application metadata required to evaluate log-deletion settings policies."""

    tenant_id: str
    app_id: str
    mode: str
    enable_api_log_deletion: bool


@dataclass(frozen=True, slots=True)
class AppApiLogDeletionSettings:
    """Committed per-application Service API log-deletion setting."""

    app_id: str
    enable_api_log_deletion: bool


class AppApiLogDeletionSettingsStore(Protocol):
    """Owner-scoped persistence port for reading and updating the per-app toggle.

    Adapters own their DB sessions and transactions and must constrain every
    read and write by both ``tenant_id`` and ``app_id``.
    """

    def get_target(self, *, tenant_id: str, app_id: str) -> AppLogDeletionTarget | None: ...

    def set_enabled(
        self,
        *,
        tenant_id: str,
        app_id: str,
        enabled: bool,
        updated_by: str,
    ) -> AppApiLogDeletionSettings | None: ...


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
    """Use cases for viewing and toggling an app's Service API log-deletion setting."""

    def __init__(
        self,
        *,
        store: AppApiLogDeletionSettingsStore,
        member_roles: WorkspaceMemberRoleQuery,
        entitlement: LogDeletionEntitlementPolicy,
    ) -> None:
        self._store = store
        self._member_roles = member_roles
        self._entitlement = entitlement

    def get_settings(self, context: RequestContext, app_id: str) -> AppApiLogDeletionSettings:
        """Return the current per-app Service API log-deletion toggle state."""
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

        return AppApiLogDeletionSettings(
            app_id=target.app_id,
            enable_api_log_deletion=target.enable_api_log_deletion,
        )

    def set_enabled(self, context: RequestContext, app_id: str, *, enabled: bool) -> AppApiLogDeletionSettings:
        """Enable or disable Service API log deletion for one owned application."""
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

        requires_paid = self._entitlement.requires_paid_plan()
        # Avoid querying billing when disabling so downgraded workspaces can always turn it off.
        has_paid = self._entitlement.has_paid_plan(tenant_id=tenant_id) if (enabled and requires_paid) else False

        try:
            ensure_can_change_api_log_deletion_toggle(
                role=role,
                app_mode=target.mode,
                target_enabled=enabled,
                requires_paid_plan=requires_paid,
                has_paid_plan=has_paid,
            )
        except LogDeletionPermissionDeniedError as exc:
            raise LogDeletionForbiddenError(str(exc)) from exc
        except LogDeletionUnsupportedAppModeError as exc:
            raise LogDeletionUnsupportedAppModeAppError(str(exc)) from exc
        except LogDeletionPaidPlanRequiredError as exc:
            raise LogDeletionPaidPlanRequiredAppError(str(exc)) from exc

        updated = self._store.set_enabled(
            tenant_id=tenant_id,
            app_id=target.app_id,
            enabled=enabled,
            updated_by=context.account_id,
        )
        if updated is None:
            raise LogDeletionAppNotFoundError("App not found.")
        return updated

    def authorize_service_api_access(
        self,
        *,
        tenant_id: str,
        app_id: str,
        expected_log_kind: LogDeletionKind,
    ) -> AppLogDeletionTarget:
        """Verify mode compatibility, per-app toggle, and Cloud paid entitlement for Service API log deletion."""
        target = self._store.get_target(tenant_id=tenant_id, app_id=app_id)
        if target is None:
            raise LogDeletionAppNotFoundError("App not found.")

        try:
            ensure_app_mode_matches_log_kind(target.mode, expected_log_kind)
        except LogDeletionUnsupportedAppModeError as exc:
            raise LogDeletionUnsupportedAppModeAppError(str(exc)) from exc

        requires_paid = self._entitlement.requires_paid_plan()
        has_paid = (
            self._entitlement.has_paid_plan(tenant_id=tenant_id)
            if (target.enable_api_log_deletion and requires_paid)
            else False
        )
        try:
            ensure_can_invoke_service_api_log_deletion(
                app_mode=target.mode,
                enable_api_log_deletion=target.enable_api_log_deletion,
                requires_paid_plan=requires_paid,
                has_paid_plan=has_paid,
            )
        except LogDeletionUnsupportedAppModeError as exc:
            raise LogDeletionUnsupportedAppModeAppError(str(exc)) from exc
        except ApiLogDeletionDisabledError as exc:
            raise LogDeletionApiDisabledAppError(str(exc)) from exc
        except LogDeletionPaidPlanRequiredError as exc:
            raise LogDeletionPaidPlanRequiredAppError(str(exc)) from exc
        return target
