"""Application service for resolving web-app access."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Protocol

from enums import WebAppAccessMode
from services.entities.passport_entities import WebAppGrant
from services.web_passport_service import WebAppAuthType, WebPassportAccessDeniedError, resolve_web_app_auth_type


class WebAppAccessQuery(Protocol):
    def find_app_id_by_code(self, app_code: str) -> str | None: ...

    def is_app_available(self, app_id: str) -> bool: ...


class WebAppAccessPolicyGateway(Protocol):
    def get_access_mode(self, app_id: str) -> WebAppAccessMode: ...

    def sso_updated_at(self, *, external: bool) -> datetime: ...

    def is_user_allowed(self, *, user_id: str, app_id: str) -> bool: ...


class WebAppAccessModesQuery(Protocol):
    def __call__(self, *, app_ids: Sequence[str]) -> Mapping[str, WebAppAccessMode]: ...


class WebAppUserPermissionsQuery(Protocol):
    def __call__(self, *, user_id: str, app_ids: Sequence[str]) -> Mapping[str, bool]: ...


class WebAppAccessReferenceRequiredError(ValueError):
    """Raised when neither an app ID nor an app code was provided."""


class WebAppAccessAppNotFoundError(LookupError):
    """Raised when an app code does not resolve to an app."""


class WebAppQuotaDisabledError(Exception):
    """A published WebApp was disabled by its quota owner."""


class WebAppAccessUnavailableError(RuntimeError):
    """Raised when an access dependency cannot answer the query."""


class WebAppAccessQueryService:
    def __init__(
        self,
        *,
        access: WebAppAccessQuery,
        policy: WebAppAccessPolicyGateway,
        webapp_auth_enabled: bool,
        get_access_modes: WebAppAccessModesQuery,
        get_user_permissions: WebAppUserPermissionsQuery,
    ) -> None:
        self._access: WebAppAccessQuery = access
        self._policy: WebAppAccessPolicyGateway = policy
        self._webapp_auth_enabled: bool = webapp_auth_enabled
        self._get_access_modes: WebAppAccessModesQuery = get_access_modes
        self._get_user_permissions: WebAppUserPermissionsQuery = get_user_permissions

    def is_webapp_auth_enabled(self) -> bool:
        """Use the same deployment policy for issuance and verification."""
        return self._webapp_auth_enabled

    def resolve_app_id(self, *, app_id: str | None = None, app_code: str | None = None) -> str:
        """Resolve a published public App identity without tokens or user writes."""
        if app_code:
            app_id = self._access.find_app_id_by_code(app_code)
            if app_id is None:
                raise WebAppAccessAppNotFoundError
        elif app_id and not self._access.is_app_available(app_id):
            raise WebAppAccessAppNotFoundError
        if not app_id:
            raise WebAppAccessReferenceRequiredError("appId or appCode must be provided")
        return app_id

    def get_access_mode(self, *, app_id: str | None, app_code: str | None) -> WebAppAccessMode:
        # Preserve the auth-disabled, reference-free bootstrap shortcut. Supplied
        # references must still resolve to a live App regardless of auth settings.
        if not self._webapp_auth_enabled and not app_id and not app_code:
            return WebAppAccessMode.PUBLIC
        app_id = self.resolve_app_id(app_id=app_id, app_code=app_code)
        return self.get_configured_access_mode(app_id=app_id)

    def get_configured_access_mode(self, *, app_id: str) -> WebAppAccessMode:
        """Read policy for an App already resolved by management or live passport admission.

        Management can configure unpublished sites. Callers without prior publication
        admission must use get_access_mode. Unavailable Enterprise policy fails closed.
        """
        if not self._webapp_auth_enabled:
            return WebAppAccessMode.PUBLIC
        return self._policy.get_access_mode(app_id)

    def find_app_id_by_code(self, app_code: str) -> str | None:
        return self._access.find_app_id_by_code(app_code)

    def requires_permission_check(self, app_id: str) -> bool:
        return resolve_web_app_auth_type(self._policy.get_access_mode(app_id)) == WebAppAuthType.INTERNAL

    def is_user_allowed(self, *, user_id: str, app_id: str) -> bool:
        if not self._webapp_auth_enabled:
            return True

        return self._policy.is_user_allowed(user_id=user_id, app_id=app_id)

    def require_passport_access(self, *, app_id: str, grant: WebAppGrant | None) -> None:
        """An omitted grant is valid only when Enterprise access checks are disabled."""
        if grant is None:
            if self._webapp_auth_enabled:
                raise WebPassportAccessDeniedError()
            return
        if self._policy.get_access_mode(app_id) != grant.access_mode:
            raise WebPassportAccessDeniedError()
        self.require_passport_user(app_id=app_id, grant=grant)

    def require_passport_user(self, *, app_id: str, grant: WebAppGrant) -> None:
        """Apply the same user and SSO policy at admission and after reading runtime configuration."""
        mode = grant.access_mode
        if mode == WebAppAccessMode.PUBLIC:
            return
        if not grant.user_id or not grant.granted_at:
            raise WebPassportAccessDeniedError()
        if resolve_web_app_auth_type(mode) == WebAppAuthType.INTERNAL and not self._policy.is_user_allowed(
            user_id=grant.user_id, app_id=app_id
        ):
            raise WebPassportAccessDeniedError()
        self.require_login_since_sso_change(
            signed_in_at=grant.granted_at, external=mode == WebAppAccessMode.SSO_VERIFIED
        )

    def require_login_since_sso_change(self, *, signed_in_at: datetime, external: bool) -> None:
        """Refuse a login made before the SSO settings it relied on last changed.

        ``external`` picks the outside-user SSO settings, otherwise the workspace members' ones. Unavailable
        Enterprise policy fails closed with WebAppAccessUnavailableError.
        """
        if signed_in_at < self._policy.sso_updated_at(external=external):
            raise WebPassportAccessDeniedError("SSO settings have been updated. Please re-login.")

    def batch_get_access_modes(self, *, app_ids: Sequence[str]) -> Mapping[str, WebAppAccessMode]:
        """Return successfully parsed modes; missing IDs do not grant access."""
        if not self._webapp_auth_enabled or not app_ids:
            return dict.fromkeys(app_ids, WebAppAccessMode.PUBLIC)

        return self._get_access_modes(app_ids=app_ids)

    def batch_get_user_permissions(self, *, user_id: str, app_ids: Sequence[str]) -> Mapping[str, bool]:
        if not self._webapp_auth_enabled or not app_ids:
            return dict.fromkeys(app_ids, True)

        return self._get_user_permissions(user_id=user_id, app_ids=app_ids)
