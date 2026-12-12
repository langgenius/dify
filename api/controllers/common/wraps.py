from collections.abc import Callable
from functools import WRAPPER_ASSIGNMENTS, wraps

from werkzeug.exceptions import ServiceUnavailable

from configs import dify_config
from controllers.common.rbac import RBAC_CHECKS_ATTR, RBACCheck, enforce_rbac_checks
from libs.login import current_account_with_tenant

__all__ = ["assert_bearer_feature_enabled", "bearer_feature_required", "rbac_permission_required"]


def rbac_permission_required[**P, R](*checks: RBACCheck) -> Callable[[Callable[P, R]], Callable[P, R]]:
    if not checks:
        raise ValueError("rbac_permission_required requires at least one RBACCheck")

    def decorator(view: Callable[P, R]) -> Callable[P, R]:
        # updated=() keeps rbac_checks on the layer that declares it; Swagger docs still pass through.
        @wraps(view, assigned=(*WRAPPER_ASSIGNMENTS, "__apidoc__"), updated=())
        def decorated(*args: P.args, **kwargs: P.kwargs) -> R:
            if not dify_config.RBAC_ENABLED:
                return view(*args, **kwargs)
            current_user, current_tenant_id = current_account_with_tenant()
            enforce_rbac_checks(
                tenant_id=current_tenant_id,
                account_id=current_user.id,
                checks=checks,
                path_args=kwargs,
            )
            return view(*args, **kwargs)

        setattr(decorated, RBAC_CHECKS_ATTR, checks)
        return decorated

    return decorator


def assert_bearer_feature_enabled() -> None:
    """503 if ENABLE_OAUTH_BEARER is off, so minted tokens are refused as a disabled feature, not a bad bearer."""
    if not dify_config.ENABLE_OAUTH_BEARER:
        raise ServiceUnavailable("bearer_auth_disabled: set ENABLE_OAUTH_BEARER=true to enable")


def bearer_feature_required[**P, R](fn: Callable[P, R]) -> Callable[P, R]:
    @wraps(fn)
    def inner(*args: P.args, **kwargs: P.kwargs) -> R:
        assert_bearer_feature_enabled()
        return fn(*args, **kwargs)

    return inner
