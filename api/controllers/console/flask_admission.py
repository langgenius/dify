"""Flask adapter for Console API admission."""

from collections.abc import Callable, Sequence
from functools import wraps
from http import HTTPStatus
from typing import Concatenate

from flask import Response, abort, request
from werkzeug.exceptions import Forbidden, Unauthorized

from configs import dify_config
from controllers.common.rbac import RBAC_CHECKS_ATTR, RBACCheck, enforce_rbac_checks
from controllers.common.wraps import bearer_feature_required
from controllers.console.admin import admin_required
from controllers.console.workspace.error import AccountNotInitializedError
from controllers.console.wraps import (
    account_initialization_required,
    cloud_edition_billing_rate_limit_check,
    cloud_edition_billing_resource_check,
    enable_change_email,
    enterprise_license_required,
    is_allow_transfer_owner,
    setup_required,
)
from core.logging.context import get_request_id, get_trace_id
from enums import DeploymentEdition
from enums.account import TenantAccountRole
from extensions.ext_login import ACCOUNT_ONLY_ADMISSION_ATTR
from libs.login import (
    current_account_with_tenant,
    current_account_with_tenant_optional,
    login_required,
    login_required_allowing_disabled_member,
)
from libs.token import extract_console_cookie_token, is_admin_api_key_request
from machinery.context import AccountRequestContext, RequestContext
from models.account import AccountStatus
from services.system_feature_service import SystemFeatureService

# Log metadata and attachment routes must use the same legacy role gate as log contents.
LOG_READER_ROLES = frozenset(filter(TenantAccountRole.is_editing_role, TenantAccountRole))


def _refuse_unless_browser_session() -> None:
    """Raise Unauthorized for the admin API key and for any request without the Console session cookie.

    Generic Console login also admits admin-key impersonation. A credential that acts as an account must only be
    issued to, or managed by, that account's own browser session.
    """
    if is_admin_api_key_request(request) or not extract_console_cookie_token(request):
        raise Unauthorized("This action requires a browser session.")


def console_personal_account_admission[T, **P, R](
    view: Callable[Concatenate[T, AccountRequestContext, P], R],
) -> Callable[Concatenate[T, P], R | Response]:
    """Require an active browser account and CSRF, without an active workspace."""

    @wraps(view)
    def inject_account_context(self: T, /, *args: P.args, **kwargs: P.kwargs) -> R:
        account, _ = current_account_with_tenant_optional()
        if account is None or account.status != AccountStatus.ACTIVE:
            raise Unauthorized("Active account required.")
        context = AccountRequestContext(
            account_id=account.id,
            request_id=get_request_id(),
            trace_id=get_trace_id() or request.headers.get("X-Trace-Id"),
        )
        return view(self, context, *args, **kwargs)

    authenticated = login_required_allowing_disabled_member(inject_account_context)

    @wraps(view)
    def require_browser_session(self: T, /, *args: P.args, **kwargs: P.kwargs) -> R | Response:
        _refuse_unless_browser_session()
        return authenticated(self, *args, **kwargs)

    admitted = setup_required(require_browser_session)
    setattr(admitted, ACCOUNT_ONLY_ADMISSION_ATTR, True)
    return admitted


def console_account_only_identity[F: Callable[..., object]](view: F) -> F:
    """Resolve this view's signed-in account without requiring a current workspace."""
    setattr(view, ACCOUNT_ONLY_ADMISSION_ATTR, True)
    return view


def console_admin_admission[T, **P, R](
    view: Callable[Concatenate[T, P], R],
) -> Callable[Concatenate[T, P], R]:
    """Admit a configured admin API key without requiring a Console account."""

    return setup_required(admin_required(view))


def console_email_registration_admission[T, **P, R](
    view: Callable[Concatenate[T, P], R],
) -> Callable[Concatenate[T, P], R | Response]:
    """Apply the complete admission policy for anonymous email registration."""

    @wraps(view)
    def check_registration_features(self: T, /, *args: P.args, **kwargs: P.kwargs) -> R:
        if (
            not SystemFeatureService.is_email_password_login_enabled()
            or not SystemFeatureService.is_registration_allowed()
        ):
            abort(403)
        return view(self, *args, **kwargs)

    return setup_required(check_registration_features)


def console_account_admission[T, **P, R](
    *,
    editions: frozenset[DeploymentEdition] | None = None,
    require_feature: Callable[[], bool] | None = None,
    require_change_email_enabled: bool = False,
    require_initialized: bool = True,
    require_active_account: bool = False,
    require_valid_enterprise_license: bool = False,
    require_owner_transfer_enabled: bool = False,
    billing_resource: str | None = None,
    billing_rate_limit: str | None = None,
    require_oauth_bearer_enabled: bool = False,
    allowed_roles: frozenset[TenantAccountRole] | None = None,
    rbac_checks: Sequence[RBACCheck] | None = None,
    require_active_workspace: bool = True,
    allow_disabled_workspace_member: bool = False,
    require_browser_session: bool = False,
) -> Callable[
    [Callable[Concatenate[T, RequestContext, P], R]],
    Callable[Concatenate[T, P], R | Response],
]:
    """Declare Console account admission and inject a stable RequestContext.

    Checks run in a fixed order: setup, optional browser-session admission, login/CSRF (and active workspace seat unless
    ``allow_disabled_workspace_member=True`` or ``require_active_workspace=False``), optional
    account initialization and active status, edition, license, feature and billing/rate-limit checks, role/RBAC
    checks, then context construction.

    With ``require_active_workspace=False`` an account without a current workspace (or with a
    disabled seat in its current workspace) is admitted via the account-only loader with an empty
    ``active_workspace_id``; role and RBAC checks cannot be combined with it.

    ``require_browser_session=True`` refuses the admin API key right after setup, before any login is resolved.
    """
    if not require_active_workspace and (allowed_roles is not None or rbac_checks is not None):
        raise ValueError("Workspace role checks require an active workspace.")

    def decorator(
        view: Callable[Concatenate[T, RequestContext, P], R],
    ) -> Callable[Concatenate[T, P], R | Response]:
        @wraps(view)
        def inject_request_context(self: T, /, *args: P.args, **kwargs: P.kwargs) -> R:
            if require_active_workspace:
                account_with_tenant = current_account_with_tenant()
                account = account_with_tenant.account
                tenant_id = account_with_tenant.tenant_id
            else:
                signed_in, current_tenant_id = current_account_with_tenant_optional()
                if signed_in is None:
                    raise Unauthorized()
                if require_initialized and signed_in.status == AccountStatus.UNINITIALIZED:
                    raise AccountNotInitializedError()
                account = signed_in
                tenant_id = current_tenant_id or ""
            if require_active_account and account.status != AccountStatus.ACTIVE:
                raise Unauthorized("Active account required.")
            if allowed_roles is not None and not dify_config.RBAC_ENABLED and account.role not in allowed_roles:
                raise Forbidden()
            if rbac_checks is not None:
                enforce_rbac_checks(
                    tenant_id=tenant_id,
                    account_id=account.id,
                    checks=rbac_checks,
                    path_args=kwargs,
                )
            request_context = RequestContext(
                account_id=account.id,
                active_workspace_id=tenant_id,
                request_id=get_request_id(),
                trace_id=get_trace_id() or request.headers.get("X-Trace-Id"),
            )
            return view(self, request_context, *args, **kwargs)

        if rbac_checks is not None:
            setattr(inject_request_context, RBAC_CHECKS_ATTR, rbac_checks)

        admitted: Callable[Concatenate[T, P], R | Response] = inject_request_context
        if billing_rate_limit is not None:
            admitted = cloud_edition_billing_rate_limit_check(billing_rate_limit)(admitted)
        if billing_resource is not None:
            admitted = cloud_edition_billing_resource_check(billing_resource)(admitted)
        if require_change_email_enabled:
            admitted = enable_change_email(admitted)
        if require_owner_transfer_enabled:
            admitted = is_allow_transfer_owner(admitted)
        if require_oauth_bearer_enabled:
            admitted = bearer_feature_required(admitted)
        if require_valid_enterprise_license:
            admitted = enterprise_license_required(admitted)
        if require_feature is not None:
            admitted = enforce_feature(admitted)
        if editions is not None:
            admitted = enforce_edition(admitted)
        if require_initialized and require_active_workspace:
            admitted = account_initialization_required(admitted)
        if allow_disabled_workspace_member or not require_active_workspace:
            admitted = login_required_allowing_disabled_member(admitted)
        else:
            admitted = login_required(admitted)
        if require_browser_session:
            admitted = browser_session_only(admitted)
        admitted = setup_required(admitted)
        if not require_active_workspace:
            setattr(admitted, ACCOUNT_ONLY_ADMISSION_ATTR, True)

        return admitted

    def enforce_feature(
        admitted: Callable[Concatenate[T, P], R | Response],
    ) -> Callable[Concatenate[T, P], R | Response]:
        @wraps(admitted)
        def checked(self: T, /, *args: P.args, **kwargs: P.kwargs) -> R | Response:
            if require_feature is not None and not require_feature():
                abort(HTTPStatus.NOT_FOUND)
            return admitted(self, *args, **kwargs)

        return checked

    def browser_session_only(
        admitted: Callable[Concatenate[T, P], R | Response],
    ) -> Callable[Concatenate[T, P], R | Response]:
        @wraps(admitted)
        def checked(self: T, /, *args: P.args, **kwargs: P.kwargs) -> R | Response:
            _refuse_unless_browser_session()
            return admitted(self, *args, **kwargs)

        return checked

    def enforce_edition(
        admitted: Callable[Concatenate[T, P], R | Response],
    ) -> Callable[Concatenate[T, P], R | Response]:
        @wraps(admitted)
        def checked(self: T, /, *args: P.args, **kwargs: P.kwargs) -> R | Response:
            if editions is not None and dify_config.DEPLOYMENT_EDITION not in editions:
                abort(HTTPStatus.NOT_FOUND)
            return admitted(self, *args, **kwargs)

        return checked

    return decorator
