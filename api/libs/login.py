from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import TYPE_CHECKING, Any, Concatenate, NamedTuple, cast, overload

from flask import Response, current_app, g, has_request_context, request
from flask_login.config import EXEMPT_METHODS
from werkzeug.exceptions import Unauthorized
from werkzeug.local import LocalProxy

from configs import dify_config
from dify_app import DifyApp
from enums.account import TenantAccountJoinStatus
from extensions.ext_login import DifyLoginManager
from libs.exception import WorkspaceMemberDisabledError
from libs.token import check_csrf_token
from machinery.errors import ActiveWorkspaceRequiredError
from models import Account

if TYPE_CHECKING:
    from models.model import EndUser


class AccountWithTenant(NamedTuple):
    """Authenticated account and its active tenant."""

    account: Account
    tenant_id: str


def _resolve_current_user() -> EndUser | Account | None:
    """
    Resolve the current user proxy to its underlying user object.
    This keeps unit tests working when they patch `current_user` directly
    instead of bootstrapping a full Flask-Login manager.
    """
    user_proxy = current_user
    get_current_object = getattr(user_proxy, "_get_current_object", None)
    return get_current_object() if callable(get_current_object) else user_proxy  # type: ignore


def current_request_actor_id() -> str:
    """Return the signed-in Console account or end-user ID for a runtime credential refresh."""
    from models.model import EndUser

    user = _resolve_current_user()
    if not isinstance(user, (Account, EndUser)):
        raise TypeError(f"current_user must be Account or EndUser, got {type(user).__name__}")
    return user.id


def _get_login_manager() -> DifyLoginManager:
    """Return the project login manager with Dify's narrowed unauthorized contract."""
    app = cast(DifyApp, current_app)
    return app.login_manager


def current_account_with_tenant() -> AccountWithTenant:
    """
    Resolve the underlying account for the current user proxy and ensure tenant context exists.
    Allows tests to supply plain Account mocks without the LocalProxy helper.
    """
    user = _resolve_current_user()

    if not isinstance(user, Account):
        raise ValueError("current_user must be an Account instance")
    tenant_id = user.current_tenant_id
    if tenant_id is None:
        raise ActiveWorkspaceRequiredError()
    return AccountWithTenant(account=user, tenant_id=tenant_id)


def current_account_with_tenant_optional() -> tuple[Account | None, str | None]:
    try:
        user = _resolve_current_user()
    except Unauthorized:
        return None, None

    if not isinstance(user, Account):
        return None, None
    if not bool(getattr(user, "is_authenticated", False)):
        return None, None
    return user, user.current_tenant_id


def resolve_account_fallback(
    current_user: Account | None = None,
    current_tenant_id: str | None = None,
    *,
    fallback_tenant_id: str | None = None,
) -> AccountWithTenant:
    """
    If the provided current user and tenant ID is None, fallback to current_account_with_tenant.
    This is useful for those service layers whose controllers are not migrated to use DI for
    resolving current user yet.

    TODO: this should be removed after all ctrls (especially service API) are migrated
    """
    if current_user is not None:
        tenant_id = current_tenant_id or fallback_tenant_id
        if tenant_id is None:
            raise ValueError("current_tenant_id is required when current_user is provided.")
        return AccountWithTenant(account=current_user, tenant_id=tenant_id)
    return current_account_with_tenant()


def resolve_tenant_id_fallback(current_tenant_id: str | None = None) -> str:
    """
    If the provided tenant ID is None, fallback to the tenant resolved from current_account_with_tenant.
    This is useful for tenant-only service paths whose controllers are not all migrated to tenant injection yet.

    TODO: this should be removed after all ctrls (especially service API) are migrated
    """
    if current_tenant_id is not None:
        return current_tenant_id
    return current_account_with_tenant().tenant_id


def _wrap_login_required[R](
    func: Callable[..., R], *, allow_disabled_workspace_member: bool
) -> Callable[..., R | Response]:
    """Enforce session authentication, CSRF, and active workspace seat status.

    Preconditions: runs inside a Flask request context unless ``LOGIN_DISABLED`` is set.
    Postconditions: rejects unauthenticated callers with 401 and, unless explicitly opted out,
    rejects accounts whose resolved current workspace seat is ``disabled`` with 403
    ``workspace_member_disabled`` without clearing session cookies or querying Billing.
    """

    @wraps(func)
    def decorated_view(*args: Any, **kwargs: Any) -> R | Response:
        # The overloads keep Resource methods method-aware for pyrefly while
        # preserving support for plain Flask view functions.
        if request.method in EXEMPT_METHODS or dify_config.LOGIN_DISABLED:
            return current_app.ensure_sync(func)(*args, **kwargs)

        user = _resolve_current_user()
        if user is None or not user.is_authenticated:
            # `DifyLoginManager` guarantees that the registered unauthorized handler
            # is surfaced here as a concrete Flask `Response`.
            unauthorized_response: Response = _get_login_manager().unauthorized()
            return unauthorized_response
        g._login_user = user
        # we put csrf validation here for less conflicts
        # TODO: maybe find a better place for it.
        check_csrf_token(request, user.id)
        if (
            not allow_disabled_workspace_member
            and isinstance(user, Account)
            and user.current_tenant_join_status == TenantAccountJoinStatus.DISABLED
        ):
            raise WorkspaceMemberDisabledError()
        return current_app.ensure_sync(func)(*args, **kwargs)

    return decorated_view


@overload
def login_required[T, **P, R](
    func: Callable[Concatenate[T, P], R],
) -> Callable[Concatenate[T, P], R | Response]: ...


@overload
def login_required[**P, R](func: Callable[P, R]) -> Callable[P, R | Response]: ...


def login_required[R](func: Callable[..., R]) -> Callable[..., R | Response]:
    """
    If you decorate a view with this, it will ensure that the current user is
    logged in and authenticated before calling the actual view. (If they are
    not, it calls the :attr:`LoginManager.unauthorized` callback.) For
    example::

        @app.route('/post')
        @login_required
        def post():
            pass

    If there are only certain times you need to require that your user is
    logged in, you can do so with::

        if not current_user.is_authenticated:
            return current_app.login_manager.unauthorized()

    ...which is essentially the code that this function adds to your views.

    It can be convenient to globally turn off authentication when unit testing.
    To enable this, if the application configuration variable `LOGIN_DISABLED`
    is set to `True`, this decorator will be ignored.

    .. Note ::

        Per `W3 guidelines for CORS preflight requests
        <http://www.w3.org/TR/cors/#cross-origin-request-with-preflight-0>`_,
        HTTP ``OPTIONS`` requests are exempt from login checks.

    :param func: The view function to decorate.
    :type func: function
    """
    return _wrap_login_required(func, allow_disabled_workspace_member=False)


def login_required_allowing_disabled_member[T, **P, R](
    func: Callable[Concatenate[T, P], R],
) -> Callable[Concatenate[T, P], R | Response]:
    """Require authentication and CSRF while admitting a disabled seat in the current workspace.

    Preconditions: reserved for bootstrap and account-scoped endpoints (such as
    ``GET /account/profile``, ``GET /workspaces``, ``POST /workspaces``, and ``POST /workspaces/switch``).
    Postconditions: preserves normal 401 and CSRF enforcement without rejecting a disabled seat.
    """
    return _wrap_login_required(func, allow_disabled_workspace_member=True)


def _get_user() -> EndUser | Account | None:
    if has_request_context():
        if "_login_user" not in g:
            _get_login_manager().load_user_from_request_context()

        return g._login_user

    return None


#: A proxy for the current user. If no user is logged in, this will be an
#: anonymous user
# NOTE: Any here, but use _get_current_object to check the fields
current_user: Any = LocalProxy(lambda: _get_user())
