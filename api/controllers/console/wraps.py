import contextlib
import json
from collections.abc import Callable
from functools import wraps
from typing import Any, Concatenate, Protocol, cast, overload

from flask import abort, request
from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from werkzeug.exceptions import Forbidden, ServiceUnavailable, UnprocessableEntity

from configs import dify_config
from controllers.common.rbac import RBACPermission, RBACResourceScope
from controllers.common.wraps import rbac_permission_required
from controllers.console.auth.error import AuthenticationFailedError, EmailCodeError
from controllers.console.error import PaidPlanRequiredError
from controllers.console.file_upload_source import FileUploadSource
from controllers.console.workspace.error import AccountNotInitializedError
from core.db.session_factory import session_factory
from enums import CloudPlan, DeploymentEdition
from extensions.ext_application_services import application_services
from libs.encryption import FieldEncryption
from libs.external_api import document_errors
from libs.login import current_account_with_tenant
from models import Account
from models.account import AccountStatus
from models.model import DifySetup
from services.app_quota_service import AppQuotaService
from services.entities.feature_entities import LicenseStatus
from services.errors.base import NoPermissionError
from services.errors.billing import BillingError
from services.feature_service import FeatureService
from services.knowledge_rate_limit_service import KnowledgeRateLimitExceededError, enforce_knowledge_rate_limit
from services.operation_service import OperationService, UtmInfo
from services.system_feature_service import SystemFeatureService

from .error import NotInitValidateError, NotSetupError, UnauthorizedAndForceLogout

# Re-exported so controllers can import the RBAC enums and decorator alongside
# other console wraps from this module.
__all__ = ["RBACPermission", "RBACResourceScope", "rbac_permission_required"]

# Field names for decryption
FIELD_NAME_PASSWORD = "password"
FIELD_NAME_CODE = "code"

# Error messages for decryption failures
ERROR_MSG_INVALID_ENCRYPTED_DATA = "Invalid encrypted data"
ERROR_MSG_INVALID_ENCRYPTED_CODE = "Invalid encrypted code"


class OnceTrueCallable[**P](Protocol):
    def __call__(self, *args: P.args, **kwargs: P.kwargs) -> bool: ...

    def mark_success(self) -> None: ...

    def reset_success(self) -> None: ...


def once_true[**P](func: Callable[P, bool]) -> OnceTrueCallable[P]:
    """Wrap a predicate so only a strict True result is memoized."""
    has_success = False

    def mark_success() -> None:
        nonlocal has_success

        has_success = True

    def reset_success() -> None:
        nonlocal has_success

        has_success = False

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> bool:
        nonlocal has_success

        if has_success:
            return True

        result = func(*args, **kwargs)
        if result is True:
            has_success = True

        return result

    wrapper.mark_success = mark_success  # type: ignore[attr-defined]
    wrapper.reset_success = reset_success  # type: ignore[attr-defined]
    return cast(OnceTrueCallable[P], wrapper)


def mark_setup_completed() -> None:
    """Remember in this process that one-time self-hosted setup has completed."""
    _is_setup_completed.mark_success()


@once_true
def _is_setup_completed() -> bool:
    """Check whether setup exists, caching only successful observations.

    Use `once_true` instead of `@cache` because a pre-setup False result must not be memoized.
    The read uses its own short session, closed before returning, so this check
    never leaves a request-scoped transaction open for the wrappers and view
    that follow (nor touches one the request already holds).
    """
    with session_factory.create_session() as session:
        return session.scalar(select(DifySetup).limit(1)) is not None


@overload
def account_initialization_required[T, **P, R](
    view: Callable[Concatenate[T, P], R],
) -> Callable[Concatenate[T, P], R]: ...


@overload
def account_initialization_required[**P, R](view: Callable[P, R]) -> Callable[P, R]: ...


def account_initialization_required[R](view: Callable[..., R]) -> Callable[..., R]:
    @wraps(view)
    def decorated(*args: Any, **kwargs: Any) -> R:
        # The overloads keep Resource methods method-aware for pyrefly while
        # preserving support for plain functions used in tests and utilities.
        # check account initialization
        current_user, _ = current_account_with_tenant()
        if current_user.status == AccountStatus.UNINITIALIZED:
            raise AccountNotInitializedError()

        return view(*args, **kwargs)

    return decorated


def only_edition_cloud[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD:
            abort(404)

        return view(*args, **kwargs)

    return decorated


def only_edition_enterprise[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.ENTERPRISE:
            abort(404)

        return view(*args, **kwargs)

    return decorated


def only_edition_self_hosted[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD:
            abort(404)

        return view(*args, **kwargs)

    return decorated


def is_cloud_edition_billing_paid_plan(tenant_id: str) -> bool:
    """Return whether a Cloud workspace has a paid subscription.

    Keep this predicate shared with the mutation decorator so read endpoints can
    expose an entitlement flag without rejecting Sandbox workspaces that need to
    render an upgrade state.
    """

    try:
        plan = FeatureService.get_workspace_plan(tenant_id)
    except BillingError as exc:
        raise ServiceUnavailable("Billing entitlement is temporarily unavailable.") from exc
    return plan is not None and plan.is_paid


def evaluation_edition_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Run the view only when Evaluation is available on this deployment, or return 404."""

    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        if not FeatureService.is_evaluation_supported():
            abort(404)

        return view(*args, **kwargs)

    return decorated


def workflow_point_and_talk_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Run the view only when Point and Talk is enabled on this deployment, or return 404."""

    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        if not FeatureService.is_workflow_point_and_talk_enabled():
            abort(404)

        return view(*args, **kwargs)

    return decorated


def evaluation_paid_plan_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Admit an authenticated Evaluation request only when the workspace may use Evaluation.

    Shares ``FeatureService.can_use_evaluation`` with the ``evaluation_enabled`` feature flag.
    The caller must authenticate and initialize the account first. On success the
    view runs unchanged; Cloud Sandbox raises 403, and billing failures raise 503.
    """

    @wraps(view)
    def evaluation_plan_decorated(*args: P.args, **kwargs: P.kwargs):
        _, tenant_id = current_account_with_tenant()
        try:
            allowed = FeatureService.can_use_evaluation(tenant_id)
        except BillingError as exc:
            raise ServiceUnavailable("Billing entitlement is temporarily unavailable.") from exc
        if not allowed:
            raise PaidPlanRequiredError()
        return view(*args, **kwargs)

    return document_errors(evaluation_plan_decorated, PaidPlanRequiredError)


def _require_workspace_paid_plan(entitlement_check: Callable[[str], bool]) -> None:
    _, tenant_id = current_account_with_tenant()
    try:
        allowed = entitlement_check(tenant_id)
    except BillingError as exc:
        raise ServiceUnavailable("Billing entitlement is temporarily unavailable.") from exc
    if not allowed:
        raise PaidPlanRequiredError()


def local_plugin_package_paid_plan_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Admit a non-marketplace plugin package upload, install, or upgrade only when entitled.

    Covers local package/bundle and GitHub release package paths.

    Preconditions: the caller has authenticated and initialized an active workspace.
    Postconditions: outside Cloud and on Cloud paid plans, delegates to ``view`` unchanged;
    on Cloud Sandbox raises ``PaidPlanRequiredError`` (403) before reading uploads, downloading
    packages, or contacting the plugin daemon; on ``BillingError`` raises ``ServiceUnavailable``
    (503) so the check fails closed without mutating state.
    """

    @wraps(view)
    def local_plugin_package_plan_decorated(*args: P.args, **kwargs: P.kwargs):
        _require_workspace_paid_plan(FeatureService.can_install_local_plugin_package)
        return view(*args, **kwargs)

    return document_errors(local_plugin_package_plan_decorated, PaidPlanRequiredError)


def plugin_debugging_paid_plan_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Admit a plugin remote-debugging key request only when the workspace is entitled.

    Preconditions: the caller has authenticated and initialized an active workspace.
    Postconditions: outside Cloud and on Cloud paid plans, delegates to ``view`` unchanged;
    on Cloud Sandbox raises ``PaidPlanRequiredError`` (403) before requesting a debugging key
    from the plugin daemon; on ``BillingError`` raises ``ServiceUnavailable`` (503) so the
    check fails closed without mutating state.
    """

    @wraps(view)
    def plugin_debugging_plan_decorated(*args: P.args, **kwargs: P.kwargs):
        _require_workspace_paid_plan(FeatureService.can_debug_plugin)
        return view(*args, **kwargs)

    return document_errors(plugin_debugging_plan_decorated, PaidPlanRequiredError)


def cloud_edition_billing_paid_plan_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        _, current_tenant_id = current_account_with_tenant()
        if not is_cloud_edition_billing_paid_plan(current_tenant_id):
            raise PaidPlanRequiredError()
        return view(*args, **kwargs)

    return decorated


def cloud_edition_billing_resource_check[**P, R](resource: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    def interceptor(view: Callable[P, R]):
        @wraps(view)
        def decorated(*args: P.args, **kwargs: P.kwargs):
            _, current_tenant_id = current_account_with_tenant()
            if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD:
                return view(*args, **kwargs)

            if resource == "vector_space":
                vector_space = application_services().feature_queries.get_workspace_vector_space(current_tenant_id)
                if 0 < vector_space.limit <= vector_space.size:
                    abort(
                        403,
                        "The capacity of the knowledge storage space has reached the limit of your subscription.",
                    )
                return view(*args, **kwargs)

            if resource == "apps":
                try:
                    AppQuotaService.check_workspace_preflight_quota(tenant_id=current_tenant_id, added_slots=1)
                except NoPermissionError as exc:
                    abort(403, str(exc))
                return view(*args, **kwargs)

            features = FeatureService.get_features(current_tenant_id, exclude_vector_space=True)
            members = features.members
            documents_upload_quota = features.documents_upload_quota
            annotation_quota_limit = features.annotation_quota_limit
            if resource == "members" and 0 < members.limit <= members.size:
                abort(403, "The number of members has reached the limit of your subscription.")
            elif resource == "documents" and 0 < documents_upload_quota.limit <= documents_upload_quota.size:
                # Shared upload routes charge only uploads for knowledge ingestion.
                if FileUploadSource.from_request() is not None:
                    abort(403, "The number of documents has reached the limit of your subscription.")
            elif resource == "workspace_custom" and not features.can_replace_logo:
                abort(403, "The workspace custom feature has reached the limit of your subscription.")
            elif resource == "annotation":
                if (
                    annotation_quota_limit.limit > 0
                    and application_services().annotation_queries.count_workspace_annotations(
                        tenant_id=current_tenant_id
                    )
                    >= annotation_quota_limit.limit
                ):
                    abort(403, "The annotation quota has reached the limit of your subscription.")
            return view(*args, **kwargs)

        return decorated

    return interceptor


def check_cloud_edition_billing_knowledge_limit(resource: str, tenant_id: str | None = None) -> None:
    resolved_tenant_id = tenant_id if tenant_id is not None else current_account_with_tenant()[1]
    if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD or resource != "add_segment":
        return

    if FeatureService.get_workspace_plan(resolved_tenant_id) == CloudPlan.SANDBOX:
        abort(
            403,
            "To unlock this feature and elevate your Dify experience, please upgrade to a paid plan.",
        )


def cloud_edition_billing_knowledge_limit_check[**P, R](
    resource: str,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    def interceptor(view: Callable[P, R]):
        @wraps(view)
        def decorated(*args: P.args, **kwargs: P.kwargs):
            _, current_tenant_id = current_account_with_tenant()
            check_cloud_edition_billing_knowledge_limit(resource, current_tenant_id)
            return view(*args, **kwargs)

        return decorated

    return interceptor


def check_knowledge_rate_limit(enforce: Callable[[str], None] = enforce_knowledge_rate_limit) -> None:
    _, current_tenant_id = current_account_with_tenant()
    try:
        enforce(current_tenant_id)
    except KnowledgeRateLimitExceededError as error:
        abort(403, str(error))


def cloud_edition_billing_rate_limit_check[**P, R](resource: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    def interceptor(view: Callable[P, R]):
        @wraps(view)
        def decorated(*args: P.args, **kwargs: P.kwargs):
            if resource == "knowledge":
                check_knowledge_rate_limit()
            return view(*args, **kwargs)

        return decorated

    return interceptor


def cloud_utm_record[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        with contextlib.suppress(Exception):
            utm_info = request.cookies.get("utm_info")
            if dify_config.DEPLOYMENT_EDITION == DeploymentEdition.CLOUD and utm_info:
                _, current_tenant_id = current_account_with_tenant()
                utm_info_dict: UtmInfo = json.loads(utm_info)
                OperationService.record_utm(current_tenant_id, utm_info_dict)

        return view(*args, **kwargs)

    return decorated


@overload
def setup_required[T, **P, R](
    view: Callable[Concatenate[T, P], R],
) -> Callable[Concatenate[T, P], R]: ...


@overload
def setup_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Require self-hosted bootstrap setup before serving protected routes."""
    ...


def setup_required[R](view: Callable[..., R]) -> Callable[..., R]:
    @wraps(view)
    def decorated(*args: Any, **kwargs: Any) -> R:
        # The overloads keep Resource methods method-aware for pyrefly while
        # preserving support for plain functions used in tests and utilities.
        # check setup
        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD and not _is_setup_completed():
            if dify_config.INIT_PASSWORD:
                raise NotInitValidateError()
            raise NotSetupError()

        return view(*args, **kwargs)

    return decorated


def enterprise_license_required[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        if SystemFeatureService.get_license_status() in [
            LicenseStatus.INACTIVE,
            LicenseStatus.EXPIRED,
            LicenseStatus.LOST,
        ]:
            raise UnauthorizedAndForceLogout("Your license is invalid. Please contact your administrator.")

        return view(*args, **kwargs)

    return decorated


def _login_method_required[**P, R](view: Callable[P, R], is_enabled: Callable[[], bool]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs) -> R:
        if not is_enabled():
            abort(403)
        return view(*args, **kwargs)

    return decorated


def email_password_login_enabled[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    return _login_method_required(view, lambda: SystemFeatureService.is_email_password_login_enabled())


def email_code_login_enabled[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    return _login_method_required(view, lambda: SystemFeatureService.is_email_code_login_enabled())


def social_oauth_login_enabled[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        if not dify_config.ENABLE_SOCIAL_OAUTH_LOGIN:
            abort(403)
        return view(*args, **kwargs)

    return decorated


def enable_change_email[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        if SystemFeatureService.is_change_email_enabled():
            return view(*args, **kwargs)

        # otherwise, return 403
        abort(403)

    return decorated


def is_allow_transfer_owner[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        from libs.workspace_permission import check_workspace_owner_transfer_permission

        _, current_tenant_id = current_account_with_tenant()
        # Check both billing/plan level and workspace policy level permissions
        features = application_services().feature_queries.get_workspace_features(current_tenant_id)
        check_workspace_owner_transfer_permission(
            current_tenant_id,
            owner_transfer_allowed=features.is_allow_transfer_workspace,
        )
        return view(*args, **kwargs)

    return decorated


def knowledge_pipeline_publish_enabled[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        _, current_tenant_id = current_account_with_tenant()
        features = FeatureService.get_features(current_tenant_id, exclude_vector_space=True)
        if features.knowledge_pipeline.publish_enabled:
            return view(*args, **kwargs)
        abort(403)

    return decorated


def edit_permission_required[**P, R](f: Callable[P, R]) -> Callable[P, R]:
    @wraps(f)
    def decorated_function(*args: P.args, **kwargs: P.kwargs):
        from libs.login import current_user

        if not dify_config.RBAC_ENABLED:
            user = current_user._get_current_object()  # type: ignore
            if not isinstance(user, Account):
                raise Forbidden()
            if not current_user.has_edit_permission:
                raise Forbidden()
        return f(*args, **kwargs)

    return decorated_function


def is_admin_or_owner_required[**P, R](f: Callable[P, R]) -> Callable[P, R]:
    @wraps(f)
    def decorated_function(*args: P.args, **kwargs: P.kwargs):
        from libs.login import current_user

        if not dify_config.RBAC_ENABLED:
            user = current_user._get_current_object()
            if not isinstance(user, Account) or not user.is_admin_or_owner:
                raise Forbidden()
        return f(*args, **kwargs)

    return decorated_function


def _decrypt_field(field_name: str, error_class: type[Exception], error_message: str) -> None:
    """
    Helper to decode a Base64 encoded field in the request payload.

    Args:
        field_name: Name of the field to decode
        error_class: Exception class to raise on decoding failure
        error_message: Error message to include in the exception
    """
    if not request or not request.is_json:
        return
    # Get the payload dict - it's cached and mutable
    payload = request.get_json()
    if not payload or field_name not in payload:
        return
    encoded_value = payload[field_name]
    decoded_value = FieldEncryption.decrypt_field(encoded_value)

    # If decoding failed, raise error immediately
    if decoded_value is None:
        raise error_class(error_message)

    # Update payload dict in-place with decoded value
    # Since payload is a mutable dict and get_json() returns the cached reference,
    # modifying it will affect all subsequent accesses including console_ns.payload
    payload[field_name] = decoded_value


def decrypt_password_field[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """
    Decorator to decrypt password field in request payload.

    Automatically decrypts the 'password' field if encryption is enabled.
    If decryption fails, raises AuthenticationFailedError.

    Usage:
        @decrypt_password_field
        def post(self):
            args = LoginPayload.model_validate(console_ns.payload)
            # args.password is now decrypted
    """

    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        _decrypt_field(FIELD_NAME_PASSWORD, AuthenticationFailedError, ERROR_MSG_INVALID_ENCRYPTED_DATA)
        return view(*args, **kwargs)

    return decorated


def decrypt_code_field[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """
    Decorator to decrypt verification code field in request payload.

    Automatically decrypts the 'code' field if encryption is enabled.
    If decryption fails, raises EmailCodeError.

    Usage:
        @decrypt_code_field
        def post(self):
            args = EmailCodeLoginPayload.model_validate(console_ns.payload)
            # args.code is now decrypted
    """

    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs):
        _decrypt_field(FIELD_NAME_CODE, EmailCodeError, ERROR_MSG_INVALID_ENCRYPTED_CODE)
        return view(*args, **kwargs)

    return decorated


def with_current_tenant_id[T, **P, R](
    view: Callable[Concatenate[T, str, P], R],
) -> Callable[Concatenate[T, P], R]:
    @wraps(view)
    def decorated(self: T, *args: P.args, **kwargs: P.kwargs) -> R:
        _, current_tenant_id = current_account_with_tenant()
        return view(self, current_tenant_id, *args, **kwargs)

    return decorated


def with_current_user[T, **P, R](
    view: Callable[Concatenate[T, Account, P], R],
) -> Callable[Concatenate[T, P], R]:
    """Inject the current authenticated Account into the handler as the first argument after self.

    Usage::

        class MyResource(Resource):
            @login_required
            @with_current_user
            def get(self, current_user: Account):
                ...
    """

    @wraps(view)
    def decorated(self: T, *args: P.args, **kwargs: P.kwargs) -> R:
        current_user, _ = current_account_with_tenant()
        return view(self, current_user, *args, **kwargs)

    return decorated


def with_current_user_id[T, **P, R](
    view: Callable[Concatenate[T, str, P], R],
) -> Callable[Concatenate[T, P], R]:
    """Inject the current authenticated user's ID (as a string) into the handler.

    Use this when the handler only needs the user ID and not the full Account object.

    Usage::

        class MyResource(Resource):
            @login_required
            @with_current_user_id
            def get(self, current_user_id: str):
                ...
    """

    @wraps(view)
    def decorated(self: T, *args: P.args, **kwargs: P.kwargs) -> R:
        current_user, _ = current_account_with_tenant()
        return view(self, current_user.id, *args, **kwargs)

    return decorated


def validate_request[M: BaseModel](model: type[M]) -> M:
    """Parse and validate the current request without exposing submitted values."""

    # TODO: Standardize request parsing and structured validation errors after
    # auditing callers. Malformed or falsy JSON currently becomes {}, allowing
    # optional payloads to succeed as no-ops; validation details currently travel
    # as a JSON string in the error message.
    if request.method == "GET":
        raw = request.args.to_dict(flat=True)
    elif request.method == "DELETE":
        raw = request.args.to_dict(flat=True) or (request.get_json(silent=True) or {})
    else:
        raw = request.get_json(silent=True) or {}

    return validate_payload(model, raw)


def validate_payload[M: BaseModel](model: type[M], raw: object) -> M:
    """Serialize only public validation details for request data."""
    try:
        return model.model_validate(raw)
    except ValidationError as exc:
        errors = exc.errors(include_url=False, include_input=False, include_context=False)
        raise UnprocessableEntity(json.dumps(errors)) from None


def model_validate[T, M: BaseModel, **P, R](
    model: type[M],
) -> Callable[
    [Callable[Concatenate[T, M, P], R]],
    Callable[Concatenate[T, P], R],
]:
    """Validate request data and inject the model instance as the first arg after self.

    Source is determined by HTTP method:
      GET -> request.args
      DELETE -> request.args, falling back to JSON body when the query string is empty
      POST/PUT/PATCH -> JSON body
    """

    def decorator(
        view: Callable[Concatenate[T, M, P], R],
    ) -> Callable[Concatenate[T, P], R]:
        @wraps(view)
        def wrapper(self: T, *args: P.args, **kwargs: P.kwargs) -> R:
            return view(self, validate_request(model), *args, **kwargs)

        return wrapper

    return decorator
